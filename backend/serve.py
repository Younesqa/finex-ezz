"""Runs the API without a console, for the scheduled task of backend_task.ps1.

Only this computer reaches it. An Android emulator does so through 10.0.2.2.
"""

import logging.config
import os
import sys
from pathlib import Path

import uvicorn


BACKEND = Path(__file__).resolve().parent
LOG_FILE = Path(os.environ["LOCALAPPDATA"]) / "FinEx" / "logs" / "backend.log"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"line": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": str(LOG_FILE),
            "maxBytes": 5_000_000,
            "backupCount": 5,
            "encoding": "utf-8",
            "formatter": "line",
        }
    },
    "root": {"handlers": ["file"], "level": "INFO"},
}


if __name__ == "__main__":
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    logging.config.dictConfig(LOGGING)
    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    # No access log: the addresses hold what people search for, such as customers' names.
    try:
        uvicorn.run(
            "app.main:app", host="127.0.0.1", port=8000, log_config=None, access_log=False
        )
    except Exception:
        logging.exception("The server stopped")
        raise
