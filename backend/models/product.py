from pydantic import BaseModel
from typing import List, Optional, Dict, Any

CV_TASK_TEMPLATES = {
    "classification": {
        "name": "Classification",
        "description": "Categorizes the image into predefined classes (e.g., sensor count: 1, 2, or 3)",
        "use_case": "Verify product configuration matches selection",
        "ai_prompt_template": "Analyze this image and classify the {target}. Expected classes: {classes}. Return the detected class and confidence score.",
        "example": "Classify sensor count in the image. Expected: 1-sensor, 2-sensor, 3-sensor"
    },
    "object_detection": {
        "name": "Object Detection",
        "description": "Locates and identifies specific objects within the image",
        "use_case": "Find and verify presence of components like power modules, grounding wires",
        "ai_prompt_template": "Detect and locate {target} in this image. Return bounding box coordinates and confidence for each detection.",
        "example": "Detect power module type (24W DC or 230W AC) in the image"
    },
    "anomaly_detection": {
        "name": "Anomaly Detection",
        "description": "Identifies defects, scratches, dents, or irregularities",
        "use_case": "Quality inspection for physical damage on chassis or components",
        "ai_prompt_template": "Inspect this image for anomalies: {anomaly_types}. Return locations and severity of any defects found.",
        "example": "Detect scratches, dents, or casting defects on the analyzer body"
    },
    "pattern_matching": {
        "name": "Pattern Matching",
        "description": "Compares image against reference pattern for correct orientation/alignment",
        "use_case": "Verify flow direction arrows, label orientations",
        "ai_prompt_template": "Match the pattern in this image against the reference. Verify {pattern_element} is correctly oriented.",
        "example": "Verify flow meter arrow points in correct direction"
    },
    "instance_counting": {
        "name": "Instance Counting",
        "description": "Counts the number of specific objects in the image",
        "use_case": "Count cables, sensors, connectors",
        "ai_prompt_template": "Count the number of {target} visible in this image. Return the count and locations.",
        "example": "Count the number of cables entering the glands"
    },
    "color_segmentation": {
        "name": "Color Segmentation",
        "description": "Identifies and segments regions by color",
        "use_case": "Verify wire colors are in correct terminal positions",
        "ai_prompt_template": "Segment this image by color and identify {color_targets}. Verify each is in the correct position.",
        "example": "Identify Red (VCC), Black (GND), Green (Signal) wires and verify positions"
    },
    "keypoint_detection": {
        "name": "Keypoint Detection",
        "description": "Detects specific points of interest (terminals, connections)",
        "use_case": "Verify wire seating, terminal connections",
        "ai_prompt_template": "Detect keypoints for {target} in this image. Check {criteria} at each keypoint.",
        "example": "Detect terminal insertion points, verify no exposed copper"
    },
    "geometric_analysis": {
        "name": "Geometric Analysis",
        "description": "Measures angles, distances, compressions",
        "use_case": "Verify gland tightness, seal compression",
        "ai_prompt_template": "Analyze geometric properties: {measurements}. Compare against specification: {specs}.",
        "example": "Measure gland compression for IP65/67 waterproof rating"
    },
    "luminance_analysis": {
        "name": "Luminance Analysis",
        "description": "Detects light emission, backlight status",
        "use_case": "Verify LCD power-on, LED indicators",
        "ai_prompt_template": "Analyze luminance in this image. Detect if {light_source} is ON/OFF. Return brightness level.",
        "example": "Verify LCD backlight is illuminated"
    },
    "ocr": {
        "name": "OCR (Optical Character Recognition)",
        "description": "Reads text, numbers, and alphanumeric values from displays/labels",
        "use_case": "Read sensor values, firmware versions, QC labels",
        "ai_prompt_template": "Read the text/numbers displayed on {target}. Extract: {fields}. Verify against expected range: {range}.",
        "example": "Read chlorine value from LCD (expected: 0-5 ppm)"
    },
    "temporal_analysis": {
        "name": "Temporal Analysis",
        "description": "Detects motion, blinking, or state changes over time",
        "use_case": "Verify flow meter LED blinking, moving indicators",
        "ai_prompt_template": "Analyze temporal changes in {target}. Detect {motion_type}. Report frequency/status.",
        "example": "Detect if flow meter LED is blinking to confirm mechanical activity"
    },
    "api_call": {
        "name": "API Call / Data Verification",
        "description": "Verifies data sync between device and server",
        "use_case": "Confirm device is transmitting data correctly",
        "ai_prompt_template": "This step requires API verification. Check if device {device_id} is sending data to server.",
        "example": "Ping server to verify device data synchronization"
    },
    "analog_gauge_reading": {
        "name": "Analog Gauge Reading",
        "description": "Uses computer vision (OpenCV) to read the needle position on an analog pressure gauge",
        "use_case": "Accurately read 0–7 bar AXIS pressure gauges — more reliable than AI for analog dials",
        "ai_prompt_template": "",
        "example": "Read pressure gauge — must read between 6.5 and 7.5 bar"
    }
}


