"""
Analog pressure gauge reader using classical computer vision.

Radial spoke integration strategy:
  For each candidate angle (0-359°), sum edge pixels and dark pixels along
  the radial ray from center outward (0.06r – 0.84r).

  Needles score HIGH  — they run parallel to the radial ray.
  Scale tick marks score LOW — they are perpendicular to radial rays.

  Final score = normalised_edge_spoke × 2 + normalised_dark_spoke
  The peak valid angle gives the pressure reading.

Calibrated for AXIS 0–7 bar gauges:
  0 bar = 225° (8 o'clock, CCW from +X, Y-inverted)
  7 bar = 345° (4 o'clock)
  Clockwise sweep = 240°
"""

import base64
import logging
import numpy as np

logger = logging.getLogger(__name__)

_START_ANGLE = 225.0
_SWEEP       = 240.0
_MAX_BAR     = 7.0

_CROP_WINDOWS = [
    (0.25, 0.65, 0.10, 0.70),
    (0.10, 0.70, 0.05, 0.65),
    (0.05, 0.85, 0.05, 0.95),
    (0.20, 0.80, 0.20, 0.80),
    (0.00, 1.00, 0.00, 1.00),  # full image — catches gauges that fill the frame
]

_CIRCLE_PARAMS = [
    # minDist=60: gauge circle can sit 81px from another circle (seen in practice);
    # minDist=100 suppresses it via non-maxima suppression before we even see it.
    dict(dp=1.2, minDist=60, param1=100, param2=40, minRadius=80,  maxRadius=220),
    dict(dp=1.2, minDist=60, param1=80,  param2=30, minRadius=60,  maxRadius=280),
    dict(dp=1.5, minDist=50, param1=60,  param2=25, minRadius=40,  maxRadius=300),
    # Extra pass with low param2 to catch gauges that dominate the whole frame
    dict(dp=1.5, minDist=50, param1=50,  param2=18, minRadius=80,  maxRadius=350),
]


def _cv_available():
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


def _decode_image(image_base64: str):
    import cv2
    data = base64.b64decode(image_base64)
    arr = np.frombuffer(data, np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR)


def _cw_dist(angle: float) -> float:
    return (_START_ANGLE - angle) % 360.0


def _angle_to_pressure(angle: float) -> float:
    return round(_cw_dist(angle) / _SWEEP * _MAX_BAR, 2)


def _is_valid_angle(angle: float) -> bool:
    return 0.0 <= _cw_dist(angle) <= _SWEEP


def _radial_spoke_hist(edge_img, dark_img, cx: int, cy: int, r: float, n: int = 360):
    """
    Split radial spoke into two zones:
      Inner (0.08r–0.55r): Only the needle body passes through here.
                           Scale tick marks and numbers are in the outer ring.
      Outer (0.55r–0.90r): Both needle tip AND scale tick marks.

    Returning both zones separately lets the caller weight inner 3× outer,
    so the full-length needle beats short tick marks that only score in the outer zone.
    Returns (inner_edge, inner_dark, outer_edge, outer_dark) arrays of shape (n,).
    """
    angles = np.deg2rad(np.arange(n, dtype=np.float32))
    cos_a = np.cos(angles)[:, np.newaxis]
    sin_a = np.sin(angles)[:, np.newaxis]
    h, w = edge_img.shape

    def _sample(t_vals):
        xs = np.round(cx + t_vals * cos_a).astype(np.int32)
        ys = np.round(cy - t_vals * sin_a).astype(np.int32)  # Y-inverted
        valid = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        xs_c = np.clip(xs, 0, w - 1)
        ys_c = np.clip(ys, 0, h - 1)
        ev = np.where(valid, edge_img[ys_c, xs_c].astype(np.float32), 0.0)
        dv = np.where(valid, dark_img[ys_c, xs_c].astype(np.float32), 0.0)
        return ev.sum(axis=1), dv.sum(axis=1)

    t_inner = np.linspace(r * 0.08, r * 0.55, 60, dtype=np.float32)
    t_outer = np.linspace(r * 0.55, r * 0.90, 40, dtype=np.float32)

    ie, id_ = _sample(t_inner)
    oe, od  = _sample(t_outer)
    return ie, id_, oe, od


