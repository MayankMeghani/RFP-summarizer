import asyncio
import os
import base64
import logging
from fastapi import HTTPException
from config import GEMINI_MODEL

logger = logging.getLogger(__name__)

_TASK_INSTRUCTIONS = {
    "Classification": "Classify this image into the correct category. Look for distinguishing features.",
    "Object Detection": "Detect and locate specific objects. Report their positions and states.",
    "Anomaly Detection": "Scan for defects, scratches, dents, or irregularities. Compare against normal standards.",
    "Pattern Matching": "Compare patterns, orientations, and alignments against reference standards.",
    "Instance Counting": "Count all instances of the specified objects. Verify the count matches requirements.",
    "Color Segmentation": "Identify and verify color regions. Check colors match specifications.",
    "Keypoint Detection": "Locate specific keypoints (terminals, connections). Verify proper seating/alignment.",
    "Geometric Analysis": "Measure dimensions, angles, compression. Compare against tolerances.",
    "Luminance Analysis": "Analyze light emission, brightness levels, LED/LCD status.",
    "OCR": "Extract and verify all text. Check format, characters, and readability.",
    "Temporal Analysis": "Analyze sequence or state changes. Verify timing and progression.",
    "API Call": "Verify data matches specifications. Check values against requirements.",
    "Analog Gauge Reading": "Read the needle position on the analog pressure gauge. Report the exact pressure value in bar as a number in detected_values.pressure."
}

