from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from services.auth import get_current_user
from services.ocr import extract_text_from_base64

router = APIRouter()


class OcrExtractRequest(BaseModel):
    image_base64: str
    screen_detection: bool = True


@router.post("/ocr/extract")
async def ocr_extract(req: OcrExtractRequest, user: dict = Depends(get_current_user)):
    if not req.image_base64:
        raise HTTPException(status_code=400, detail="image_base64 is required")
    result = await extract_text_from_base64(req.image_base64, skip_screen_detection=not req.screen_detection)
    if result.get("error"):
        raise HTTPException(status_code=500, detail=result["error"])
    return result
