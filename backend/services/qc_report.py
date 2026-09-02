import re


def _is_new_template_schema(template: dict) -> bool:
    """True if the template uses new schema: rows have 'id' and 'source' fields."""
    if not template or not template.get("sections"):
        return False
    for section in template["sections"]:
        for row in section.get("rows", []):
            if "id" in row and "source" in row:
                return True
    return False


def _normalize_template(template: dict) -> dict:
    """Ensure every template row has 'id' and 'source' so the new code path always runs.
    Old templates have neither; we derive stable ids from section key + row index."""
    if not template:
        return template
    sections = []
    for section in template.get("sections", []):
        sec_key = section.get("key", f"s{len(sections)}")
        rows = []
        for idx, row in enumerate(section.get("rows", [])):
            row = dict(row)
            if "id" not in row:
                row["id"] = f"{sec_key}_r{str(idx + 1).zfill(2)}"
            if "source" not in row:
                row["source"] = "step_result"
            if "label" not in row:
                row["label"] = row.get("particulars", row["id"])
            rows.append(row)
        sections.append({**section, "rows": rows})
    return {**template, "sections": sections}


def _status_to_symbol(status: str) -> str:
    """Convert step status to QC report observation symbol."""
    if status == "pass":
        return "○"
    if status == "fail":
        return "×"
    if status == "warning":
        return "△"
    return ""   # pending / skipped → blank, engineer fills manually


_SYMBOL_SEVERITY = {"×": 3, "△": 2, "○": 1, "": 0, "/": -1}


def _worse_symbol(a, b) -> str:
    """Return the symbol with higher severity."""
    if a is None:
        return b
    if b is None:
        return a
    return a if _SYMBOL_SEVERITY.get(a, 0) >= _SYMBOL_SEVERITY.get(b, 0) else b


_PACKING_SEVERITY = {"Needs Attention": 2, "Not Included": 2, "Pending": 2,
                     "Properly Done": 1, "Not Required": 1, "Included": 1, "Not Done": 0, "": 0}


def _worse_packing(a: str, b: str) -> str:
    return a if _PACKING_SEVERITY.get(a, 0) >= _PACKING_SEVERITY.get(b, 0) else b


def _get_session_field_value(session: dict, field_key: str, value_map: dict = None) -> str:
    """Read a value from session.custom_values or top-level session fields, apply optional value_map."""
    val = (session.get("custom_values") or {}).get(field_key)
    if val is None:
        val = session.get(field_key)
    if val is None:
        return ""
    val_str = str(val)
    return (value_map or {}).get(val_str, val_str)


def _extract_text_value(ai_analysis: dict, ocr_text, extraction_key: str) -> str:
    """Extract a text value from AI-detected values using extraction_key(s) (comma-separated),
    falling back to joining all detected fields, then to raw OCR text. Returns "" if nothing usable."""
    dv = (ai_analysis or {}).get("detected_values") or {}
    _skip = {"true", "false", "none", "null"}
    extracted_parts = []
    if extraction_key and isinstance(dv, dict):
        for ek in [k.strip() for k in extraction_key.split(",") if k.strip()]:
            raw = dv.get(ek)
            if raw is not None:
                raw_str = str(raw).strip()
                if raw_str and raw_str.lower() not in _skip:
                    extracted_parts.append(raw_str)
    if not extracted_parts and isinstance(dv, dict):
        for k, v in dv.items():
            raw_str = str(v).strip() if v is not None else ""
            if raw_str and raw_str.lower() not in _skip:
                extracted_parts.append(f"{k}: {raw_str}")
    if extracted_parts:
        return "; ".join(extracted_parts)
    return ocr_text or ""