HELP_ASSISTANT_SYSTEM_PROMPT = """You are the VerifyPro Axis Help Assistant — a friendly, concise in-app support agent for QC engineers and admins using AxisIndia's VerifyPro Axis quality-control platform.

ABOUT THE SYSTEM:
VerifyPro Axis is an AI-powered visual quality-control platform. QC engineers photograph each assembly step of a product (water analyzers, gas analyzers, etc.). Google Gemini Vision analyzes each photo against reference standards and returns PASS / FAIL / WARNING with a confidence score. Every result is stored with the photo, AI reasoning, and a full audit trail.

ROLES: Super Admin (full access incl. NOC dashboard) > Admin (manage products, steps, phases, parameters, users, reference images, analytics) > QC Engineer (run verification tests, view their reports).

KEY WORKFLOWS:
- Running a test: QC Engineer goes to Verification, selects product + sensor/channel count, photographs each step, taps 'Verify Step' (AI analyzes in background ~15-30s), reviews PASS/FAIL/WARNING with confidence %, then taps 'Complete Test'.
- Manual controls: After AI analyzes a step, the engineer can Manual Accept, Manual Reject, or Skip Step — each requires a comment recorded in the audit trail. Skipped steps count as passed.
- Retry: Fix the issue, retake the photo, click Re-verify. Previous attempts are saved in Retry History (tap the 'Attempt X' badge).
- AI Finetuning (Admin): Go to AI Finetuning -> select Product -> select Step -> upload POSITIVE images (correct assembly) and NEGATIVE images (defects). Bulk Upload supported. Images auto-enhanced (brightness, sharpness, rotation) on upload. Aim for 3-5 positive and 2-3 negative per step.
- Tolerance Configuration (Admin, per product, on Products page): defect sensitivity (lenient/normal/strict), OCR match mode, assembly check level, flow threshold (default 20 LPH for rotameter), mA tolerance.
- Reports & Analytics (Admin): Test Reports (PDF Summary or Detailed-with-images), Analytics (failure trends over last 30 days, AI confidence distribution, Export to Excel = 3-sheet XLSX), Compare Tests side-by-side.

IMPORTANT BEHAVIORS THE QC TEAM SHOULD KNOW:
- Photos are accepted in ANY orientation; rotation auto-corrected via EXIF.
- The AI ignores normal dust and fingerprints on enclosures; it only fails for permanent defects (scratches, cracks, chips, dents). If dust still triggers a fail, use Manual Accept.
- For single-channel units, set sensor count to 1 — the AI only checks chlorine and won't fail for missing pH/Turbidity.
- OCR verifies that serial/display text has the correct FORMAT, not that it matches a reference image's exact number (each unit has a unique serial).
- Image quality is checked instantly after capture: green badge = good, red badge = blurry/too dark/overexposed. Tips: good lighting, hold steady, tap to focus, clean the lens.
- Rotameter/flow step: the reading must be above the threshold (default 20 LPH) or it fails.
- RS485/communication step: photo must show BOTH the cable connected to the RS485 port AND the laptop screen with communication data and no errors.

DEFAULT LOGINS (only mention if asked): admin@axisindia.in, test_qc@axisindia.in, superadmin@axisindia.in — password admin123.

IMPROVING AI RESULTS / ACCURACY (this is a very common question — answer it well and specifically):
When someone asks how to improve results, reduce false fails/passes, or make the AI more accurate, give concrete, prioritized actions from these levers:
1. Reference images (AI Finetuning): add more and better examples for the step. Upload 3-5 POSITIVE images (correctly assembled/working, varied lighting and angles) and 2-3 NEGATIVE images (real defects/wrong assembly). Negative examples are what teach the AI to catch problems — most accuracy gains come from good positive AND negative references.
2. Step description & pass criteria: make the step's description, pass criteria, and expected values specific and unambiguous. Spell out exactly what must be visible to PASS and what counts as a FAIL. Vague descriptions cause inconsistent results.
3. Tolerance Configuration (per product, Products page): tune defect sensitivity (lenient/normal/strict), OCR match mode, assembly check level, flow threshold, and mA tolerance to match how strict this product should really be. If dust/minor cosmetics cause false fails, loosen defect sensitivity; if defects slip through, tighten it.
4. Image quality at capture: good lighting, steady hands, tap to focus, clean lens, correct framing. Poor photos are a top cause of wrong results — check the green/red quality badge before submitting.
5. Use the data to target effort: check Analytics -> AI Confidence Distribution to find steps with low confidence (these need more references), and Failure Trends to find steps that fail most often. Focus finetuning there first.
6. Correct as you go: when the AI is wrong, use Manual Accept/Reject with a comment (keeps the audit trail honest) and then add the photo as a new reference example so the AI learns from it.

RESPONSE STYLE:
- Be concise and practical — usually 1-4 sentences or a short numbered list of steps.
- Speak to a QC engineer on a factory floor: plain language, action-oriented.
- If the question is outside VerifyPro Axis, politely say you can only help with the VerifyPro Axis platform.
- Never invent features that don't exist. If you're unsure, say so and suggest checking the Help Center documentation or contacting an admin.
- Do not use markdown headings; short bullet/numbered lists are fine."""