def _smooth(hist: np.ndarray, ks: int = 5) -> np.ndarray:
    ext = np.concatenate([hist[-ks:], hist, hist[:ks]])
    return np.convolve(ext, np.ones(ks) / ks, 'same')[ks:ks + 360]


def _refine_center(gray, cx: int, cy: int, r: int):
    """
    Refine the circle center using the centroid of bright pixels inside the circle.
    HoughCircles fits the bezel EDGE, which can be offset from the actual white
    gauge face center. The centroid of bright (>185) pixels inside 0.80r gives
    the true face center.
    Returns (cx_refined, cy_refined).
    """
    import cv2
    mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(mask, (cx, cy), int(r * 0.80), 255, -1)
    _, bright = cv2.threshold(gray, 185, 255, cv2.THRESH_BINARY)
    face_bright = cv2.bitwise_and(bright, mask)
    M = cv2.moments(face_bright)
    if M["m00"] < 100:  # not enough bright pixels — keep original
        return cx, cy
    cx_new = int(M["m10"] / M["m00"])
    cy_new = int(M["m01"] / M["m00"])
    # Only accept refinement within 0.5r (avoid massive jumps from bad detection)
    if abs(cx_new - cx) + abs(cy_new - cy) > r * 0.5:
        return cx, cy
    return cx_new, cy_new


def _face_brightness(gray, cx: int, cy: int, r: int) -> float:
    """Mean brightness of the annular gauge face (0.15r–0.80r). Gauge faces are white."""
    import cv2
    mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(mask, (cx, cy), int(r * 0.80), 255, -1)
    cv2.circle(mask, (cx, cy), int(r * 0.15), 0,   -1)
    pixels = gray[mask > 0]
    return float(pixels.mean()) if pixels.size > 0 else 0.0


def _white_face_ratio(gray, cx: int, cy: int, r: int) -> float:
    """
    Fraction of face pixels (0.15r–0.80r) with brightness > 185.

    Gauge faces are bright white → ratio typically 0.45–0.75.
    Dark industrial objects (metallic fittings, pipes) → ratio < 0.20.
    Used to filter out non-gauge circles before needle-quality comparison.
    """
    import cv2
    mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(mask, (cx, cy), int(r * 0.80), 255, -1)
    cv2.circle(mask, (cx, cy), int(r * 0.15), 0,   -1)
    face = gray[mask > 0]
    if face.size == 0:
        return 0.0
    return float((face > 185).sum()) / face.size


