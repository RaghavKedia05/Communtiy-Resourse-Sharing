"""Item photo processing.

Every upload is re-encoded with Pillow, which:
  * proves the file really is an image (a renamed .exe is rejected),
  * fixes phone rotation (EXIF orientation),
  * shrinks huge camera photos so pages stay fast and the database stays small,
  * strips all metadata - phone photos often contain the GPS location of the
    owner's room, which must never be published.
The resulting JPEG bytes are stored in the database (see PhotoRepository), so
the app keeps no files on disk and runs on hosts whose disk is wiped on restart.
"""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from .errors import ValidationError

MAX_DIMENSION = 1280          # longest side in pixels after resizing
JPEG_QUALITY = 80
MAX_UPLOAD_MB = 10            # enforced by Flask's MAX_CONTENT_LENGTH
Image.MAX_IMAGE_PIXELS = 40_000_000   # refuse "decompression bomb" images


def has_upload(file) -> bool:
    return file is not None and bool(getattr(file, "filename", ""))


def process_image(file) -> bytes:
    """Validate an uploaded image and return a clean, resized JPEG."""
    try:
        with Image.open(file.stream) as original:
            img = ImageOps.exif_transpose(original)
            if img.mode not in ("RGB", "L"):
                img = _flatten(img)
            img.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
            out = io.BytesIO()
            img.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValidationError("That file isn't a supported image. "
                              "Please upload a JPG, PNG or WebP photo.") from None
    return out.getvalue()


def _flatten(img: Image.Image) -> Image.Image:
    """Put transparent images (PNG/WebP) on a white background for JPEG."""
    img = img.convert("RGBA")
    background = Image.new("RGB", img.size, (255, 255, 255))
    background.paste(img, mask=img.getchannel("A"))
    return background
