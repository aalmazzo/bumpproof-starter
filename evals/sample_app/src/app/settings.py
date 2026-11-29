"""Settings read from the environment."""

import os

DEBUG = os.environ.get("APP_DEBUG") == "1"
PAGE_SIZE = 20
UPLOAD_LIMIT_BYTES = 1_000_000
