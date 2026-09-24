"""Weekly email report — data aggregation + HTML rendering + sending."""
import os
import logging
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from collections import defaultdict

import aiosmtplib

from db import db

logger = logging.getLogger(__name__)


# ── helpers ──────────────────────────────────────────────────────────────────

def _fmt_date_range(start: datetime, end: datetime) -> str:
    months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
    s = f"{months[start.month-1]} {start.day}"
    e = f"{months[end.month-1]} {end.day}, {end.year}"
    return f"{s} – {e}"


def _pass_rate(passed: int, total: int) -> str:
    if not total:
        return "—"
    return f"{round(passed / total * 100)}%"


def _badge_color(rate_str: str) -> str:
    if rate_str == "—":
        return "#64748b"
    r = int(rate_str.rstrip("%"))
    if r >= 80:
        return "#16a34a"
    if r >= 60:
        return "#d97706"
    return "#dc2626"


def _badge_bg(rate_str: str) -> str:
    if rate_str == "—":
        return "#f1f5f9"
    r = int(rate_str.rstrip("%"))
    if r >= 80:
        return "#dcfce7"
    if r >= 60:
        return "#fef3c7"
    return "#fee2e2"


# ── data aggregation ─────────────────────────────────────────────────────────

async def _aggregate_report_data(start: datetime, end: datetime) -> dict:
    start_iso = start.isoformat()
    end_iso   = end.isoformat()

    sessions = await db.test_sessions.find(
        {"started_at": {"$gte": start_iso, "$lte": end_iso}},
        {"_id": 0, "id": 1, "status": 1, "product_name": 1, "serial_number": 1,
         "tester_name": 1, "step_results": 1}
    ).to_list(5000)

    total = len(sessions)
    passed = sum(1 for s in sessions if s.get("status") == "passed")
    failed = sum(1 for s in sessions if s.get("status") == "failed")
    in_progress = sum(1 for s in sessions if s.get("status") not in ("passed", "failed"))

    # By product
    by_product: dict = defaultdict(lambda: {"tests": 0, "passed": 0, "failed": 0})
    for s in sessions:
        p = s.get("product_name", "Unknown")
        by_product[p]["tests"] += 1
        if s.get("status") == "passed":
            by_product[p]["passed"] += 1
        elif s.get("status") == "failed":
            by_product[p]["failed"] += 1

    by_product_list = sorted(
        [{"product": k, **v} for k, v in by_product.items()],
        key=lambda x: -x["tests"]
    )

    # Failed steps — all individual step failures
    failed_steps = []
    for s in sessions:
        for sr in s.get("step_results", []):
            if sr.get("status") == "fail":
                failed_steps.append({
                    "step_name": sr.get("step_name", ""),
                    "product": s.get("product_name", ""),
                    "serial_number": s.get("serial_number", ""),
                    "tester_name": s.get("tester_name", ""),
                })

    # By tester
    by_tester: dict = defaultdict(lambda: {"tests": 0, "passed": 0, "in_progress": 0})
    for s in sessions:
        t = s.get("tester_name", "Unknown")
        by_tester[t]["tests"] += 1
        if s.get("status") == "passed":
            by_tester[t]["passed"] += 1
        elif s.get("status") not in ("passed", "failed"):
            by_tester[t]["in_progress"] += 1

    by_tester_list = sorted(
        [{"tester": k, **v} for k, v in by_tester.items()],
        key=lambda x: -x["tests"]
    )

    return {
        "period": _fmt_date_range(start, end),
        "generated": datetime.now(timezone.utc).strftime("%b %d, %Y"),
        "summary": {"total": total, "passed": passed, "failed": failed, "in_progress": in_progress},
        "by_product": by_product_list,
        "failed_steps": failed_steps,
        "by_tester": by_tester_list,
    }


# ── HTML rendering ────────────────────────────────────────────────────────────

