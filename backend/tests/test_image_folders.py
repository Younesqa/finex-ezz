"""The test run itself: pictures must not end up in the real private_data folder."""

import base64
from io import BytesIO
from pathlib import Path

from PIL import Image

from app.core.config import PROJECT_ROOT, settings
from app.services.customer_document_service import store_customer_document_image


def test_pictures_are_stored_outside_the_project():
    folders = (settings.EMPLOYEE_ID_IMAGE_STORAGE_DIR,
               settings.CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR)
    for folder in folders:
        assert PROJECT_ROOT.resolve() not in Path(folder).resolve().parents
    buffer = BytesIO()
    Image.new("RGB", (160, 120), "white").save(buffer, format="PNG")
    key = store_customer_document_image(base64.b64encode(buffer.getvalue()).decode("ascii"))
    assert (Path(folders[1]) / key).is_file()
    assert not (PROJECT_ROOT / "private_data" / "customer_document_images" / key).exists()
