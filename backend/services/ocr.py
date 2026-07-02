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


def _run_ocr(image_bytes: bytes) -> list[dict]:
    """Run PaddleOCR on raw image bytes. Returns list of {text, confidence, bbox} dicts."""
    import numpy as np
    from PIL import Image

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    img_array = np.array(img)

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

    return results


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
