import asyncio
import base64
import json
import logging
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path

import httpx

from config import AZURE_DOCUMENT_AI_ENDPOINT, AZURE_DOCUMENT_AI_KEY, OCR_DEBUG_DIR

logger = logging.getLogger(__name__)

_API_VERSION = "2024-11-30"
_MODEL_ID = "prebuilt-read"
_POLL_INTERVAL_SECONDS = 1.0
_POLL_TIMEOUT_SECONDS = 60.0

_YOLO_MODEL_PATH = Path(__file__).parent.parent / "model" / "best.pt"
_SCREEN_CONF_THRESHOLD = 0.3
_SCREEN_CROP_PADDING = 0.12  # extra margin around each detected box, as a fraction of its size

_screen_detector = None


def _get_screen_detector():
    """Lazily load the YOLOv8 screen-detector model (trained to find display/
    screen regions — there can be more than one in a single photo, e.g. a
    multimeter and a separate panel display both in frame)."""
    global _screen_detector
    if _screen_detector is not None:
        return _screen_detector
    from ultralytics import YOLO
    _screen_detector = YOLO(str(_YOLO_MODEL_PATH))
    logger.info("[OCR] YOLO screen-detector model loaded")
    return _screen_detector


def _detect_screens(img_array) -> list[tuple[int, int, int, int]]:
    """Run the screen detector and return padded (x0, y0, x1, y1) boxes in
    original-image pixel coordinates, one per detected screen. Padding gives
    OCR a little breathing room around the glass edge so characters right at
    the boundary don't get clipped."""
    model = _get_screen_detector()
    h, w = img_array.shape[:2]
    start = time.monotonic()
    results = model.predict(img_array, conf=_SCREEN_CONF_THRESHOLD, verbose=False)
    logger.info(f"[OCR] YOLO screen detection took {time.monotonic() - start:.3f}s")

    raw = []
    for r in results:
        for (x0, y0, x1, y1), conf in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
            bw, bh = x1 - x0, y1 - y0
            raw.append((conf, bw, bh, x0, y0, x1, y1))

    if not raw:
        return []

    # Drop portrait/square boxes when at least one landscape box exists —
    # real instrument displays are always wider than tall; safety-label areas
    # and meter body regions that YOLO sometimes picks up tend to be square.
    landscape = [(conf, bw, bh, x0, y0, x1, y1) for conf, bw, bh, x0, y0, x1, y1 in raw if bw > bh]
    candidates = landscape if landscape else raw
    logger.info(f"[OCR] YOLO boxes: {[(round(c,2), int(bw), int(bh)) for c,bw,bh,*_ in raw]} "
                f"→ kept {len(candidates)} after landscape filter")

    boxes = []
    for conf, bw, bh, x0, y0, x1, y1 in candidates:
        pad_x, pad_y = bw * _SCREEN_CROP_PADDING, bh * _SCREEN_CROP_PADDING
        boxes.append((
            max(0, int(x0 - pad_x)),
            max(0, int(y0 - pad_y)),
            min(w, int(x1 + pad_x)),
            min(h, int(y1 + pad_y)),
        ))
    return boxes


