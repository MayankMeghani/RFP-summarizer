# VerifyPro Axis — Custom Rules Guide

## What Are Custom Rules?

Custom Rules are free-text instructions in the **Product → Tolerance Configuration** that give the AI product-specific knowledge. They tell the AI things that don't fit into the standard dropdown settings (defect sensitivity, OCR mode, etc.).

The AI reads these rules before every verification step and applies them alongside the step-specific instructions.

---

## Where to Set Custom Rules

1. Go to **Products** page
2. Click **Edit** on a product
3. Scroll to **AI Tolerance Configuration**
4. Find the **Custom Rules** text area at the bottom
5. Type your rules in plain English
6. Click **Update**

Rules apply to ALL verification steps for that product.

---

## How to Write Good Custom Rules

### Do:
- Be specific: "Minimum firmware version S.V. 4.0.0" not "firmware should be recent"
- Use numbers: "flow above 20 LPH" not "flow should be adequate"
- Name components exactly: "BRIX ABSC controller" not "the controller"
- Mention exceptions: "For single-channel: ignore pH and Turbidity"
- State what to accept AND what to reject

### Don't:
- Write generic instructions the AI already knows ("check for defects")
- Contradict the step descriptions
- Write more than 500 words — keep it focused

---

## Examples by Product Type

### Water Analyzer — Single Channel (Chlorine Only)

```
SINGLE CHANNEL CONFIGURATION:
- Only chlorine sensor installed. Do NOT require pH or Turbidity sensors.
- 4-20mA: check ONLY chlorine output channel. Ignore other channels.
- Calibration: verify chlorine low (0.00 mg/L) and high (2.00 mg/L) only.
- Rotameter: minimum flow 20 LPH required.
- Controller: BRIX ABSC, accept firmware S.V. 4.0.0 and above.
- Earthing lug is mandatory on all units.
- Power supply: 24V DC variant — single input only.
```

### Water Analyzer — Multi Channel (Chlorine + pH + Turbidity)

```
MULTI CHANNEL CONFIGURATION:
- All three sensors must be installed: Chlorine, pH, Turbidity.
- Each sensor must be in its own flow cell — verify 3 separate flow cells.
- 4-20mA: check ALL three channels. Each must be within ±0.1mA.
- Calibration: verify low AND high for all three parameters:
  * Chlorine: 0.00 and 2.00 mg/L
  * pH: 4.00 and 10.00
  * Turbidity: 0.00 and 100 NTU
- Rotameter: minimum flow 20 LPH.
- Controller: BRIX ABSC, minimum firmware S.V. 5.0.0.
- Dual power supply (24V DC + 230V AC) — verify BOTH inputs.
- RS485 AND RS232 communication must both be tested.
```

### Gas Analyzer

```
GAS ANALYZER SPECIFIC RULES:
- Gas sensor must be calibrated with certified test gas before verification.
- Zero gas reading must be below 0.5 ppm.
- Span gas reading must be within ±5% of gas certificate value.
- Enclosure must be ATEX/IECEx certified — check certification label.
- No plastic components allowed inside hazardous zone enclosure.
- Grounding resistance must be below 1 ohm — verify with multimeter reading.
- Flame arrestor must be installed on sensor port.
- Response time test: sensor must reach 90% of span in under 30 seconds.
```

### Pressure Analyzer

```
PRESSURE ANALYZER SPECIFIC RULES:
- Pressure sensor range must match tag plate specification (0-10 bar or 0-25 bar).
- Hydraulic connections: SS316 fittings ONLY — no brass fittings allowed.
- Pressure test: apply 1.5x rated pressure for 15 minutes — ZERO leaks allowed.
- Display must show readings in both bar and psi simultaneously.
- Damping setting must be between 2-5 seconds.
- Overrange protection: verify relief valve is installed and set to 1.2x rated.
- Cable entries must use armored cable glands (not standard nylon).
```

### Export/International Units

```
EXPORT UNIT REQUIREMENTS (stricter than domestic):
- ALL labels must be bilingual: English AND Arabic (or local language).
- CE marking must be visible on front panel — verify CE label.
- ZERO cosmetic defects allowed — even minor scratches are rejected.
- Export packaging checklist:
  * Foam inserts present
  * Desiccant/silica gel pack inside
  * Calibration certificate enclosed
  * User manual in English + target language
- QR code on packaging must be scannable and link to product registration.
- Serial number must follow export format: EXP-YYYY-NNNNN.
```

### High-Temperature Environment Units

```
HIGH-TEMP VARIANT RULES:
- All seals must be Viton (not standard NBR) — check seal color (brown = Viton).
- Sensor cables must be silicone-jacketed (not PVC) — verify cable marking.
- Display must be readable at 60°C — verify thermal rating label.
- Fan/ventilation must be operational — verify fan spins on power-up.
- Thermal cutoff switch must be installed — verify presence inside panel.
- Maximum ambient temperature rating on tag plate: 70°C minimum.
```

---

## How Custom Rules Affect AI Behavior

When the AI analyzes a verification step, it receives:

1. **Step description** (e.g., "Check 4-20mA Output")
2. **Pass criteria** (e.g., "within ±0.1mA for configured channels")
3. **Expected values** (e.g., `{"chlorine_ma_ok": true}`)
4. **Product tolerance config** (defect sensitivity, OCR mode, etc.)
5. **Custom rules** ← your free-text instructions
6. **Reference images** (positive and negative examples)
7. **Channel configuration** (single vs multi-channel)

The custom rules are injected into the AI prompt as:
```
PRODUCT CUSTOM RULES: [your text here]
```

The AI treats these as additional pass/fail criteria on top of the step-specific instructions.

---

## Tips

- **Start simple** — add 3-5 rules, test, then refine
- **Check AI confidence** in Analytics to see if rules are helping
- **Upload reference images** that match your rules (e.g., if rule says "ATEX label required", upload a positive image showing the label)
- **Use Manual Accept/Reject** when AI doesn't follow a custom rule correctly — this helps you identify rules that need clearer wording
- **Different products, different rules** — a single-channel chlorine unit has completely different rules than a multi-channel export unit