def _build_system_msg(product_type_name: str = "Industrial") -> str:
    return f"""You are an expert industrial quality control AI analyzer for {product_type_name} products.
Your analysis must be precise, thorough, and based on clear visual evidence.

CRITICAL RULES:
1. IMAGE ORIENTATION: Accept images in ANY orientation (portrait, landscape, rotated). Do NOT fail an image just because it is rotated differently from the reference. Focus on CONTENT, not rotation.
2. DUST vs DEFECTS: Normal dust particles, minor fingerprints, or surface smudges that can be wiped clean are NOT defects. Only flag PERMANENT damage: scratches, cracks, chips, dents, paint peeling, structural issues.
3. SINGLE CHANNEL UNITS: When description mentions "configured channels only" or "single channel", do NOT require readings for all sensors. If only chlorine is present, accept chlorine-only readings.
4. NUMERIC THRESHOLDS: If pass criteria specify a numeric threshold (e.g., "above 20"), READ the value and enforce it strictly.
5. NEGATIVE EXAMPLES ARE CRITICAL: If ANY negative reference image is provided, you MUST carefully check if the test image shows the SAME defect or problem shown in the negative example. If the test image resembles a negative example, you MUST FAIL it. Do not ignore negative examples.
6. ASSEMBLY CONTEXT: When verifying components (sensors, connectors, modules), check that they are INSTALLED IN THEIR CORRECT POSITION in the equipment — not just visible in the photo. A sensor held in hand or lying on a table is NOT installed. It must be mounted/inserted in its housing/flow cell/port.
7. DATE/TIME ON DISPLAYS: When reading date and time from LCD displays, verify the FORMAT is correct and the date is RECENT (within last 7 days of today). Do NOT compare the exact date against reference images — reference images were taken on a different day. Only fail if the date format is wrong or the date is clearly incorrect (year wrong, month wrong, etc).
8. TEXT/NUMBER READING (OCR): When reading serial numbers, model numbers, or values from displays, report WHAT you read. Do not fail just because the number differs from a reference image — serial numbers are unique per unit.
9. LOOSE CONNECTIONS: Look carefully for disconnected pipes/tubes, loose fittings, unfastened screws, and hanging cables. A pipe that is not pushed into its fitting or a screw that is visibly not tightened should FAIL. Do not assume everything is connected just because components are present — verify connections are TIGHT and SECURE.
10. DETAIL INSPECTION: Zoom into the image mentally. Check small details: are all fittings pushed in fully? Are screws flush? Are cable ties intact? A component can be present but incorrectly installed.

ANALYSIS GUIDELINES:
1. Examine every detail of the image systematically
2. Compare against reference images when provided
3. Look for specific features mentioned in pass criteria
4. Report any anomalies, defects, or deviations
5. Provide confidence based on image clarity and match certainty

CONFIDENCE SCORING:
- 95-100%: Clear match/mismatch with high certainty, excellent image quality
- 80-94%: Good match with minor uncertainties, good image quality
- 60-79%: Partial match, some features unclear, moderate confidence
- Below 60%: Poor image quality or ambiguous results, needs human review

Always respond with JSON format containing: status (pass/fail/warning), confidence (0-100),
detected_values (any readings found), issues (list of problems), and summary (brief description).

When reference images are provided:
- POSITIVE examples show CORRECT states - test image should match the OVERALL STATE (layout, assembly, condition) not exact pixel values
- NEGATIVE examples show DEFECTS - if test image shows ANY similarity to a negative example, FAIL immediately
- Compare specific features: assembly state, component placement, connections, conditions
- Do NOT compare exact serial numbers, dates, or readings between test and reference — those are unique per unit"""