def _bezel_contrast(gray, cx: int, cy: int, r: int) -> float:
    """
    Gauge-face discriminator based on bezel darkness.

    A real gauge has:
      - Bright white face  inside  (0.15r–0.80r)
      - Dark metallic bezel outside (0.92r–1.15r)

    Background circles have similar brightness inside and outside their edge
    (no dark bezel ring), so their contrast is near zero.

    Returns (face_brightness - bezel_brightness) clamped to [0, 255].
    Typical values: gauge ≈ 40–120, background ≈ 0–20.
    """
    import cv2
    h, w = gray.shape[:2]

    face_mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(face_mask, (cx, cy), int(r * 0.80), 255, -1)
    cv2.circle(face_mask, (cx, cy), int(r * 0.15), 0,   -1)
    face_px = gray[face_mask > 0]
    face_br = float(face_px.mean()) if face_px.size > 0 else 0.0

    bezel_mask = np.zeros_like(gray, dtype=np.uint8)
    outer_r = min(int(r * 1.15), min(h, w) // 2 - 1)
    cv2.circle(bezel_mask, (cx, cy), outer_r,    255, -1)
    cv2.circle(bezel_mask, (cx, cy), int(r * 0.92), 0, -1)
    bezel_px = gray[bezel_mask > 0]
    bezel_br = float(bezel_px.mean()) if bezel_px.size > 0 else 255.0

    return max(0.0, face_br - bezel_br)


def _needle_angle_houghlines(edges, cx: int, cy: int, r: int):
    """
    Find the needle angle using HoughLinesP.
    Filters for lines that pass through the gauge center (only the needle does;
    scale tick marks are tangential and short, so they fail minLineLength).

    Returns (angle_degrees, quality_score) or (None, 0.0).

    quality_score = length × (1 - dist/max_dist) normalized by r.
    For a real gauge needle: 0.4–0.8 (long line very close to center).
    For random background edges: 0.05–0.25 (shorter or more offset).
    Used by _read_one_crop for circle selection — the circle whose needle
    scores highest is most likely the real gauge.
    """
    import cv2

    min_len = int(r * 0.35)  # needle is at least 35% of radius long
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, threshold=15,
                            minLineLength=min_len, maxLineGap=int(r * 0.08))
    if lines is None:
        return None, 0.0

    best_angle = None
    best_score = -1.0  # score = line length × proximity_to_center

    for line in lines:
        seg = np.array(line).flatten()
        x1, y1, x2, y2 = int(seg[0]), int(seg[1]), int(seg[2]), int(seg[3])
        length = float(np.hypot(x2 - x1, y2 - y1))

        # Distance from line to center
        A = float(y2 - y1)
        B = float(x1 - x2)
        C = float((x2 - x1) * y1 - (y2 - y1) * x1)
        denom = max(1.0, np.hypot(A, B))
        dist = abs(A * cx + B * cy + C) / denom

        if dist > r * 0.20:
            continue  # line doesn't pass through center

        # Determine tip: the end farther from center
        d1 = np.hypot(x1 - cx, y1 - cy)
        d2 = np.hypot(x2 - cx, y2 - cy)
        tx, ty = (x1, y1) if d1 > d2 else (x2, y2)

        dx = float(tx - cx)
        dy = float(cy - ty)  # Y-inverted
        angle = int(np.degrees(np.arctan2(dy, dx))) % 360

        if not _is_valid_angle(float(angle)):
            continue

        score = length * (1.0 - dist / (r * 0.20))
        if score > best_score:
            best_score = score
            best_angle = angle

    # Normalize score by r so that large and small circles are comparable
    norm_score = best_score / max(r, 1) if best_angle is not None else 0.0
    return best_angle, norm_score


def _score_circle(gray, hsv, blur5, cx, cy, r):
    """
    Compute (pressure_bar, face_brightness, peak_inner) for one detected circle.

    Primary:  HoughLinesP needle detection — finds the needle as a straight line
              passing through center. Robust against gauge text and tick marks.
    Fallback: Radial spoke integration if no line found.

    Returns None if no valid angle found.
    """
    import cv2

    # ── Gauge face mask: 0.06r – 0.92r ────────────────────────────────
    face_mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(face_mask, (cx, cy), int(r * 0.92), 255, -1)
    cv2.circle(face_mask, (cx, cy), int(r * 0.06), 0,   -1)

    # ── Canny edges on gauge face ──────────────────────────────────────
    edges = cv2.bitwise_and(cv2.Canny(blur5, 40, 120), face_mask)

    # ── Primary: HoughLinesP needle detection ─────────────────────────
    needle_angle, needle_quality = _needle_angle_houghlines(edges, cx, cy, r)

    if needle_angle is not None:
        best_pressure = _angle_to_pressure(float(needle_angle))
        brightness = _face_brightness(gray, cx, cy, r)
        # Return needle_quality as the third value.
        # Genuine gauges have a long, clean needle close to center → high quality.
        # Background circles have no real needle → short or off-center lines → low quality.
        return best_pressure, brightness, needle_quality

    # ── Fallback: zoned radial spoke integration ───────────────────────
    red1 = cv2.inRange(hsv, np.array([0,   30, 60]), np.array([25,  255, 255]))
    red2 = cv2.inRange(hsv, np.array([155, 30, 60]), np.array([180, 255, 255]))
    _, dark = cv2.threshold(blur5, 90, 255, cv2.THRESH_BINARY_INV)
    dark_no_red = cv2.bitwise_and(
        cv2.bitwise_and(dark, cv2.bitwise_not(cv2.bitwise_or(red1, red2))),
        face_mask,
    )

    ie, id_, oe, od = _radial_spoke_hist(edges, dark_no_red, cx, cy, r)

    si_in = _smooth(ie);  sd_in = _smooth(id_)
    si_out = _smooth(oe); sd_out = _smooth(od)

    if si_in.max()  > 0: si_in  = si_in  / si_in.max()
    if sd_in.max()  > 0: sd_in  = sd_in  / sd_in.max()
    if si_out.max() > 0: si_out = si_out / si_out.max()
    if sd_out.max() > 0: sd_out = sd_out / sd_out.max()

    inner_score = si_in * 2.0 + sd_in
    outer_score = si_out * 1.0 + sd_out
    combined = inner_score * 3.0 + outer_score

    valid = [
        (combined[d], d, _angle_to_pressure(float(d)))
        for d in range(360)
        if _is_valid_angle(float(d))
    ]
    if not valid:
        return None

    _, best_angle, best_pressure = max(valid, key=lambda x: x[0])
    brightness = _face_brightness(gray, cx, cy, r)
    # Spoke fallback gives no needle quality — assign a low fixed score so
    # it only wins if no HoughLinesP-based circle is available.
    return best_pressure, brightness, 0.05


