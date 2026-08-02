import asyncio
import base64
import logging
from io import BytesIO

logger = logging.getLogger(__name__)

_ocr_engine = None


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is not None:
        return _ocr_engine
    from paddleocr import PaddleOCR
    _ocr_engine = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
    logger.info("[OCR] PaddleOCR engine initialised")
    return _ocr_engine


def _sort_reading_order(results: list[dict]) -> list[dict]:
    """
    Sort detected lines into genuine reading order — top-to-bottom, then
    left-to-right within a row — instead of trusting PaddleOCR's own internal
    order. For multi-column layouts (e.g. a label | value tag plate),
    PaddleOCR can return values and labels interleaved out of row order,
    which breaks the "value immediately follows its label" assumption the
    OCR validation anchor matching relies on.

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


def _enhance_for_ocr(img_array):
    """
    Boost local contrast and sharpen before OCR. Helps PaddleOCR read
    low-contrast displays — LCD/7-segment multimeter screens, dim panel
    meters — where digits, decimal points, and small mode indicators
    ("DC"/"AC") often come out garbled or missed entirely at native contrast.

    Uses CLAHE (adaptive, LOCAL contrast) rather than a flat brightness/
    contrast boost or hard black/white threshold: it corrects uneven
    lighting/glare on a glossy LCD without blowing out or distorting
    already-well-lit parts of the same photo (e.g. a printed label sitting
    next to the display), which a global adjustment or binarization risks
    doing.
    """
    import cv2

    gray = cv2.cvtColor(img_array, cv2.COLOR_RGB2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)

    # Mild unsharp-mask sharpening to crisp up digit/segment edges
    blurred = cv2.GaussianBlur(enhanced, (0, 0), sigmaX=3)
    sharpened = cv2.addWeighted(enhanced, 1.5, blurred, -0.5, 0)

    return cv2.cvtColor(sharpened, cv2.COLOR_GRAY2RGB)


def _run_ocr(image_bytes: bytes) -> list[dict]:
    """Run PaddleOCR on raw image bytes. Returns list of {text, confidence, bbox} dicts,
    sorted into reading order (see _sort_reading_order)."""
    import numpy as np
    from PIL import Image

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    img_array = np.array(img)
    img_array = _enhance_for_ocr(img_array)

    ocr = _get_ocr()
    raw = ocr.ocr(img_array, cls=True)

    results = []
    if not raw:
        return results

    for page in raw:
        if not page:
            continue
        for line in page:
            bbox, (text, confidence) = line
            results.append({
                "text": text.strip(),
                "confidence": round(float(confidence), 4),
                "bbox": bbox,
            })

    return _sort_reading_order(results)


def _extract_plain_text(ocr_results: list[dict]) -> str:
    """Join all detected text lines into a single string."""
    return " ".join(r["text"] for r in ocr_results if r["text"])


async def extract_text_from_base64(image_base64: str) -> dict:
    """
    Run PaddleOCR on a base64-encoded image.

    Returns:
        {
            "lines": [{"text": ..., "confidence": ..., "bbox": ...}, ...],
            "full_text": "all text joined",
        }
    """
    try:
        image_bytes = base64.b64decode(image_base64)
        results = await asyncio.to_thread(_run_ocr, image_bytes)
        return {
            "lines": results,
            "full_text": _extract_plain_text(results),
        }
    except Exception as e:
        logger.error(f"[OCR] Extraction failed: {e}")
        return {"lines": [], "full_text": "", "error": str(e)}


async def extract_text_from_bytes(image_bytes: bytes) -> dict:
    """Same as extract_text_from_base64 but accepts raw bytes."""
    try:
        results = await asyncio.to_thread(_run_ocr, image_bytes)
        return {
            "lines": results,
            "full_text": _extract_plain_text(results),
        }
    except Exception as e:
        logger.error(f"[OCR] Extraction failed: {e}")
        return {"lines": [], "full_text": "", "error": str(e)}