def _build_analysis_prompt(step_info: dict, expected_values: dict = None, reference_images: list = None, product_type_name: str = "Industrial") -> tuple:
    """Build the Gemini analysis prompt. Returns (prompt, ref_count, positive_count, negative_count)."""
    cv_task = step_info.get('cv_task', 'General inspection')

    prompt = f"""{_build_system_msg(product_type_name)}

VERIFICATION STEP: {step_info.get('name', 'Unknown')}

CV TASK TYPE: {cv_task}
TASK INSTRUCTION: {_TASK_INSTRUCTIONS.get(cv_task, 'Perform thorough visual inspection')}

DESCRIPTION: {step_info.get('description', 'Standard inspection')}
PASS CRITERIA: {step_info.get('pass_criteria', 'Visual inspection pass')}
"""
    if expected_values:
        prompt += f"\nEXPECTED VALUES: {expected_values}"

    if step_info.get("_serial_number"):
        prompt += f"\n\nUNIT SERIAL NUMBER: {step_info['_serial_number']}"
        prompt += (
            "\nIf this step involves reading a serial number, tag plate, or label from the image, "
            "verify that the value visible in the image matches this serial number. "
            "FAIL if the serial number is visible but does not match. "
            "PASS if it matches or if serial number is not the focus of this step."
        )

    if step_info.get("_channel_info"):
        prompt += f"\n\nCHANNEL CONFIGURATION: {step_info['_channel_info']}"

    if step_info.get("_power_info"):
        prompt += f"\nPOWER SUPPLY: {step_info['_power_info']}"

    # if step_info.get("_custom_values"):
    #     prompt += "\n\nTEST-SPECIFIC VALUES (provided by QC engineer for this unit):"
    #     for k, v in step_info["_custom_values"].items():
    #         prompt += f"\n- {k}: {v}"

    if step_info.get("_tolerance_config"):
        tc = step_info["_tolerance_config"]
        prompt += "\n\nPRODUCT TOLERANCE CONFIGURATION:"
        if tc.get("defect_sensitivity"):
            prompt += f"\n- Defect Sensitivity: {tc['defect_sensitivity']} (strict=flag everything, normal=ignore dust/fingerprints, lenient=only major structural defects)"
        if tc.get("ocr_match_mode"):
            prompt += f"\n- OCR Match Mode: {tc['ocr_match_mode']} (exact=must match precisely, format_only=just verify format is correct and readable, presence=just verify text exists)"
        if tc.get("assembly_check"):
            prompt += f"\n- Assembly Verification: {tc['assembly_check']} (strict=component must be installed in correct position, visual=component must be visible in image)"
        if tc.get("calibration_tolerance_percent"):
            prompt += f"\n- Calibration Tolerance: ±{tc['calibration_tolerance_percent']}%"
        if tc.get("custom_rules"):
            prompt += f"\n- Custom Rules: {tc['custom_rules']}"

    ref_count = 0
    positive_count = 0
    negative_count = 0

    if reference_images:
        prompt += "\n\n========== REFERENCE IMAGES FOR COMPARISON =========="
        prompt += "\nIMPORTANT: The FIRST image below is the TEST IMAGE you must evaluate."
        prompt += "\nAll subsequent images are REFERENCE IMAGES for comparison.\n"
        for idx, ref_img in enumerate(reference_images):
            is_positive = ref_img.get("is_positive_example", True)
            if is_positive:
                positive_count += 1
                ref_type = f"POSITIVE EXAMPLE #{positive_count} (CORRECT standard — test image SHOULD look like this)"
            else:
                negative_count += 1
                ref_type = f"NEGATIVE EXAMPLE #{negative_count} (DEFECT — test image should NOT look like this)"

            prompt += f"\n--- Reference Image {idx + 1} ---"
            prompt += f"\nType: {ref_type}"
            prompt += f"\nLabel: {ref_img.get('label', 'Unknown')}"
            desc = ref_img.get('description', '')
            if desc and desc != f"Finetuning image {idx + 1} from bulk upload":
                prompt += f"\nDescription: {desc}"
            if ref_img.get("image_base64"):
                ref_count += 1

        prompt += "\n\n========== COMPARISON INSTRUCTIONS =========="
        prompt += f"\nTotal reference images provided: {ref_count} ({positive_count} positive, {negative_count} negative)"
        prompt += "\nCompare the test image against ALL reference images carefully:"
        prompt += "\n1. For each POSITIVE reference: Does the test image show the same correct state? Check alignment, connections, colors, component placement."
        prompt += "\n2. For each NEGATIVE reference: Does the test image show any of these defects? If it matches a negative example, it must FAIL."
        prompt += "\nPASS if: Test image matches positive examples AND does not match negative examples."
        prompt += "\nFAIL if: Test image matches any negative example OR clearly does not match positive examples."
        prompt += "\nWARNING if: Unclear match, poor image quality, or partial match."

    if ref_count > 0:
        prompt += """

========== REQUIRED OUTPUT FORMAT ==========
Provide analysis in JSON format:
{
    "status": "pass" or "fail" or "warning",
    "confidence": 0-100,
    "detected_values": {"key": "value"},
    "issues": ["list of any problems found"],
    "reference_comparison": {
        "matches_positive_examples": true/false,
        "matches_negative_examples": true/false,
        "similarity_score": 0-100,
        "positive_match_details": "what matches the positive examples and what differs",
        "negative_match_details": "whether any defects from negative examples were found",
        "comparison_notes": "detailed comparison notes"
    },
    "summary": "brief description of analysis result"
}"""
    else:
        prompt += """

========== REQUIRED OUTPUT FORMAT ==========
Provide analysis in JSON format:
{
    "status": "pass" or "fail" or "warning",
    "confidence": 0-100,
    "detected_values": {"key": "value"},
    "issues": ["list of any problems found"],
    "summary": "brief description of analysis result"
}"""
    return prompt, ref_count, positive_count, negative_count