def _sort_reading_order(results: list[dict]) -> list[dict]:
    """
    Sort detected lines into genuine reading order — top-to-bottom, then
    left-to-right within a row — instead of trusting the OCR engine's own
    internal order. For multi-column layouts (e.g. a label | value tag plate),
    lines can come back interleaved out of row order, which breaks the
    "value immediately follows its label" assumption the OCR validation
    anchor matching relies on.

    Two lines count as the same row only if BOTH hold, checked against every
    existing member of the row (not the row's aggregate bounds — comparing
    against aggregate bounds lets a row's bounds grow with each merge, and an
    unrelated line can then bridge two genuinely separate lines that never
    overlap each other directly, e.g. two lines from two different physical
    labels positioned at different x locations that happen to span the same
    vertical gap between them):
    - substantial y-overlap (>= half the shorter line's height) — a couple of
      pixels isn't enough, since two truly separate lines stacked with tight
      spacing (e.g. a 2-line label like "TURBIDITY" / "INLET" on one small
      sticker) can still overlap slightly at their edges without being the
      same row.
    - the x-gap between them isn't huge relative to their own text height —
      real same-row content (a label next to its value) sits close together
      horizontally; a large gap means they're unrelated labels elsewhere in
      the photo that just happen to sit at a similar height.
    """
    def y_range(r):
        ys = [p[1] for p in r["bbox"]]
        return min(ys), max(ys)

    def x_range(r):
        xs = [p[0] for p in r["bbox"]]
        return min(xs), max(xs)

    def x_center(r):
        x0, x1 = x_range(r)
        return (x0 + x1) / 2

    def _same_row(a, b):
        ay0, ay1 = y_range(a)
        by0, by1 = y_range(b)
        overlap = min(ay1, by1) - max(ay0, by0)
        min_height = min(ay1 - ay0, by1 - by0)
        if not (overlap > 0 and min_height > 0 and overlap / min_height >= 0.5):
            return False

        ax0, ax1 = x_range(a)
        bx0, bx1 = x_range(b)
        if ax1 < bx0:
            x_gap = bx0 - ax1
        elif bx1 < ax0:
            x_gap = ax0 - bx1
        else:
            x_gap = 0
        avg_height = ((ay1 - ay0) + (by1 - by0)) / 2
        return x_gap <= avg_height * 6

    items = [r for r in results if r.get("bbox")]
    no_bbox = [r for r in results if not r.get("bbox")]
    items.sort(key=lambda r: sum(y_range(r)) / 2)  # seed order by y-center

    rows = []  # each: {"items": [...]}
    for r in items:
        for row in rows:
            if any(_same_row(r, member) for member in row["items"]):
                row["items"].append(r)
                break
        else:
            rows.append({"items": [r]})

    rows.sort(key=lambda row: min(y_range(m)[0] for m in row["items"]))
    ordered = []
    for row in rows:
        row["items"].sort(key=x_center)
        ordered.extend(row["items"])
    return ordered + no_bbox


def _polygon_to_bbox(polygon: list[float]) -> list[list[float]]:
    """Azure returns polygons as a flat [x1,y1,x2,y2,x3,y3,x4,y4,...] list;
    convert to the [[x,y],[x,y],...] point-pair shape the rest of the OCR
    pipeline (row sorting, position-pair geometry in ocr_validation.py) expects."""
    return [[polygon[i], polygon[i + 1]] for i in range(0, len(polygon), 2)]


def _line_confidence(line: dict, words: list[dict]) -> float:
    """Azure's Read model reports confidence per word, not per line. Approximate
    a line-level confidence by averaging the confidences of words whose span
    falls inside the line's span range. Falls back to 1.0 if nothing matches —
    confidence here is informational (shown in the review UI) and isn't relied
    on by any matching logic."""
    spans = line.get("spans") or []
    if not spans or not words:
        return 1.0
    matched = []
    for word in words:
        w_span = word.get("span") or {}
        w_offset = w_span.get("offset")
        if w_offset is None:
            continue
        for s in spans:
            if s["offset"] <= w_offset < s["offset"] + s["length"]:
                matched.append(word.get("confidence", 1.0))
                break
    if not matched:
        return 1.0
    return sum(matched) / len(matched)