def _render_no_activity_html(period: str, generated: str) -> str:
    return f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"><title>VerifyPro Weekly Report</title></head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:Inter,-apple-system,BlinkMacSystemFont,sans-serif;font-size:14px;color:#0f172a;">
<table width="100%" cellpadding="0" cellspacing="0">
  <tr><td align="center" style="padding:32px 16px;">
    <table width="620" cellpadding="0" cellspacing="0" style="max-width:620px;width:100%;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 1px 4px rgba(0,0,0,.06);">
      <tr>
        <td style="background:#fff;padding:24px 32px;border-bottom:2px solid #f1f5f9;border-left:4px solid #0f172a;">
          <table width="100%" cellpadding="0" cellspacing="0"><tr>
            <td>
              <table cellpadding="0" cellspacing="0"><tr>
                <td style="width:38px;height:38px;background:#0f172a;border-radius:8px;text-align:center;vertical-align:middle;">
                  <span style="color:#fff;font-weight:700;font-size:15px;">VP</span>
                </td>
                <td style="padding-left:12px;">
                  <div style="font-size:17px;font-weight:700;">VerifyPro</div>
                  <div style="font-size:11px;color:#64748b;margin-top:1px;">Weekly Quality Report</div>
                </td>
              </tr></table>
            </td>
            <td style="text-align:right;vertical-align:top;">
              <div style="font-size:10px;font-weight:600;color:#64748b;text-transform:uppercase;letter-spacing:.07em;">Report Period</div>
              <div style="font-size:13px;font-weight:600;margin-top:2px;">{period}</div>
            </td>
          </tr></table>
        </td>
      </tr>
      <tr>
        <td style="background:#fff;padding:40px 32px;text-align:center;">
          <div style="font-size:15px;font-weight:600;color:#0f172a;margin-bottom:8px;">No tests were run this week.</div>
          <div style="font-size:13px;color:#64748b;">There is no activity to report for this period.</div>
        </td>
      </tr>
      <tr>
        <td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:14px 32px;">
          <span style="font-size:11px;color:#64748b;">Generated by VerifyPro · {generated}</span>
        </td>
      </tr>
    </table>
  </td></tr>
