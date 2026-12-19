import base64
import binascii
import os
import re
import uuid
from pathlib import Path

from app.core.config import settings


MAX_IMAGE_BYTES = 5 * 1024 * 1024
_IMAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png)$")


class InvalidEmployeeImage(ValueError):
    pass


def store_employee_image(encoded_image: str) -> str:
    try:
        image_bytes = base64.b64decode(encoded_image, validate=True)
    except (binascii.Error, ValueError) as error:
        raise InvalidEmployeeImage("صورة الهوية ليست بترميز صالح.") from error

    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise InvalidEmployeeImage("حجم صورة الهوية يجب ألا يتجاوز 5 ميجابايت.")

    if image_bytes.startswith(b"\xff\xd8\xff"):
        extension = "jpg"
    elif image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = "png"
    else:
        raise InvalidEmployeeImage("يجب أن تكون صورة الهوية بصيغة JPEG أو PNG.")

    storage_dir = Path(settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)
    key = f"{uuid.uuid4().hex}.{extension}"
    image_path = storage_dir / key
    with image_path.open("xb") as image_file:
        image_file.write(image_bytes)
    os.chmod(image_path, 0o600)
    return key


def employee_image_path(key: str | None) -> Path | None:
    if key is None or not _IMAGE_KEY_PATTERN.fullmatch(key):
        return None
    path = Path(settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR) / key
    return path if path.is_file() else None


def remove_employee_image(key: str | None) -> None:
    path = employee_image_path(key)
    if path is not None:
        path.unlink()


def employee_image_media_type(key: str) -> str:
    return "image/png" if key.endswith(".png") else "image/jpeg"
