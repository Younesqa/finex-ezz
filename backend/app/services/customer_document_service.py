import base64
import binascii
import os
import re
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.config import settings


MAX_CUSTOMER_DOCUMENT_BYTES = 5 * 1024 * 1024
MAX_CUSTOMER_DOCUMENT_BASE64_LENGTH = (
    (MAX_CUSTOMER_DOCUMENT_BYTES + 2) // 3
) * 4
_IMAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png)$")


class InvalidCustomerDocument(ValueError):
    pass


def decode_customer_document(encoded_image: str) -> bytes:
    if len(encoded_image) > MAX_CUSTOMER_DOCUMENT_BASE64_LENGTH:
        raise InvalidCustomerDocument("حجم صورة الوثيقة يجب ألا يتجاوز 5 ميجابايت.")

    try:
        image_bytes = base64.b64decode(encoded_image, validate=True)
    except (binascii.Error, ValueError) as error:
        raise InvalidCustomerDocument("صورة الوثيقة ليست بترميز صالح.") from error

    if not image_bytes or len(image_bytes) > MAX_CUSTOMER_DOCUMENT_BYTES:
        raise InvalidCustomerDocument("حجم صورة الوثيقة يجب ألا يتجاوز 5 ميجابايت.")
    return image_bytes


def prepare_customer_document_image(image_bytes: bytes) -> tuple[bytes, str]:
    if image_bytes.startswith(b"\xff\xd8\xff"):
        expected_format = "JPEG"
        extension = "jpg"
    elif image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        expected_format = "PNG"
        extension = "png"
    else:
        raise InvalidCustomerDocument("يجب أن تكون الوثيقة صورة JPEG أو PNG.")

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            if source.format != expected_format:
                raise InvalidCustomerDocument("صيغة صورة الوثيقة غير صالحة.")
            image = ImageOps.exif_transpose(source)
            image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise InvalidCustomerDocument("تعذر قراءة صورة الوثيقة.") from error

    if image.width < 80 or image.height < 80:
        raise InvalidCustomerDocument("دقة صورة الوثيقة منخفضة جداً.")
    image.thumbnail((3000, 3000), Image.Resampling.LANCZOS)

    output = BytesIO()
    if expected_format == "JPEG":
        image.convert("RGB").save(output, format="JPEG", quality=92, optimize=True)
    else:
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.save(output, format="PNG", optimize=True)
    prepared_image = output.getvalue()
    if len(prepared_image) > MAX_CUSTOMER_DOCUMENT_BYTES:
        raise InvalidCustomerDocument("حجم صورة الوثيقة يجب ألا يتجاوز 5 ميجابايت.")
    return prepared_image, extension


def store_customer_document_image(encoded_image: str) -> str:
    image_bytes = decode_customer_document(encoded_image)
    prepared_image, extension = prepare_customer_document_image(image_bytes)

    storage_dir = Path(settings.CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR)
    storage_dir.mkdir(parents=True, exist_ok=True)
    key = f"{uuid.uuid4().hex}.{extension}"
    image_path = storage_dir / key
    with image_path.open("xb") as image_file:
        image_file.write(prepared_image)
    os.chmod(image_path, 0o600)
    return key


def customer_document_path(key: str | None) -> Path | None:
    if key is None or not _IMAGE_KEY_PATTERN.fullmatch(key):
        return None
    path = Path(settings.CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR) / key
    return path if path.is_file() else None


def remove_customer_document_image(key: str | None) -> None:
    path = customer_document_path(key)
    if path is not None:
        path.unlink()


def customer_document_media_type(key: str) -> str:
    return "image/png" if key.endswith(".png") else "image/jpeg"
