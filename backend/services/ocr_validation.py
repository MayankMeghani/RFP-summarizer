"""
OCR validation service.

Config-time:  process_rules(rules) — derives anchor + shape from extracted_values
              and stores them back so runtime never needs to re-derive.

Runtime:      validate_rules(rules, image_base64) — runs OCR on the test image,
              combines lines in reading order, then evaluates each rule.
"""
import re
import logging
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)


# ─────────────────────────── helpers ────────────────────────────────────────

def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _derive_shape(text: str) -> str:
    """Convert text to positional shape mask.
    Letters → 'A', digits → '9', everything else preserved.
    e.g. "HH:MM" → "AA:AA",  "SC222332" → "AA999999"
    """
    out = []
    for ch in text:
        if ch.isalpha():
            out.append("A")
        elif ch.isdigit():
            out.append("9")
        else:
            out.append(ch)
    return "".join(out)


def _shape_matches(shape: str, candidate: str) -> bool:
    if len(shape) != len(candidate):
        return False
    for s, c in zip(shape, candidate):
        if s == "A" and not c.isalnum():   # A = alphanumeric (letter or digit)
            return False
        if s == "9" and not c.isdigit():   # 9 = digit only
            return False
        if s not in ("A", "9") and s.lower() != c.lower():
            return False
    return True


# ──────────────────────────── config-time ────────────────────────────────────