def _analyze_document(image_bytes: bytes) -> dict:
    """Submit an image to Azure AI Document Intelligence's prebuilt-read model
    and poll until the async analysis completes. Returns the raw analyzeResult dict."""
    if not AZURE_DOCUMENT_AI_KEY:
        raise RuntimeError("AZURE_DOCUMENT_AI_KEY is not set — add it to backend/.env")

    headers = {
        "Ocp-Apim-Subscription-Key": AZURE_DOCUMENT_AI_KEY,
        "Content-Type": "application/octet-stream",
    }
    submit_url = (
        f"{AZURE_DOCUMENT_AI_ENDPOINT}/documentintelligence/documentModels/"
        f"{_MODEL_ID}:analyze?api-version={_API_VERSION}"
    )

    start = time.monotonic()
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(submit_url, headers=headers, content=image_bytes)
        resp.raise_for_status()
        operation_url = resp.headers.get("Operation-Location")
        if not operation_url:
            raise RuntimeError("Azure Document Intelligence did not return an Operation-Location header")

        deadline = time.monotonic() + _POLL_TIMEOUT_SECONDS
        while True:
            poll_resp = client.get(operation_url, headers={"Ocp-Apim-Subscription-Key": AZURE_DOCUMENT_AI_KEY})
            poll_resp.raise_for_status()
            body = poll_resp.json()
            status = body.get("status")
            if status == "succeeded":
                logger.info(f"[OCR] Azure Document Intelligence took {time.monotonic() - start:.3f}s")
                return body.get("analyzeResult") or {}
            if status == "failed":
                logger.info(f"[OCR] Azure Document Intelligence failed after {time.monotonic() - start:.3f}s")
                raise RuntimeError(f"Azure Document Intelligence analysis failed: {body.get('error')}")
            if time.monotonic() > deadline:
                logger.info(f"[OCR] Azure Document Intelligence timed out after {time.monotonic() - start:.3f}s")
                raise TimeoutError("Azure Document Intelligence analysis timed out")
            time.sleep(_POLL_INTERVAL_SECONDS)


def _lines_from_analyze_result(analyze_result: dict) -> list[dict]:
    """Convert a raw Azure analyzeResult into the {text, confidence, bbox} shape
    the rest of the OCR pipeline expects."""
    results = []
    for page in analyze_result.get("pages") or []:
        words = page.get("words") or []
        for line in page.get("lines") or []:
            polygon = line.get("polygon") or []
            if not polygon:
                continue
            results.append({
                "text": (line.get("content") or "").strip(),
                "confidence": round(float(_line_confidence(line, words)), 4),
                "bbox": _polygon_to_bbox(polygon),
            })
    return results


_CROP_STACK_GAP_PX = 80  # blank vertical gap between stacked crops in the composite image
_MIN_CROP_DIM = 200      # crops whose shorter side is under this get upscaled before OCR

_TILT_DETECTION_RANGE = 65   # ±degrees to sweep for tilt
_TILT_DETECTION_STEP = 3     # degrees per step — coarser = faster, finer = more precise
_TILT_CORRECTION_THRESHOLD = 8  # skip correction when detected tilt is within this many degrees
_TILT_MIN_VARIANCE_RATIO = 3.0  # best angle must have this much more row-variance than 0° to avoid false positives

def _detect_tilt_angle(crop_img) -> float:
    """
    Estimate dominant text tilt via a projection-profile sweep.
    Rotates a binary version of the crop at each candidate angle and picks the
    angle where horizontal row sums have maximum variance — that's when text
    lines are most horizontal. Only returns a non-zero angle when the gain over
    0° is substantial (ratio >= _TILT_MIN_VARIANCE_RATIO); otherwise returns 0
    to avoid false-positive corrections on LCD crops with structural edges.
    """
    import numpy as np
    gray = np.array(crop_img.convert("L"))
    binary = (gray < np.mean(gray)).astype(np.float32)  # 1 = dark pixel
    from PIL import Image as _PILImage

    def _row_var(angle):
        rot = _PILImage.fromarray((binary * 255).astype(np.uint8)).rotate(angle, expand=False)
        return float(np.var(np.array(rot).sum(axis=1)))

    var_at_zero = _row_var(0)
    best_angle, best_var = 0, var_at_zero
    for angle in range(-_TILT_DETECTION_RANGE, _TILT_DETECTION_RANGE + 1, _TILT_DETECTION_STEP):
        if angle == 0:
            continue
        v = _row_var(angle)
        if v > best_var:
            best_var, best_angle = v, angle

    # Require a meaningful variance improvement; small gains are structural noise not text tilt
    if var_at_zero > 0 and (best_var / var_at_zero) < _TILT_MIN_VARIANCE_RATIO:
        return 0.0
    return float(best_angle)


