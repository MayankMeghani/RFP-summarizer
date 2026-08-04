import asyncio
import base64
import logging
import time
from io import BytesIO

import httpx

from config import AZURE_DOCUMENT_AI_ENDPOINT, AZURE_DOCUMENT_AI_KEY

logger = logging.getLogger(__name__)

_API_VERSION = "2024-11-30"
_MODEL_ID = "prebuilt-read"
_POLL_INTERVAL_SECONDS = 1.0
_POLL_TIMEOUT_SECONDS = 60.0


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
                return body.get("analyzeResult") or {}
            if status == "failed":
                raise RuntimeError(f"Azure Document Intelligence analysis failed: {body.get('error')}")
            if time.monotonic() > deadline:
                raise TimeoutError("Azure Document Intelligence analysis timed out")
            time.sleep(_POLL_INTERVAL_SECONDS)


def _run_ocr(image_bytes: bytes) -> list[dict]:
    """Run Azure AI Document Intelligence (prebuilt-read) on raw image bytes.
    Returns list of {text, confidence, bbox} dicts, sorted into reading order
    (see _sort_reading_order)."""
    analyze_result = _analyze_document(image_bytes)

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

    return _sort_reading_order(results)


def _extract_plain_text(ocr_results: list[dict]) -> str:
    """Join all detected text lines into a single string."""
    return " ".join(r["text"] for r in ocr_results if r["text"])


async def extract_text_from_base64(image_base64: str) -> dict:
    """
    Run OCR (Azure AI Document Intelligence) on a base64-encoded image.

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
