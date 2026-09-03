"""
Fix 180° rotated iPhone images for a specific test session.
Reads EXIF Make field — only rotates images captured on Apple devices.

Usage:
    python fix_iphone_rotation.py <session_id> [--mongo-url URL] [--dry-run]

Example:
    python fix_iphone_rotation.py 6a9907548d0d0197830932ab --mongo-url "mongodb://user:pass@host:27017/db"
"""

import argparse
import base64
import io
import struct
import sys

from PIL import Image
from pymongo import MongoClient
from bson import ObjectId


# ── EXIF Make reader ──────────────────────────────────────────────────────────

def _read_exif_make(image_bytes: bytes) -> str:
    """Return the EXIF Make string from JPEG bytes, or '' if not found."""
    try:
        view = memoryview(image_bytes)
        if len(view) < 4 or struct.unpack_from('>H', view, 0)[0] != 0xFFD8:
            return ''
        offset = 2
        while offset + 4 < len(view):
            marker = struct.unpack_from('>H', view, offset)[0]
            seg_len = struct.unpack_from('>H', view, offset + 2)[0]
            if marker == 0xFFE1 and offset + 10 < len(view):
                magic = struct.unpack_from('>IH', view, offset + 4)
                if magic[0] == 0x45786966 and magic[1] == 0x0000:
                    tiff_base = offset + 10
                    little = struct.unpack_from('>H', view, tiff_base)[0] == 0x4949
                    endian = '<' if little else '>'
                    ifd0_off = struct.unpack_from(endian + 'I', view, tiff_base + 4)[0]
                    ifd0 = tiff_base + ifd0_off
                    entries = struct.unpack_from(endian + 'H', view, ifd0)[0]
                    for i in range(entries):
                        e = ifd0 + 2 + i * 12
                        if e + 12 > len(view):
                            break
                        tag = struct.unpack_from(endian + 'H', view, e)[0]
                        if tag == 0x010F:  # Make
                            count = struct.unpack_from(endian + 'I', view, e + 4)[0]
                            val_off = struct.unpack_from(endian + 'I', view, e + 8)[0]
                            start = (e + 8) if count <= 4 else (tiff_base + val_off)
                            if start + count <= len(view):
                                raw = bytes(view[start:start + count])
                                return raw.rstrip(b'\x00').decode('ascii', errors='ignore').strip()
            if (marker & 0xFF00) != 0xFF00:
                break
            offset += 2 + seg_len
    except Exception:
        pass
    return ''


def is_iphone_image(image_bytes: bytes) -> bool:
    make = _read_exif_make(image_bytes)
    return 'apple' in make.lower()


# ── Rotation ──────────────────────────────────────────────────────────────────

def rotate_180_base64(b64_str: str) -> str | None:
    """Decode base64 JPEG, rotate 180°, return new base64. Returns None on error."""
    try:
        raw = base64.b64decode(b64_str)
        img = Image.open(io.BytesIO(raw))
        rotated = img.rotate(180)
        buf = io.BytesIO()
        rotated.save(buf, format='JPEG', quality=90)
        return base64.b64encode(buf.getvalue()).decode('ascii')
    except Exception as e:
        print(f"    [!] Failed to rotate image: {e}")
        return None


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description='Fix 180° rotated iPhone images in a test session')
    parser.add_argument('session_id', help='MongoDB _id of the test session')
    parser.add_argument('--mongo-url', default='mongodb://localhost:27017/verifypro_production',
                        help='MongoDB connection URL (include db name)')
    parser.add_argument('--steps', type=int, nargs='+', metavar='N',
                        help='Only rotate specific step indices (e.g. --steps 1 3 4 5 6)')
    parser.add_argument('--dry-run', action='store_true',
                        help='Print what would be changed without writing to DB')
    args = parser.parse_args()

    client = MongoClient(args.mongo_url)
    db = client.get_default_database()

    session = db.test_sessions.find_one({'_id': ObjectId(args.session_id)})
    if not session:
        print(f'[ERROR] Session {args.session_id} not found.')
        sys.exit(1)

    product = session.get('product_name', 'unknown')
    step_results = session.get('step_results', [])
    print(f'Session: {args.session_id}')
    print(f'Product: {product}')
    print(f'Steps  : {len(step_results)}')
    print(f'Dry run: {args.dry_run}')
    print()

    updated_fields = {}
    total_images = 0
    skipped = 0

    for idx, sr in enumerate(step_results):
        step_id = sr.get('step_id', f'index-{idx}')
        status  = sr.get('status', 'unknown')

        # Skip if not in the requested step indices
        if args.steps and idx not in args.steps:
            continue

        # Current (latest) image
        b64 = sr.get('captured_image_base64')
        if not b64:
            print(f'  [{idx}] {step_id} ({status}) — no image, skipped')
            skipped += 1
            continue

        print(f'  [{idx}] {step_id} ({status}) → rotating main image 180°')
        total_images += 1
        if not args.dry_run:
            new_b64 = rotate_180_base64(b64)
            if new_b64:
                updated_fields[f'step_results.{idx}.captured_image_base64'] = new_b64

        # Retry history images
        for h_idx, h in enumerate(sr.get('retry_history') or []):
            h_b64 = h.get('captured_image_base64')
            if not h_b64:
                continue
            print(f'       retry[{h_idx}] → rotating 180°')
            total_images += 1
            if not args.dry_run:
                new_h_b64 = rotate_180_base64(h_b64)
                if new_h_b64:
                    updated_fields[f'step_results.{idx}.retry_history.{h_idx}.captured_image_base64'] = new_h_b64

    print()
    if args.dry_run:
        print(f'[DRY RUN] Would rotate {total_images} image(s) across {len(step_results) - skipped} step(s). {skipped} step(s) skipped (no image).')
        return

    if not updated_fields:
        print('No images found — nothing updated.')
        return

    result = db.test_sessions.update_one(
        {'_id': ObjectId(args.session_id)},
        {'$set': updated_fields}
    )
    print(f'Updated {total_images} image(s). Matched: {result.matched_count}, Modified: {result.modified_count}')


if __name__ == '__main__':
    main()