def _unrotate_point(xr: float, yr: float, angle_deg: float,
                    orig_w: int, orig_h: int, rot_w: int, rot_h: int):
    """
    Map (xr, yr) from a CCW-rotated image back to original-image coordinates.
    PIL rotate(angle) is CCW; inverse is CW by the same angle.
    Verified: rotate(90) → (0,0) at top-left goes to (rot_w, 0); inverse recovers (0,0).
    """
    import math
    a = math.radians(angle_deg)
    dx = xr - rot_w / 2
    dy = yr - rot_h / 2
    xo = dx * math.cos(a) + dy * math.sin(a) + orig_w / 2
    yo = -dx * math.sin(a) + dy * math.cos(a) + orig_h / 2
    return xo, yo


def _straighten_crop(crop_img):
    """
    Detect and correct significant tilt before sending the crop to Azure.
    Returns (straightened_image, angle, orig_w, orig_h) — angle=0 when no
    correction was applied. The caller uses orig_w/h and the rotated image's
    size to inverse-rotate Azure's bbox coordinates back to original-crop space.
    """
    orig_w, orig_h = crop_img.size
    try:
        angle = _detect_tilt_angle(crop_img)
        if abs(angle) < _TILT_CORRECTION_THRESHOLD:
            return crop_img, 0.0, orig_w, orig_h
        from PIL import Image as _PILImage
        straightened = crop_img.rotate(angle, expand=True, fillcolor=(255, 255, 255))
        logger.info(f"[OCR] Pre-Azure tilt correction applied: {angle}°")
        return straightened, angle, orig_w, orig_h
    except Exception as e:
        logger.warning(f"[OCR] Tilt detection failed, skipping correction: {e}")
        return crop_img, 0.0, orig_w, orig_h


def _upscale_if_small(crop_img):
    """Azure (like most OCR) reads small text more reliably with more pixels
    to work with. A crop that's already comfortably sized is returned
    unchanged (scale=1.0); a small one (e.g. a tiny detected screen box) is
    scaled up proportionally with LANCZOS resampling. Returns (image, scale) —
    callers must divide returned bbox coordinates by scale before offsetting
    back into original-image pixel space."""
    from PIL import Image
    w, h = crop_img.size
    short_side = min(w, h)
    if short_side >= _MIN_CROP_DIM:
        return crop_img, 1.0
    scale = _MIN_CROP_DIM / short_side
    return crop_img.resize((round(w * scale), round(h * scale)), Image.LANCZOS), scale


def _prepare_crop_for_ocr(crop_img):
    """Upscale a small crop so Azure has enough pixels to read it reliably.
    Returns (prepared_image, scale, meta)."""
    upscaled, scale = _upscale_if_small(crop_img)
    return upscaled, scale, {"enhanced": False}


def _threshold_enhance(img):
    """Adaptive-threshold fallback for dim LCD displays where Azure returns
    nothing from the plain upscaled image. Blurs to suppress ghost segments,
    then binarises locally so digit strokes become solid black on white.
    Only called when the first Azure attempt yields no text."""
    import cv2
    import numpy as np
    from PIL import Image as _PILImage
    arr = np.array(img.convert("RGB"))
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    thresh = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 3
    )
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2, 2))
    cleaned = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, kernel)
    return _PILImage.fromarray(cv2.cvtColor(cleaned, cv2.COLOR_GRAY2RGB))


def _clahe_enhance(img):
    """CLAHE contrast normalisation for displays with uneven lighting or shadow.
    Equalises local contrast across dark and bright regions without harsh
    binarisation — produces a greyscale image that Azure reads more reliably
    than the raw dark crop."""
    import cv2
    import numpy as np
    from PIL import Image as _PILImage
    arr = np.array(img.convert("RGB"))
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    return _PILImage.fromarray(cv2.cvtColor(enhanced, cv2.COLOR_GRAY2RGB))