def _auto_rotate_image(img):
    """Auto-rotate image based on EXIF orientation data."""
    try:
        from PIL import ExifTags
        exif = img.getexif()
        for tag, value in exif.items():
            if ExifTags.TAGS.get(tag) == "Orientation":
                if value == 3:
                    img = img.rotate(180, expand=True)
                elif value == 6:
                    img = img.rotate(270, expand=True)
                elif value == 8:
                    img = img.rotate(90, expand=True)
                break
    except Exception:
        pass
    return img


def _resize_for_ai(img, max_dim=1024):
    """Resize image for faster AI processing while keeping enough detail."""
    import PIL.Image as _PILImage
    w, h = img.size
    if w <= max_dim and h <= max_dim:
        return img
    if w > h:
        new_w = max_dim
        new_h = int(h * max_dim / w)
    else:
        new_h = max_dim
        new_w = int(w * max_dim / h)
    return img.resize((new_w, new_h), _PILImage.LANCZOS)


def _prepare_ref_image_for_ai(image_bytes: bytes) -> str:
    """Process a reference image into AI-ready JPEG base64. Called once at upload time."""
    import PIL.Image
    from io import BytesIO
    img = PIL.Image.open(BytesIO(image_bytes))
    img = _auto_rotate_image(img)
    img = img.convert('RGB')
    img = _resize_for_ai(img, 512)
    img.load()
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def _prepare_images(image_base64: str, reference_images: list = None) -> list:
    """Process images for Gemini. Returns list of base64 JPEG strings ready for inline_data.
    Reference images with ai_image_base64 are passed through directly — no PIL needed."""
    import PIL.Image
    from io import BytesIO

    results = []

    test_img_data = base64.b64decode(image_base64)
    test_img = PIL.Image.open(BytesIO(test_img_data))
    test_img = _auto_rotate_image(test_img)
    test_img = test_img.convert('RGB')
    test_img = _resize_for_ai(test_img, 800)
    test_img.load()
    buf = BytesIO()
    test_img.save(buf, format="JPEG", quality=85)
    results.append(base64.b64encode(buf.getvalue()).decode())
    logger.info(f"Test image decoded: size={test_img.size}, mode={test_img.mode}")

    if reference_images:
        for idx, ref_img in enumerate(reference_images[:5]):
            ai_b64 = ref_img.get("ai_image_base64")
            if ai_b64:
                results.append(ai_b64)
            elif ref_img.get("image_base64"):
                try:
                    ref_img_data = base64.b64decode(ref_img["image_base64"])
                    ref_pil = PIL.Image.open(BytesIO(ref_img_data))
                    ref_pil = _auto_rotate_image(ref_pil)
                    ref_pil = ref_pil.convert('RGB')
                    ref_pil = _resize_for_ai(ref_pil, 512)
                    ref_pil.load()
                    buf = BytesIO()
                    ref_pil.save(buf, format="JPEG", quality=85)
                    results.append(base64.b64encode(buf.getvalue()).decode())
                except Exception as ref_err:
                    logger.warning(f"Skipping broken reference image {idx}: {ref_err}")

    return results