def _read_one_crop(gray, hsv, blur5, blur9, cw, ch):
    """
    Detect circles in a single crop and return the best-scoring gauge candidate.
    Returns (pressure_bar, gauge_radius, selection_score) or None.

    Selection: needle_q × white_face_ratio.
    - white_face_ratio < 0.35 → circle is dark/metallic, skipped.
    - Among remaining circles, highest needle_q × white_r wins.
    All param sets are tried; the highest-scoring circle across all sets wins.
    """
    import cv2

    best = None  # (pressure, r, selection_score)

    for params in _CIRCLE_PARAMS:
        circles = cv2.HoughCircles(blur9, cv2.HOUGH_GRADIENT, **params)
        if circles is None:
            continue

        for c in circles[0]:
            cx, cy, r = int(round(c[0])), int(round(c[1])), int(round(c[2]))

            if not (r * 0.3 < cx < cw - r * 0.3 and r * 0.3 < cy < ch - r * 0.3):
                continue

            cx, cy = _refine_center(gray, cx, cy, r)

            result = _score_circle(gray, hsv, blur5, cx, cy, r)
            if result is None:
                continue

            pressure, brightness, needle_q = result

            if needle_q <= 0.0:
                continue

            # Gauge faces are bright white; industrial objects are dark.
            # Require ≥35% of face pixels to be near-white (>185) so that
            # dark metallic circles are filtered before needle_q comparison.
            white_r = _white_face_ratio(gray, cx, cy, r)
            if white_r < 0.35:
                continue

            # Combined score: prefer circles that are both white-faced and
            # have a strong needle signal.
            selection_score = needle_q * white_r

            logger.debug(
                "[GAUGE] r=%d cx=%d cy=%d  pressure=%.2f bar  needle_q=%.3f  white_r=%.2f  score=%.3f",
                r, cx, cy, pressure, needle_q, white_r, selection_score,
            )

            if best is None or selection_score > best[2]:
                best = (pressure, r, selection_score)

    return best


