import hashlib
import logging
from io import BytesIO
from pytz import timezone as pytz_timezone

logger = logging.getLogger(__name__)

AXISINDIA_LOGO_URL = "https://axisindia.in/wp-content/uploads/2024/03/logo-scaled.webp"
_logo_cache = None


def generate_qr_code(data: str) -> bytes:
    """Generate a QR code image from data."""
    import qrcode
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buffer = BytesIO()
    img.save(buffer, format='PNG')
    buffer.seek(0)
    return buffer.getvalue()


def generate_digital_signature_hash(session: dict) -> str:
    """Generate a unique digital signature hash for report authenticity."""
    sig_data = f"{session['id']}|{session['product_name']}|{session['serial_number']}|{session['started_at']}|{session['status']}"
    for sr in session.get('step_results', []):
        sig_data += f"|{sr['step_id']}:{sr['status']}"
    return hashlib.sha256(sig_data.encode()).hexdigest()[:16].upper()


def format_datetime_ist(iso_string):
    """Convert ISO datetime to dd/mm/yyyy HH:MM:SS IST format."""
    if not iso_string:
        return "N/A"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
        ist = pytz_timezone('Asia/Kolkata')
        dt_ist = dt.astimezone(ist)
        return dt_ist.strftime('%d/%m/%Y %H:%M:%S IST')
    except Exception:
        return iso_string[:19].replace('T', ' ')


def format_date_ist(iso_string):
    """Convert ISO datetime to dd/mm/yyyy format."""
    if not iso_string:
        return "N/A"
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(iso_string.replace('Z', '+00:00'))
        ist = pytz_timezone('Asia/Kolkata')
        dt_ist = dt.astimezone(ist)
        return dt_ist.strftime('%d/%m/%Y')
    except Exception:
        return iso_string[:10]


def get_logo_image():
    """Fetch and cache the AxisIndia logo for PDF reports."""
    global _logo_cache
    if _logo_cache is not None:
        return _logo_cache
    try:
        import requests
        from PIL import Image as PILImage
        response = requests.get(AXISINDIA_LOGO_URL, timeout=10)
        if response.status_code == 200:
            img = PILImage.open(BytesIO(response.content))
            png_buffer = BytesIO()
            img.save(png_buffer, format='PNG')
            png_buffer.seek(0)
            _logo_cache = png_buffer.getvalue()
            return _logo_cache
    except Exception as e:
        logger.warning(f"Failed to fetch logo: {e}")
    return None