class TestInputField(BaseModel):
    key: str            # machine key used in custom_values dict
    label: str          # display label shown to QC engineer
    type: str = "text"  # "text", "number", "select"
    required: bool = True
    placeholder: Optional[str] = None
    options: Optional[List[str]] = None  # predefined choices for "select" type


class QCReportRow(BaseModel):
    id: str
    label: str
    observationType: str                     # "symbol" | "text"
    required: bool = False
    source: str                              # "step_result" | "session_field" | "static" | "manual"
    # source == "step_result"
    separator: str = ", "                    # joins multiple step values when multiple steps map here
    # source == "session_field"
    session_field: Optional[str] = None     # key in session.custom_values (or top-level session field)
    value_map: Optional[Dict[str, str]] = None  # e.g. {"1": "Single", "2": "Dual"}
    # source == "static"
    static_value: Optional[str] = None
    # source == "manual" with predefined choices
    options: Optional[List[str]] = None     # if set, tester selects from these at report time


class QCReportSection(BaseModel):
    key: str
    title: str
    rows: List[QCReportRow]


class QCReportTemplate(BaseModel):
    title: str
    sections: List[QCReportSection]


class StepQCMapping(BaseModel):
    section_key: str                       # matches QCReportSection.key
    row_id: str                            # matches QCReportRow.id
    extraction_key: Optional[str] = None  # for text rows: key to read from ai_analysis.detected_values
    # Set when row_id refers to a "grid" row with grid_config.configure_columns enabled —
    # targets one specific cell instead of the whole row (one step per grid row).
    col_index: Optional[int] = None
    grid_row_index: Optional[int] = None


class ProductTypeCreate(BaseModel):
    name: str
    description: str
    icon: str = "droplets"
    status: str = "draft"
    require_serial_number: bool = True
    default_power_options: Optional[List[str]] = None
    default_test_input_fields: Optional[List[TestInputField]] = None
    default_phases: List[str] = ["phase_1", "phase_2", "phase_3"]
    report_template: Optional[Dict[str, Any]] = None
    report_header_config: Optional[Dict[str, Any]] = None


class ProductTypeResponse(BaseModel):
    id: str
    name: str
    description: str
    icon: str
    status: str = "draft"
    require_serial_number: bool = True
    default_power_options: Optional[List[str]] = None
    default_test_input_fields: Optional[List[Dict[str, Any]]] = None
    default_phases: List[str]
    report_template: Optional[Dict[str, Any]] = None
    report_header_config: Optional[Dict[str, Any]] = None
    created_at: str
    created_by: str


class ProductCreate(BaseModel):
    name: str
    description: str
    model_name: Optional[str] = None  # short product identifier used in QC report footer
    report_name: Optional[str] = None  # overrides auto-generated report title; falls back to "{model_name} {name} - {template_title}"
    product_type_id: str  # Reference to ProductType
    product_type: str = ""  # Will be populated from ProductType
    power_options: Optional[List[str]] = None
    test_input_fields: Optional[List[Dict[str, Any]]] = None
    field_option_config: Optional[Dict[str, List[str]]] = None  # field_key → allowed options for this product
    disabled_fields: Optional[List[str]] = None  # field keys hidden for this product (non-required fields only)
    tolerance_config: Optional[Dict[str, Any]] = None
    qc_session_mappings: Optional[Dict[str, str]] = None  # row_id → session field key


class ProductResponse(BaseModel):
    id: str
    name: str
    description: str
    model_name: Optional[str] = None
    report_name: Optional[str] = None
    product_type_id: str
    product_type: str
    product_type_name: Optional[str] = None
    product_type_icon: Optional[str] = "droplets"
    power_options: Optional[List[str]] = None
    test_input_fields: Optional[List[Dict[str, Any]]] = None
    field_option_config: Optional[Dict[str, List[str]]] = None
    disabled_fields: Optional[List[str]] = None
    tolerance_config: Optional[Dict[str, Any]] = None
    qc_session_mappings: Optional[Dict[str, str]] = None
    created_at: Optional[str] = None
    created_by: Optional[str] = None
