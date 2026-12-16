"""QR image generation and decoding (qrcode + Pillow + zxing-cpp).

Decoding of untrusted uploads is guarded:
  * at most MAX_IMAGE_BYTES bytes are read; anything larger is refused before parsing,
  * only PNG and JPEG files are accepted (checked by their leading bytes, not by file name),
  * the decoded pixel count is capped (decompression-bomb guard),
  * uploaded content is never executed or written to disk; it is decoded in memory only.
"""
import io

import qrcode
import zxingcpp
from PIL import Image

from qtrust.qr.payload import QRError

MAX_IMAGE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_PIXELS = 6_000_000
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


def generate_png(text, box_size=8, border=4):
    """PNG bytes of a QR code encoding `text` (error correction level M)."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=box_size, border=border)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def decode_image(data):
    """Return the text of the single QR code in an uploaded image.

    Raises QRError with code IMAGE_TOO_LARGE, UNSUPPORTED_IMAGE, UNREADABLE or MULTIPLE_CODES.
    """
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise QRError("UNREADABLE", "No image data was received.")
    if len(data) > MAX_IMAGE_BYTES:
        raise QRError("IMAGE_TOO_LARGE", f"The image is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    data = bytes(data)
    if not (data.startswith(_PNG_MAGIC) or data.startswith(_JPEG_MAGIC)):
        raise QRError("UNSUPPORTED_IMAGE", "Only PNG and JPEG images can be read.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            width, height = probe.size
            if width * height > MAX_IMAGE_PIXELS:
                raise QRError("IMAGE_TOO_LARGE", "The image has too many pixels to read safely.")
            img = probe.convert("RGB")
    except QRError:
        raise
    except Exception:  # corrupt or truncated files raise several Pillow exception types
        raise QRError("UNSUPPORTED_IMAGE", "The file could not be opened as a PNG or JPEG image.") from None
    results = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.QRCode)
    if not results:
        raise QRError("UNREADABLE", "No QR code could be read in this image.")
    if len(results) > 1:
        raise QRError("MULTIPLE_CODES", "The image contains more than one QR code. Upload an image with a single code.")
    text = results[0].text
    if not isinstance(text, str) or not text:
        raise QRError("UNREADABLE", "The QR code is empty.")
    return text