def _build_qc_sections_new(template: dict, session: dict, step_results: list, step_defs: dict, session_field_mappings: dict = None) -> dict:
    """Build final section rows from new-schema template + session + step results.

    Symbol rows:  worst_status aggregation across all mapped steps.
    Text rows:    all_values aggregation — collects every unique extracted value, joins with separator.
    Packing/touchup/inclusion rows: worst-severity aggregation.
    session_field rows: filled from session.custom_values.
    static rows: fixed value from template.

    Returns { section_key: [row_list] } ready for JSON.
    """
    # Accumulators keyed by (section_key, row_id)
    symbol_acc = {}   # -> worst symbol string
    text_acc = {}     # -> list of unique text values
    packing_acc = {}  # -> worst packing/touchup/inclusion string
    remarks_acc = {}  # -> list of manual override comment strings
    step_hit_keys = set()  # keys touched by at least one executed step result

    # Build row state from template — static + session_field filled immediately
    section_rows = {}  # section_key -> ordered list of row dicts
    for section_def in template.get("sections", []):
        sec_key = section_def["key"]
        rows = []
        for row_def in section_def.get("rows", []):
            row_id = row_def["id"]
            obs_type = row_def.get("observationType", "symbol")
            source = row_def.get("source", "step_result")
            columns = row_def.get("columns") if obs_type == "multi_column" else None
            grid_config = row_def.get("grid_config") if obs_type == "grid" else None
            obs = ""
            if source == "static":
                obs = str(row_def.get("static_value") or "")
            elif source == "session_field":
                field_key = (session_field_mappings or {}).get(row_id) or \
                            row_def.get("session_field") or \
                            re.sub(r'[^a-z0-9]+', '_', row_def.get("label", "").lower()).strip('_')
                obs = _get_session_field_value(session, field_key, row_def.get("value_map"))
            elif obs_type == "multi_column" and columns:
                obs = {col["key"]: col.get("static_value", "") for col in columns if col.get("key")}
            elif obs_type == "grid" and grid_config:
                # "configure_columns" lets the LAST column be configured per grid row (its own
                # type/source, like a normal row); every other column stays a plain default value.
                configure_columns = bool(grid_config.get("configure_columns"))
                last_col_idx = len(grid_config.get("col_headers") or []) - 1
                obs = []
                for gi, row_g in enumerate(grid_config.get("rows") or []):
                    defaults = row_g.get("defaults") or []
                    obs_row = []
                    for gj in range(len(defaults)):
                        col_source = (row_g.get("cell_source") or "manual") if (configure_columns and gj == last_col_idx) else "static"
                        if col_source == "session_field":
                            field_key = (session_field_mappings or {}).get(f"{row_id}::c{gj}::r{gi}") or ""
                            obs_row.append(_get_session_field_value(session, field_key) if field_key else "")
                        elif col_source == "step_result":
                            obs_row.append("")  # filled from step results below
                        else:  # static or manual — pre-filled default, editable by the QC engineer
                            obs_row.append(defaults[gj] or "")
                    obs.append(obs_row)
            rows.append({
                "id": row_id,
                "check_point": row_def.get("label", ""),
                "observation": obs,
                "remarks": "",
                "required_value": row_def.get("required_value", ""),
                "observationType": obs_type,
                "source": source,
                "required": bool(row_def.get("required", False)),
                "options": row_def.get("options") or None,
                "_separator": row_def.get("separator", ", "),
                "_columns": columns,
                "_grid_config": grid_config,
            })
            key = (sec_key, row_id)
            if source == "step_result":
                if obs_type == "text":
                    text_acc[key] = []
                elif obs_type in ("packing", "touchup", "inclusion"):
                    packing_acc[key] = ""
                elif obs_type not in ("multi_column", "grid"):
                    symbol_acc[key] = None
        section_rows[sec_key] = rows

    # Process each step result
    for sr in step_results:
        step_def = step_defs.get(sr.get("step_id"), {})
        raw_mappings = step_def.get("qc_mappings") or []
        if not raw_mappings and step_def.get("qc_mapping"):
            raw_mappings = [step_def["qc_mapping"]]
        if not raw_mappings:
            continue

        status = sr.get("status", "pending")
        ai_analysis = sr.get("ai_analysis") or {}
        ocr_text = sr.get("ocr_text")

        for qc_map in raw_mappings:
            if not isinstance(qc_map, dict):
                continue
            sec_key = qc_map.get("section_key")
            row_id = qc_map.get("row_id")
            if not sec_key or not row_id or sec_key not in section_rows:
                continue
            target = next((r for r in section_rows[sec_key] if r["id"] == row_id), None)
            if not target:
                continue

            obs_type = target["observationType"]

            # Grid cell mapping — targets one specific (col_index, grid_row_index) cell in the LAST
            # column of a "configure_columns" grid, instead of a whole row (each grid row needs its
            # own step mapping).
            col_index = qc_map.get("col_index")
            grid_row_index = qc_map.get("grid_row_index")
            if obs_type == "grid" and col_index is not None and grid_row_index is not None:
                grid_cfg = target.get("_grid_config") or {}
                grid_rows_cfg = grid_cfg.get("rows") or []
                last_col_idx = len(grid_cfg.get("col_headers") or []) - 1
                if col_index != last_col_idx or grid_row_index < 0 or grid_row_index >= len(grid_rows_cfg):
                    continue
                cell_cfg = grid_rows_cfg[grid_row_index]
                if (cell_cfg.get("cell_source") or "manual") != "step_result":
                    continue
                cell_type = cell_cfg.get("cell_type") or "text"
                cell_key = (sec_key, row_id, col_index, grid_row_index)
                step_hit_keys.add(cell_key)
                if cell_type == "text":
                    if status == "pass" and not bool(sr.get("manual_override")):
                        val = _extract_text_value(ai_analysis, ocr_text, qc_map.get("extraction_key") or "")
                        if val:
                            existing = text_acc.get(cell_key, [])
                            if val not in existing:
                                existing.append(val)
                            text_acc[cell_key] = existing
                else:
                    symbol_acc[cell_key] = _worse_symbol(symbol_acc.get(cell_key), _status_to_symbol(status))
                continue

            if target.get("source") != "step_result":
                continue

            key = (sec_key, row_id)
            step_hit_keys.add(key)

            # Accumulate manual override comment into remarks
            manual_override = sr.get("manual_override") or {}
            override_comment = (manual_override.get("comments") or "").strip()
            if override_comment:
                existing_remarks = remarks_acc.get(key, [])
                if override_comment not in existing_remarks:
                    existing_remarks.append(override_comment)
                remarks_acc[key] = existing_remarks

            if obs_type == "text":
                # Only use detected text when the step genuinely passed OCR/AI
                # validation without a manual override. A manual accept means the
                # engineer overrode a failed/inconclusive result — the detected value
                # is wrong and should not populate the QC form.
                manually_overridden = bool(sr.get("manual_override"))
                if status == "pass" and not manually_overridden:
                    val = _extract_text_value(ai_analysis, ocr_text, qc_map.get("extraction_key") or "")
                    if val:
                        existing = text_acc.get(key, [])
                        if val not in existing:
                            existing.append(val)
                        text_acc[key] = existing

            elif obs_type in ("packing", "touchup", "inclusion"):
                if obs_type == "packing":
                    val = "Properly Done" if status == "pass" else ("Needs Attention" if status in ("fail", "warning") else "Not Done")
                elif obs_type == "touchup":
                    val = "Not Required" if status == "pass" else ("Pending" if status in ("fail", "warning") else "Not Required")
                else:
                    val = "Included" if status == "pass" else "Not Included"
                packing_acc[key] = _worse_packing(packing_acc.get(key, ""), val)

            else:  # symbol
                symbol_acc[key] = _worse_symbol(symbol_acc.get(key), _status_to_symbol(status))

    # Apply accumulators back to rows, strip internal fields
    result = {}
    for sec_key, rows in section_rows.items():
        clean = []
        for row in rows:
            configured = True
            if row["source"] == "step_result":
                key = (sec_key, row["id"])
                obs_type = row["observationType"]
                if obs_type in ("multi_column", "grid"):
                    configured = True  # manual entry row — always considered configured
                elif obs_type == "text":
                    row["observation"] = row["_separator"].join(text_acc.get(key, []))
                    # Configured if text extracted OR step was executed (mapping hit at runtime)
                    configured = bool(row["observation"]) or key in step_hit_keys
                    if not row["observation"] and key in step_hit_keys:
                        # Step ran but passed no value (failed, skipped, or manually overridden)
                        row["observation"] = "Not Found"
                    elif not row["observation"] and row.get("required"):
                        row["observation"] = "Not Applicable"
                elif obs_type in ("packing", "touchup", "inclusion"):
                    row["observation"] = packing_acc.get(key, "")
                    configured = bool(row["observation"]) or key in step_hit_keys
                    if not row["observation"] and row.get("required"):
                        row["observation"] = "Not Applicable"
                else:
                    row["observation"] = symbol_acc.get(key) or ""
                    configured = bool(row["observation"]) or key in step_hit_keys
                    if not row["observation"] and row.get("required"):
                        row["observation"] = "/"

            if row["observationType"] == "grid":
                grid_cfg = row.get("_grid_config") or {}
                if grid_cfg.get("configure_columns") and isinstance(row["observation"], list):
                    grid_rows_cfg = grid_cfg.get("rows") or []
                    last_col_idx = len(grid_cfg.get("col_headers") or []) - 1
                    for gi, obs_row in enumerate(row["observation"]):
                        if last_col_idx < 0 or last_col_idx >= len(obs_row):
                            continue
                        cell_cfg = grid_rows_cfg[gi] if gi < len(grid_rows_cfg) else {}
                        if (cell_cfg.get("cell_source") or "manual") != "step_result":
                            continue
                        cell_key = (sec_key, row["id"], last_col_idx, gi)
                        cell_type = cell_cfg.get("cell_type") or "text"
                        if cell_type == "text":
                            obs_row[last_col_idx] = row["_separator"].join(text_acc.get(cell_key, []))
                        else:
                            obs_row[last_col_idx] = symbol_acc.get(cell_key) or ""

            # Apply accumulated manual override remarks (only if not already filled)
            if row["source"] == "step_result" and not row["remarks"]:
                key = (sec_key, row["id"])
                accumulated_remarks = remarks_acc.get(key, [])
                if accumulated_remarks:
                    row["remarks"] = "; ".join(accumulated_remarks)

            out = {
                "id": row["id"],
                "check_point": row["check_point"],
                "observation": row["observation"],
                "remarks": row["remarks"],
                "required_value": row.get("required_value", ""),
                "observationType": row["observationType"],
                "source": row["source"],
                "required": bool(row.get("required", False)),
                "configured": configured,
            }
            if row.get("_columns") is not None:
                out["columns"] = row["_columns"]
            if row.get("_grid_config") is not None:
                out["grid_config"] = row["_grid_config"]
            clean.append(out)
        result[sec_key] = clean
    return result