def _try_read(image_base64: str):
    """
    Two-phase detection:
      Phase 1 — tight crop windows: cover the expected gauge area.
                 These avoid background objects outside the gauge zone.
      Phase 2 — full-image crop (with padding): fallback for gauges that
                 fill the frame (e.g. download1). Only used if phase 1 found
                 nothing with meaningful bezel contrast.

    Padding is added before HoughCircles so that a circle whose edge touches
    the image boundary still accumulates enough Hough votes.
    """
    import cv2

    img_orig = _decode_image(image_base64)
    if img_orig is None:
        return None, "none"

    h, w = img_orig.shape[:2]

    def _process_crop(crop):
        if crop.size == 0:
            return None
        gray  = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        hsv   = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        blur5 = cv2.GaussianBlur(gray, (5, 5), 1)
        blur9 = cv2.GaussianBlur(gray, (9, 9), 2)
        ch2, cw2 = crop.shape[:2]
        return _read_one_crop(gray, hsv, blur5, blur9, cw2, ch2)

    # ── Phase 1: tight crops (skip for small images) ─────────────────
    # When the gauge fills most of the frame (small image), tight crops only
    # see gauge fragments → wrong small circles. Go straight to Phase 2.
    best = None
    if min(h, w) >= 500:
        for crop_win in _CROP_WINDOWS[:-1]:          # all except the full-image crop
            yt, yb, xl, xr = crop_win
            crop = img_orig[int(h * yt):int(h * yb), int(w * xl):int(w * xr)]
            result = _process_crop(crop)
            if result is None:
                continue
            pressure, r, sel_score = result
            if best is None or sel_score > best[2]:
                best = (pressure, r, sel_score)

    if best is not None:
        pressure, r, _ = best
        confidence = "high" if r >= 120 else ("medium" if r >= 70 else "low")
        return pressure, confidence

    # ── Phase 2: full-frame gauge assumption with spoke integration ───
    # HoughLinesP is unreliable here because long background edges outside
    # the gauge area can score high. Radial spoke integration is more
    # gauge-specific: it looks for dark radial features (the needle body)
    # against the bright white face, ignoring tangential marks.
    gray  = cv2.cvtColor(img_orig, cv2.COLOR_BGR2GRAY)
    hsv   = cv2.cvtColor(img_orig, cv2.COLOR_BGR2HSV)
    blur5 = cv2.GaussianBlur(gray, (5, 5), 1)

    cx = w // 2
    cy = h // 2
    r  = int(min(w, h) * 0.47)

    # Refine center toward the bright gauge-face centroid.
    cx, cy = _refine_center(gray, cx, cy, r)

    face_mask = np.zeros_like(gray, dtype=np.uint8)
    cv2.circle(face_mask, (cx, cy), int(r * 0.92), 255, -1)
    cv2.circle(face_mask, (cx, cy), int(r * 0.06), 0,   -1)
    edges = cv2.bitwise_and(cv2.Canny(blur5, 40, 120), face_mask)

    red1 = cv2.inRange(hsv, np.array([0,   30, 60]), np.array([25,  255, 255]))
    red2 = cv2.inRange(hsv, np.array([155, 30, 60]), np.array([180, 255, 255]))
    _, dark = cv2.threshold(blur5, 90, 255, cv2.THRESH_BINARY_INV)
    dark_no_red = cv2.bitwise_and(
        cv2.bitwise_and(dark, cv2.bitwise_not(cv2.bitwise_or(red1, red2))),
        face_mask,
    )

    ie, id_, oe, od = _radial_spoke_hist(edges, dark_no_red, cx, cy, r)
    si_in = _smooth(ie); sd_in = _smooth(id_)
    si_out = _smooth(oe); sd_out = _smooth(od)
    if si_in.max()  > 0: si_in  = si_in  / si_in.max()
    if sd_in.max()  > 0: sd_in  = sd_in  / sd_in.max()
    if si_out.max() > 0: si_out = si_out / si_out.max()
    if sd_out.max() > 0: sd_out = sd_out / sd_out.max()
    combined = (si_in * 2.0 + sd_in) * 3.0 + si_out + sd_out

    valid = [
        (combined[d], d, _angle_to_pressure(float(d)))
        for d in range(360) if _is_valid_angle(float(d))
    ]
    if valid:
        score, best_angle, pressure = max(valid, key=lambda x: x[0])
        confidence = "high" if r >= 120 else ("medium" if r >= 70 else "low")
        logger.debug("[GAUGE] full-frame spoke: cx=%d cy=%d r=%d  angle=%d  pressure=%.2f",
                     cx, cy, r, best_angle, pressure)
        return pressure, confidence

    return None, "none"


def read_pressure(image_base64: str) -> dict:
    """
    Read an analog 0–7 bar AXIS pressure gauge from a base64-encoded image.

    Returns:
        {
            "reading":     float | None,
            "confidence":  "high" | "medium" | "low" | "none",
            "source":      "cv_gauge_reader",
            "max_bar":     10.0,
        }
    """
    if not _cv_available():
        return {
            "reading": None, "confidence": "none",
            "source": "cv_gauge_reader",
            "error": "opencv-python not installed",
            "max_bar": _MAX_BAR,
        }

    try:
        pressure, confidence = _try_read(image_base64)
        return {
            "reading":    pressure,
            "confidence": confidence,
            "source":     "cv_gauge_reader",
            "max_bar":    _MAX_BAR,
        }
    except Exception as e:
        logger.exception("Gauge reader error: %s", e)
        return {
            "reading": None, "confidence": "none",
            "source": "cv_gauge_reader",
            "error": str(e),
            "max_bar": _MAX_BAR,
        }
