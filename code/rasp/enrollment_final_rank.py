"""Review the whole retained candidate pool when the operator selects photos."""
from base64 import b64decode
from io import BytesIO
from itertools import combinations
from statistics import median

from ranked_window import coverage, refine_set, select_set


def patch_detail(np, cv, gray):
    """Median fine detail across 16 interior patches of a 128px or 256px square."""
    side = gray.shape[0]
    margin = side // 16
    smooth = cv.GaussianBlur(gray.astype(np.float32), (3, 3), 0)
    energy = np.abs(cv.Laplacian(smooth, cv.CV_32F))[margin:-margin, margin:-margin]
    block = energy.shape[0] // 4
    return float(np.median(energy.reshape(4, block, 4, block).mean(axis=(1, 3))))


def image_quality(photo, candidate):
    import cv2
    import numpy as np
    from PIL import Image

    roi = np.asarray(photo.payload["roi"])
    if roi.shape != (128, 128):
        return candidate.sharpness, candidate.contrast, 1.0, None
    detail = patch_detail(np, cv2, roi)
    native_detail = None
    if photo.payload.get("station_native_original"):
        from enrollment_archive import review_detail_jpeg
        with Image.open(BytesIO(review_detail_jpeg(photo))) as image:
            if min(image.size) >= 256:
                gray_preview = image.convert("L").resize((256, 256), Image.Resampling.BOX)
                native_detail = patch_detail(np, cv2, np.asarray(gray_preview))
    low, high = np.percentile(roi, (10, 90))
    contrast = float(high - low)
    gray = float(np.median(roi))
    # Keep the operating range soft so different skin tones or lighting can
    # still produce a complete set. Penalize washed-out or very dark regions.
    offset = max(0., 55. - gray, gray - 215.)
    dark = float(np.mean(roi <= 5))
    bright = float(np.mean(roi >= 250))
    preview = photo.payload.get("station_review_rgb")
    if preview:
        try:
            with Image.open(BytesIO(b64decode(preview))) as image:
                rgb = np.asarray(image.convert("RGB"))
            mask = np.zeros(rgb.shape[:2], np.uint8)
            cv2.fillConvexPoly(mask, np.rint(photo.roi_quad).astype(np.int32), 1)
            pixels = rgb[mask != 0]
            if pixels.size:
                bright = max(bright, float(np.mean(np.any(pixels >= 250, axis=1))))
        except (OSError, ValueError):
            pass  # Grayscale metrics remain available on older candidates.
    exposure = max(0., 1. - offset / 90. - 2. * (bright + dark))
    return detail, contrast, exposure, native_detail


def order_for_template(chosen, quality, template_count):
    """Put a strong, varied subset first without discarding any review photos."""
    if len(chosen) <= template_count or template_count < 2:
        return tuple(sorted(chosen, key=lambda c: (-quality[c.frame_id], c.frame_id)))
    by_id = {c.frame_id: c for c in chosen}
    ids = sorted(by_id)
    separation = {pair: coverage(*(by_id[i] for i in pair)) for pair in combinations(ids, 2)}

    def utility(group):
        quality_scores = [quality[i] for i in group]
        diversity = sum(
            min(separation[tuple(sorted((i, j)))] for j in group if j != i)
            for i in group
        ) / template_count
        return .65 * sum(quality_scores) / template_count + .15 * min(quality_scores) + .20 * diversity

    best = set(max(combinations(ids, template_count), key=utility))
    return tuple(sorted(chosen, key=lambda c: (c.frame_id not in best, -quality[c.frame_id], c.frame_id)))


def rank_final(window, picked, payloads, *, template_count=5):
    candidates = tuple(window.pool) + tuple(window.retained)
    measured = {}
    for c in candidates:
        photo = payloads[c.frame_id]
        # A refill may keep several photos from the last selection.
        cached = photo.payload.get("station_final_quality")
        if cached is None:
            cached = photo.payload["station_final_quality"] = image_quality(photo, c)
        measured[c.frame_id] = cached
    ref_detail = max(1e-6, median(values[0] for values in measured.values()))
    ref_contrast = max(1e-6, median(values[1] for values in measured.values()))
    native = [v[3] for v in measured.values() if v[3] is not None]
    ref_native = max(1e-6, median(native)) if native else 1.
    quality = {}
    for c in candidates:
        detail, contrast, exposure, native_detail = measured[c.frame_id]
        detail = min(1., detail / (1.5 * ref_detail))
        contrast = min(1., contrast / (1.5 * ref_contrast))
        clarity = detail if native_detail is None else .75 * detail + .25 * min(1., native_detail / (1.5 * ref_native))
        quality[c.frame_id] = (.70 * clarity + .30 * contrast) * (.35 + .65 * exposure)
    alternative = select_set(window.pool, retained=window.retained, count=window.target_count, frame_quality=quality)
    chosen = refine_set(picked, candidates, quality, retained=window.retained, alternative=alternative)
    chosen = order_for_template(chosen, quality, template_count)
    selected = {c.frame_id for c in chosen}
    reserves = sorted((c for c in candidates if c.frame_id not in selected),
                      key=lambda c: (-quality[c.frame_id], c.frame_id))
    return chosen, reserves, quality