# ---- Legacy keyword-based helpers (kept for products without qc_mapping) ----

def _categorize_step_to_sections(step_name: str, status: str, ai_analysis: dict, ocr_text: str = None):
    name_lower = step_name.lower()
    detected_values = (ai_analysis or {}).get("detected_values", {})
    if isinstance(detected_values, str):
        detected_values = {}

    if status == "pass":
        obs_symbol = "○"
    elif status == "fail":
        obs_symbol = "×"
    elif status == "warning":
        obs_symbol = "⊗"
    else:
        obs_symbol = "/"

    matches = []

    summary = (ai_analysis or {}).get("summary", "")

    def _ocr_val(*dv_keys):
        if ocr_text:
            return ocr_text
        for k in dv_keys:
            v = detected_values.get(k)
            if v and str(v).strip() and str(v).strip() not in ("true", "false", "True", "False", "None"):
                return str(v).strip()
        candidates = []
        for k, v in detected_values.items():
            if isinstance(v, str) and v.strip() and len(v.strip()) > 2 and v.strip().lower() not in ("true", "false", "ok", "pass", "fail", "yes", "no", "none", "n/a"):
                candidates.append(v.strip())
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("confidence",):
                candidates.append(str(v))
        if candidates:
            return max(candidates, key=len)
        if summary and len(summary) > 5 and any(c.isdigit() for c in summary):
            short = summary[:100].strip()
            if short:
                return short
        return obs_symbol

    if any(kw in name_lower for kw in ("arrangement", "component", "panel")) and "sensor" not in name_lower:
        matches.append(("mechanical", 0, "Arrangement of Components", obs_symbol))

    if "controller" in name_lower and "sensor" not in name_lower and "display" not in name_lower and "version" not in name_lower:
        matches.append(("mechanical", 1, "Controller Number", _ocr_val("controller_number", "model_number", "part_number")))

    if "sensor" in name_lower and ("number" in name_lower or "serial" in name_lower):
        matches.append(("mechanical", 2, "Sensor Number", _ocr_val("sensor_number", "serial_number")))

    if any(kw in name_lower for kw in ("tag plate", "tag_plate", "model number")) and "sensor" not in name_lower:
        matches.append(("mechanical", 3, "Tag Plate Number", _ocr_val("tag_plate_number", "model_number", "part_number")))

    if ("power supply" in name_lower or "supply check" in name_lower or ("voltage" in name_lower and "version" not in name_lower)):
        matches.append(("electrical", 0, "Power Supply", obs_symbol))

    if any(kw in name_lower for kw in ("power on", "boot", "display", "version, date", "date & time", "date and time")):
        matches.append(("electrical", 1, "Power On Check", _ocr_val("firmware_version", "software_version")))

    if "channel" in name_lower:
        matches.append(("technical", 0, "Channel", _ocr_val("channel_type")))

    if "sensor" in name_lower and "number" not in name_lower and "serial" not in name_lower and "check" not in name_lower and "cleaning" not in name_lower:
        matches.append(("technical", 1, "Sensors/Electrodes", obs_symbol))

    if any(kw in name_lower for kw in ("4-20", "4 -20", "4-20ma", "ma output")):
        matches.append(("technical", 2, "Outputs 4-20mA", obs_symbol))

    if any(kw in name_lower for kw in ("rs485", "modbus", "rs 485")):
        matches.append(("technical", 3, "Outputs RS485", obs_symbol))

    if any(kw in name_lower for kw in ("calibration", "low and high", "rotameter")):
        matches.append(("technical", 4, "Check readings", obs_symbol))

    if "wiring" in name_lower:
        matches.append(("electrical", 0, "Power Supply", obs_symbol))

    if any(kw in name_lower for kw in ("sticker", "label verification", "inlet label", "outlet", "drain")):
        matches.append(("technical", 1, "Sensors/Electrodes", obs_symbol))

    if "enclosure" in name_lower and any(kw in name_lower for kw in ("front", "outer", "right", "body")):
        packing_val = "Properly Done" if status == "pass" else ("Needs Attention" if status in ("fail", "warning") else "Not Done")
        matches.append(("packing", 0, "Visual Finish", packing_val))
        matches.append(("packing", 1, "Cleaning", packing_val))
        if status in ("fail", "warning"):
            matches.append(("packing", 2, "Touch Up", "Pending"))
        else:
            matches.append(("packing", 2, "Touch Up", "Not Required"))

    return matches


