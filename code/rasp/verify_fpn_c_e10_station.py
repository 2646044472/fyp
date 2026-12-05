#!/usr/bin/env python3
"""HTTP acceptance path against generated non-biometric camera frames and a stub model."""
import base64
import io
import json
import shutil
from pathlib import Path
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from urllib import error, request

import cv2
import numpy as np
from PIL import Image

import fpn_c_e10_station as sut
from enrollment_final_rank import image_quality, order_for_template
from enrollment_archive import review_detail_jpeg
from palm_app import debug_ui as camera_contract
from ranked_window import Candidate


def check_template_selection():
    # A sharp burst from one pose shouldn't occupy all five template slots.
    positions = [(.50 + i * .002, .50) for i in range(5)]
    positions += [(.45, .50), (.55, .50), (.50, .45), (.50, .55), (.60, .50)]
    candidates = [Candidate(i, float(i), 1., 1., x, y, .35, 0., (1., 0., -1.))
                  for i, (x, y) in enumerate(positions)]
    quality = {i: .9 if i < 5 else .86 for i in range(9)}
    quality[9] = .05
    ordered = order_for_template(candidates, quality, 5)
    assert set(ordered) == set(candidates)
    assert sum(5 <= item.frame_id < 9 for item in ordered[:5]) >= 2
    assert all(item.frame_id != 9 for item in ordered[:5])
    assert ordered == order_for_template(list(reversed(candidates)), quality, 5)


def check_native_detail():
    # Two different originals whose 128px model input is identical.
    rng = np.random.default_rng(16)
    native = rng.integers(80, 180, (512, 512), dtype=np.uint8)
    roi = cv2.resize(native, (128, 128), interpolation=cv2.INTER_AREA)
    values = []
    for pixels in (native, cv2.GaussianBlur(native, (0, 0), 4.)):
        out = io.BytesIO()
        Image.fromarray(pixels).save(out, "JPEG", quality=92)
        photo = SimpleNamespace(roi_quad=np.float32(((32,32),(480,32),(480,480),(32,480))),
                                frame_size=(512,512), payload={"roi":roi, "station_native_original":True,
                                "station_original_jpeg":out.getvalue()})
        values.append(image_quality(photo, None))
        with Image.open(io.BytesIO(review_detail_jpeg(photo))) as preview:
            assert preview.size == (384,384)
    assert values[0][:3] == values[1][:3] and values[0][3] > values[1][3]


