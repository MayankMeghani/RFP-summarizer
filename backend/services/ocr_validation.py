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
    """Remove all whitespace. PaddleOCR is inconsistent about inserting spaces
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


def _split_range(combined: str) -> tuple:
    """
    Anchor derivation for Range rules: find the LAST number anywhere in the
    chip's own text; everything before it is the (prefix) anchor, everything
    after it is a suffix — e.g. a mode indicator a multimeter shows right
    next to its reading ("6.90, DC" -> suffix "DC"), or the unit itself
    ("1579 mV" -> suffix "mV"). Returns (anchor, suffix).

    This is deliberately not "strip the unit, then strip trailing digits" —
    that only works if the number is the very last thing in the string. A
    reading with any trailing content after the number would leave that
    suffix unstripped and the whole string would wrongly become the anchor,
    including the number itself (which changes every test). Locating the
    number directly by regex works regardless of what follows it.

    The suffix is kept (not discarded) because when there's no prefix anchor
    at all (a bare standalone reading like "6.90, DC"), it gives the test-time
    standalone search something to locate the right number BY — "the number
    followed by DC" — instead of blindly grabbing the first number anywhere
    in the whole photo, which can be wrong if anything else in frame shows a
    number too.
    """
    text = combined.strip()
    if not text:
        return "", ""
    matches = list(re.finditer(r"[-+]?\d+\.?\d*", text))
    if not matches:
        return text, ""
    last = matches[-1]
    anchor = text[:last.start()].strip()
    suffix = text[last.end():].strip(" ,;:")
    return anchor, suffix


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
    A 2-chip rule whose anchor comes back empty (neither chip is a label for
    the other — both chips together ARE the value) also gets a 'position_pair'
    geometry, since text adjacency can't reliably locate a compound value in a
    photo with multiple separate label groups (see module docstring).
    Called when a step is created or updated.
    Idempotent — safe to re-run.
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
            anchor, _ = _split_fixed(combined, r.get("value", ""))
            r["anchor"] = anchor

        elif rtype == "range":
            anchor, suffix = _split_range(combined)
            r["anchor"] = anchor
            if suffix:
                r["anchor_suffix"] = suffix

        elif rtype == "similar":
            anchor, shape = _split_similar(combined, r.get("value", ""))
            r["anchor"] = anchor
            r["shape"] = shape

        if (len(extracted) == 2 and not r.get("anchor")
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
    Sliding-window search for rules with no anchor. The window is always
    EXACTLY the expected value's (or shape's) length — no ± slack — so the
    matched span can never bleed into neighboring text; the similarity/shape
    thresholds below are what absorb real OCR character misreads, not window
    size.
    Returns (candidate, reason) or (None, reason).
    """
    rtype = rule.get("type", "fixed")

    if rtype == "fixed":
        expected = _strip_ws((rule.get("value") or "").strip())
        if not expected:
            return None, "no expected value configured"
        # Search on whitespace-stripped text: a window that happens to catch a
        # stray space would otherwise score artificially high once _sim strips
        # it internally (comparing against a shorter effective string) — see
        # module docstring for why spacing is treated as noise here.
        stripped_text = _strip_ws(text)
        wlen = len(expected)
        best_score, best_span = 0.0, None
        for start in range(len(stripped_text) - wlen + 1):
            window = stripped_text[start: start + wlen]
            score  = _sim(window, expected)
            if score > best_score:
                best_score, best_span = score, window
        if best_score < 0.75:
            return None, f"'{expected}' not found in text (best similarity={best_score:.2f})"
        return best_span, f"sliding window match (similarity={best_score:.2f})"

    elif rtype == "similar":
        value = (rule.get("value") or "").strip()
        shape = rule.get("shape") or _derive_shape(value)
        wlen  = len(shape)
        # Exact shape match first
        for start in range(len(text) - wlen + 1):
            candidate = text[start: start + wlen]
            if _shape_matches(shape, candidate):
                return candidate, "shape match"
        # Fuzzy fallback
        best_score, best_span = 0.0, None
        for start in range(len(text) - wlen + 1):
            window = text[start: start + wlen]
            score  = _sim(window, value)
            if score > best_score:
                best_score, best_span = score, window
        if best_score < 0.60:
            return None, f"no span matching shape '{shape}' found (best similarity={best_score:.2f})"
        return best_span, f"fuzzy shape match (similarity={best_score:.2f})"

    elif rtype == "range":
        # Prefer a number immediately followed by the suffix seen at config
        # time (e.g. a multimeter's own mode indicator "DC" right after its
        # reading) over just grabbing the first number anywhere — much more
        # precise if anything else in frame happens to show a number too.
        suffix = (rule.get("anchor_suffix") or "").strip()
        if suffix:
            for m in re.finditer(r"[-+]?\d+\.?\d*", text):
                # Skip past separator punctuation between the number and the
                # suffix word (e.g. "7.25, DC" — the comma+space shouldn't
                # count against the match).
                tail = text[m.end(): m.end() + len(suffix) + 5].strip().lstrip(",;: ")
                if tail and _sim(tail[:len(suffix)], suffix) >= 0.7:
                    return m.group(), f"number followed by '{suffix}' found"
        m = re.search(r"[-+]?\d+\.?\d*", text)
        if not m:
            return None, "no number found in text"
        return m.group(), "first number found"

    return None, f"unknown type '{rtype}'"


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
        # Range rules have no fixed "value" to disambiguate with (the number
        # is what's being read, it's expected to change) — use the constant
        # suffix/unit instead (e.g. a multimeter's "DC" mode indicator).
        text_hint = rule.get("anchor_suffix") or rule.get("unit") if rtype == "range" else rule.get("value")
        match = _find_position_pair_match(lines or [], position_pair, expected_text=text_hint)
        if not match:
            return {"passed": None, "found": None,
                    "reason": "could not locate the two-field layout by relative position"}
        line_a, line_b = match
        candidate = f"{line_a.get('text', '')} {line_b.get('text', '')}".strip()
    elif anchor:
        end_pos, score = _find_anchor_pos(combined, anchor)
        if end_pos < 0:
            # The label is a locating aid, not something being verified itself
            # — if it can't be confidently placed (missing, or ambiguous with
            # several equally-good matches), don't give up yet. Fall back to
            # searching for the value on its own: a misread/duplicated label
            # shouldn't block a value that's still clearly readable elsewhere
            # in the text.
            fb_candidate, fb_reason = _find_standalone(combined, rule)
            if fb_candidate is None:
                anchor_reason = ("ambiguous (multiple close matches)" if end_pos == -2
                                  else f"not found (best similarity={score:.2f})")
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

    # ── Full-text fallback for non-standard label layouts (anchor path only) ──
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
    lines = ocr.get("lines", [])
    results = []

    for rule in rules:
        eval_result = _evaluate_rule(rule, combined, lines)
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
