import base64
import logging
from config import S3_ENDPOINT, S3_BUCKET, S3_ACCESS_KEY, S3_SECRET_KEY, S3_CDN_URL

_s3_client = None


def _get_s3():
    global _s3_client
    if _s3_client:
        return _s3_client
    if not S3_ACCESS_KEY or not S3_SECRET_KEY or not S3_ENDPOINT or not S3_BUCKET:
        return None
    import boto3
    try:
        _s3_client = boto3.client('s3',
            endpoint_url=S3_ENDPOINT,
            aws_access_key_id=S3_ACCESS_KEY,
            aws_secret_access_key=S3_SECRET_KEY,
            region_name='sgp1'
        )
    except Exception as e:
        logging.warning(f"S3 client init failed: {e}")
        return None
    return _s3_client


def upload_to_s3(image_bytes: bytes, key: str, content_type: str = "image/jpeg") -> str:
    """Upload image to S3. Returns CDN URL or None on failure."""
    s3 = _get_s3()
    if not s3:
        return None
    try:
        s3.put_object(Bucket=S3_BUCKET, Key=key, Body=image_bytes,
                      ContentType=content_type, ACL='public-read')
        return f"{S3_CDN_URL}/{key}"
    except Exception as e:
        logging.warning(f"S3 upload failed: {e}")
        return None


def upload_base64_to_s3(base64_str: str, key: str) -> str:
    """Decode base64 and upload to S3. Returns CDN URL or None."""
    try:
        image_bytes = base64.b64decode(base64_str)
        return upload_to_s3(image_bytes, key)
    except Exception as e:
        logging.warning(f"S3 base64 upload failed: {e}")
        return None


def s3_enabled() -> bool:
    """True when S3 is fully and validly configured."""
    return bool(S3_ACCESS_KEY and S3_SECRET_KEY and S3_ENDPOINT and S3_BUCKET)
