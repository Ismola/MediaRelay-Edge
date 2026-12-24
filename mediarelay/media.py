import re
import threading
from datetime import date
from io import BytesIO

IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
METADATA_EXTENSIONS = IMAGE_EXTENSIONS | {"nef", "dng", "cr2", "arw"}
PREVIEW_LOCK = threading.BoundedSemaphore(1)
MAX_PREVIEW_PIXELS = 24_000_000


def metadata(file, extension):
    if extension not in METADATA_EXTENSIONS:
        return {}
    try:
        from PIL import Image
    except ModuleNotFoundError:
        return {}

    formats = ["JPEG", "PNG", "WEBP"] if extension in IMAGE_EXTENSIONS else ["TIFF"]
    try:
        with Image.open(file, formats=formats) as image:
            exif = image.getexif()
            image_ifd = exif.get_ifd(0x8769)
            tags = {
                "camera_model": exif.get(272),
                "camera_make": exif.get(271),
                "camera_serial": image_ifd.get(42033),
            }
            result = {
                key: value.strip()[:128]
                for key, value in tags.items()
                if isinstance(value, str) and value.strip()
            }
            timestamp = image_ifd.get(36867) or exif.get(306)
            if isinstance(timestamp, str) and re.match(
                r"^\d{4}:\d{2}:\d{2}", timestamp
            ):
                try:
                    result["capture_date"] = date.fromisoformat(
                        timestamp[:10].replace(":", "-")
                    ).isoformat()
                except ValueError:
                    pass
            return result
    except (OSError, ValueError, TypeError, Image.DecompressionBombError):
        return {}


def thumbnail(file):
    from PIL import Image, ImageOps

    with Image.open(file, formats=["JPEG", "PNG", "WEBP"]) as image:
        if image.format == "JPEG":
            image.draft("RGB", (480, 480))
        if image.width * image.height > MAX_PREVIEW_PIXELS:
            raise ValueError("Image too large to preview")
        image.thumbnail((480, 480))
        upright = ImageOps.exif_transpose(image)
        output = BytesIO()
        upright.convert("RGB").save(output, "JPEG", quality=78)
    return output.getvalue()