def _save_debug_artifacts(original_img, boxes, crops_sent, crop_meta, composite, results, note: str):
    """When OCR_DEBUG_DIR is set, dump the original image, the exact crop
    images actually sent to Azure (post any upscaling/enhancement), the
    composite (if one was built), and the final merged OCR result to a
    per-request directory — lets you visually check detection/cropping/
    enhancement/merging without trusting the pipeline blindly while testing."""
    if not OCR_DEBUG_DIR:
        return
    try:
        out_dir = Path(OCR_DEBUG_DIR) / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        out_dir.mkdir(parents=True, exist_ok=True)

        original_img.save(out_dir / "original.jpg", format="JPEG", quality=92)
        for i, crop_img in enumerate(crops_sent):
            crop_img.save(out_dir / f"crop_{i}.jpg", format="JPEG", quality=92)
        if composite is not None:
            composite.save(out_dir / "composite.jpg", format="JPEG", quality=92)

        with open(out_dir / "result.json", "w") as f:
            json.dump({"note": note, "boxes": boxes, "crop_meta": crop_meta, "lines": results}, f, indent=2)
        logger.info(f"[OCR] Debug artifacts saved to {out_dir}")
    except Exception as e:
        logger.warning(f"[OCR] Failed to save debug artifacts: {e}")


