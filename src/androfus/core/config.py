"""Persistent user configuration for Androfus (custom application name and language)."""

from __future__ import annotations

import json
import os
from typing import Any

DEFAULT_APP_NAME = "Androfus"
MAX_APP_NAME_LEN = 40
DEFAULT_LANGUAGE = "auto"
VALID_LANGUAGES = ("auto", "en", "es")


def config_dir_path() -> str:
    cfg_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(cfg_home, "androfus")


def config_file_path() -> str:
    return os.path.join(config_dir_path(), "config.json")


def load_config() -> dict[str, Any]:
    path = config_file_path()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(data: dict[str, Any]) -> None:
    path = config_file_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)


def sanitize_app_name(name: str) -> str:
    cleaned = " ".join((name or "").split()).strip()
    if not cleaned:
        return DEFAULT_APP_NAME
    return cleaned[:MAX_APP_NAME_LEN]


def get_app_name() -> str:
    raw = str(load_config().get("app_name") or "")
    return sanitize_app_name(raw)


def set_app_name(name: str) -> str:
    clean = sanitize_app_name(name)
    data = load_config()
    data["app_name"] = clean
    save_config(data)
    return clean


def sanitize_language(lang: str) -> str:
    clean = (lang or "").strip().lower()
    return clean if clean in VALID_LANGUAGES else DEFAULT_LANGUAGE


def get_language_setting() -> str:
    raw = str(load_config().get("language") or "")
    return sanitize_language(raw)


def set_language_setting(lang: str) -> str:
    clean = sanitize_language(lang)
    data = load_config()
    data["language"] = clean
    save_config(data)
    return clean
