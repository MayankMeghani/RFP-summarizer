"""
OCR validation service.

Config-time:  process_rules(rules) — derives anchor + shape from extracted_values
              and stores them back so runtime never needs to re-derive.

Runtime:      validate_rules(rules, image_base64) — runs OCR on the test image,
              combines lines in reading order, then evaluates each rule.

Anchor matching tries an EXACT (case-insensitive) substring match first, only
falling back to fuzzy sliding-window similarity if no exact match exists. This
matters for displays with several near-identical rows (e.g. "Factory
Calibration 1Point/2Point/3Point Voltage", differing by 1-2 characters) —
pure fuzzy matching scores every near-duplicate row almost as high as the
correct one and can silently lock onto the wrong row; an exact substring
search has no such ambiguity when the text is actually read correctly.

Two-chip COMPOUND VALUES (both chips together ARE the value, e.g. "Time and
date", "TURBIDITY FLOW CELL") are matched by relative POSITION, not by text
adjacency. A photo can contain multiple separate, unrelated label groups
(e.g. valve labels vs. an electrical panel's labels) — an unrelated word from
a totally different label can end up positioned between the two real chips
in the flattened reading-order text purely because it happens to sit at a
similar height, breaking a text-adjacency search even though both chips were
read correctly. Position is immune to that: we store the direction and
text-height-normalized distance between the two reference chips, and at test
time search all pairs of detected lines for the one whose geometry best
matches — independent of what else is elsewhere in the photo.
This only applies when a rule's derived anchor comes back empty for a 2-chip
selection (i.e. neither chip is a "label" for the other — both are the
value); a label+value pair (e.g. "mV" + "1579") still resolves to a normal
anchor and uses plain text matching.
"""
import math
import re
import logging
from difflib import SequenceMatcher

logger = logging.getLogger(__name__)

# Loose defaults — camera angle/zoom will never reproduce the reference
# geometry exactly, so these tolerances are generous by design.
POSITION_ANGLE_TOLERANCE_DEG = 25
POSITION_RATIO_TOLERANCE = 0.6  # relative deviation allowed, e.g. 0.6 = ±60%


# ─────────────────────────── helpers ────────────────────────────────────────

def _strip_ws(s: str) -> str:
    """Remove all whitespace. The underlying OCR engine is inconsistent about inserting spaces
    within a line between two different photos of the same physical label
    (e.g. "2 Point" in one read, "2Point" in another) — every comparison in
    this module should be blind to that, since it's noise, not a real
    difference in the underlying text."""
    return "".join(s.split())


def _strip_ws_with_map(s: str):
    """Like _strip_ws, but also returns a position map: map[i] is the index in
    the original `s` of stripped-text character i. Lets a match found in the
    whitespace-stripped text be translated back to a real offset in `s`."""
    stripped_chars, index_map = [], []
    for i, ch in enumerate(s):
        if not ch.isspace():
            stripped_chars.append(ch)
            index_map.append(i)
    return "".join(stripped_chars), index_map


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, _strip_ws(a).lower(), _strip_ws(b).lower()).ratio()


