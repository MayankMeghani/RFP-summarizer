from pydantic import BaseModel
from typing import List, Optional, Dict, Any


class ParameterCreate(BaseModel):
    name: str
    unit: str
    min_value: float
    max_value: float
    description: Optional[str] = None


class ParameterResponse(BaseModel):
    id: str
    name: str
    unit: str
    min_value: float
    max_value: float
    description: Optional[str] = None
    created_at: str


class AnalyticsResponse(BaseModel):
    total_tests: int
    passed_tests: int
    failed_tests: int
    pass_rate: float
    tests_by_date: List[Dict[str, Any]]
    tests_by_product: List[Dict[str, Any]]
    failure_by_step: List[Dict[str, Any]]


class PhaseCreate(BaseModel):
    name: str
    code: str  # e.g., configuration, wiring, functional
    description: str
    color: str = "#3b82f6"  # Hex color for UI
    icon: str = "settings"  # Icon name
    order: int = 1  # Display order


class PhaseResponse(BaseModel):
    id: str
    name: str
    code: str
    description: str
    color: str
    icon: str
    order: int
    created_at: str
    created_by: str


class CompressionSettings(BaseModel):
    max_width: int = 1920
    max_height: int = 1080
    quality: float = 0.85
    max_size_kb: int = 500


class DigitalSignature(BaseModel):
    signer_name: str
    signer_role: str
    signature_data: Optional[str] = None  # Base64 signature image
    timestamp: str
    certificate_id: str


class ComparisonReportRequest(BaseModel):
    test_ids: List[str]


class CustomQCReportData(BaseModel):
    general_details: Dict[str, Any] = {}
    mechanical: List[Dict[str, Any]] = []
    electrical: List[Dict[str, Any]] = []
    technical: List[Dict[str, Any]] = []
    packing: List[Dict[str, Any]] = []


class CustomQCReportSave(BaseModel):
    general_details: Dict[str, Any] = {}
    mechanical: List[Dict[str, Any]] = []
    electrical: List[Dict[str, Any]] = []
    technical: List[Dict[str, Any]] = []
    packing: List[Dict[str, Any]] = []
    # Template-driven format: unified sections dict + metadata
    sections: Optional[Dict[str, List[Dict[str, Any]]]] = None
    report_title: Optional[str] = None
    report_template: Optional[Dict[str, Any]] = None


class HelpChatMessage(BaseModel):
    role: str
    content: str


class HelpChatRequest(BaseModel):
    message: str
    history: Optional[List[HelpChatMessage]] = None
