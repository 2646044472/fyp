#!/usr/bin/env python3
"""Loopback FPN+C capture and demonstration verification."""
import argparse
import base64
import fcntl
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import threading
import time
from functools import cached_property
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import urlsplit

from fpn_c_e10_shadow import PIPELINE, ShadowFailure, load_pipeline, parse_manifest
from station_camera_power import CameraPower
from enrollment_final_rank import patch_detail

GEOMETRY = "fpn-native-gray128-v1"
MAX_FRAME_AGE = 1.2
SCORE_AGE_LIMIT = 1.25
DEMO_MATCH_THRESHOLD = 0.80
CAPTURE_COUNT = 10
TEMPLATE_COUNT = 5
# Explicitly separate from old 8088, which may still own the camera.
PORT = 8080
CAPTURE_SOURCE = "fpn-c-e10-v3-video-native"
MPD_ROI_ROUTE = re.compile(
    r"/api/library/mpd/roi/(mpd-[0-9]{3}-[lr])"
    r"(?:/([1-9][0-9]?)(?:\.png|/(original\.jpg|preview\.jpg|detail\.png|detail-preview\.jpg)))?"
)
MPD_ROI_FILE = re.compile(r"([0-9]{3})/\1_[12]_[hm]_([lr])_[0-9]{2}\.png")
START_ERRORS = {
    "Enter a name and choose left or right hand.": "Enter a display name and choose the left or right hand.",
    "user must contain a letter or number": "Enter a valid ID.",
    "Invalid enrollment request ID. Start again.": "Invalid enrollment session. Start again.",
    "The hand suffix in the ID does not match the selected hand.": "The hand suffix in the ID does not match the selected hand.",
    "An enrollment is already in progress. Cancel it first.": "A capture session is already in progress. Save or cancel it first.",
    "This enrollment request has ended. Start again.": "This capture session has ended. Start again.",
    "This ID is already enrolled. Choose another ID.": "This ID is already enrolled. Use a different ID for a new session.",
    "The hand in the original ID differs from the selected hand.": "The other hand is already enrolled under this ID.",
}


class VerificationUnavailable(ValueError):
    """A recoverable verification request with a message for the station UI."""


def identify_namespace(config):
    signature = ":".join((PIPELINE, GEOMETRY, config["fpn"][1], config["c"][1]))
    return hashlib.sha256(signature.encode("ascii")).hexdigest()


def open_workspace(path, identity):
    """Use an empty exclusive directory or one marked for these exact assets."""
    if path.is_symlink():
        raise ShadowFailure("runtime_path_must_not_be_symlink")
    if not path.is_dir():
        path.mkdir(mode=0o700, parents=False, exist_ok=False)
    if path.stat().st_mode & 0o077:
        raise ShadowFailure("runtime_must_be_private_0700")
    marker = path / ".fpn-c-e10-runtime.json"
    lock = path / ".fpn-c-e10-lock"
    if not marker.exists() and not marker.is_symlink() and set(path.iterdir()) - {lock}:
        raise ShadowFailure("runtime_not_empty_or_legacy")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(fd, "r+", encoding="ascii")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        expected = {"geometry": GEOMETRY, "identity": identity, "schema": 1}
        if marker.exists() or marker.is_symlink():
            if marker.is_symlink() or json.loads(marker.read_text("ascii")) != expected:
                raise ShadowFailure("runtime_identity_mismatch")
        elif set(path.iterdir()) != {lock}:
            raise ShadowFailure("runtime_not_empty_or_legacy")
        else:
            with marker.open("x", encoding="ascii") as file:
                json.dump(expected, file)
        gallery = path / "templates"
        if gallery.is_symlink() or any(f.is_symlink() for f in gallery.glob("*")):
            raise ShadowFailure("runtime_templates_must_not_be_symlinks")
        return handle
    except BaseException:
        handle.close()
        # Do not remove the lock file; another process may own the inode.
        raise


def classify_frame(np, cv, backend, model, rgb, *, processed_age):
    """Evaluate exactly the captured RGB; a low confidence is not 'no hand'."""
    roi, reason, corners = backend.crop_gray(model, rgb, device="cpu")
    if processed_age() > MAX_FRAME_AGE:
        return None, None, {"contrast": 0., "sharpness": 0.}, "fpn_frame_stale"
    if roi is None:
        directional = (reason == "invalid_original_geometry" and corners is not None and corners.shape == (4, 2)
                       and np.isfinite(corners).all() and cv.isContourConvex(corners.astype(np.float32)))
        return None, corners if directional else None, {"contrast": 0., "sharpness": 0.}, reason
    if (roi.dtype != np.uint8 or roi.shape != (128, 128)
            or corners.shape != (4, 2) or not np.isfinite(corners).all()):
        return None, None, {"contrast": 0., "sharpness": 0.}, "fpn_output_mismatch"
    x = roi.astype(np.float32)
    gx = cv.Sobel(x, cv.CV_32F, 1, 0, ksize=3)
    gy = cv.Sobel(x, cv.CV_32F, 0, 1, ksize=3)
    quality = {"contrast": float(np.std(x)), "sharpness": float(np.var(np.hypot(gx, gy)))}
    if not all(math.isfinite(v) and v > 0 for v in quality.values()):
        return None, None, quality, "fpn_crop_unusable"
    return roi, corners, quality, "valid"


def crop_quality_issue(np, cv, roi, quality=None):
    """Screen the model's own 128px crop before accepting this exposure."""
    smooth = cv.GaussianBlur(roi, (5, 5), 0)
    center = smooth[32:96, 32:96].astype(np.float32)
    if np.mean((roi <= 5) | (roi >= 250)) > .20:
        return "roi_exposure"
    low, gray, high = np.percentile(center, (10, 50, 90))
    spread = float(np.median(np.abs(center - gray)))
    mask = (np.abs(smooth.astype(np.float32) - gray) > max(32., 5.93 * spread)).astype(np.uint8)
    _, labels, stats, _ = cv.connectedComponentsWithStats(mask)
    border = np.unique(np.concatenate((labels[0], labels[-1], labels[:, 0], labels[:, -1])))
    if any(stats[k, cv.CC_STAT_AREA] >= .10 * roi.size for k in border if k):
        return "roi_background"
    detail = patch_detail(np, cv, roi)
    if quality is not None:
        quality["review_usable"] = bool(high - low >= 5 and detail >= .45)
    if high - low < 10:
        return "roi_low_contrast"
    if detail < .85:
        return "roi_blurry"
    return None


def aligned_corners(np, previous, corners):
    side = np.linalg.norm(corners[1] - corners[0])
    return np.linalg.norm(corners - previous, axis=1).max() <= .20 * side