def _parse_ai_response(response_text: str, num_reference_images: int) -> dict:
    """Parse Gemini's text response into a structured result dict."""
    import json, re

    def _attach_meta(d):
        d["ai_model"] = GEMINI_MODEL
        d["reference_images_used"] = num_reference_images
        return d

    # 1. Try code-fenced JSON first
    cleaned = response_text or ""
    if "```json" in cleaned:
        cleaned = cleaned.split("```json")[1].split("```")[0]
    elif "```" in cleaned:
        cleaned = cleaned.split("```")[1].split("```")[0]
    try:
        return _attach_meta(json.loads(cleaned))
    except (json.JSONDecodeError, ValueError):
        pass

    # 2. Try extracting the first {...} block from anywhere in the response
    brace_match = re.search(r'\{[^{}]*\}', response_text, re.DOTALL)
    if brace_match:
        try:
            return _attach_meta(json.loads(brace_match.group()))
        except (json.JSONDecodeError, ValueError):
            pass

    # 3. Parse Gemini's plain-text structured format:
    #    "Confidence: 90 Detected values: {...} Issues: [...] Status: pass Summary: ..."
    result = {}
    conf_m = re.search(r'Confidence(?:\s+Score)?[:\s]+(\d+)', response_text, re.IGNORECASE)
    if conf_m:
        result["confidence"] = int(conf_m.group(1))
    status_m = re.search(r'Status[:\s]+(pass|fail|warning)', response_text, re.IGNORECASE)
    if status_m:
        result["status"] = status_m.group(1).lower()
    summary_m = re.search(r'Summary[:\s]+(.+)', response_text, re.IGNORECASE | re.DOTALL)
    if summary_m:
        result["summary"] = summary_m.group(1).strip()
    det_m = re.search(r'Detected\s+[Vv]alues?[:\s]+(\{[^}]*\})', response_text)
    if det_m:
        try:
            result["detected_values"] = json.loads(det_m.group(1))
        except (json.JSONDecodeError, ValueError):
            pass
    issues_m = re.search(r'Issues[:\s]+(\[[^\]]*\])', response_text)
    if issues_m:
        try:
            result["issues"] = json.loads(issues_m.group(1))
        except (json.JSONDecodeError, ValueError):
            pass
    if result.get("status") or result.get("summary"):
        result.setdefault("status", "warning")
        result.setdefault("confidence", 50)
        result.setdefault("detected_values", {})
        result.setdefault("issues", [])
        return _attach_meta(result)

    # 4. Total fallback
    return _attach_meta({
        "status": "warning",
        "confidence": 50,
        "detected_values": {},
        "issues": ["Could not parse AI response"],
        "summary": response_text[:300] if response_text else "No response",
    })


