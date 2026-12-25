"""Uploaded pictures of a test run go to a temporary folder, never to private_data."""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Before anything imports app.core.config. The environment also reaches subprocesses, and
# it wins over .env. Tests that choose a folder of their own still can.
_FOLDER = tempfile.mkdtemp(prefix="finex-test-images-")
atexit.register(shutil.rmtree, _FOLDER, ignore_errors=True)
for _name in ("EMPLOYEE_ID_IMAGE_STORAGE_DIR", "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR"):
    os.environ[_name] = str(Path(_FOLDER) / _name.lower())