def _edit_distance(a: str, b: str) -> int:
    """Levenshtein distance (substitutions/insertions/deletions). Used for
    Fixed-type matching instead of a fuzzy ratio: "at most 1 character wrong"
    is a precise, length-independent bar — a ratio threshold like 0.85 tolerates
    more wrong characters as the string gets longer, which isn't what we want
    for a serial/model number where every character is meant to be exact."""
    if a == b:
        return 0
    m, n = len(a), len(b)
    if m == 0:
        return n
    if n == 0:
        return m
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        curr = [i] + [0] * n
        for j in range(1, n + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[n]


def _bbox_center(bbox) -> tuple:
    xs = [p[0] for p in bbox]
    ys = [p[1] for p in bbox]
    return sum(xs) / len(xs), sum(ys) / len(ys)


def _bbox_height(bbox) -> float:
    ys = [p[1] for p in bbox]
    return max(ys) - min(ys)


def _pair_geometry(bbox_a, bbox_b) -> dict:
    """Angle (degrees) and text-height-normalized distance from chip A to chip B."""
    ax, ay = _bbox_center(bbox_a)
    bx, by = _bbox_center(bbox_b)
    dx, dy = bx - ax, by - ay
    angle = math.degrees(math.atan2(dy, dx))
    distance = math.hypot(dx, dy)
    avg_height = (_bbox_height(bbox_a) + _bbox_height(bbox_b)) / 2 or 1.0
    return {"angle": angle, "distance_ratio": distance / avg_height}


def _angle_diff(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def _score_pair(ref_geo: dict, cand_geo: dict):
    """Lower is better; None if outside tolerance."""
    ang_diff = _angle_diff(ref_geo["angle"], cand_geo["angle"])
    if ang_diff > POSITION_ANGLE_TOLERANCE_DEG:
        return None
    ref_ratio = ref_geo["distance_ratio"]
    if ref_ratio <= 0:
        return None
    ratio_dev = abs(cand_geo["distance_ratio"] - ref_ratio) / ref_ratio
    if ratio_dev > POSITION_RATIO_TOLERANCE:
        return None
    return ang_diff / POSITION_ANGLE_TOLERANCE_DEG + ratio_dev / POSITION_RATIO_TOLERANCE


def _find_position_pair_match(lines: list, position_pair: dict, expected_text: str = None):
    """
    Search all ordered pairs of detected lines for the one whose geometry
    matches the reference pair, within tolerance. Returns (line_a, line_b) or
    None.

    Position alone isn't always enough to disambiguate: a photo can contain
    multiple pairs of words with very similar relative geometry (e.g. two
    different 2-line stacked labels using the same font/spacing — "TURBIDITY
    INLET" and "POWER SUPPLY" are both vertically-stacked pairs with a similar
    gap). When expected_text is given, it's used to pick between
    geometrically-plausible candidates — geometry narrows the field to
    physically-plausible pairs, text picks the one that's actually the right
    content. For a Fixed/Similar compound value, expected_text is the whole
    expected value and is compared against the pair's combined text. For a
    Range rule there's no fixed "value" to compare (that's the number being
    read, it changes every test) — the caller passes the constant part
    instead (e.g. a multimeter's mode suffix "DC"), and that's compared
    against each chip's own text individually, not the combined pair, since
    the joined "6.90 DC" would score badly against just "DC" on its own.
    """
    candidates = []
    for i, line_i in enumerate(lines):
        bbox_i = line_i.get("bbox")
        if not bbox_i:
            continue
        for j, line_j in enumerate(lines):
            if i == j:
                continue
            bbox_j = line_j.get("bbox")
            if not bbox_j:
                continue
            geo_score = _score_pair(position_pair, _pair_geometry(bbox_i, bbox_j))
            if geo_score is None:
                continue
            candidates.append((geo_score, line_i, line_j))

    if not candidates:
        return None

    if expected_text:
        best_text_score, best_pair = -1.0, None
        for _geo_score, line_i, line_j in candidates:
            text_i, text_j = line_i.get("text", ""), line_j.get("text", "")
            text_score = max(
                _sim(f"{text_i} {text_j}", expected_text),
                _sim(text_i, expected_text),
                _sim(text_j, expected_text),
            )
            if text_score > best_text_score:
                best_text_score, best_pair = text_score, (line_i, line_j)
        return best_pair

    best_geo_score, best_pair = None, None
    for geo_score, line_i, line_j in candidates:
        if best_geo_score is None or geo_score < best_geo_score:
            best_geo_score, best_pair = geo_score, (line_i, line_j)
    return best_pair


def _derive_shape(text: str) -> str:
    """Convert text to positional shape mask.
    Letters → 'A', digits → '9', everything else preserved.
    e.g. "HH:MM" → "AA:AA",  "SC222332" → "AA999999"

    Whitespace is stripped first, same rationale as _strip_ws: OCR is
    inconsistent about inserting spaces (e.g. a clock read as "16:29" one
    capture and "16: 29" the next) — the shape should never encode that
    noise as a required literal character."""
    text = _strip_ws(text)
    out = []
    for ch in text:
        if ch.isalpha():
            out.append("A")
        elif ch.isdigit():
            out.append("9")
        else:
            out.append(ch)
    return "".join(out)


def _shape_mismatch_count(shape: str, candidate: str):
    """Count of positions where candidate's character class disagrees with
    shape (digit expected where a digit wasn't found, etc). Returns None if
    the lengths differ — not a positional comparison at that point."""
    if len(shape) != len(candidate):
        return None
    bad = 0
    for s, c in zip(shape, candidate):
        if s == "A" and not c.isalnum():   # A = alphanumeric (letter or digit)
            bad += 1
        elif s == "9" and not c.isdigit():   # 9 = digit only
            bad += 1
        elif s not in ("A", "9") and s.lower() != c.lower():
            bad += 1
    return bad


def _shape_matches(shape: str, candidate: str) -> bool:
    return _shape_mismatch_count(shape, candidate) == 0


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


def process_rules(rules: list) -> list:
    """
    Config-time: enrich each rule with derived 'anchor' (and 'shape' for Similar).

    Fixed: a 2-chip rule whose anchor comes back empty (neither chip is a
    label for the other — both chips together ARE the value, e.g. a compound
    sticker like "Chlorine"+"Inlet") also gets a 'position_pair' geometry,
    since text adjacency can't reliably locate a compound value in a photo
    with multiple separate label groups (see module docstring).

    Similar/Range: no such ambiguity, so neither ever needs position_pair.
    Similar always treats the first selected chip as the label, the second as
    the value. Range picks whichever chip holds a digit as the value and the
    other as the label, deriving 'anchor' (label before the value) or
    'anchor_suffix' (label after it, e.g. a multimeter's "DC" indicator)
    depending on which chip that was.

    Called when a step is created or updated. Idempotent — safe to re-run.
    """
    enriched = []
    for rule in rules:
        r = dict(rule)
        # Drop fields from prior approaches, in case this rule was created/edited
        # while a different matching strategy was in place.
        r.pop("position_pair", None)
        r.pop("row_index", None)
        r.pop("value_chip_index", None)
        r.pop("anchor_suffix", None)

        extracted = r.get("extracted_values") or []
        combined = " ".join(v["text"] for v in extracted if v.get("text"))

        rtype = r.get("type", "fixed")
        if rtype == "fixed":
            if len(extracted) == 2:
                # Two chips — could be label+value ("Model No."+"SGC1234") or
                # a compound identifying label where neither is a label for
                # the other ("Chlorine"+"Inlet"); _split_fixed sorts out which.
                anchor, _ = _split_fixed(combined, r.get("value", ""))
                r["anchor"] = anchor
            else:
                # Single chip — no label to split out, consistent with
                # Similar/Range's single-chip case. If a label genuinely
                # exists, select it as a second chip instead.
                r["anchor"] = ""

        elif rtype == "range":
            if len(extracted) == 2:
                # Convention: whichever chip holds a digit is the live reading
                # (the value); the other is the label — and which SIDE it's on
                # falls out of which chip that was, since a Range label can
                # legitimately sit before the value ("Running Current: 20.1")
                # or after it (a multimeter's own "DC" mode indicator right
                # after the reading, "7.96 DC"). No geometry needed either way.
                text_a = (extracted[0].get("text") or "").strip()
                text_b = (extracted[1].get("text") or "").strip()
                a_has_digit = bool(re.search(r"\d", text_a))
                b_has_digit = bool(re.search(r"\d", text_b))
                if a_has_digit and not b_has_digit:
                    r["anchor"] = ""
                    r["anchor_suffix"] = text_b
                elif b_has_digit and not a_has_digit:
                    r["anchor"] = text_a
                    r.pop("anchor_suffix", None)
                else:
                    # Ambiguous (both or neither chip has a digit) — fall back
                    # to a deterministic default rather than guessing further.
                    r["anchor"] = text_a
                    r.pop("anchor_suffix", None)
            else:
                # Single chip — no label to split out, same as Similar's
                # single-chip case. Attempting to derive an anchor from the
                # chip's own text is exactly what let OCR noise (e.g. "23.7
                # 1", a stray extra digit) get mistaken for a label, silently
                # discarding the real reading. Leave it anchor-less and let
                # the test-all-numbers fallback (_evaluate_range_any) handle
                # it — if a label genuinely exists, select it as a second
                # chip instead (see the 2-chip branch above).
                r["anchor"] = ""

        elif rtype == "similar":
            if len(extracted) == 2:
                # Convention: the first selected chip is always the label, the
                # second is the value being shape-checked — no more guessing
                # which chip is which from the combined text.
                anchor = (extracted[0].get("text") or "").strip()
                shape_source = r.get("value") or extracted[1].get("text") or ""
            else:
                # Single chip (or none selected) — nothing to anchor on, pure
                # shape search across the whole photo at evaluation time.
                anchor = ""
                shape_source = r.get("value") or combined
            r["anchor"] = anchor
            r["shape"] = _derive_shape(shape_source.strip())

        if (rtype == "fixed" and len(extracted) == 2 and not r.get("anchor")
                and extracted[0].get("bbox") and extracted[1].get("bbox")):
            r["position_pair"] = _pair_geometry(extracted[0]["bbox"], extracted[1]["bbox"])
            logger.debug("[OCR config] rule '%s' position_pair=%r", r.get("label"), r["position_pair"])

        logger.debug("[OCR config] rule '%s' anchor=%r", r.get("label"), r.get("anchor"))
        enriched.append(r)
    return enriched


# ──────────────────────────── runtime ────────────────────────────────────────

def _find_anchor_pos(text: str, anchor: str):
    """
    Search for anchor as a substring of text — exact (case-insensitive) match
    first, since that's unambiguous even when several other near-identical
    anchors exist elsewhere in the text (e.g. a table of "Factory Calibration
    1Point/2Point/3Point Voltage" rows differing by 1-2 characters — a fuzzy
    sliding-window match scores all of them almost equally and can silently
    pick the wrong one; an exact match can't be confused that way). Only
    falls back to fuzzy matching when no exact match exists (e.g. real OCR
    noise/misreads on the anchor text itself).
    Returns (best_end_pos, score) where best_end_pos is where the anchor ends.
    Returns (-1, 0) if not found with sufficient confidence.
    """
    if not anchor:
        return 0, 1.0  # no anchor → start from beginning

    # Search on whitespace-stripped text so a spacing difference between the
    # reference read and the test read (e.g. "2 Point" vs "2Point") can't break
    # the match, but keep a position map back to the real `text` so the caller
    # can still extract the value that follows using real (unstripped) offsets.
    stripped_text, text_map = _strip_ws_with_map(text)
    stripped_anchor = _strip_ws(anchor)
    alen = len(stripped_anchor)
    if not stripped_anchor or alen > len(stripped_text):
        return -1, 0.0

    def _map_end(stripped_end: int) -> int:
        # stripped_end is the index right after the last matched (stripped) char.
        if stripped_end <= 0:
            return 0
        return text_map[stripped_end - 1] + 1

    # Exact pass — every case-insensitive occurrence, unambiguous by construction.
    lower_text, lower_anchor = stripped_text.lower(), stripped_anchor.lower()
    exact_positions = []
    start = 0
    while True:
        idx = lower_text.find(lower_anchor, start)
        if idx == -1:
            break
        exact_positions.append(idx)
        start = idx + 1

    if len(exact_positions) == 1:
        return _map_end(exact_positions[0] + alen), 1.0
    if len(exact_positions) > 1:
        return -2, 1.0  # multiple identical occurrences — genuinely ambiguous

    # No exact match — fall back to fuzzy sliding-window search.
    scores = []
    for i in range(len(stripped_text) - alen + 1):
        window = stripped_text[i: i + alen]
        score = _sim(window, stripped_anchor)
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

    return _map_end(best_pos + alen), best_score  # return END of matched anchor, in real-text offsets


def _find_all_anchor_ends(text: str, anchor: str) -> list:
    """Return all real-text end positions for every exact (case-insensitive)
    occurrence of `anchor` in `text` (whitespace-stripped comparison).
    Used to try each occurrence when _find_anchor_pos returns -2 (ambiguous)."""
    if not anchor:
        return []
    stripped_text, text_map = _strip_ws_with_map(text)
    stripped_anchor = _strip_ws(anchor)
    alen = len(stripped_anchor)
    if not stripped_anchor or alen > len(stripped_text):
        return []
    lower_text = stripped_text.lower()
    lower_anchor = stripped_anchor.lower()
    ends = []
    start = 0
    while True:
        idx = lower_text.find(lower_anchor, start)
        if idx == -1:
            break
        stripped_end = idx + alen
        real_end = text_map[stripped_end - 1] + 1 if stripped_end > 0 else 0
        ends.append(real_end)
        start = idx + 1
    return ends


def _extract_candidate(text: str, start: int, ref_len: int) -> str:
    """
    Extract the value following the anchor — built from whole words only,
    never a partial fragment of the next one (e.g. a short value like "1422"
    immediately followed by "Factory..." with just one space must come back
    as "1422", not "1422 F") — and capped at EXACTLY ref_len, no extra slack.
    A wider window here is what let a short value silently absorb whole
    unrelated words after it; the anchor-derivation tolerance elsewhere in
    this module is a different, still-intentional thing (finding where the
    anchor ends), and is unaffected by this.
    """
    raw = text[start: start + ref_len + 20]  # generous slice; rebuilt from whole tokens below

    out = ""
    for tok in raw.split():
        candidate = f"{out} {tok}".strip()
        if out and len(candidate) > ref_len:
            break
        out = candidate
        if len(out) >= ref_len:
            break
    return out


def _describe_char_diff(dist: int) -> str:
    """Plain-language version of an edit distance, for display to a technician
    who has no reason to know what "edit distance" means."""
    if dist == 0:
        return "matches exactly"
    return f"{dist} character{'s' if dist != 1 else ''} different from expected"


def _evaluate_fixed(candidate: str, expected: str):
    """Sticker/nameplate matching: whitespace-blind, at most 1 character wrong
    (substitution, insertion, or deletion) — a precise bar regardless of the
    value's length, not a fuzzy ratio that grows more permissive as the string
    gets longer."""
    cand = _strip_ws(candidate).lower()
    exp = _strip_ws(expected).lower()
    elen = len(exp)
    dist = _edit_distance(cand, exp)
    if dist <= 1:
        return True, _describe_char_diff(dist)
    # Candidate may be wider than expected (OCR trailing chars) — check prefix match
    if len(cand) > elen:
        prefix_dist = _edit_distance(cand[:elen], exp)
        if prefix_dist <= 1:
            return True, _describe_char_diff(prefix_dist) + " (ignoring extra trailing characters)"
    return False, _describe_char_diff(dist)


def _describe_shape_mismatch(shape: str, candidate: str) -> str:
    """Plain-language explanation of why a structural (Similar-type) check
    failed — a length mismatch (most common: OCR missed trailing characters)
    or a count of how many positions have the wrong character class, rather
    than a bare boolean."""
    bad = _shape_mismatch_count(shape, candidate)
    if bad is None:
        return f"expected {len(shape)} characters, only {len(candidate)} were read"
    return f"{bad} of {len(shape)} character{'s' if len(shape) != 1 else ''} don't match the expected format"


def _evaluate_similar(candidate: str, shape: str):
    """Structural check: the candidate must be the same length as the shape,
    with each position the right character class (digit where the example
    had a digit, alnum where it had a letter, exact literal for anything
    else). Exactly one mismatched position is tolerated — same policy as
    Fixed's edit-distance-1 allowance, since a single OCR misread (one digit
    read as a similar-looking letter, etc.) shouldn't fail an otherwise
    correct value. Two or more wrong positions, or a wrong length, is a real
    fail — not something to rescue further.

    Whitespace is stripped from the candidate first (shape is already
    whitespace-free, see _derive_shape) — an OCR read that happens to insert
    or drop a stray space (e.g. "16:29" vs "16: 29") shouldn't fail a
    structurally-correct value."""
    candidate = _strip_ws(candidate)
    mismatches = _shape_mismatch_count(shape, candidate)
    # Extraction window is sometimes wider than the value — try trimming to shape length
    if (mismatches is None or mismatches > 1) and shape and len(candidate) > len(shape):
        trimmed = candidate[:len(shape)]
        trimmed_mismatches = _shape_mismatch_count(shape, trimmed)
        if trimmed_mismatches is not None and (mismatches is None or trimmed_mismatches < mismatches):
            candidate, mismatches = trimmed, trimmed_mismatches
    if mismatches is not None and mismatches <= 1:
        return True, ("matches the expected format" if mismatches == 0
                      else "matches (1 character different, within tolerance)")
    return False, _describe_shape_mismatch(shape, candidate)


def _collapse_ocr_spaces(text: str) -> str:
    """Remove spaces that OCR inserted inside a number.
    "23.7 1" -> "23.71",  "0. 3" -> "0.3",  "1 2 3" -> "123"
    Only collapses where both neighbours are digits (or digit + decimal separator),
    so "23.7 NTU" is left untouched."""
    import re as _re
    prev = None
    result = text
    while result != prev:
        prev = result
        result = _re.sub(r"(\d[.,]?)\s+(\d)", r"\1\2", result)
    return result


def _place_decimal_by_range(raw: str, lo, hi) -> str:
    """Insert a decimal point at the position(s) implied by the range bounds.

    The number of integer digits in each bound determines which positions to try:
      [0.2, 0.9]  → both bounds have 1 integer digit → only try pos=1  ("023" → "0.23")
      [4, 20]     → 1 and 2 integer digits            → try pos=1, pos=2
      [235, 343]  → 3 integer digits each             → pos=3 (= no decimal, whole number)

    Returns `raw` unchanged if nothing fits or both bounds are None.
    """
    if "." in raw or (lo is None and hi is None):
        return raw

    def _in(val):
        if lo is not None and hi is not None:
            return lo <= val <= hi
        if lo is not None:
            return val >= lo
        return val <= hi

    def _int_digit_count(val):
        abs_val = abs(val)
        return len(str(int(abs_val))) if abs_val >= 1 else 1

    sign = ""
    digits = raw
    if digits and digits[0] in "+-":
        sign, digits = digits[0], digits[1:]
    if not digits:
        return raw

    # Leading-zero takes absolute priority: "03" → "0.3" always.
    # A display showing "03" means 0.something — meters never show leading zeros on integers.
    if len(digits) > 1 and digits[0] == "0":
        return sign + digits[0] + "." + digits[1:]

    lo_pos = _int_digit_count(lo) if lo is not None else None
    hi_pos = _int_digit_count(hi) if hi is not None else None
    min_pos = min(p for p in [lo_pos, hi_pos] if p is not None)
    max_pos = max(p for p in [lo_pos, hi_pos] if p is not None)

    for pos in range(min_pos, max_pos + 1):
        # pos >= len(digits) means the value is a whole number (no decimal needed)
        candidate = sign + digits if pos >= len(digits) else sign + digits[:pos] + "." + digits[pos:]
        try:
            if _in(float(candidate)):
                return candidate
        except ValueError:
            continue
    return raw


def _apply_decimal_fix(text: str, decimal_after: int) -> str:
    """
    Correct OCR decimal errors on the first numeric token in `text`.
    `decimal_after` = number of decimal places expected (digits AFTER the decimal).
    - Comma → dot always applied.
    - If decimal already present, leave it alone.
    - Otherwise insert "." so the last `decimal_after` digits become the decimal part:
        "162" with decimal_after=1 → "16.2"
        "42"  with decimal_after=1 → "4.2"
        "03"  with decimal_after=1 → "0.3"
      This is insertion from the RIGHT so values of any integer size work correctly
      within the same range (e.g. 4–20 mA: both "42"→"4.2" and "162"→"16.2").
    """
    def fix_number(m):
        val = m.group(0).replace(",", ".")
        if "." in val:
            return val
        # leading-zero heuristic: "023" → "0.23", "075" → "0.75"
        # a bare 0 with more digits means the decimal was dropped right after the 0
        sign = ""
        digits = val
        if digits and digits[0] in "+-":
            sign, digits = digits[0], digits[1:]
        if len(digits) > 1 and digits[0] == "0":
            return sign + digits[0] + "." + digits[1:]
        if decimal_after and len(val) > decimal_after:
            pos = len(val) - decimal_after
            return val[:pos] + "." + val[pos:]
        return val
    return re.sub(r"[-+]?\d+[.,]\d+|[-+]?\d+", fix_number, text, count=1)


def _evaluate_range(candidate: str, min_s: str, max_s: str, unit: str):
    """Returns (passed, found_value, reason). found_value is the number actually
    evaluated — the first numeric token extracted from the candidate — not the
    full candidate string (which may contain stray extra text, e.g. "23.7 1")."""
    num_text = candidate
    if unit:
        unit_pat = re.escape(unit.strip())
        num_text = re.sub(unit_pat, "", candidate, flags=re.IGNORECASE).strip()

    m = re.search(r"[-+]?\d+\.?\d*", num_text)
    if not m:
        return False, candidate, f"'{candidate}' isn't a number"

    num_str = m.group()
    try:
        num = float(num_str)
    except ValueError:
        return None, candidate, f"could not parse number from '{num_str}'"

    try:
        lo = float(min_s) if min_s not in (None, "") else None
        hi = float(max_s) if max_s not in (None, "") else None
    except ValueError:
        return None, candidate, "invalid min/max configuration"

    if lo is None and hi is None:
        return None, candidate, "no range bounds configured"

    if lo is not None and hi is not None:
        passed = lo <= num <= hi
        return passed, num_str, f"reading {num} is {'within' if passed else 'outside'} the expected range"
    if lo is not None:
        passed = num >= lo
        return passed, num_str, f"reading {num} is {'above' if passed else 'below'} the expected minimum"
    passed = num <= hi
    return passed, num_str, f"reading {num} is {'below' if passed else 'above'} the expected maximum"


def _evaluate_range_any(text: str, min_s: str, max_s: str, unit: str, decimal_after: int = 0):
    """
    Fully standalone Range rule (no anchor or suffix at all to key off) —
    test every number found anywhere against the configured bounds and pass if
    any one satisfies them. When decimal_after > 0, each candidate without a
    decimal is also tried with the decimal inserted from the right before
    comparing (e.g. "162" with decimal_after=1 → "16.2").
    Returns (passed, found, reason).
    """
    try:
        lo = float(min_s) if min_s not in (None, "") else None
        hi = float(max_s) if max_s not in (None, "") else None
    except ValueError:
        return None, None, "invalid min/max configuration"
    if lo is None and hi is None:
        return None, None, "no range bounds configured"

    num_text = text
    if unit:
        num_text = re.sub(re.escape(unit.strip()), "", text, flags=re.IGNORECASE)
    # Normalise comma-as-decimal-separator before splitting into numbers so
    # "4,2" is treated as a single token "4.2" rather than two tokens "4" "2".
    num_text = re.sub(r"(\d),(\d)", r"\1.\2", num_text)

    candidates = [m.group() for m in re.finditer(r"[-+]?\d+\.?\d*", num_text)]
    if not candidates:
        return False, text.strip(), "no number found anywhere in this photo"
    # Prefer candidates that already contain a decimal point — a directly read
    # decimal is more reliable than one inferred by range-based placement.
    candidates.sort(key=lambda c: ("." not in c))

    def _in_range(val):
        if lo is not None and hi is not None:
            return lo <= val <= hi
        if lo is not None:
            return val >= lo
        return val <= hi

    for raw in candidates:
        # range-guided decimal placement: try all positions, pick first in range;
        # fall back to decimal_after (positional) only when no range is configured
        if lo is not None or hi is not None:
            adjusted = _place_decimal_by_range(raw, lo, hi)
        elif decimal_after:
            adjusted = _apply_decimal_fix(raw, decimal_after)
        else:
            adjusted = raw.replace(",", ".")
        try:
            num = float(adjusted)
        except ValueError:
            continue
        if _in_range(num):
            suffix = f" (decimal corrected from '{raw}')" if adjusted != raw else ""
            return True, adjusted, f"reading {num} is within the expected range (checked {len(candidates)} number{'s' if len(candidates) != 1 else ''} found in this photo){suffix}"

    plural = "s" if len(candidates) != 1 else ""
    return False, ", ".join(candidates), f"none of the {len(candidates)} number{plural} found in this photo fall within the expected range"


def _find_standalone(text: str, rule: dict):
    """
    Sliding-window search for rules with no anchor. The window is always
    EXACTLY the expected value's (or shape's) length — no ± slack — so the
    matched span can never bleed into neighboring text; the similarity/shape
    thresholds below are what absorb real OCR character misreads, not window
    size.
    Returns (candidate, reason) or (None, reason).
    """
    rtype = rule.get("type", "fixed")

    # In every branch below: "no text at all detected" stays inconclusive
    # (OCR genuinely captured nothing — blank/failed capture, can't tell pass
    # from fail). But once there IS text, the closest/best candidate is always
    # surfaced and handed to the strict type-specific evaluator — even a very
    # poor match becomes a definite fail, not an inconclusive shrug, since OCR
    # clearly worked and simply found nothing resembling the expected value.

    if rtype == "fixed":
        expected = _strip_ws((rule.get("value") or "").strip())
        if not expected:
            return None, "no expected value configured"
        expected_lower = expected.lower()
        # Search on whitespace-stripped text: a window that happens to catch a
        # stray space would otherwise score artificially high once _sim strips
        # it internally (comparing against a shorter effective string) — see
        # module docstring for why spacing is treated as noise here.
        stripped_text = _strip_ws(text)
        if not stripped_text:
            return None, "no text detected in this capture"
        wlen = len(expected)
        if len(stripped_text) <= wlen:
            # Text shorter than the expected value — no full-length window
            # exists, so evaluate the whole thing as-is (edit distance against
            # a shorter string will correctly fail it).
            best_span = stripped_text
            best_dist = _edit_distance(stripped_text.lower(), expected_lower)
        else:
            best_dist, best_span = None, None
            for start in range(len(stripped_text) - wlen + 1):
                window = stripped_text[start: start + wlen]
                dist = _edit_distance(window.lower(), expected_lower)
                if best_dist is None or dist < best_dist:
                    best_dist, best_span = dist, window
                    if best_dist == 0:
                        break
        return best_span, f"closest match found ({_describe_char_diff(best_dist)})"

    elif rtype == "similar":
        value = (rule.get("value") or "").strip()
        shape = rule.get("shape") or _derive_shape(value)
        if not shape:
            return None, "no shape configured"
        if not text.strip():
            return None, "no text detected in this capture"
        # Search whitespace-stripped (shape is already whitespace-free, see
        # _derive_shape) — otherwise a stray inserted/dropped space (e.g. a
        # clock reading "16: 29" instead of "16:29") makes the true value a
        # different length than the shape and the search below can never
        # find it as a contiguous raw-text window, even though it's really
        # right there.
        stripped_text = _strip_ws(text)
        wlen = len(shape)
        if len(stripped_text) <= wlen:
            return stripped_text.strip(), "no span matching shape found in this photo"
        # Collect all windows that exactly match the shape, then rank by
        # textual similarity to the reference value so the closest candidate
        # wins — not whichever happens to appear first in reading order.
        shape_matches = []
        for start in range(len(stripped_text) - wlen + 1):
            window = stripped_text[start: start + wlen]
            if _shape_matches(shape, window):
                shape_matches.append(window)
        if shape_matches:
            if value and len(shape_matches) > 1:
                shape_matches.sort(key=lambda w: _sim(w, value), reverse=True)
            return shape_matches[0], "shape match"
        # No exact shape match anywhere. Rather than falling back to an
        # arbitrary prefix of the whole photo's text (which tells the
        # technician nothing — it could be a label the value doesn't even
        # sit near), pick whichever same-length window most closely
        # resembles the expected example textually. If the real value is
        # present but partially misread (or missing a trailing character
        # that breaks strict shape matching), this surfaces that near-miss
        # instead of an unrelated snippet.
        if value:
            best_score, best_span = -1.0, stripped_text[:wlen]
            for start in range(len(stripped_text) - wlen + 1):
                window = stripped_text[start: start + wlen]
                score = _sim(window, value)
                if score > best_score:
                    best_score, best_span = score, window
            return best_span, "no exact shape match found in this photo"
        return stripped_text[:wlen], "no exact shape match found in this photo"

    elif rtype == "range":
        if not text.strip():
            return None, "no text detected in this capture"
        # Prefer a number immediately followed by the suffix seen at config
        # time (e.g. a multimeter's own mode indicator "DC" right after its
        # reading) over just grabbing the first number anywhere — much more
        # precise if anything else in frame happens to show a number too.
        suffix = (rule.get("anchor_suffix") or "").strip()
        near_suffix = _find_number_near_suffix(text, suffix)
        if near_suffix:
            return near_suffix, f"number followed by '{suffix}' found"
        m = re.search(r"[-+]?\d+\.?\d*", text)
        if m:
            return m.group(), "first number found"
        # No number anywhere in the photo at all — still surface the text so
        # _evaluate_range fails it explicitly, rather than staying
        # inconclusive when OCR clearly detected text, just none of it numeric.
        return text.strip(), "no number found anywhere in this photo"

    return None, f"unknown type '{rtype}'"


def _find_number_near_suffix(text: str, suffix: str) -> str | None:
    """Search the full flattened text for a number immediately followed by
    something matching `suffix` (e.g. a multimeter's mode indicator "DC" right
    after its reading). Unlike the bare "first number anywhere" fallback, this
    only returns a match when the suffix text is actually present and
    adjacent — safe to use even for rules whose photo has several unrelated
    numbers in frame, since it doesn't fire on ambiguity alone."""
    suffix = suffix.strip()
    if not suffix:
        return None
    for m in re.finditer(r"[-+]?\d+\.?\d*", text):
        # Skip past separator punctuation between the number and the suffix
        # word (e.g. "7.25, DC" — the comma+space shouldn't count against it).
        tail = text[m.end(): m.end() + len(suffix) + 5].strip().lstrip(",;: ")
        if tail and _sim(tail[:len(suffix)], suffix) >= 0.7:
            return m.group()
    return None


def _find_sequential_pair(text: str, first: str, second: str, max_gap: int = 20) -> bool:
    """
    Bounded-gap fallback for a compound 2-chip Fixed/Similar label (e.g.
    "Chlorine" + "Inlet") when bbox geometry can't place the pair — one chip
    can occasionally fail to be detected clearly enough for reliable geometry
    even when it's ordinary printed text (glare, partial occlusion).

    Locates `first`, then requires `second` within `max_gap` characters after
    it in the flattened OCR text — a text-distance proxy for physical
    adjacency. Close enough to absorb incidental interposed content (a stray
    number, a short word) without matching two unrelated occurrences on
    opposite sides of a busy multi-label photo, which an unbounded "both words
    appear somewhere" check would risk.
    """
    end_pos, _score = _find_anchor_pos(text, first)
    if end_pos < 0:
        return False
    window = text[end_pos: end_pos + len(_strip_ws(second)) + max_gap]
    pos2, _score2 = _find_anchor_pos(window, second)
    return pos2 >= 0


def _evaluate_rule(rule: dict, combined: str, lines: list = None):
    """
    Returns dict: { passed: bool|None, found: str|None, reason: str }
    None = inconclusive.
    """
    anchor = (rule.get("anchor") or "").strip()
    rtype  = rule.get("type", "fixed")
    position_pair = rule.get("position_pair")

    # ── Locate value candidate ──
    anchor_end_pos = None  # track for before-anchor fallback
    if position_pair:
        # position_pair is only ever derived for Fixed rules (see
        # process_rules) — Range and Similar both resolve to a normal anchor
        # deterministically, so they never reach this branch.
        match = _find_position_pair_match(lines or [], position_pair, expected_text=rule.get("value"))
        if not match:
            # Geometry alone couldn't place the pair (e.g. a chip wasn't
            # detected clearly enough in this capture to derive reliable
            # geometry). Fall back to the two reference chips' own text
            # ("Chlorine" + "Inlet"), found within a bounded gap of each other
            # — a text-distance proxy for physical adjacency, tolerant of a
            # little interposed content but not of matching two unrelated
            # occurrences on opposite sides of a busy multi-label photo.
            fb_candidate = None
            extracted = rule.get("extracted_values") or []
            if len(extracted) == 2:
                chip_a = (extracted[0].get("text") or "").strip()
                chip_b = (extracted[1].get("text") or "").strip()
                if chip_a and chip_b and _find_sequential_pair(combined, chip_a, chip_b):
                    fb_candidate = f"{chip_a} {chip_b}".strip()
            if fb_candidate is None:
                return {"passed": None, "found": None,
                        "reason": "could not locate the two-field layout by relative position"}
            candidate = fb_candidate
        else:
            line_a, line_b = match
            candidate = f"{line_a.get('text', '')} {line_b.get('text', '')}".strip()
    elif anchor:
        end_pos, score = _find_anchor_pos(combined, anchor)
        if end_pos < 0:
            anchor_reason = ("ambiguous (multiple close matches)" if end_pos == -2
                              else f"not found (best similarity={score:.2f})")
            if rtype == "range":
                # A configured prefix label that's simply missing from this
                # capture is a stronger "something's off" signal than the
                # no-label-at-all case — stay inconclusive rather than
                # guessing at some other number in a busy photo.
                return {"passed": None, "found": None,
                        "reason": f"anchor '{anchor}' {anchor_reason}"}
            # Ambiguous anchor (multiple occurrences, e.g. "SR NO" appears on
            # both a flow-meter label and the actual serial number field): try
            # the value following EACH occurrence and return the first one that
            # passes evaluation. This avoids the standalone fallback picking up
            # an unrelated number that happens to match the format.
            if end_pos == -2:
                ref = rule.get("value") or rule.get("shape") or ""
                ref_len = len(ref) if ref else 20
                all_ends = _find_all_anchor_ends(combined, anchor)
                for try_end in all_ends:
                    try_cand = _extract_candidate(combined, try_end, ref_len)
                    if not try_cand:
                        continue
                    if rtype == "fixed":
                        expected = (rule.get("value") or "").strip()
                        p, r = _evaluate_fixed(try_cand, expected)
                    elif rtype == "similar":
                        value = (rule.get("value") or "").strip()
                        shape = rule.get("shape") or _derive_shape(value)
                        p, r = _evaluate_similar(try_cand, shape)
                    else:
                        p, r = False, "unsupported type for multi-anchor try"
                    if p:
                        return {"passed": True, "found": try_cand, "reason": r}
                # None of the occurrences produced a passing candidate — fall through
                # to standalone so at least something is reported.
            # The label is a locating aid, not something being verified itself
            # — if it can't be confidently placed (missing, or ambiguous with
            # several equally-good matches), don't give up yet. Fall back to
            # searching for the value on its own: a misread/duplicated label
            # shouldn't block a value that's still clearly readable elsewhere
            # in the text.
            fb_candidate, fb_reason = _find_standalone(combined, rule)
            if fb_candidate is None:
                return {"passed": None, "found": None,
                        "reason": f"anchor '{anchor}' {anchor_reason}; value not found either ({fb_reason})"}
            candidate = fb_candidate
        else:
            if rtype == "range":
                # No expected 'value' string to size the window by — use the
                # min/max bounds' own digit length instead, so the window is only
                # as wide as the number actually needs. Left at 20 (the old
                # default), a short reading like "1579" keeps absorbing whole
                # extra words after it ("1579 Temp. 2651 aTemp.") until it hits
                # that ceiling, since the window is far wider than the value.
                bound_lens = [len(str(b)) for b in (rule.get("min"), rule.get("max")) if b not in (None, "")]
                ref_len = max(bound_lens) if bound_lens else 6
            else:
                ref = rule.get("value") or rule.get("shape") or ""
                ref_len = len(ref) if ref else 20
            candidate = _extract_candidate(combined, end_pos, ref_len)
            anchor_end_pos = end_pos
            if not candidate:
                return {"passed": None, "found": None,
                        "reason": "anchor found but nothing follows it"}
    elif rtype == "range" and rule.get("anchor_suffix"):
        # Suffix-only anchor (e.g. a multimeter's "DC" mode indicator chip
        # selected after the reading chip) — search specifically for "number
        # immediately followed by the suffix" first, since that's the most
        # precise signal available. If the suffix genuinely isn't detected
        # this capture, fall back the same way as the other label-not-found
        # cases: test every number in the photo, pass if any satisfies bounds.
        suffix = rule.get("anchor_suffix")
        candidate = _find_number_near_suffix(combined, suffix)
        if candidate is None:
            passed, found, reason = _evaluate_range_any(
                combined, rule.get("min", ""), rule.get("max", ""), rule.get("unit", ""),
                decimal_after=rule.get("decimal_after") or 0,
            )
            return {"passed": passed, "found": found, "reason": reason}
    elif rtype == "range":
        # Fully standalone Range rule — no anchor or suffix at all to key off,
        # so there's no way to identify a single "right" number ahead of time.
        # Test every number found anywhere in the photo and pass if any one
        # satisfies the configured bounds, rather than committing to just the
        # first number encountered (which risks a false fail if something
        # unrelated happens to appear earlier in reading order).
        passed, found, reason = _evaluate_range_any(
            combined, rule.get("min", ""), rule.get("max", ""), rule.get("unit", ""),
            decimal_after=rule.get("decimal_after") or 0,
        )
        return {"passed": passed, "found": found, "reason": reason}
    else:
        # Standalone — sliding window search across full text
        candidate, reason = _find_standalone(combined, rule)
        if candidate is None:
            return {"passed": None, "found": None, "reason": reason}

    # ── Evaluate by type ──
    decimal_after = rule.get("decimal_after") or 0

    def _eval(cand):
        """Returns (passed, found, reason). found is the value actually evaluated
        — for range rules this is the extracted number, not the full candidate."""
        if rtype == "fixed":
            expected = (rule.get("value") or "").strip()
            if not expected:
                return None, cand, "no expected value configured"
            passed, reason = _evaluate_fixed(cand, expected)
            return passed, cand, reason
        if rtype == "similar":
            value = (rule.get("value") or "").strip()
            shape = rule.get("shape") or _derive_shape(value)
            if not value and not shape:
                return None, cand, "no value/shape configured"
            passed, reason = _evaluate_similar(cand, shape)
            return passed, cand, reason
        if rtype == "range":
            collapsed = _collapse_ocr_spaces(cand)
            try:
                _lo = float(rule["min"]) if rule.get("min") not in (None, "") else None
                _hi = float(rule["max"]) if rule.get("max") not in (None, "") else None
            except (ValueError, KeyError):
                _lo = _hi = None
            if _lo is not None or _hi is not None:
                adjusted = _place_decimal_by_range(collapsed, _lo, _hi)
            elif decimal_after:
                adjusted = _apply_decimal_fix(collapsed, decimal_after)
            else:
                adjusted = collapsed.replace(",", ".")
            return _evaluate_range(adjusted, rule.get("min", ""), rule.get("max", ""), rule.get("unit", ""))
        return None, cand, f"unknown type '{rtype}'"

    passed, found, reason = _eval(candidate)
    if passed is None:
        return {"passed": None, "found": found, "reason": reason}

    # ── Full-text fallback for non-standard label layouts (anchor path only) ──
    # When the label is a 2-column layout (value column to the LEFT of label
    # column), the anchor appears AFTER the value in OCR reading order.
    # A narrow before-window won't reach it; scanning the full text will.
    if not passed and anchor_end_pos is not None:
        fb_cand, _ = _find_standalone(combined, rule)
        if fb_cand and fb_cand != candidate:
            passed_fb, fb_found, reason_fb = _eval(fb_cand)
            if passed_fb:
                return {"passed": True, "found": fb_found, "reason": reason_fb + " (layout fallback)"}

    return {"passed": passed, "found": found, "reason": reason}


def _expected_display(rule: dict) -> str:
    """Human-readable expected value/spec for a rule, shown alongside its result
    so a failed/inconclusive check tells the technician what it was actually
    checking against, not just what was found."""
    if rule.get("type") == "range":
        lo, hi, unit = rule.get("min", ""), rule.get("max", ""), (rule.get("unit") or "").strip()
        if lo not in (None, "") and hi not in (None, ""):
            bounds = f"{lo}–{hi}"
        elif lo not in (None, ""):
            bounds = f"≥{lo}"
        else:
            bounds = f"≤{hi}"
        return f"{bounds} {unit}".strip()
    return (rule.get("value") or "").strip()


async def validate_rules(rules: list, image_base64: str, screen_detection: bool = True, step_variables: dict = None) -> dict:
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

    ocr = await extract_text_from_base64(image_base64, skip_screen_detection=not screen_detection)
    if ocr.get("error"):
        return {
            "passed": None,
            "results": [],
            "inconclusive_count": len(rules),
            "combined_text": "",
            "error": ocr["error"],
        }

    combined = ocr.get("full_text", "")
    lines = ocr.get("lines", [])
    results = []

    sv = step_variables or {}
    for rule in rules:
        # For dynamic rules, substitute the tester-provided value before evaluation
        if rule.get("type") == "dynamic":
            var_name = (rule.get("value") or "").strip()
            runtime_val = sv.get(var_name, "")
            if not runtime_val:
                eval_result = {"passed": None, "found": None,
                               "reason": f"dynamic variable '{var_name}' not provided at test start"}
                results.append({
                    "rule_id": rule.get("id"), "label": rule.get("label"),
                    "type": rule.get("type"), "expected": f"{{{{{var_name}}}}}",
                    **eval_result,
                })
                continue
            # Evaluate as a similar rule with the runtime value
            runtime_rule = {**rule, "type": "similar", "value": runtime_val}
            eval_result = _evaluate_rule(runtime_rule, combined, lines)
        else:
            eval_result = _evaluate_rule(rule, combined, lines)
        results.append({
            "rule_id":  rule.get("id"),
            "label":    rule.get("label"),
            "type":     rule.get("type"),
            "expected": _expected_display(rule),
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
        "screens_found":      ocr.get("screens_found"),
    }