def _run_ocr(image_bytes: bytes, skip_screen_detection: bool = False) -> tuple:
    """
    Run Azure AI Document Intelligence (prebuilt-read) on raw image bytes.

    First detects screen/display regions via the YOLOv8 model (a photo can
    contain more than one — e.g. a multimeter and a separate panel display
    both in frame). Cropping to just the detected screen(s) keeps background
    text (other instruments, control panels elsewhere in frame) out of the
    reading entirely, instead of relying on ocr_validation.py's matching
    logic to disambiguate it after the fact.

    Pass skip_screen_detection=True to bypass YOLO entirely and send the full
    image to Azure — useful for sticker/nameplate steps where the text is not
    on a screen and YOLO would crop the wrong region.

    Azure bills per call, so with 2+ screens detected, every crop is stacked
    vertically (with a blank gap between them) into ONE composite image and
    sent as a single call, rather than one call per screen. Each returned
    line's bbox is mapped back — first out of its position in the composite,
    then into original-image pixel coordinates — so downstream geometry (row
    sorting, position-pair matching in ocr_validation.py) works on the merged
    result exactly as it would on a single photo.

    Falls back to the whole original image if no screen is detected (or the
    detector itself fails), so a photo that doesn't match the trained screen
    shape still gets read.

    Returns list of {text, confidence, bbox} dicts, sorted into reading order
    (see _sort_reading_order).
    """
    import numpy as np
    from PIL import Image

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    img_array = np.array(img)

    if skip_screen_detection:
        boxes = []
        logger.info("[OCR] Screen detection disabled for this step — using full image")
    else:
        try:
            boxes = _detect_screens(img_array)
        except Exception as e:
            logger.warning(f"[OCR] Screen detection failed, falling back to full image: {e}")
            boxes = []

    if not boxes:
        if skip_screen_detection:
            # User explicitly disabled screen detection (sticker/nameplate step) —
            # send the full image as-is, no tilt correction needed.
            final = _sort_reading_order(_lines_from_analyze_result(_analyze_document(image_bytes)))
            for line in final:
                line["screen_index"] = 0
            _save_debug_artifacts(img, [], [], [], None, final, note="screen detection disabled — used full image")
            return final, None  # None = detection was not run

        # YOLO ran but found no screen — fall back to full image with tilt correction.
        straight_img, tilt_angle, orig_w, orig_h = _straighten_crop(img)
        if tilt_angle != 0:
            buf = BytesIO()
            straight_img.save(buf, format="JPEG", quality=92)
            send_bytes = buf.getvalue()
        else:
            send_bytes = image_bytes
        rot_w, rot_h = straight_img.size
        lines = _lines_from_analyze_result(_analyze_document(send_bytes))
        for line in lines:
            if tilt_angle != 0:
                line["bbox"] = [list(_unrotate_point(p[0], p[1], tilt_angle, orig_w, orig_h, rot_w, rot_h))
                                for p in line["bbox"]]
            line["screen_index"] = 0
        final = _sort_reading_order(lines)
        crop_meta = [{"tilt_corrected_deg": tilt_angle, "enhanced": False}] if tilt_angle != 0 else []
        _save_debug_artifacts(img, [], [straight_img] if tilt_angle != 0 else [], crop_meta, None, final,
                              note="no screen detected — used full original image")
        return final, 0  # 0 = YOLO ran but found nothing

    if len(boxes) == 1:
        x0, y0, x1, y1 = boxes[0]
        raw_crop = img.crop((x0, y0, x1, y1))
        straightened, tilt_angle, crop_orig_w, crop_orig_h = _straighten_crop(raw_crop)
        crop_img, scale, meta = _prepare_crop_for_ocr(straightened)
        if tilt_angle != 0:
            meta["tilt_corrected_deg"] = tilt_angle
        rot_w, rot_h = straightened.size
        import numpy as _np
        _crop_brightness = float(_np.array(crop_img.convert("L")).mean())
        _is_dark = _crop_brightness < 80
        if _is_dark:
            logger.info(f"[OCR] Dark crop detected (brightness={_crop_brightness:.1f}) — applying CLAHE before first read")
            send_img = _clahe_enhance(crop_img)
            meta["enhanced"] = "clahe"
        else:
            send_img = crop_img
        crop_buf = BytesIO()
        send_img.save(crop_buf, format="JPEG", quality=92)
        crop_lines = _lines_from_analyze_result(_analyze_document(crop_buf.getvalue()))
        has_digits = any(any(c.isdigit() for c in l["text"]) for l in crop_lines)
        if not crop_lines or not has_digits:
            logger.info("[OCR] %s — retrying with adaptive threshold",
                        "No text from upscaled crop" if not crop_lines else "Text found but no digits")
            thresh_img = _threshold_enhance(crop_img)
            thresh_buf = BytesIO()
            thresh_img.save(thresh_buf, format="JPEG", quality=92)
            thresh_lines = _lines_from_analyze_result(_analyze_document(thresh_buf.getvalue()))
            # Only accept the threshold result if at least one line contains a digit
            if any(any(c.isdigit() for c in l["text"]) for l in thresh_lines):
                crop_lines = thresh_lines
                meta["enhanced"] = "threshold"
            else:
                if thresh_lines:
                    logger.info("[OCR] Threshold retry returned no digits — trying CLAHE")
                clahe_img = _clahe_enhance(crop_img)
                clahe_buf = BytesIO()
                clahe_img.save(clahe_buf, format="JPEG", quality=92)
                clahe_lines = _lines_from_analyze_result(_analyze_document(clahe_buf.getvalue()))
                if any(any(c.isdigit() for c in l["text"]) for l in clahe_lines):
                    crop_lines = clahe_lines
                    meta["enhanced"] = "clahe"
                else:
                    logger.info("[OCR] CLAHE retry also returned no digits — keeping original result")
        for line in crop_lines:
            pts = [[p[0] / scale, p[1] / scale] for p in line["bbox"]]
            if tilt_angle != 0:
                pts = [list(_unrotate_point(p[0], p[1], tilt_angle, crop_orig_w, crop_orig_h, rot_w, rot_h)) for p in pts]
            line["bbox"] = [[p[0] + x0, p[1] + y0] for p in pts]
        final = _sort_reading_order(crop_lines)
        for line in final:
            line["screen_index"] = 0
        _save_debug_artifacts(img, boxes, [crop_img], [meta], None, final, note="single screen detected")
        return final, 1

    # Stack every (individually upscaled/enhanced) crop into one composite image
    # so a single Azure call covers all of them.
    # Tilt correction is applied per crop before prepare (local, no API cost).
    straightened_crops = [_straighten_crop(img.crop(b)) for b in boxes]
    prepared = [_prepare_crop_for_ocr(s) for s, _a, _ow, _oh in straightened_crops]
    composite = Image.new("RGB", (max(c.width for c, _, _ in prepared),
                                   sum(c.height for c, _, _ in prepared) + _CROP_STACK_GAP_PX * (len(prepared) - 1)),
                           "white")

    placements = []  # (comp_y0, comp_y1, orig_x0, orig_y0, scale, tilt_angle, crop_orig_w, crop_orig_h, rot_w, rot_h)
    y_cursor = 0
    for (crop, scale, _meta), (x0, y0, x1, y1), (straightened, tilt_angle, crop_orig_w, crop_orig_h) in zip(prepared, boxes, straightened_crops):
        composite.paste(crop, (0, y_cursor))
        rot_w, rot_h = straightened.size  # straightened dims (pre-upscale) needed for inverse rotation
        placements.append((y_cursor, y_cursor + crop.height, x0, y0, scale, tilt_angle, crop_orig_w, crop_orig_h, rot_w, rot_h))
        y_cursor += crop.height + _CROP_STACK_GAP_PX

    composite_buf = BytesIO()
    composite.save(composite_buf, format="JPEG", quality=92)
    lines = _lines_from_analyze_result(_analyze_document(composite_buf.getvalue()))

    # Group lines by which screen they belong to, rather than merging
    # everything into one list and sorting by absolute position — two
    # unrelated screens (e.g. a laptop's software UI and a small instrument
    # panel) can easily land at overlapping heights in the original photo,
    # and a single global sort would interleave their content line-by-line.
    # Each screen's own reading order is still resolved independently below;
    # this only stops DIFFERENT screens' content from mixing together.
    screen_groups = [[] for _ in placements]
    for line in lines:
        ys = [p[1] for p in line["bbox"]]
        line_y = sum(ys) / len(ys)
        for i, (comp_y0, comp_y1, orig_x0, orig_y0, scale, tilt_angle, crop_orig_w, crop_orig_h, rot_w, rot_h) in enumerate(placements):
            if comp_y0 <= line_y < comp_y1:
                pts = [[p[0] / scale, (p[1] - comp_y0) / scale] for p in line["bbox"]]
                if tilt_angle != 0:
                    pts = [list(_unrotate_point(p[0], p[1], tilt_angle, crop_orig_w, crop_orig_h, rot_w, rot_h)) for p in pts]
                line["bbox"] = [[p[0] + orig_x0, p[1] + orig_y0] for p in pts]
                screen_groups[i].append(line)
                break
            # A line landing inside the blank gap between crops shouldn't
            # normally happen — dropped rather than mis-assigned to a crop.

    # Concatenate screens top-to-bottom by their own original position, each
    # screen's lines already in internal reading order.
    screen_order = sorted(range(len(placements)), key=lambda i: placements[i][3])  # by orig_y0
    final = []
    for screen_index, i in enumerate(screen_order):
        for line in _sort_reading_order(screen_groups[i]):
            line["screen_index"] = screen_index
            final.append(line)

    _save_debug_artifacts(img, boxes, [c for c, _, _ in prepared], [m for _, _, m in prepared], composite, final,
                           note=f"{len(boxes)} screens detected, composited")
    return final, len(boxes)