def _merge_extracted_into_report(report_data: dict, extracted: dict):
    """Merge Gemini-extracted identifiers/packing observations into the report sections."""
    for key, values in extracted.items():
        if not isinstance(values, dict) or values.get("error"):
            continue
        if key.startswith("identifiers_"):
            mech = report_data.get("mechanical", [])
            if values.get("controller_number") and len(mech) > 1 and not mech[1].get("observation"):
                mech[1]["observation"] = values["controller_number"]
            if values.get("sensor_number") and len(mech) > 2 and not mech[2].get("observation"):
                mech[2]["observation"] = values["sensor_number"]
            if values.get("tag_plate_number") and len(mech) > 3 and not mech[3].get("observation"):
                mech[3]["observation"] = values["tag_plate_number"]
        elif key.startswith("packing_"):
            packing = report_data.get("packing", [])
            field_map = [
                ("finish_quality", 0),
                ("cleanliness", 1),
                ("touch_up_needed", 2),
                ("sensor_kit_present", 3),
                ("packing_quality", 4),
            ]
            for field, idx in field_map:
                val = values.get(field)
                if val and idx < len(packing) and not packing[idx].get("observation"):
                    packing[idx]["observation"] = str(val)


def _build_empty_report_sections():
    mechanical = [
        {"index": 0, "check_point": "Arrangement of Components", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Controller Number", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Sensor Number", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Tag Plate Number", "observation": "", "remarks": ""},
    ]
    electrical = [
        {"index": 0, "check_point": "Power Supply", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Power On Check", "observation": "", "remarks": ""},
    ]
    technical = [
        {"index": 0, "check_point": "Channel", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Sensors/Electrodes", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Outputs 4-20mA", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Outputs RS485", "observation": "", "remarks": ""},
        {"index": 4, "check_point": "Check readings", "observation": "", "remarks": ""},
    ]
    packing = [
        {"index": 0, "check_point": "Visual Finish", "observation": "", "remarks": ""},
        {"index": 1, "check_point": "Cleaning", "observation": "", "remarks": ""},
        {"index": 2, "check_point": "Touch Up", "observation": "", "remarks": ""},
        {"index": 3, "check_point": "Sensor/Electrode Cleaning Kit", "observation": "", "remarks": ""},
        {"index": 4, "check_point": "Sensor/Electrode Packing", "observation": "", "remarks": ""},
    ]
    return mechanical, electrical, technical, packing


def _build_sections_from_template(template):
    """Build report sections from a product type's report_template.
    Falls back to _build_empty_report_sections() if template is None."""
    if not template or not template.get("sections"):
        return _build_empty_report_sections(), None

    sections = {}
    for section_def in template["sections"]:
        key = section_def["key"]
        rows = []
        for idx, row_def in enumerate(section_def.get("rows", [])):
            rows.append({
                "index": idx,
                "check_point": row_def.get("particulars", ""),
                "observation": "",
                "remarks": "",
                "observationType": row_def.get("observationType", "symbol"),
            })
        sections[key] = rows
    return sections, template


def _get_observation_value(status, ai_analysis, ocr_text, observation_type, detected_values=None):
    """Determine observation value based on step status and observation type."""
    if detected_values is None:
        detected_values = (ai_analysis or {}).get("detected_values", {})
        if isinstance(detected_values, str):
            detected_values = {}

    if status == "pass":
        obs_symbol = "○"
    elif status == "fail":
        obs_symbol = "×"
    elif status == "warning":
        obs_symbol = "⊗"
    else:
        obs_symbol = "/"

    if observation_type == "text":
        if status not in ("pass",):
            return obs_symbol
        if ocr_text:
            return ocr_text
        candidates = []
        for k, v in detected_values.items():
            if isinstance(v, str) and v.strip() and len(v.strip()) > 2 and v.strip().lower() not in ("true", "false", "ok", "pass", "fail", "yes", "no", "none", "n/a"):
                candidates.append(v.strip())
            elif isinstance(v, (int, float)) and not isinstance(v, bool) and k.lower() not in ("confidence",):
                candidates.append(str(v))
        if candidates:
            return max(candidates, key=len)
        summary = (ai_analysis or {}).get("summary", "")
        if summary and len(summary) > 5 and any(c.isdigit() for c in summary):
            return summary[:100].strip()
        return obs_symbol

    if observation_type == "packing":
        if status == "pass":
            return "Properly Done"
        elif status in ("fail", "warning"):
            return "Needs Attention"
        else:
            return "Not Done"

    if observation_type == "touchup":
        if status in ("fail", "warning"):
            return "Pending"
        else:
            return "Not Required"

    if observation_type == "inclusion":
        if status == "pass":
            return "Included"
        else:
            return "Not Included"

    return obs_symbol
