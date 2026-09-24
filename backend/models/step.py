from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from models.product import StepQCMapping


class StepReferenceImage(BaseModel):
    id: str
    step_id: str
    image_base64: str
    label: str  # e.g., "correct_1", "correct_2", "incorrect_example"
    description: str
    is_positive_example: bool = True  # True for correct examples, False for incorrect
    created_at: str
    created_by: str


class ReferenceImageUpdate(BaseModel):
    reference_image_base64: str


class VerificationStepCreate(BaseModel):
    product_id: str
    step_number: int
    name: str
    description: str
    phase: str  # phase_1, phase_2, phase_3 (legacy support)
    phase_id: Optional[str] = None  # Reference to Phase collection
    cv_task: str
    reference_image_base64: Optional[str] = None
    expected_values: Optional[Dict[str, Any]] = None
    pass_criteria: Optional[str] = None
    mandatory: bool = False  # If True, this step MUST pass for the test to complete
    is_optional: bool = False  # If True, a failure on this step does not fail the overall test
    report_mapping: Optional[Dict[str, Any]] = None  # legacy — use qc_mappings for new products
    qc_mapping: Optional[StepQCMapping] = None       # legacy single mapping — use qc_mappings
    qc_mappings: Optional[List[StepQCMapping]] = None  # maps this step to multiple QC report rows
    conditional_expected_values: Optional[List[Dict[str, Any]]] = None
    ocr_validation: Optional[Dict[str, Any]] = None
    step_condition: Optional[Dict[str, Any]] = None  # {"conditions": [{"when_field": "key", "when_values": ["val", ...]}, ...]} — step only included when every condition's field matches one of its values (AND across conditions, OR within values)
    gauge_config: Optional[Dict[str, Any]] = None  # Only for cv_task == "Analog Gauge Reading"; see gauge_reader.py


class VerificationStepResponse(BaseModel):
    id: str
    product_id: str
    step_number: int
    name: str
    description: str
    phase: str
    phase_id: Optional[str] = None
    phase_name: Optional[str] = None
    phase_color: Optional[str] = None
    cv_task: str
    reference_image_base64: Optional[str] = None
    reference_image_url: Optional[str] = None
    expected_values: Optional[Dict[str, Any]] = None
    pass_criteria: Optional[str] = None
    mandatory: bool = False
    is_optional: bool = False
    report_mapping: Optional[Dict[str, Any]] = None  # legacy
    qc_mapping: Optional[Dict[str, Any]] = None       # legacy single mapping
    qc_mappings: Optional[List[Dict[str, Any]]] = None  # maps to multiple QC report rows
    conditional_expected_values: Optional[List[Dict[str, Any]]] = None
    ocr_validation: Optional[Dict[str, Any]] = None
    step_condition: Optional[Dict[str, Any]] = None
    gauge_config: Optional[Dict[str, Any]] = None
    created_at: str