def main():
    check_template_selection()
    check_native_detail()
    def image_for(frame_id):
        # The production best-frame selector repeatedly finds the same sharp
        # pixels when a short test loop recycles them. A unique, reproducible
        # image per exposure tests distinct capture without weakening de-dup.
        rng = np.random.default_rng(338 + frame_id)
        return Image.fromarray(rng.integers(0, 256, (160, 192, 3), dtype=np.uint8))

    clear = np.asarray(image_for(0))[:128, :128, 0].copy()
    assert sut.crop_quality_issue(np, cv2, clear) is None
    edge = clear.copy()
    edge[:, :22] = 15
    assert sut.crop_quality_issue(np, cv2, edge) == "roi_background"
    assert sut.crop_quality_issue(np, cv2, np.full_like(clear, 255)) == "roi_exposure"
    assert sut.crop_quality_issue(np, cv2, np.full_like(clear, 80)) == "roi_low_contrast"
    quad = np.float32(((0, 0), (128, 0), (128, 128), (0, 128)))
    assert sut.aligned_corners(np, quad, quad + 4)
    assert not sut.aligned_corners(np, quad, quad + 40)
    for gap, shift, dt, expected in [
        ([], 0, .3, True), (["roi_blurry"], 2, 1., True),
        (["roi_low_contrast"], 0, .9, True), (["roi_blurry"] * 2, 0, .8, False),
        (["roi_background"], 0, .4, False), (["low_chart_confidence"], 0, .4, False),
        ([], 40, .4, False), ([], 0, 1.01, False),
    ]:
        window = sut.VerificationWindow()
        assert window.observe(np, 9, 2., quad, clear, "roi_settling") is None
        for i, reason in enumerate(gap):
            assert window.observe(np, 10+i, 2.1+i*.1, quad, None, reason) is None
        peer = window.observe(np, 12, 2.+dt, quad+shift, clear, "roi_settling")
        assert (peer is not None) == expected and (window.run == 9) == expected
    blurred = threading.Event()
    conflicting_peer = threading.Event()
    borderline = threading.Event()
    frame_class = camera_contract.CapturedFrame
    encoded_batches = []

    def encode_batch(model, crops, *, device):
        encoded_batches.append(len(crops))
        features = np.pad(np.asarray(crops[:, 0, :], dtype=np.float32) + 1., ((0, 0), (0, 384)))
        if conflicting_peer.is_set() and len(crops) == 2:
            features[1] *= -1
        return features

    backend = SimpleNamespace(
        crop_gray=lambda m, arr, *, device: (
            arr[:128, :128, 0].copy(), "valid", np.array(((0, 0), (128, 0), (128, 128), (0, 128)), dtype=float)),
        encode_c=encode_batch,
    )

    # The FPN route must discard a geometrically valid but stale crop.
    assert sut.classify_frame(np, cv2, backend, object(), np.asarray(image_for(0)),
                              processed_age=lambda: sut.MAX_FRAME_AGE + .001)[-1] == "fpn_frame_stale"

    class Feed:
        capture_profile = "synthetic-only"
        camera_backend = "synthetic"

        def __init__(self):
            self.running = True
            self.lock = threading.Lock()
            self.frame_condition = threading.Condition(self.lock)
            self.latest = self.pending_frame = self.latest_processed = None
            self.latest_roi_status = {}
            self.processing_thread = threading.Thread(target=self._processing_loop, daemon=True)
            self.processing_thread.start()
            self.producer = threading.Thread(target=self.stream, daemon=True)
            self.producer.start()

        def stream(self):
            index = 0
            while self.running:
                with self.frame_condition:
                    index += 1
                    img = image_for(index)
                    if borderline.is_set():
                        img = Image.fromarray(100 + np.asarray(img) // 8)
                    if blurred.is_set():
                        img = Image.fromarray(cv2.GaussianBlur(np.asarray(img), (0, 0), 5.))
                    self.latest = self.pending_frame = frame_class(index, img, time.monotonic())
                    self.frame_condition.notify_all()
                time.sleep(.07)

        def status(self):
            return dict(self.latest_roi_status, camera_ready=True, processing_thread_alive=True, roi_status_fresh=True)

        def _camera_frame_state(self):
            return {"camera_ready": True}

        def capture_ready_processed_frame(self):
            raise AssertionError("would reach legacy capture")
        capture_highres = capture_ready_processed_frame

        def close(self):
            with self.frame_condition:
                self.running = False
                self.frame_condition.notify_all()
            self.processing_thread.join(timeout=2)
            self.producer.join(timeout=2)

    base = SimpleNamespace(CameraFeed=Feed, App=object, ProcessedFrame=camera_contract.ProcessedFrame,
                           CaptureProcessingFailure=camera_contract.CaptureProcessingFailure,
                           _capture_readiness_gate_failure=camera_contract._capture_readiness_gate_failure)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "isolated"
        identity = "synthetic-checkpoint-identities"
        with sut.open_workspace(root, identity):
            Camera, App = sut.station_stack(base, backend, object(), object(), root, identity, np, cv2)
            feed = Camera()
            app = App(feed)
            page = sut.render_enrollment()
            assert "FPN + C E10" in page and "select early" in page and "station-review" in page
            assert 'id="save" hidden' in page and 'id="verify-start"' in page
            assert 'id="save-progress"' in page
            assert 'aria-current=page>② Palm verification' in sut.render_enrollment("/gate")
            assert 'aria-current=page>① Palm enrollment' in page
            library = sut.render_enrollment("/collect")
            assert 'aria-current=page>③ Photo library' in library
            assert '③ Data management' not in library
            server = ThreadingHTTPServer(("127.0.0.1", 0), sut.build_handler(app, page))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            origin = f"http://127.0.0.1:{server.server_port}"

            def http(path, data=None, *, status=200, headers=None):
                hdr = {"Content-Type": "application/json", **(headers or {})}
                r = request.Request(origin + path, data=None if data is None else json.dumps(data).encode(),
                                    headers=hdr)
                try:
                    with request.urlopen(r, timeout=6) as f:
                        assert status == f.status, (path, status, f.status)
                        raw = f.read()
                        return json.loads(raw) if f.headers.get_content_type() == "application/json" else raw
                except error.HTTPError as e:
                    assert status == e.code, (path, status, e.code, e.read())
                    return json.loads(e.read())

            try:
                assert http("/station-health")["backend"] == sut.PIPELINE
                for route in ("/api/demo/identify", "/api/demo/confirm", "/api/gate/identify", "/api/demo/cancel",
                              "/api/collection/start"):
                    http(route, {}, status=404)
                assert http("/api/fpn/score", {}, status=403, headers={"Origin": "http://example.invalid"}) == {
                    "message": "This request is only available from this station.",
                }
                token = "a" * 32
                t = {"token": token}
                http("/api/demo/enroll/start", dict(t, user_id="synthetic", display_name="Synthetic", hand="left"))
                w = app.demo.enrollment_session["station_window"]
                assert w.absolute_timeout_s == 60 and w.target_count == sut.CAPTURE_COUNT
                # Space synthetic exposures beyond the station's 240 ms de-dup
                # window. Verify enough eligible candidates without relying on
                # the larger raw pool, and prove ten alone cannot unlock selection.
                for _ in range(2 * sut.CAPTURE_COUNT):
                    time.sleep(.27)
                    assert http("/api/demo/enroll/step", t)["status"] != "READY"
                    review = http("/api/station/enroll-review", t)
                    if review["eligible_count"] == sut.CAPTURE_COUNT:
                        break
                assert review["eligible_count"] == sut.CAPTURE_COUNT
                assert review["review_photo_count"] > 0
                review_request = dict(t, request_id="f" * 32)
                batch = http("/api/station/enroll-save-review", review_request)
                assert http("/api/station/enroll-save-review", review_request) == batch
                assert not encoded_batches and not list((root / "templates").glob("*"))
                saved_review, = http("/api/library/list", {})["archives"]
                assert saved_review["review_only"] and len(saved_review["samples"]) == batch["count"]
                assert all(sample["review_reason"] for sample in saved_review["samples"])
                assert not review["minimumComplete"]
                http("/api/station/enroll-select", t, status=400)
                for _ in range(30):
                    time.sleep(.27)
                    review = http("/api/demo/enroll/step", dict(t, include_review=True))
                    if review["minimumComplete"]:
                        break
                assert review["candidate_count"] == 24 and time.monotonic() < w.deadline
                assert http("/api/station/enroll-review", t)["state"] == "collecting"
                result = http("/api/station/enroll-select", t)
                assert result["kept"] == sut.CAPTURE_COUNT, result["state"]
                assert not list((root / "templates").glob("*"))
                for item in result["items"]:
                    # Prove review image/crop refer to the same accepted exposure.
                    exposure = image_for(item["frame"])
                    frame = np.asarray(exposure)[:128, :128, 0]
                    roi = Image.open(io.BytesIO(base64.b64decode(item["roi"])))
                    expected = io.BytesIO()
                    exposure.save(expected, "JPEG", quality=87)
                    assert base64.b64decode(item["rgb"]) == expected.getvalue()
                    assert np.array_equal(frame, np.asarray(roi))
                known = [item["frame"] for item in result["items"]]
                compact = http("/api/station/enroll-review", dict(t, known_frames=known))
                assert compact["items"] == [{"frame": i} for i in known]
                assert len(json.dumps(compact)) * 10 < len(json.dumps(result))
                partial = http("/api/station/enroll-review", dict(t, known_frames=known[1:]))
                assert partial["items"][0] == result["items"][0]
                assert partial["items"][1:] == compact["items"][1:]
                drop = result["items"][0]["frame"]
                after_remove = http("/api/station/enroll-remove", dict(t, frame=drop))
                previous_ids = {item["frame"] for item in result["items"]}
                assert after_remove["kept"] == sut.CAPTURE_COUNT
                deleted = {drop}
                while after_remove["kept"] == sut.CAPTURE_COUNT:
                    ids = {item["frame"] for item in after_remove["items"]}
                    assert len(ids & previous_ids) == sut.CAPTURE_COUNT - 1 and not ids & deleted
                    drop, = ids - previous_ids
                    deleted.add(drop)
                    previous_ids = ids
                    after_remove = http("/api/station/enroll-remove", dict(t, frame=drop))
                assert after_remove["kept"] == sut.CAPTURE_COUNT - 1 and not after_remove["reserve_count"]
                http("/api/demo/enroll/commit", dict(t, confirm_hand="left"), status=400)
                http("/api/station/enroll-refill", t)
                for _ in range(2):
                    time.sleep(.27)
                    http("/api/demo/enroll/step", t)
                assert http("/api/station/enroll-select", t)["kept"] == sut.CAPTURE_COUNT
                http("/api/demo/enroll/commit", dict(t, confirm_hand="right"), status=400)
                assert not encoded_batches, "Preview, capture, review and failed confirmation must not embed photos"
                result = http("/api/demo/enroll/commit", dict(t, confirm_hand="left"))
                assert encoded_batches == [sut.TEMPLATE_COUNT]
                assert "token" not in result and "balance_cents" not in result
                data, meta = app.demo.store.load("synthetic")
                assert meta["algorithm"] == sut.PIPELINE and meta["matcher_runtime_identity"] == identity
                assert data.shape == (sut.TEMPLATE_COUNT, 512)
                archive = result["enrollment_archive_id"]
                archive_path = root / "enrollment_pairs" / archive
                chosen = json.loads((archive_path / "manifest.json").read_text(encoding="utf-8"))["samples"]
                expected = np.stack([np.asarray(Image.open(archive_path / sample["roi"]))[0]
                                     for sample in chosen[:sut.TEMPLATE_COUNT]]).astype(np.float32) + 1.
                np.testing.assert_array_equal(data[:, :128], expected)
                confirmed, = [a for a in http("/api/library/list", {})["archives"] if not a["review_only"]]
                assert len(confirmed["samples"]) == sut.CAPTURE_COUNT
                assert Image.open(io.BytesIO(http("/api/library/image",
                    {"archive": archive, "index": sut.CAPTURE_COUNT, "kind": "model"}))).size == (128, 128)
                verified = sut.score_gallery(np, data[0], app.demo.store, app.demo.gallery.required_metadata,
                                             threshold=sut.DEMO_MATCH_THRESHOLD)
                assert verified["decision"] == "MATCH" and verified["best_match"]["archive_id"] == archive
                assert not list(root.rglob("*.sqlite3"))
                score = http("/api/fpn/score", {})
                assert set(score) == {"mode", "gallery_size", "top_cosines", "tied_top"}
                assert score["gallery_size"] == 1 and len(score["top_cosines"]) == 1
                def verify(threshold):
                    time.sleep(.16)
                    return http("/api/fpn/verify", dict(t, threshold=threshold))

                below = verify(1.)
                assert below["best_match"] is None and below["rank1"]["user_id"] == "synthetic"
                # Two different winners above the threshold do not confirm.
                app.demo.store.save("opposite", -data, dict(meta, display_name="Opposite"))
                assert {u["user_id"] for u in http("/api/demo/users")["users"]} == {"synthetic"}
                time.sleep(.16)
                assert http("/api/fpn/score", {})["gallery_size"] == 1
                def photo_group(participant, id):
                    folder = root / "enrollment_pairs" / id
                    shutil.copytree(archive_path, folder)
                    manifest = folder / "manifest.json"
                    record = json.loads(manifest.read_text())
                    manifest.write_text(json.dumps(dict(record, participant_code=participant)))
                    return id
                opposite_archive = photo_group("opposite", "a" * 32)
                toggle = {"user_id":"synthetic", "hand":"left", "enabled":False}
                listing = http("/api/library/list", {})
                assert all(row["verification_enabled"] for row in listing["local_templates"])
                http("/api/library/local-enabled", toggle)
                disabled = next(row for row in http("/api/library/list", {})["local_templates"] if row["user_id"]=="synthetic")
                assert not disabled["verification_enabled"] and app.demo.store.exists("synthetic")
                time.sleep(.16)
                assert http("/api/fpn/score", {})["gallery_size"] == 1
                assert "synthetic" not in {row["user_id"] for row in http("/api/demo/users")["users"]}
                http("/api/library/local-enabled", dict(toggle, enabled=True))
                time.sleep(.16)
                assert http("/api/fpn/score", {})["gallery_size"] == 2
                conflicting_peer.set()
                pending = verify(0.)
                assert pending["decision"] == "CONFIRMING" and pending["best_match"] is None
                assert "probe_roi_png" not in pending and pending["rank1"]["user_id"] == "synthetic"
                conflicting_peer.clear()
                passed = verify(0.)
                assert passed["decision"] == "MATCH" and passed["best_match"] == passed["rank1"]
                live_roi = np.asarray(Image.open(io.BytesIO(base64.b64decode(passed["probe_roi_png"]))))
                np.testing.assert_array_equal(live_roi, np.asarray(image_for(passed["frame_id"]))[:128,:128,0])
                blurred.set()
                time.sleep(.3)
                count = len(encoded_batches)
                http("/api/fpn/verify", dict(t, threshold=0.), status=409)
                assert len(encoded_batches) == count
                blurred.clear()
                assert verify(0.)["decision"] in ("CONFIRMING", "MATCH")
                # Reject a shape-compatible foreign template rather than silently using it.
                data, meta = app.demo.store.load("synthetic")
                assert http("/api/library/delete", {"archive": opposite_archive})["remaining"] == 0
                assert not app.demo.store.exists("opposite")
                app.demo.store.save("test_wrong_version", data, dict(meta, algorithm="legacy"))
                wrong_archive = photo_group("test_wrong_version", "b" * 32)
                time.sleep(.15)  # no duplicate exposure; fail due to wrong template, not age/ID
                try:
                    sut.score_gallery(np, data[0], app.demo.store, app.demo.gallery.required_metadata)
                except ValueError as e:
                    assert "FPN+C template version mismatch" in str(e)
                else:
                    raise AssertionError("shape-compatible legacy template accepted")
                http("/api/fpn/score", {}, status=400)
                http("/api/library/delete", {"archive": wrong_archive})
                assert not app.demo.store.exists("test_wrong_version")
                another = photo_group("synthetic", "d" * 32)
                http("/api/library/delete", {"archive": another})
                assert app.demo.store.exists("synthetic")

                # A slower session can still select a smaller pool after the timer.
                t = {"token": "b" * 32}
                http("/api/demo/enroll/start", dict(t, user_id="fallback", display_name="Synthetic", hand="left"))
                for _ in range(2 * sut.CAPTURE_COUNT):
                    time.sleep(.27)
                    http("/api/demo/enroll/step", t)
                    review = http("/api/station/enroll-review", t)
                    if review["eligible_count"] == sut.CAPTURE_COUNT:
                        break
                assert review["eligible_count"] == sut.CAPTURE_COUNT and not review["minimumComplete"]
                with app.demo.lock:
                    window = app.demo.enrollment_session["station_window"]
                    window.absolute_timeout_s = time.monotonic() - window.started_s
                assert http("/api/station/enroll-select", t)["kept"] == sut.CAPTURE_COUNT
                http("/api/demo/enroll/cancel", t)

                borderline.set()
                t = {"token": "c" * 32}
                http("/api/demo/enroll/start", dict(t, user_id="review", display_name="Synthetic", hand="left"))
                time.sleep(.2)
                with feed.lock:
                    frame = feed.latest_processed
                    assert frame.roi_status["roi_reason"] == "roi_low_contrast"
                    assert frame.roi_quad is not None and frame.enrollment_quad is None
                review = http("/api/demo/enroll/step", dict(t, include_review=True))
                assert review["review_photo_count"] == 1 and review["candidate_count"] == 0
                request_id = dict(t, request_id="e" * 32)
                single = http("/api/station/enroll-save-review", request_id)
                assert single["count"] == 1 and http("/api/station/enroll-save-review", request_id) == single
                saved = next(a for a in http("/api/library/list", {})["archives"] if a["id"] == single["archive"])
                assert saved["review_only"] and saved["samples"][0]["review_reason"] == "roi_low_contrast"
                http("/api/demo/enroll/cancel", t)
                http("/api/fpn/verify", dict(t, threshold=0.), status=409)
                http("/api/library/delete", {"archive": archive})
                assert not app.demo.store.exists("synthetic")
                assert http("/api/demo/users")["users"] == []
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=2)
                feed.close()
        legacy = Path(td) / "legacy"
        legacy.mkdir(mode=0o700)
        (legacy / "unrelated").touch()
        try:
            sut.open_workspace(legacy, identity)
        except sut.ShadowFailure as e:
            assert str(e) == "runtime_not_empty_or_legacy" and [f.name for f in legacy.iterdir()] == ["unrelated"]
        else:
            raise AssertionError("legacy runtime accepted")
        try:
            sut.open_workspace(root, "wrong-weights")
        except sut.ShadowFailure as e:
            assert str(e) == "runtime_identity_mismatch"
        else:
            raise AssertionError("foreign runtime accepted")
    print("PASS: actual V3 HTTP enrollment; same-frame pairs, delete/refill, confirmation, private score-only namespace")


if __name__ == "__main__":
    main()