def _split_fixed(combined: str, expected: str):
    """
    Right-to-left split for Fixed rules.
    Returns (anchor, value_span) where value_span is the matched tail.
    """
    if not expected or not combined:
        return combined.strip(), expected

    val = expected.strip()
    val_len = len(val)
    tolerance = max(2, val_len // 5)

    # Slide a window from the right, sized val_len ± tolerance
    best_score, best_start, best_len = 0.0, len(combined) - val_len, val_len
    for wlen in range(max(1, val_len - tolerance), val_len + tolerance + 1):
        start = len(combined) - wlen
        if start < 0:
            continue
        candidate = combined[start:]
        score = _sim(candidate, val)
        if score > best_score:
            best_score, best_start, best_len = score, start, wlen

    if best_score >= 0.75:
        anchor = combined[:best_start].strip()
        return anchor, combined[best_start:]

    # Fallback: rfind anywhere
    idx = combined.lower().rfind(val.lower())
    if idx >= 0:
        return combined[:idx].strip(), combined[idx:idx + val_len]

    return combined.strip(), ""


def _split_range(combined: str, unit: str):
    """
    Right-to-left split for Range rules.
    Strips optional unit then numeric characters from the right.
    Returns anchor string.
    """
    text = combined.strip()
    if not text:
        return ""

    # Try stripping unit from the right (fuzzy)
    right = text
    if unit:
        unit_len = len(unit)
        for end in range(len(text), max(0, len(text) - unit_len - 2), -1):
            tail = text[end - unit_len:end] if end >= unit_len else text[:end]
            if tail and _sim(tail.lower(), unit.lower()) >= 0.7:
                right = text[:end - unit_len].rstrip()
                break

    # Consume numeric characters (digits, decimal, sign) from the right
    i = len(right) - 1
    while i >= 0 and (right[i].isdigit() or right[i] in ".,-+"):
        i -= 1

    anchor = right[: i + 1].strip() if i >= 0 else ""
    return anchor


def _split_similar(combined: str, example: str):
    """
    Right-to-left split for Similar rules.
    Derives shape from example, searches the combined text for a span matching it.
    Returns (anchor, shape).
    Returns ("", shape) when no clean split is found — standalone rule.
    """
    if not example or not combined:
        return "", _derive_shape(example or combined)

    shape = _derive_shape(example.strip())
    val_len = len(shape)
    tolerance = max(1, val_len // 5)
    text = combined.strip()

    # Search right-to-left for a window matching the shape (exact length first, then ±tol)
    for wlen in range(val_len, max(1, val_len - tolerance) - 1, -1):
        for start in range(len(text) - wlen, -1, -1):
            candidate = text[start: start + wlen]
            if _shape_matches(shape, candidate):
                anchor = text[:start].strip()
                return anchor, shape

    # Fallback: fuzzy similarity scan — only trust it if score is high enough
    # to indicate the combined text really contains a distinct anchor + value.
    # A low score means the whole combined text IS the value (no anchor present).
    best_score, best_start = 0.0, 0
    for start in range(max(0, len(text) - val_len - tolerance), len(text)):
        candidate = text[start: start + val_len]
        score = _sim(candidate, example.strip())
        if score > best_score:
            best_score, best_start = score, start

    if best_score < 0.60 or best_start == 0:
        # Can't reliably identify where the value starts — treat as standalone
        return "", shape

    anchor = text[:best_start].strip()
    return anchor, shape


def process_rules(rules: list) -> list:
    """
    Config-time: enrich each rule with derived 'anchor' (and 'shape' for Similar).
    Called when a step is created or updated.
    Idempotent — safe to re-run.
    """
    enriched = []
    for rule in rules:
        r = dict(rule)
        extracted = r.get("extracted_values") or []
        combined = " ".join(v["text"] for v in extracted if v.get("text"))

        rtype = r.get("type", "fixed")
        if rtype == "fixed":
            anchor, _ = _split_fixed(combined, r.get("value", ""))
            r["anchor"] = anchor

        elif rtype == "range":
            r["anchor"] = _split_range(combined, r.get("unit", ""))

        elif rtype == "similar":
            anchor, shape = _split_similar(combined, r.get("value", ""))
            r["anchor"] = anchor
            r["shape"] = shape

        logger.debug("[OCR config] rule '%s' anchor=%r", r.get("label"), r.get("anchor"))
        enriched.append(r)
    return enriched


# ──────────────────────────── runtime ────────────────────────────────────────

def _find_anchor_pos(text: str, anchor: str):
    """
    Fuzzy-search for anchor as a substring of text.
    Returns (best_end_pos, score) where best_end_pos is where the anchor ends.
    Returns (-1, 0) if not found with sufficient confidence.
    """
    if not anchor:
        return 0, 1.0  # no anchor → start from beginning

    alen = len(anchor)
    if alen > len(text):
        return -1, 0.0

    # Slide window
    scores = []
    for i in range(len(text) - alen + 1):
        window = text[i: i + alen]
        score = _sim(window, anchor)
        scores.append((i, score))

    if not scores:
        return -1, 0.0

    scores.sort(key=lambda x: -x[1])
    best_pos, best_score = scores[0]

    if best_score < 0.70:
        return -1, best_score

    # Ambiguity: only compare windows that are non-overlapping with the best hit.
    # Adjacent windows (offset < alen//2) share most characters and trivially score
    # close to the best — they represent the same occurrence, not a genuine second match.
    min_sep = max(1, alen // 2)
    rivals = [(p, s) for p, s in scores[1:] if abs(p - best_pos) >= min_sep and s > 0.70]
    if rivals and (best_score - rivals[0][1]) < 0.02:
        return -2, best_score  # -2 = ambiguous

    return best_pos + alen, best_score  # return END of matched anchor


def _extract_candidate(text: str, start: int, ref_len: int) -> str:
    """
    Extract a window of text starting at `start`, sized to ref_len ± 20%.
    Strips whitespace from both ends.
    """
    tolerance = max(3, ref_len // 5)
    window = text[start: start + ref_len + tolerance].strip()
    # Trim to ref_len + tolerance characters, stopping at whitespace boundary if possible
    if len(window) > ref_len + tolerance:
        window = window[: ref_len + tolerance]
    return window


def _evaluate_fixed(candidate: str, expected: str):
    elen = len(expected)
    direct_sim = _sim(candidate, expected)
    if direct_sim >= 0.85:
        return True, f"similarity={direct_sim:.2f}"
    # Candidate may be wider than expected (OCR trailing chars) — check prefix match
    if len(candidate) > elen:
        prefix_sim = _sim(candidate[:elen].strip(), expected)
        if prefix_sim >= 0.85:
            return True, f"similarity={prefix_sim:.2f} (prefix match)"
    return False, f"similarity={direct_sim:.2f} (threshold 0.85)"


def _evaluate_similar(candidate: str, value: str, shape: str):
    shape_ok = _shape_matches(shape, candidate)
    sim = _sim(candidate, value)
    # Extraction window is sometimes wider than the value — try trimming to shape length
    if not shape_ok and shape and len(candidate) > len(shape):
        trimmed = candidate[:len(shape)].strip()
        if _shape_matches(shape, trimmed):
            shape_ok = True
            sim = _sim(trimmed, value)
    passed = shape_ok or sim >= 0.70
    return passed, f"shape_match={shape_ok}, similarity={sim:.2f}"


def _evaluate_range(candidate: str, min_s: str, max_s: str, unit: str):
    # Strip unit from candidate (fuzzy)
    num_text = candidate
    if unit:
        unit_pat = re.escape(unit.strip())
        num_text = re.sub(unit_pat, "", candidate, flags=re.IGNORECASE).strip()

    m = re.search(r"[-+]?\d+\.?\d*", num_text)
    if not m:
        return None, f"no number found in candidate '{candidate}'"

    try:
        num = float(m.group())
    except ValueError:
        return None, f"could not parse number from '{m.group()}'"

    try:
        lo = float(min_s) if min_s not in (None, "") else None
        hi = float(max_s) if max_s not in (None, "") else None
    except ValueError:
        return None, "invalid min/max configuration"

    if lo is None and hi is None:
        return None, "no range bounds configured"

    if lo is not None and hi is not None:
        passed = lo <= num <= hi
        return passed, f"value={num}, range=[{lo}, {hi}]"
    if lo is not None:
        passed = num >= lo
        return passed, f"value={num} >= min={lo}"
    passed = num <= hi
    return passed, f"value={num} <= max={hi}"


def _find_standalone(text: str, rule: dict):
    """
    Sliding-window search for rules with no anchor.
    Returns (candidate, reason) or (None, reason).
    """
    rtype = rule.get("type", "fixed")

    if rtype == "fixed":
        expected = (rule.get("value") or "").strip()
        if not expected:
            return None, "no expected value configured"
        val_len   = len(expected)
        tolerance = max(3, val_len // 5)
        best_score, best_span = 0.0, None
        for wlen in range(max(1, val_len - tolerance), val_len + tolerance + 1):
            for start in range(len(text) - wlen + 1):
                window = text[start: start + wlen]
                score  = _sim(window, expected)
                if score > best_score:
                    best_score, best_span = score, window
        if best_score < 0.75:
            return None, f"'{expected}' not found in text (best similarity={best_score:.2f})"
        return best_span, f"sliding window match (similarity={best_score:.2f})"

    elif rtype == "similar":
        value     = (rule.get("value") or "").strip()
        shape     = rule.get("shape") or _derive_shape(value)
        val_len   = len(shape)
        tolerance = max(1, val_len // 5)
        # Exact shape match first
        for wlen in range(val_len, max(1, val_len - tolerance) - 1, -1):
            for start in range(len(text) - wlen + 1):
                candidate = text[start: start + wlen]
                if _shape_matches(shape, candidate):
                    return candidate, "shape match"
        # Fuzzy fallback
        best_score, best_span = 0.0, None
        for wlen in range(max(1, val_len - tolerance), val_len + tolerance + 1):
            for start in range(len(text) - wlen + 1):
                window = text[start: start + wlen]
                score  = _sim(window, value)
                if score > best_score:
                    best_score, best_span = score, window
        if best_score < 0.60:
            return None, f"no span matching shape '{shape}' found (best similarity={best_score:.2f})"
        return best_span, f"fuzzy shape match (similarity={best_score:.2f})"

    elif rtype == "range":
        m = re.search(r"[-+]?\d+\.?\d*", text)
        if not m:
            return None, "no number found in text"
        return m.group(), "first number found"

    return None, f"unknown type '{rtype}'"


def _evaluate_rule(rule: dict, combined: str):
    """
    Returns dict: { passed: bool|None, found: str|None, reason: str }
    None = inconclusive.
    """
    anchor = (rule.get("anchor") or "").strip()
    rtype  = rule.get("type", "fixed")

    # ── Locate value candidate ──
    anchor_end_pos = None  # track for before-anchor fallback
    if anchor:
        end_pos, score = _find_anchor_pos(combined, anchor)
        if end_pos == -2:
            return {"passed": None, "found": None,
                    "reason": f"anchor '{anchor}' ambiguous (multiple close matches)"}
        if end_pos < 0:
            return {"passed": None, "found": None,
                    "reason": f"anchor '{anchor}' not found (best similarity={score:.2f})"}
        ref     = rule.get("value") or rule.get("shape") or ""
        ref_len = len(ref) if ref else 20
        candidate = _extract_candidate(combined, end_pos, ref_len)
        anchor_end_pos = end_pos
        if not candidate:
            return {"passed": None, "found": None,
                    "reason": "anchor found but nothing follows it"}
    else:
        # Standalone — sliding window search across full text
        candidate, reason = _find_standalone(combined, rule)
        if candidate is None:
            return {"passed": None, "found": None, "reason": reason}

    # ── Evaluate by type ──
    def _eval(cand):
        if rtype == "fixed":
            expected = (rule.get("value") or "").strip()
            if not expected:
                return None, "no expected value configured"
            return _evaluate_fixed(cand, expected)
        if rtype == "similar":
            value = (rule.get("value") or "").strip()
            shape = rule.get("shape") or _derive_shape(value)
            if not value and not shape:
                return None, "no value/shape configured"
            return _evaluate_similar(cand, value, shape)
        if rtype == "range":
            return _evaluate_range(cand, rule.get("min", ""), rule.get("max", ""), rule.get("unit", ""))
        return None, f"unknown type '{rtype}'"

    passed, reason = _eval(candidate)
    if passed is None:
        return {"passed": None, "found": candidate, "reason": reason}

    # ── Full-text fallback for non-standard label layouts ────────────────────
    # When the label is a 2-column layout (value column to the LEFT of label
    # column), the anchor appears AFTER the value in OCR reading order.
    # A narrow before-window won't reach it; scanning the full text will.
    if not passed and anchor_end_pos is not None:
        fb_cand, _ = _find_standalone(combined, rule)
        if fb_cand and fb_cand != candidate:
            passed_fb, reason_fb = _eval(fb_cand)
            if passed_fb:
                return {"passed": True, "found": fb_cand, "reason": reason_fb + " (layout fallback)"}

    return {"passed": passed, "found": candidate, "reason": reason}


async def validate_rules(rules: list, image_base64: str) -> dict:
    """
    Runtime: run OCR on image, evaluate all rules.
    Returns:
      {
        passed: bool | None,   # None = inconclusive (let AI decide)
        results: [...],
        inconclusive_count: int,
        combined_text: str,
      }
    """
    from services.ocr import extract_text_from_base64

    ocr = await extract_text_from_base64(image_base64)
    if ocr.get("error"):
        return {
            "passed": None,
            "results": [],
            "inconclusive_count": len(rules),
            "combined_text": "",
            "error": ocr["error"],
        }

    combined = ocr.get("full_text", "")
    results = []

    for rule in rules:
        eval_result = _evaluate_rule(rule, combined)
        results.append({
            "rule_id":  rule.get("id"),
            "label":    rule.get("label"),
            "type":     rule.get("type"),
            **eval_result,
        })
        logger.info("[OCR runtime] rule '%s' → passed=%s, found=%r, reason=%s",
                    rule.get("label"), eval_result["passed"],
                    eval_result["found"], eval_result["reason"])

    definitive        = [r for r in results if r["passed"] is not None]
    inconclusive      = [r for r in results if r["passed"] is None]
    failed_definitive = [r for r in definitive if not r["passed"]]

    if not definitive:
        overall = None   # everything inconclusive — hand off to AI
    elif failed_definitive:
        overall = False  # at least one definitive failure
    else:
        overall = True   # all definitive rules passed (inconclusive ones don't block)

    return {
        "passed":             overall,
        "results":            results,
        "inconclusive_count": len(inconclusive),
        "combined_text":      combined,
    }