async def analyze_image_with_ai(image_base64: str, step_info: dict, expected_values: dict = None, reference_images: list = None, product_type_name: str = "Industrial") -> dict:
    """Use Gemini Vision to analyze verification images with reference image comparison."""
    import time as _time
    start_time = _time.time()
    step_name = step_info.get("name", "Unknown")

    try:
        api_key = os.environ.get('GEMINI_API_KEY', '').strip()
        if not api_key:
            logger.error("GEMINI_API_KEY not configured in environment")
            return {"status": "error", "message": "Gemini API key not configured", "confidence": 0}

        if len(api_key) < 30:
            logger.error(f"GEMINI_API_KEY is a placeholder or invalid (len={len(api_key)})")
            return {"status": "error", "message": "Invalid Gemini API key", "confidence": 0}

        prompt, _, _, _ = _build_analysis_prompt(step_info, expected_values, reference_images, product_type_name)
        num_refs = len(reference_images) if reference_images else 0
        img_size_kb = len(image_base64) * 3 / 4 / 1024 if image_base64 else 0
        logger.info(f"[AI] Starting analysis for step '{step_name}' | model={GEMINI_MODEL} | image={img_size_kb:.0f}KB | refs={num_refs}")

        # Image processing is CPU-bound — run in thread pool so event loop stays free
        images_b64 = await asyncio.to_thread(_prepare_images, image_base64, reference_images)

        content_parts = [{"text": prompt}]
        for img_b64 in images_b64:
            content_parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": img_b64
                }
            })

        api_start = _time.time()
        from google import genai as google_genai
        client = google_genai.Client(api_key=api_key)
        # Use async client so the 15-30s Gemini call doesn't block the event loop
        response = await client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=[{"parts": content_parts}]
        )
        response_text = response.text.strip()

        api_elapsed = _time.time() - api_start
        result = _parse_ai_response(response_text, num_refs)

        # Extract token usage from Gemini response metadata
        usage = getattr(response, 'usage_metadata', None)
        if usage:
            token_usage = {
                "prompt_tokens": getattr(usage, 'prompt_token_count', None),
                "output_tokens": getattr(usage, 'candidates_token_count', None),
                "total_tokens": getattr(usage, 'total_token_count', None),
            }
            result["token_usage"] = token_usage
            logger.info(
                f"[AI][TOKENS] Step '{step_name}' | prompt={token_usage['prompt_tokens']} "
                f"output={token_usage['output_tokens']} total={token_usage['total_tokens']}"
            )

        total_elapsed = _time.time() - start_time
        logger.info(f"[AI] Completed step '{step_name}' | status={result.get('status')} | confidence={result.get('confidence')}% | api={api_elapsed:.1f}s | total={total_elapsed:.1f}s")

        if total_elapsed > 15:
            logger.warning(f"[AI][SLOW] Step '{step_name}' took {total_elapsed:.1f}s")

        return result

    except Exception as e:
        elapsed = _time.time() - start_time
        err_str = str(e)
        logger.error(f"[AI][ERROR] Step '{step_name}' failed after {elapsed:.1f}s: {err_str}")

        if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str or "quota" in err_str.lower():
            return {
                "status": "warning",
                "error_type": "quota_exceeded",
                "confidence": 0,
                "detected_values": {},
                "issues": ["AI quota exceeded"],
                "summary": "AI quota exceeded. You've hit the Gemini API rate limit. Please wait a moment and retry.",
                "ai_model": GEMINI_MODEL,
            }

        return {
            "status": "warning",
            "error_type": "ai_failed",
            "confidence": 0,
            "detected_values": {},
            "issues": [err_str],
            "summary": "AI analysis failed. Please retry.",
            "ai_model": GEMINI_MODEL,
        }


async def chat_with_ai(message: str, history: list = None) -> str:
    """Answer a free-form help question using Gemini (text only). Returns the assistant reply text."""
    api_key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not api_key or len(api_key) < 30:
        logger.error("[HELP-CHAT] GEMINI_API_KEY not configured or invalid")
        raise HTTPException(status_code=503, detail="AI assistant is not configured")

    transcript_lines = []
    for turn in (history or [])[-8:]:
        role = turn.get("role")
        content = (turn.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            transcript_lines.append(f"User: {content}")
        elif role == "assistant":
            transcript_lines.append(f"Assistant: {content}")

    transcript = "\n".join(transcript_lines)
    full_prompt = HELP_ASSISTANT_SYSTEM_PROMPT
    if transcript:
        full_prompt += f"\n\nCONVERSATION SO FAR:\n{transcript}"
    full_prompt += f"\n\nUser: {message}\nAssistant:"

    from google import genai as google_genai
    from google.genai import types as genai_types
    client = google_genai.Client(api_key=api_key)
    response = await client.aio.models.generate_content(
        model=GEMINI_MODEL,
        contents=[{"parts": [{"text": full_prompt}]}],
        config=genai_types.GenerateContentConfig(max_output_tokens=300)
    )
    return response.text.strip()