</table>
</body></html>"""


def _render_html(data: dict) -> str:
    s = data["summary"]
    period   = data["period"]
    generated = data["generated"]

    # Product rows
    product_rows = ""
    for p in data["by_product"]:
        rate = _pass_rate(p["passed"], p["tests"])
        bar_w = round(p["passed"] / p["tests"] * 100) if p["tests"] else 0
        product_rows += f"""
        <tr>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{p['product']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;">{p['tests']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;color:#16a34a;font-weight:600;">{p['passed']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;color:#dc2626;font-weight:600;">{p['failed']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;">
            {rate}
            <div style="height:4px;background:#e2e8f0;border-radius:99px;overflow:hidden;margin-top:5px;">
              <div style="height:100%;width:{bar_w}%;background:#16a34a;border-radius:99px;"></div>
            </div>
          </td>
        </tr>"""

    # Failed step rows
    if data["failed_steps"]:
        failed_rows = ""
        for i, fs in enumerate(data["failed_steps"], 1):
            failed_rows += f"""
            <tr>
              <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;color:#64748b;">{i}</td>
              <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;">{fs['step_name']}</td>
              <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;color:#64748b;">{fs['product']}</td>
              <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;color:#64748b;">{fs['serial_number'] or '—'}</td>
              <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;">{fs['tester_name']}</td>
            </tr>"""
        failed_section = f"""
        <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;">
          <thead>
            <tr>
              <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">#</th>
              <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Step</th>
              <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Product</th>
              <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">S/N</th>
              <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Tester</th>
            </tr>
          </thead>
          <tbody>{failed_rows}</tbody>
        </table>"""
    else:
        failed_section = '<p style="font-size:13px;color:#64748b;padding:10px 0;margin:0;">No failures this week.</p>'

    # Tester rows
    tester_rows = ""
    for t in data["by_tester"]:
        rate = _pass_rate(t["passed"], t["tests"])
        color = _badge_color(rate)
        bg    = _badge_bg(rate)
        tester_rows += f"""
        <tr>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;">{t['tester']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;">{t['tests']}</td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;">
            <span style="display:inline-block;font-size:11px;font-weight:600;padding:2px 8px;border-radius:99px;background:{bg};color:{color};">{rate}</span>
          </td>
          <td style="padding:9px 10px;border-bottom:1px solid #e2e8f0;text-align:center;">{t['in_progress'] or '—'}</td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>VerifyPro Weekly Report</title>
</head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:Inter,-apple-system,BlinkMacSystemFont,sans-serif;font-size:14px;color:#0f172a;">
<table width="100%" cellpadding="0" cellspacing="0">
  <tr><td align="center" style="padding:32px 16px;">

    <table width="620" cellpadding="0" cellspacing="0" style="max-width:620px;width:100%;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 1px 4px rgba(0,0,0,.06);">

      <!-- Header -->
      <tr>
        <td style="background:#fff;padding:24px 32px;border-bottom:2px solid #f1f5f9;border-left:4px solid #0f172a;">
          <table width="100%" cellpadding="0" cellspacing="0">
            <tr>
              <td>
                <table cellpadding="0" cellspacing="0">
                  <tr>
                    <td style="width:38px;height:38px;background:#0f172a;border-radius:8px;text-align:center;vertical-align:middle;">
                      <span style="color:#fff;font-weight:700;font-size:15px;letter-spacing:-.5px;">VP</span>
                    </td>
                    <td style="padding-left:12px;">
                      <div style="font-size:17px;font-weight:700;letter-spacing:-.02em;">VerifyPro</div>
                      <div style="font-size:11px;color:#64748b;margin-top:1px;">Weekly Quality Report</div>
                    </td>
                  </tr>
                </table>
              </td>
              <td style="text-align:right;vertical-align:top;">
                <div style="font-size:10px;font-weight:600;color:#64748b;text-transform:uppercase;letter-spacing:.07em;">Report Period</div>
                <div style="font-size:13px;font-weight:600;margin-top:2px;">{period}</div>
              </td>
            </tr>
          </table>
        </td>
      </tr>

      <!-- Body -->
      <tr>
        <td style="background:#fff;padding:28px 32px;">

          <!-- Week at a Glance -->
          <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.09em;color:#64748b;padding-bottom:8px;border-bottom:1px solid #e2e8f0;margin-bottom:12px;">Week at a Glance</div>
          <table width="100%" cellpadding="0" cellspacing="0" style="margin-bottom:28px;">
            <tr>
              <td width="25%" style="padding-right:5px;">
                <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;text-align:center;">
                  <tr><td style="padding:14px 10px;">
                    <div style="font-size:28px;font-weight:700;letter-spacing:-.03em;">{s['total']}</div>
                    <div style="font-size:11px;color:#64748b;margin-top:4px;">Total Tests</div>
                  </td></tr>
                </table>
              </td>
              <td width="25%" style="padding:0 5px;">
                <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;text-align:center;">
                  <tr><td style="padding:14px 10px;">
                    <div style="font-size:28px;font-weight:700;letter-spacing:-.03em;color:#16a34a;">{s['passed']}</div>
                    <div style="font-size:11px;color:#64748b;margin-top:4px;">Passed</div>
                  </td></tr>
                </table>
              </td>
              <td width="25%" style="padding:0 5px;">
                <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;text-align:center;">
                  <tr><td style="padding:14px 10px;">
                    <div style="font-size:28px;font-weight:700;letter-spacing:-.03em;color:#dc2626;">{s['failed']}</div>
                    <div style="font-size:11px;color:#64748b;margin-top:4px;">Failed</div>
                  </td></tr>
                </table>
              </td>
              <td width="25%" style="padding-left:5px;">
                <table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;text-align:center;">
                  <tr><td style="padding:14px 10px;">
                    <div style="font-size:28px;font-weight:700;letter-spacing:-.03em;color:#2563eb;">{s['in_progress']}</div>
                    <div style="font-size:11px;color:#64748b;margin-top:4px;">In Progress</div>
                  </td></tr>
                </table>
              </td>
            </tr>
          </table>

          <!-- Results by Product -->
          <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.09em;color:#64748b;padding-bottom:8px;border-bottom:1px solid #e2e8f0;margin-bottom:12px;">Results by Product</div>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;margin-bottom:28px;">
            <thead>
              <tr>
                <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Product</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Tests</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Passed</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Failed</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Pass Rate</th>
              </tr>
            </thead>
            <tbody>{product_rows}</tbody>
          </table>

          <!-- Failed Steps -->
          <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.09em;color:#64748b;padding-bottom:8px;border-bottom:1px solid #e2e8f0;margin-bottom:12px;">Failed Steps</div>
          <div style="margin-bottom:28px;">{failed_section}</div>

          <!-- Tester Activity -->
          <div style="font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.09em;color:#64748b;padding-bottom:8px;border-bottom:1px solid #e2e8f0;margin-bottom:12px;">Tester Activity</div>
          <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;font-size:13px;">
            <thead>
              <tr>
                <th style="text-align:left;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Tester</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Tests</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">Pass Rate</th>
                <th style="text-align:center;font-size:10px;font-weight:700;color:#64748b;letter-spacing:.05em;text-transform:uppercase;padding:6px 10px 8px;border-bottom:1px solid #e2e8f0;">In Progress</th>
              </tr>
            </thead>
            <tbody>{tester_rows}</tbody>
          </table>

        </td>
      </tr>

      <!-- Footer -->
      <tr>
        <td style="background:#f8fafc;border-top:1px solid #e2e8f0;padding:14px 32px;">
          <span style="font-size:11px;color:#64748b;">Generated by VerifyPro · {generated}</span>
        </td>
      </tr>

    </table>

  </td></tr>
</table>
</body>
</html>"""


# ── send ──────────────────────────────────────────────────────────────────────

async def send_weekly_report(recipients: list[str], start: datetime = None, end: datetime = None):
    """Aggregate last week's data and send the report email."""
    if not recipients:
        logger.warning("[EMAIL] No recipients configured, skipping.")
        return

    if end is None:
        end = datetime.now(timezone.utc)
    if start is None:
        start = end - timedelta(days=7)

    smtp_host     = os.environ.get("SMTP_HOST", "")
    smtp_port     = int(os.environ.get("SMTP_PORT", 587))
    smtp_user     = os.environ.get("SMTP_USER", "")
    smtp_password = os.environ.get("SMTP_PASSWORD", "")

    if not smtp_host or not smtp_user:
        logger.error("[EMAIL] SMTP_HOST / SMTP_USER not configured.")
        return

    data = await _aggregate_report_data(start, end)

    if data["summary"]["total"] == 0:
        html = _render_no_activity_html(data["period"], data["generated"])
        subject = f"VerifyPro Weekly Report · {data['period']} · No Activity"
    else:
        html = _render_html(data)
        subject = f"VerifyPro Weekly Report · {data['period']}"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"]    = smtp_user
    msg["To"]      = ", ".join(recipients)
    msg.attach(MIMEText(html, "html"))

    try:
        await aiosmtplib.send(
            msg,
            hostname=smtp_host,
            port=smtp_port,
            username=smtp_user,
            password=smtp_password,
            start_tls=True,
        )
        logger.info(f"[EMAIL] Weekly report sent to {recipients}")
    except Exception as e:
        logger.error(f"[EMAIL] Failed to send report: {e}")
        raise
