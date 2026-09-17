from pydantic import BaseModel
from typing import List, Optional, Dict, Any

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5MB


class TestSessionCreate(BaseModel):
    product_id: str
    power_supply: Optional[str] = None
    serial_number: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None
    step_variables: Optional[Dict[str, str]] = None


class StepResultCreate(BaseModel):
    step_id: str
    captured_image_base64: str
    notes: Optional[str] = None


class ManualOverride(BaseModel):
    step_id: str
    action: str  # "accept" or "reject"
    comments: str


class StepSkip(BaseModel):
    step_id: str
    reason: str


class OCRCorrection(BaseModel):
    step_id: str
    corrected_text: str
    notes: Optional[str] = None


class StepResultResponse(BaseModel):
    step_id: str
    step_number: int
    step_name: str
    status: str  # pending, pass, fail, warning
    captured_image_base64: Optional[str] = None
    ai_analysis: Optional[Dict[str, Any]] = None
    ocr_text: Optional[str] = None  # Text read from the label for OCR steps
    ocr_corrected: Optional[bool] = None  # True if a human corrected the OCR reading
    notes: Optional[str] = None
    verified_at: Optional[str] = None


class TestSessionResponse(BaseModel):
    id: str
    product_id: str
    product_name: str
    model_name: Optional[str] = None
    power_supply: Optional[str] = None
    serial_number: Optional[str] = None
    custom_values: Optional[Dict[str, Any]] = None
    status: str  # in_progress, passed, failed
    current_step: int
    total_steps: int
    step_results: List[StepResultResponse]
    started_at: str
    completed_at: Optional[str] = None
    tester_id: str
    tester_name: str


class ReAnalyzeRequest(BaseModel):
    step_id: str
    force_gemini: bool = False  # bypass OCR-config routing and use Gemini instead — a manual
                                 # escape hatch for when the OCR engine genuinely can't read a step