def _extract_plain_text(ocr_results: list[dict]) -> str:
    """Join all detected text lines into a single string."""
    return " ".join(r["text"] for r in ocr_results if r["text"])


async def extract_text_from_base64(image_base64: str, skip_screen_detection: bool = False) -> dict:
    """
    Run OCR (Azure AI Document Intelligence) on a base64-encoded image.

    Returns:
        {
            "lines": [{"text": ..., "confidence": ..., "bbox": ...}, ...],
            "full_text": "all text joined",
            "screens_found": int | None,  # None=detection skipped, 0=none found, N=count
        }
    """
    try:
        image_bytes = base64.b64decode(image_base64)
        results, screens_found = await asyncio.to_thread(_run_ocr, image_bytes, skip_screen_detection)
        return {
            "lines": results,
            "full_text": _extract_plain_text(results),
            "screens_found": screens_found,
        }
    except Exception as e:
        logger.error(f"[OCR] Extraction failed: {e}")
        return {"lines": [], "full_text": "", "screens_found": None, "error": str(e)}


async def extract_text_from_bytes(image_bytes: bytes) -> dict:
    """Same as extract_text_from_base64 but accepts raw bytes."""
    try:
        results, screens_found = await asyncio.to_thread(_run_ocr, image_bytes)
        return {
            "lines": results,
            "full_text": _extract_plain_text(results),
            "screens_found": screens_found,
        }
    except Exception as e:
        logger.error(f"[OCR] Extraction failed: {e}")
        return {"lines": [], "full_text": "", "screens_found": None, "error": str(e)}
