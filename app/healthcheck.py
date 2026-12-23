import os
import sys
import urllib.request

from .config import normalise_base_path

url = f"http://127.0.0.1:8000{normalise_base_path(os.environ.get('BASE_PATH', ''))}/healthz"
try:
    with urllib.request.urlopen(url, timeout=3) as response:
        sys.exit(0 if response.status == 200 else 1)
except OSError:
    sys.exit(1)