class VerificationWindow:
    """Pair distinct processed exposures independently of enrollment and browser polling."""
    def __init__(self):
        self.previous = None
        self.skipped = False
        self.run = None

    def observe(self, np, frame_id, stamp, corners, roi, reason):
        previous = self.previous
        aligned = (previous is not None and frame_id > previous[0] and 0 < stamp - previous[1] <= 1.
                   and corners is not None and aligned_corners(np, previous[2], corners))
        if reason in ("roi_blurry", "roi_low_contrast") and aligned and not self.skipped:
            self.skipped = True
            return None
        self.skipped = False
        if roi is None or reason not in ("valid", "roi_settling"):
            self.previous = self.run = None
            return None
        if not aligned:
            self.run = frame_id
        self.previous = (frame_id, stamp, corners, roi)
        return (previous[1], previous[3]) if aligned else None


def capture_reference(np, cv, roi, corners, size):
    """Descriptive measurements from the same exposure as the visible ROI."""
    histogram = cv.calcHist([roi], [0], None, [256], [0, 256]).ravel()
    cumulative = histogram.cumsum()
    median_bins = np.searchsorted(cumulative, [(roi.size - 1) // 2, roi.size // 2], side="right")
    return {
        "roi_area_pct": round(100 * cv.contourArea(corners.astype(np.float32)) / math.prod(size), 1),
        "median_gray": round(float(median_bins.mean()), 1),
        "dark_pct": round(100 * (float(cumulative[5]) / roi.size), 1),
        "bright_pct": round(100 * ((roi.size - float(cumulative[249])) / roi.size), 1),
    }


def read_uvc_controls(camera):
    settings = {}
    if camera is None:
        return settings
    try:
        result = subprocess.run(["v4l2-ctl", "--device", str(camera.device), "--list-ctrls"],
                                capture_output=True, text=True, timeout=1.5, check=True)
    except (OSError, subprocess.SubprocessError):
        return settings
    controls = {"auto_exposure", "focus_automatic_continuous", "brightness", "contrast", "sharpness"}
    for line in result.stdout.splitlines():
        match = re.match(r"\s*(\w+)\s+0x\w+.*?\bvalue=(-?\d+)", line)
        if match and match[1] in controls:
            settings[match[1]] = int(match[2])
    return settings


def require_template(np, features, metadata, required):
    if any(metadata.get(key) != value for key, value in required.items()):
        raise ValueError("FPN+C template version mismatch. Re-enroll in a separate directory.")
    if features.shape != (TEMPLATE_COUNT, 512) or features.dtype != np.float32 or not np.isfinite(features).all():
        raise ValueError("The FPN+C template is corrupt or incomplete.")
    template = features.astype(np.float64)
    lengths = np.linalg.norm(template, axis=1, keepdims=True)
    if np.any(lengths <= 0):
        raise ValueError("The FPN+C template is corrupt or incomplete.")
    return template / lengths


def template_revision(store, name):
    """Detect replacements, edits, and removal before reusing a template."""
    revision = []
    for path in store.paths(name):
        try:
            info = path.stat()
        except FileNotFoundError as error:
            raise ValueError("The station template is incomplete.") from error
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("The station template is incomplete.")
        revision.append((path, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return tuple(revision)


def score_gallery(np, probe, store, required, *, threshold=None, template_cache=None, mpd_store=None,
                  local_records=None):
    vector = np.asarray(probe, dtype=np.float64)
    length = np.linalg.norm(vector)
    if vector.shape != (512,) or not np.isfinite(vector).all() or not math.isfinite(length) or length <= 0:
        raise ValueError("Invalid query embedding.")
    vector /= length
    scores = []
    local_names = {name for name, _ in local_records} if local_records is not None else None
    entries = [(name, store) for name in store.list_template_ids() if local_names is None or name in local_names]
    if mpd_store is not None:
        entries.extend((name, mpd_store) for name in mpd_store.list_template_ids())
    names = {name for name, _ in entries}
    if len(names) != len(entries):
        raise ValueError("Duplicate enrollment ID across station and MPD templates.")
    if template_cache is not None:
        for removed in template_cache.keys() - names:
            del template_cache[removed]
    for name, source in entries:
        revision = template_revision(source, name) if template_cache is not None else None
        cached = template_cache.get(name) if template_cache is not None else None
        if cached is not None and revision == cached[0] and required == cached[1]:
            _, _, template, metadata = cached
        else:
            if template_cache is None and not source.exists(name):
                raise ValueError("The station template is incomplete.")
            features, metadata = source.load(name)
            template = require_template(np, features, metadata, required)
            if template_cache is not None:
                if revision != template_revision(source, name):
                    raise ValueError("The station template changed while being loaded.")
                template_cache[name] = (revision, dict(required), template, metadata)
        if source is store and metadata.get("verification_enabled", True) is False:
            continue
        if source is store and local_records is not None:
            record = local_records.get((name, metadata.get("hand_declared_by_user")))
            if record is None:
                continue
            metadata = {**metadata, "display_name": record["display_name"]}
        similarities = template @ vector
        sample_index = int(np.argmax(similarities))
        a = similarities[sample_index]
        if not np.isfinite(a) or abs(float(a)) > 1 + 1e-12:
            raise ValueError("Invalid match scores.")
        scores.append((float(np.clip(a, -1., 1.)), name, metadata, sample_index + 1))
    scores.sort(key=lambda item: item[0], reverse=True)
    top = [item[0] for item in scores[:2]]
    tied = len(top) == 2 and abs(top[0] - top[1]) <= 1e-12
    result = {"mode": "scores_only", "gallery_size": len(scores), "top_cosines": top, "tied_top": tied}
    if threshold is None:
        return result
    result.update(mode="demo_verification", threshold=threshold, decision="EMPTY", best_match=None)
    if tied:
        result["decision"] = "TIED"
    elif scores:
        score, name, meta, index = scores[0]
        result["decision"] = "MATCH" if score >= threshold else "BELOW_THRESHOLD"
        result["best_match"] = {
            "user_id": name, "display_name": meta.get("display_name", name), "hand": meta.get("hand_declared_by_user"),
            "archive_id": meta.get("enrollment_archive_id"), "sample_index": index,
        }
        if meta.get("source") == "MPD":
            result["best_match"]["source"] = "MPD"
    return result


def make_camera(base, frame_class, backend, localizer, np, cv):
    class Camera(base):
        # The continuous station ranks a full candidate pool across exposures.
        enrollment_sample_window = 0.
        use_ready_exposure = True

        def preview_packet(self):
            with self._jpeg_lock:
                with self.lock:
                    if not self._camera_frame_state()["camera_ready"] or self.latest is None:
                        raise RuntimeError("camera unavailable")
                    frame = self.latest_processed
                    fresh = frame is not None and 0 <= time.monotonic() - frame.captured.captured_monotonic <= MAX_FRAME_AGE
                    source = frame.captured if fresh else self.latest
                    key = (source.frame_id, fresh)
                    if getattr(self, "_station_preview_key", None) == key:
                        return self._station_preview
                guide = {"reason": "fpn_frame_stale", "box": None, "run": None}
                preview = source.image
                if fresh:
                    guide = {"reason": frame.roi_status["roi_reason"], "box": frame.roi_status["guide_box"],
                             "id": source.frame_id, "run": frame.roi_status["verification_run"],
                             "review_usable": frame.roi_status["quality"].get("review_usable", False)}
                    if frame.roi_quad is not None:
                        from PIL import ImageDraw
                        preview = preview.copy()
                        ImageDraw.Draw(preview).polygon([tuple(map(float, p)) for p in frame.roi_quad],
                                                        outline=(37, 211, 102), width=3)
                packet = self._encode_preview(preview, None, {"roi_mode": "capture"}), guide
                self._station_preview_key, self._station_preview = key, packet
                return packet

        def jpeg_frame(self):
            return self.preview_packet()[0]

        def _processing_loop(self):
            previous = None
            previous_time = 0.
            verification = VerificationWindow()
            run = None
            while self.running:
                with self.frame_condition:
                    self.frame_condition.wait_for(lambda: not self.running or self.pending_frame is not None)
                    if not self.running:
                        return
                    captured, self.pending_frame = self.pending_frame, None
                try:
                    roi, corners, quality, reason = classify_frame(
                        np, cv, backend, localizer, np.asarray(captured.image, dtype=np.uint8),
                        processed_age=lambda: time.monotonic() - captured.captured_monotonic,
                    )
                    detected_roi = roi
                    if roi is not None:
                        issue = crop_quality_issue(np, cv, roi, quality)
                        if issue:
                            roi, reason = None, issue
                        else:
                            settled = (previous is not None and captured.captured_monotonic - previous_time <= MAX_FRAME_AGE
                                       and aligned_corners(np, previous, corners))
                            previous, previous_time = corners.copy(), captured.captured_monotonic
                            if not settled:
                                roi, reason = None, "roi_settling"
                except Exception:
                    roi, detected_roi, corners, quality, reason = None, None, None, {}, "fpn_processing_error"
                peer = verification.observe(np, captured.frame_id, captured.captured_monotonic, corners, detected_roi, reason)
                valid = roi is not None
                if not valid:
                    run = None
                    if reason != "roi_settling":
                        previous = None
                elif run is None:
                    run = captured.frame_id
                state = "READY" if valid else "TRACKING"
                status = {
                    "roi_mode": PIPELINE, "roi_geometry": GEOMETRY, "roi_status": "tracking" if valid else reason,
                    "roi_reason": None if valid else reason, "frame_id": captured.frame_id,
                    "quality_status": state, "quality_reason": None if valid else reason,
                    "quality_consecutive_frames": int(valid), "quality_required_frames": 1,
                    "demo_quality_status": state, "demo_quality_reason": None if valid else reason,
                    "demo_quality_consecutive_frames": int(valid), "demo_quality_required_frames": 1,
                    "verification_run": verification.run,
                    "enrollment_geometry_valid": valid, "quality": quality, "quality_run": run,
                    "guide_box": (np.round(corners / captured.image.size, 4).tolist() if corners is not None else None),
                    "preview_label": "FPN ROI",
                    "capture_reference": capture_reference(np, cv, detected_roi, corners, captured.image.size) if detected_roi is not None else None,
                    "captured_monotonic_ms": captured.captured_monotonic * 1000.,
                    "processed_monotonic_ms": time.monotonic() * 1000.,
                }
                with self.frame_condition:
                    # Replace stale success even on failure; never recycle it.
                    self.latest_processed = frame_class(
                        captured, corners if detected_roi is not None else None,
                        detected_roi if detected_roi is not None else np.zeros((128, 128), np.uint8), status, corners if valid else None)
                    self.comparison_peer = peer
                    self.latest_roi_status = status
                    self.frame_condition.notify_all()
    return Camera


def station_stack(base, backend, localizer, c_model, root, identity, np, cv, *, match_threshold=DEMO_MATCH_THRESHOLD):
    """Reuse V3 session window and review, no DemoFlow payment/storage bootstrap."""
    import demo_flow
    import enrollment_best_frame
    from enrollment_window_adapter import arm_preview, sync_selection
    from station_library import list_archives
    from templates import TemplateStore

    required = {"algorithm": PIPELINE, "roi_geometry": GEOMETRY, "matcher_runtime_identity": identity}

    def active_enrollment(flow):
        session = flow.enrollment_session
        return bool(session and time.monotonic() - session["last_activity"] < demo_flow.ENROLLMENT_TIMEOUT_SECONDS)

    class Roster:
        """Compatibility facade for the enrollment lifecycle; no payment system."""
        def __init__(self, store):
            self.store = store
        def user_exists(self, user_id):
            return self.store.exists(user_id)
        def display_name_for(self, user_id):
            return self.store.read_metadata(user_id)["display_name"]
        def create_account(self, user_id, display_name, _amount):
            if display_name != self.display_name_for(user_id):
                raise ValueError("The station templates are inconsistent.")
        def balance_for(self, _name):
            return 0
        def list_users(self):
            result = []
            for name in self.store.list_template_ids():
                if self.store.exists(name):
                    result.append({"user_id": name, "display_name": self.display_name_for(name), "balance_cents": 0})
            return result

    class ShadowFlow(demo_flow.DemoFlow):
        station_capture_seconds = 60
        station_continuous = True
        station_target_count = CAPTURE_COUNT
        station_template_count = TEMPLATE_COUNT
        allow_repeat_capture = True
        archive_native_roi = True

        def __init__(self, capture_profile, candidate, encode_rois):
            self.algorithm = SimpleNamespace(name=PIPELINE)
            self.gallery = SimpleNamespace(required_metadata=required)
            self.runtime_identity = identity
            self.roi_geometry = GEOMETRY
            self.capture_profile = "fpn-shadow-" + capture_profile
            self.capture_source = CAPTURE_SOURCE
            self.store = TemplateStore(root / "templates", compression_level=1)
            self.payments = Roster(self.store)
            self.lock = threading.Lock()
            self.enrollment_capture_lock = threading.Lock()
            self.enrollment_candidate = candidate
            self.encode_rois = encode_rois
            self.pending = {}
            self.enrollment_session = None
            self.enrollment_request_states = {}
            self.enrollment_archive_root = root / "enrollment_pairs"
        def enrollment_start(self, user_id, display_name, hand, request_token=None):
            # Do not use base refresh semantics to overwrite wrong-version records.
            user_id = demo_flow.safe_user_id(user_id)
            if re.fullmatch(r"mpd-[0-9]{3}-[lr]", user_id, re.IGNORECASE):
                raise ValueError("Choose an ID outside the reserved MPD experiment range.")
            if self.store.exists(user_id):
                require_template(np, *self.store.load(user_id), required)
            return super().enrollment_start(user_id, display_name, hand, request_token)
        def identify(self):
            raise ValueError("No verification decision is available.")

        def _prepare_enrollment_template(self, session, template_count):
            return self.encode_rois(np.stack(session["rois"][:template_count]))

    class ShadowApp:
        def __init__(self, feed=None, *, create_feed=None, native_size=None):
            self.power = CameraPower(create_feed, on_idle=self.pause_camera)
            self.power.feed = feed
            self.managed_camera = create_feed is not None
            self.native_size = native_size
            self.camera_controls = read_uvc_controls(getattr(feed, "uvc_camera", None))
            self.score_lock = threading.Lock()
            self.encode_lock = threading.Lock()
            self.template_cache = {}
            self.mpd_store = TemplateStore(root / "mpd_templates")
            self.mpd_flag = root / ".use-mpd-templates"
            self.last_probe_frame = -1
            profile = feed.capture_profile if feed is not None else "camera-off"
            self.demo = ShadowFlow(profile, lambda: self.capture_demo_feature(enrollment=True, include_candidate=True),
                                   self.encode_rois)
            self.demo.station_preview_seconds = 5 if self.managed_camera else 0

        @property
        def camera(self):
            return self.power.feed

        def mpd_settings(self):
            names = self.mpd_store.list_template_ids()
            return {"enabled": self.mpd_flag.is_file(), "available": bool(names), "hands": len(names),
                    "identities": names}

        def local_verification_records(self):
            return {(entry["participant"], entry["hand"]): entry
                    for entry in reversed(list_archives(self.demo.enrollment_archive_root))
                    if not entry["review_only"]}

        def local_verification_users(self, *, include_disabled=False):
            records = self.local_verification_records()
            users = []
            for name in self.demo.store.list_users():
                metadata = self.demo.store.read_metadata(name)
                hand = metadata.get("hand_declared_by_user")
                record = records.get((name, hand))
                enabled = metadata.get("verification_enabled", True)
                if record is not None and (enabled or include_disabled):
                    users.append({"user_id": name, "display_name": record["display_name"], "balance_cents": 0,
                                  "hand": hand, "verification_enabled": enabled})
            return users

        def set_local_enabled(self, name, hand, enabled):
            if type(enabled) is not bool or not isinstance(name, str) or hand not in ("left", "right"):
                raise ValueError("Invalid local template setting.")
            if (name, hand) not in self.local_verification_records() or not self.demo.store.exists(name):
                raise ValueError("This hand has no active enrollment record.")
            features, metadata = self.demo.store.load(name)
            if metadata.get("hand_declared_by_user") != hand:
                raise ValueError("The enrolled hand has changed.")
            if metadata.get("verification_enabled", True) != enabled:
                self.demo.store.save(name, features, {**metadata, "verification_enabled": enabled})
                self.template_cache.pop(name, None)
            return {"enabled": enabled}

        @cached_property
        def mpd_roi_index(self):
            directory = root.parent / "mpd" / "roi"
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            groups = {}
            for sample in manifest["rows"]:
                relative = sample["file"]
                match = MPD_ROI_FILE.fullmatch(relative)
                if match is None:
                    raise ValueError("Invalid MPD ROI filename in the manifest.")
                participant, hand = match.groups()
                groups.setdefault(f"mpd-{participant}-{hand}", []).append((sample["rank"], relative))
            return {name: tuple(directory / relative for _, relative in sorted(photos))
                    for name, photos in groups.items()}

        @cached_property
        def mpd_demo_views(self):
            path = root.parent / "mpd" / "demo" / "views.json"
            if not path.is_file():
                return {}
            views = json.loads(path.read_text(encoding="utf-8"))
            return {sample["file"]: {"size": sample["size"], "quad": sample["quad"]} for sample in views
                    if MPD_ROI_FILE.fullmatch(sample["file"])}

        def mpd_demo_view(self, photo):
            return self.mpd_demo_views.get(f"{photo.parent.name}/{photo.name}")

        def mpd_roi_photos(self, name):
            try:
                return self.mpd_roi_index[name]
            except KeyError as error:
                raise FileNotFoundError(name) from error

        def mpd_library_settings(self):
            settings = self.mpd_settings()
            try:
                settings["roi_counts"] = {name: len(photos) for name, photos in self.mpd_roi_index.items()}
                settings["demo_hands"] = [name for name, photos in self.mpd_roi_index.items()
                                          if any(self.mpd_demo_view(photo) for photo in photos)]
            except (OSError, ValueError, KeyError, TypeError):
                settings["roi_counts"] = {}
                settings["demo_hands"] = []
            return settings

        def set_mpd_enabled(self, enabled):
            if type(enabled) is not bool:
                raise VerificationUnavailable("Select whether to include the MPD templates.")
            with self.score_lock, self.demo.lock:
                if enabled:
                    names = self.mpd_store.list_template_ids()
                    if not names:
                        raise VerificationUnavailable("No MPD templates are installed.")
                    if set(names) & set(self.demo.store.list_template_ids()):
                        raise VerificationUnavailable("An MPD ID conflicts with a local enrollment.")
                    for name in names:
                        features, metadata = self.mpd_store.load(name)
                        require_template(np, features, metadata, {**required, "source": "MPD"})
                    self.mpd_flag.touch(mode=0o600, exist_ok=True)
                else:
                    self.mpd_flag.unlink(missing_ok=True)
                self.previous_winner = None
                return self.mpd_settings()

        def use_camera(self, owner):
            previous = self.camera
            feed = self.power.use(owner)
            if feed is not previous:
                self.camera_controls = read_uvc_controls(getattr(feed, "uvc_camera", None))
                with self.demo.lock:
                    self.demo.capture_profile = "fpn-shadow-" + feed.capture_profile

        def reconcile_capture(self, token):
            if not self.managed_camera:
                return
            owner = ("capture", token)
            with self.power.lock:
                with self.demo.lock:
                    s = self.demo.enrollment_session
                    collecting = (active_enrollment(self.demo) and s["token"] == token
                                  and s.get("station_state") == "collecting")
                if collecting:
                    self.use_camera(owner)
                    if s.get("station_preview_until") is None:
                        camera = self.camera
                        with camera.lock:
                            camera_ready = camera._camera_frame_state()["camera_ready"]
                        if camera_ready:
                            with self.demo.lock:
                                if self.demo.enrollment_session is s and s.get("station_state") == "collecting":
                                    arm_preview(s, time.monotonic())
                else:
                    self.power.close(owner)

        def pause_camera(self, owner):
            if owner[0] == "capture":
                with self.demo.lock:
                    s = self.demo.enrollment_session
                    if active_enrollment(self.demo) and s["token"] == owner[1] and s.get("station_state") == "collecting":
                        sync_selection(s, stop=True)

        def verify_camera(self, token, action):
            owner = ("verify", token)
            with self.power.lock:
                if action == "stop":
                    self.power.close(owner)
                    return {"camera_open": False}
                with self.demo.lock:
                    if active_enrollment(self.demo):
                        raise VerificationUnavailable("Capture is in progress. Save or cancel the current session first.")
                if action == "keepalive" and self.power.owner != owner:
                    return {"camera_open": False}
                if self.power.owner not in (None, owner):
                    raise VerificationUnavailable("The camera is in use in another tab.")
                if self.managed_camera:
                    self.use_camera(owner)
                return {"camera_open": self.camera is not None}

        def status(self):
            with self.power.lock:
                camera = self.camera
                mode = self.power.owner[0] if self.power.owner else None
                controls = self.camera_controls
            status = camera.status() if camera is not None else {
                "camera_ready": False, "processing_thread_alive": False, "roi_status_fresh": False,
            }
            status.update(backend=PIPELINE, mode="scores_only", acceptance_available=False,
                          camera_open=camera is not None, camera_mode=mode)
            status.update(match_threshold=match_threshold, capture_target_count=CAPTURE_COUNT)
            with self.demo.lock:
                status["enrollment_active"] = active_enrollment(self.demo)
            uvc = getattr(camera, "uvc_camera", None)
            if uvc is not None:
                status.update(capture_format=uvc.fourcc, analysis_size=list(uvc.analysis_size))
            if controls:
                status["camera_controls_at_start"] = controls
            original_size = self.native_size or getattr(camera, "uvc_native_size", None) or getattr(camera, "capture_size", None)
            if original_size is not None:
                status["original_capture_size"] = list(original_size)
            return status
        def sample_for_review(self, token):
            from enrollment_window_adapter import preview_remaining
            from PIL import Image
            with self.power.lock:
                camera = self.camera
                if camera is None or (self.managed_camera and self.power.owner != ("capture", token)):
                    return
                with camera.lock:
                    frame = camera.latest_processed
                    if frame is None or not camera._camera_frame_state()["camera_ready"]:
                        return
            with self.demo.lock:
                s = self.demo._active_enrollment(token)
                stamp = frame.captured.captured_monotonic
                if (not active_enrollment(self.demo) or s.get("station_state") != "collecting" or preview_remaining(s)
                        or stamp < s["station_window"].started_s or not 0 <= time.monotonic() - stamp <= MAX_FRAME_AGE
                        or frame.captured.frame_id <= s.get("review_last_frame", -1)
                        or not frame.roi_status["quality"].get("review_usable") or frame.roi_quad is None):
                    return
                reason = frame.roi_status["roi_reason"] or "valid"
                photos = s.setdefault("review_photos", [])
                raw = frame.captured.original_jpeg
                if raw is None:
                    out = io.BytesIO()
                    frame.captured.image.save(out, "JPEG", quality=90)
                    raw = out.getvalue()
                if len(photos) >= 96 or s.get("review_bytes", 0) + len(raw) + 32768 > 64 * 1024**2:
                    s["review_full"] = True
                    return
                out = io.BytesIO()
                Image.fromarray(frame.roi).save(out, "PNG", compress_level=1)
                encoded = base64.b64encode(out.getvalue()).decode("ascii")
                payload = {"station_original_jpeg": raw, "station_native_original": frame.captured.original_jpeg is not None,
                           "encoded_roi": encoded, "review_reason": reason}
                photos.append(SimpleNamespace(frame_id=frame.captured.frame_id, roi_quad=frame.roi_quad,
                                              frame_size=frame.captured.image.size, payload=payload))
                s["review_bytes"] = s.get("review_bytes", 0) + len(raw) + len(encoded)
                s["review_last_frame"] = frame.captured.frame_id

        def save_review_batch(self, token, request_id):
            from enrollment_archive import save_enrollment
            if not isinstance(request_id, str) or not re.fullmatch("[0-9a-f]{32}", request_id):
                raise ValueError("Invalid review batch request.")
            with self.demo.lock:
                s = self.demo._active_enrollment(token)
                if not active_enrollment(self.demo):
                    raise ValueError("Capture session expired.")
                if s.get("review_save_id") == request_id:
                    return s["review_save_result"]
                photos = s.get("review_photos", [])
                if not photos:
                    raise ValueError("No review photos yet.")
                batch = dict(hand=s["hand"], station_target_count=len(photos), photo_candidates=photos,
                             selected_frame_ids=[p.frame_id for p in photos],
                             selected_roi_images=[p.payload["encoded_roi"] for p in photos])
                archive = save_enrollment(self.demo.enrollment_archive_root, self.demo.store, s["user_id"], None,
                                          {"display_name": s["display_name"]}, batch, update_template=False,
                                          review_only=True)
                result = {"status": "REVIEW_SAVED", "count": len(photos), "archive": archive}
                s.update(review_photos=[], review_bytes=0, review_full=False, review_save_id=request_id,
                         review_save_result=result, last_activity=time.monotonic())
                return result

        def encode_rois(self, crops):
            with self.encode_lock:
                feature = np.asarray(backend.encode_c(c_model, crops, device="cpu"))
            if feature.shape != (len(crops), 512) or feature.dtype != np.float32 or not np.isfinite(feature).all():
                raise ValueError("FPN+C did not produce a usable embedding.")
            return feature
        def capture_demo_feature(self, *, enrollment, include_candidate):
            camera = self.camera
            if not enrollment or not include_candidate or camera is None:
                raise demo_flow.CaptureProcessingFailure("ROI_NOT_READY")
            _preview, full, snapshot = camera.capture_ready_processed_frame()
            if snapshot.get("processed_roi_mode") != PIPELINE:
                raise demo_flow.CaptureProcessingFailure("ROI_NOT_READY")
            crop, quad = snapshot["processed_roi"], snapshot["processed_roi_quad"]
            if crop.shape != (128, 128) or quad.shape != (4, 2):
                raise demo_flow.CaptureProcessingFailure("ROI_NOT_READY")
            out = io.BytesIO()
            from PIL import Image
            Image.fromarray(crop).save(out, "PNG", compress_level=1)
            tags = {"roi_quad": quad, "frame_size": full.size, "capture_frame_id": snapshot["capture_frame_id"],
                    "capture_kind": CAPTURE_SOURCE, "localization_reused": True}
            # The station ranks pixels and geometry. It embeds only the final template photos.
            return (None, base64.b64encode(out.getvalue()).decode("ascii"),
                    PIPELINE, snapshot["processed_roi_quality"], crop, tags)
        def check_score(self, *, verify=False, token=None, threshold=None):
            if not self.score_lock.acquire(blocking=False):
                raise VerificationUnavailable("The previous check is still running. Please wait.")
            try:
                with self.demo.lock:
                    if active_enrollment(self.demo):
                        raise VerificationUnavailable("Capture is in progress. Save or cancel the current session first.")
                # Read a current processed exposure once, no second localization.
                with self.power.lock:
                    camera = self.camera
                    if (camera is None or (self.managed_camera and verify and self.power.owner != ("verify", token))):
                        raise VerificationUnavailable("Select Start verification to open the camera.")
                with camera.lock:
                    frame = camera.latest_processed
                    now = time.monotonic()
                    if (frame is None or frame.captured.frame_id <= self.last_probe_frame
                            or not 0 <= now - frame.captured.captured_monotonic <= SCORE_AGE_LIMIT
                            or frame.roi_status.get("roi_mode") != PIPELINE
                            or (frame.enrollment_quad is None and not (verify and frame.roi_status.get("roi_reason") == "roi_settling"))
                            or not camera._camera_frame_state()["camera_ready"]):
                        raise VerificationUnavailable("No new usable palm region yet. Face your palm toward the camera and hold still.")
                    self.last_probe_frame = frame.captured.frame_id
                    roi = frame.roi
                    peer = camera.comparison_peer if verify else None
                    if peer is not None and now - peer[0] > SCORE_AGE_LIMIT:
                        peer = None
                crops = roi[None] if peer is None else np.stack((roi, peer[1]))
                features = self.encode_rois(crops)
                with self.demo.lock:
                    if active_enrollment(self.demo):
                        raise VerificationUnavailable("Capture is in progress. Save or cancel the current session first.")
                    settings = self.mpd_settings()
                    if settings["enabled"] and not settings["available"]:
                        raise VerificationUnavailable("MPD is enabled but its templates are missing. Check the photo library.")
                    started = time.perf_counter()
                    cutoff = (match_threshold if threshold is None else threshold) if verify else None
                    local_records = self.local_verification_records()
                    scores = [score_gallery(np, feature, self.demo.store, required, threshold=cutoff,
                                            template_cache=self.template_cache,
                                            mpd_store=self.mpd_store if settings["enabled"] else None,
                                            local_records=local_records)
                              for feature in features]
                    result = scores[0]
                    if verify:
                        result.update(gallery_ms=(time.perf_counter() - started) * 1000,
                                      mpd_enabled=settings["enabled"])
                if not verify:
                    return result
                with self.power.lock, camera.lock:
                    run = frame.roi_status.get("verification_run")
                    if (self.camera is not camera or (self.managed_camera and self.power.owner != ("verify", token))
                            or camera.latest_processed is None
                            or not camera._camera_frame_state()["camera_ready"]
                            or time.monotonic() - frame.captured.captured_monotonic > SCORE_AGE_LIMIT):
                        raise VerificationUnavailable("Palm moved or focus changed. Hold still and try again.")
                    uninterrupted = run is not None and camera.latest_processed.roi_status.get("verification_run") == run
                    fresh_pair = peer is not None and time.monotonic() - peer[0] <= SCORE_AGE_LIMIT
                result["quality_run"] = run
                result["frame_id"] = frame.captured.frame_id
                result["rank1"] = result["best_match"]
                if result["decision"] == "MATCH":
                    if not (fresh_pair and uninterrupted and scores[1]["decision"] == "MATCH"
                            and scores[1]["best_match"]["user_id"] == result["best_match"]["user_id"]):
                        result["decision"] = "CONFIRMING"
                    else:
                        ok, encoded = cv.imencode(".png", roi)
                        if not ok:
                            raise VerificationUnavailable("Could not display the verified crop. Try again.")
                        result["probe_roi_png"] = base64.b64encode(encoded).decode("ascii")
                if result["decision"] != "MATCH":
                    result["best_match"] = None
                return result
            finally:
                self.score_lock.release()

    base.CameraFeed = make_camera(base.CameraFeed, base.ProcessedFrame, backend, localizer, np, cv)
    base.App = ShadowApp
    enrollment_best_frame.install(base)
    return base.CameraFeed, base.App


def build_handler(application, enrollment_html):
    from capture_station import send
    from enrollment_best_frame import ranking_status
    from enrollment_review import mutate, selected_photo
    from enrollment_archive import native_roi_png, review_detail_jpeg
    from station_library import ArchiveEditError, list_archives, archive_image, delete_archive, edit_archive, read_manifest
    from enrollment_window_adapter import start_refill
    from demo_flow import CaptureProcessingFailure

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, value, status=200):
            return send(self, json.dumps(value, ensure_ascii=False, allow_nan=False), status,
                        "application/json; charset=utf-8")

        def local_request(self):
            port = self.server.server_port
            h = self.headers.get("Host")
            return h in {f"127.0.0.1:{port}", f"localhost:{port}"} and (
                self.headers.get("Origin") in {None, "http://" + h}
            )

        def image(self, data, mime, *, guide=None):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            if guide is not None:
                self.send_header("X-Palm-Guide", json.dumps(guide, separators=(",", ":"), allow_nan=False))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if not self.local_request():
                return self.respond({"message": "This request is only available from this station."}, 403)
            route = urlsplit(self.path).path
            if route in ("/", "/enroll"):
                return send(self, enrollment_html)
            if route in ("/gate", "/collect", "/library"):
                return send(self, render_enrollment("/gate" if route == "/gate" else "/collect"))
            if route in ("/api/status", "/api/station/enroll-status"):
                status = application.status()
                return self.respond(ranking_status(status) if route.endswith("enroll-status") else status)
            if route == "/station-health":
                status = application.status()
                return self.respond({"backend": PIPELINE, "mode": "scores_only",
                                    "inference_engine": getattr(application, "inference_engine", "torch"),
                                    "ready": not status["camera_open"] or bool(status.get("camera_ready") and status.get("processing_thread_alive")),
                                    "camera_open": status["camera_open"],
                                    "camera_ready": status["camera_ready"],
                                    "acceptance_available": False})
            if route == "/api/demo/users":
                with application.demo.lock:
                    return self.respond({"users": application.local_verification_users()})
            if route == "/api/library/mpd":
                return self.respond(application.mpd_library_settings())
            mpd_roi = MPD_ROI_ROUTE.fullmatch(route)
            if mpd_roi:
                name, index, kind = mpd_roi.groups()
                try:
                    photos = application.mpd_roi_photos(name)
                    if index is None:
                        samples = []
                        for i, photo in enumerate(photos, 1):
                            sample = {"sample_id": photo.stem, "model": f"{route}/{i}.png"}
                            view = application.mpd_demo_view(photo)
                            if view:
                                sample.update(view)
                                sample.update({key: f"{route}/{i}/{key}.{ext}" for key, ext in
                                               (("original", "jpg"), ("preview", "jpg"),
                                                ("detail", "png"), ("detail-preview", "jpg"))})
                            samples.append(sample)
                        return self.respond({"photos": [sample["model"] for sample in samples], "samples": samples})
                    photo = photos[int(index) - 1]
                    if kind is None:
                        return self.image(photo.read_bytes(), "image/png")
                    if not application.mpd_demo_view(photo):
                        raise FileNotFoundError(name)
                    view_kind, suffix = kind.split(".")
                    path = photo.parents[2] / "demo" / view_kind / f"{photo.stem}.{suffix}"
                    return self.image(path.read_bytes(), "image/png" if suffix == "png" else "image/jpeg")
                except (FileNotFoundError, IndexError):
                    return self.respond({"message": "This MPD ROI is unavailable."}, 404)
                except (OSError, ValueError, KeyError, TypeError):
                    return self.respond({"message": "Could not open the MPD ROI library."}, 503)
            if route == "/frame.jpg":
                try:
                    camera = application.camera
                    if camera is None:
                        return self.respond({"message": "Camera on standby."}, 503)
                    data, guide = camera.preview_packet()
                except (OSError, RuntimeError, ValueError):
                    return self.respond({"message": "Waiting for the local camera."}, 503)
                return self.image(data, "image/jpeg", guide=guide)
            return self.respond({"message": "This route is not available on this station."}, 404)

        def do_POST(self):
            if not self.local_request():
                return self.respond({"message": "This request is only available from this station."}, 403)
            route = urlsplit(self.path).path
            allow = {
                "/api/demo/enroll/start", "/api/demo/enroll/status", "/api/demo/enroll/step",
                "/api/demo/enroll/commit", "/api/demo/enroll/cancel", "/api/station/enroll-review",
                "/api/station/enroll-remove", "/api/station/enroll-refill", "/api/station/enroll-stop",
                "/api/station/enroll-select", "/api/station/enroll-save-review",
                "/api/fpn/score", "/api/fpn/verify", "/api/fpn/camera", "/api/station/camera-sleep", "/api/station/enroll-image",
                "/api/library/list", "/api/library/local-enabled", "/api/library/image", "/api/library/delete", "/api/library/edit", "/api/library/mpd",
            }
            if route not in allow:
                return self.respond({"message": "This station does not support access actions, payments, or writes to legacy templates."}, 404)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 1 <= length <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError("Invalid request format.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Invalid request format.")
                if route == "/api/fpn/score":
                    if data:
                        raise ValueError("Only the current camera frame can be used.")
                    return self.respond(application.check_score())
                if route == "/api/fpn/verify":
                    threshold = data.get("threshold")
                    if "threshold" in data and (type(threshold) not in (int, float) or not 0 <= threshold <= 1):
                        return self.respond({"message": "Enter a threshold between 0 and 1."}, 400)
                    return self.respond(application.check_score(verify=True, token=data.get("token"), threshold=threshold))
                if route == "/api/library/mpd":
                    return self.respond(application.set_mpd_enabled(data.get("enabled")))
                flow = application.demo
                if route.startswith("/api/library/"):
                    root = flow.enrollment_archive_root
                    with flow.lock:
                        if route.endswith("/list"):
                            result = {"archives": list_archives(root),
                                      "local_templates": application.local_verification_users(include_disabled=True)}
                        elif route.endswith("/local-enabled"):
                            result = application.set_local_enabled(data.get("user_id"), data.get("hand"), data.get("enabled"))
                        elif route.endswith("/delete"):
                            result = delete_archive(root, data)
                            if result["remaining"] == 0:
                                removed = root / ".trash" / data["archive"]
                                if removed.is_dir():
                                    record = read_manifest(removed)
                                    name, hand = record["participant_code"], record["hand"]
                                    if (not record.get("review_only") and flow.store.exists(name)
                                            and (name, hand) not in application.local_verification_records()
                                            and flow.store.read_metadata(name).get("hand_declared_by_user") == hand):
                                        flow.store.delete(name)
                        elif route.endswith("/edit"):
                            result = edit_archive(root, data)
                        else:
                            image = archive_image(root, data)
                    if route.endswith("/image"):
                        return self.image(*image)
                    return self.respond(result)
                token = data.get("token")
                if not isinstance(token, str) or len(token) != 32:
                    raise ValueError("This enrollment session is no longer valid.")
                if route == "/api/fpn/camera":
                    action = data.get("action")
                    if action not in ("start", "stop", "keepalive"):
                        raise ValueError("Invalid camera command.")
                    return self.respond(application.verify_camera(token, action))
                if route == "/api/station/camera-sleep":
                    owner = ("capture", token)
                    with application.power.lock:
                        if application.power.owner == owner:
                            application.pause_camera(owner)
                            application.power.close(owner)
                    return self.respond({"camera_open": False})
                if route.endswith("-image"):
                    candidate = selected_photo(flow, token, data.get("frame"))
                    kind = data.get("kind")
                    if kind == "original":
                        return self.image(candidate.payload["station_original_jpeg"], "image/jpeg")
                    if kind == "detail":
                        return self.image(native_roi_png(candidate)[0], "image/png")
                    if kind == "detail-preview":
                        return self.image(review_detail_jpeg(candidate), "image/jpeg")
                    raise ValueError("Unknown image type.")
                if route.endswith("/start"):
                    result = flow.enrollment_start(str(data.get("user_id", "")),
                                                   str(data.get("display_name", "")), str(data.get("hand", "")), token)
                elif route.endswith("/status"):
                    result = flow.enrollment_status(token)
                elif route.endswith("/step"):
                    include_review = data.get("include_review") is True
                    known = data.get("known_frames", []) if include_review else []
                    if not isinstance(known, list) or len(known) > CAPTURE_COUNT or any(type(i) is not int for i in known):
                        raise ValueError("Invalid review frame list.")
                    application.sample_for_review(token)
                    result = flow.enrollment_step(token, selection_only=data.get("selection_only") is True)
                    if include_review:
                        result = mutate(flow, token, geometry=True, known_frames=known)
                elif route.endswith("/commit"):
                    result = flow.enrollment_commit(token, str(data.get("confirm_hand", "")))
                    result.pop("balance_cents", None)
                elif route.endswith("/cancel"):
                    result = flow.enrollment_cancel(token)
                elif route.endswith("-save-review"):
                    result = application.save_review_batch(token, data.get("request_id"))
                elif route.endswith("-refill"):
                    result = start_refill(flow, token)
                else:
                    frame = data.get("frame") if route.endswith("-remove") else None
                    if route.endswith("-remove") and type(frame) is not int:
                        raise ValueError("Select a photo from this enrollment session.")
                    known = data.get("known_frames", [])
                    if not isinstance(known, list) or len(known) > CAPTURE_COUNT or any(type(i) is not int for i in known):
                        raise ValueError("Invalid review frame list.")
                    result = mutate(flow, token, frame, stop=route.endswith("-stop"),
                                    select=route.endswith("-select"), geometry=True, known_frames=known)
                application.reconcile_capture(token)
                return self.respond(result)
            except ArchiveEditError as error:
                return self.respond({"message": str(error)}, 400)
            except FileNotFoundError:
                if route.startswith("/api/library/"):
                    return self.respond({"message": "This photo has been removed from the library. Refresh to continue."}, 404)
                return self.respond({"message": "A required file is temporarily unavailable."}, 503)
            except VerificationUnavailable as error:
                return self.respond({"message": str(error)}, 400 if route == "/api/fpn/score" else 409)
            except (ValueError, TypeError, CaptureProcessingFailure) as error:
                message = START_ERRORS.get(str(error)) if route.endswith("/start") else None
                if route.endswith("/commit"):
                    message = "Could not save. Make sure all 10 photos are selected and the hand is correct."
                elif route.endswith("-select"):
                    message = "Wait for the candidate pool and the current frame to finish before selecting 10 distinct photos."
                elif route == "/api/fpn/verify":
                    message = "Could not match the enrolled templates. Refresh and try again."
                return self.respond({"message": message or "This operation is temporarily unavailable. Refresh and try again."}, 400)
            except (OSError, RuntimeError):
                return self.respond({"message": "The local camera or station templates are unavailable."}, 503)

    return Handler


def render_enrollment(active="/enroll"):
    from capture_station import nav
    page = Path(__file__).with_name("fpn_station.html").read_text("utf-8")
    navigation = nav(active).replace("③ Data management", "③ Photo library")
    return page.replace("<!--station-nav-->", navigation).replace("__ACTIVE_PAGE__", active)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True, help="Private empty directory, not the old station runtime")
    camera = parser.add_mutually_exclusive_group()
    camera.add_argument("--uvc-device", type=Path)
    camera.add_argument("--csi-tuning", type=Path)
    parser.add_argument("--uvc-native-size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"),
                        help="Keep native MJPEG originals while processing at 640×480.")
    parser.add_argument("--cpu-threads", type=int, choices=(1, 2, 3, 4), default=2)
    parser.add_argument("--inference-engine", choices=("torch", "onnx"), default="torch")
    parser.add_argument("--onnx-threads", type=int, choices=(1, 2, 3, 4), default=4)
    parser.add_argument("--match-threshold", type=float, default=DEMO_MATCH_THRESHOLD,
                        help="Demo cosine threshold. Default 0.80 is an uncalibrated starting point.")
    args = parser.parse_args(argv)
    if args.uvc_native_size and (not args.uvc_device or args.uvc_native_size[0] < 640 or args.uvc_native_size[1] < 480):
        parser.error("--uvc-native-size requires a UVC device and dimensions at least 640×480")
    if not 0 <= args.match_threshold <= 1:
        parser.error("--match-threshold must be between 0 and 1")
    try:
        import cv2
        import numpy as np
        import torch
        import frozen_fpn_c_e10 as backend
        from palm_app import debug_ui as base
        torch.set_num_threads(args.cpu_threads)
        cv2.setNumThreads(1)
        config = parse_manifest(args.manifest)
        fpn, c = load_pipeline(config, backend)
        fpn.to(memory_format=torch.channels_last)
        identity = identify_namespace(config)
        with open_workspace(args.runtime, identity):
            # Bind first; no camera race if an existing process owns this port.
            server = ThreadingHTTPServer(("127.0.0.1", PORT), BaseHTTPRequestHandler)
            try:
                engine = "torch"
                if args.inference_engine == "onnx":
                    try:
                        from station_onnx import accelerate
                        fpn, c = accelerate(fpn, c, args.onnx_threads)
                        engine = "onnx-fp32"
                    except Exception as error:
                        print(f"Using native PyTorch after ONNX startup check: {type(error).__name__}: {error}", file=sys.stderr)
                Camera, App = station_stack(base, backend, fpn, c, args.runtime, identity, np, cv2,
                                            match_threshold=args.match_threshold)
                # Internal 'fixed' prevents creating any legacy tracker; the override
                # supplies the one native FPN worker and explicit frame provenance.
                native_size = tuple(args.uvc_native_size) if args.uvc_native_size else None
                def create_feed(last_frame):
                    return Camera(
                        0, 640, 480, roi_mode="fixed", hand_model=base.DEFAULT_HAND_MODEL,
                        hand_pose_model=base.DEFAULT_HAND_POSE_MODEL, refine_pose=False,
                        inference_ms=0., input_size=(256, 320), recovery_pass=False,
                        camera_tuning_file=args.csi_tuning, capture_only=False,
                        camera_backend="uvc" if args.uvc_device else "picamera2", uvc_device=args.uvc_device,
                        uvc_native_size=native_size, initial_frame_id=last_frame,
                    )
                application = App(create_feed=create_feed, native_size=native_size)
                application.inference_engine = engine
                try:
                    server.RequestHandlerClass = build_handler(application, render_enrollment())
                    print(f"FPN+C capture and verification: http://127.0.0.1:{PORT}/enroll", flush=True)
                    server.serve_forever()
                finally:
                    application.power.close()
            finally:
                server.server_close()
    except KeyboardInterrupt:
        return 0
    except ShadowFailure as error:
        print("FPN+C station unavailable: " + str(error), file=sys.stderr)
        return 2
    except Exception:
        print("FPN+C station unavailable: check native dependencies, camera, port and private runtime", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
