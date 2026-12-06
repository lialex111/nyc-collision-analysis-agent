import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent


def get_setting(name: str, default: str = "") -> str:
    return os.environ.get(name) or dotenv_values(ROOT / ".env").get(name) or default
