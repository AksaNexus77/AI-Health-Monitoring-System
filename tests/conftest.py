import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

# Must be set before the app/config modules import config defaults.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", "unit-test-secret-key-at-least-32-bytes-long")
os.environ.setdefault("RATELIMIT_DEFAULT", "100000/hour")
os.environ.setdefault("APP_ENV", "testing")