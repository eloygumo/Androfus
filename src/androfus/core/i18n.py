"""Automatic system localization with English (`en`) as canonical default."""

from __future__ import annotations

import functools
import json
import os

from androfus.core.config import get_language_setting

DEFAULT_LOCALE = "en"
BUNDLED_LOCALES = ("en", "es")

LANGUAGE_CHOICES: tuple[tuple[str, str], ...] = (
    ("auto", "Automatic (System — English default)"),
    ("en", "English (Default)"),
    ("es", "Español (Spanish)"),
)


def _extract_lang_code(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        return ""
    for sep in (".", "@", "_", "-"):
        cleaned = cleaned.split(sep, 1)[0]
    return cleaned.lower()


def detect_system_language() -> str:
    """Detect user UI language from Linux locale env vars, defaulting to English."""
    candidates: list[str] = []
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        val = os.environ.get(var, "").strip()
        if not val:
            continue
        if var == "LANGUAGE":
            candidates.extend(part for part in val.split(":") if part.strip())
        else:
            candidates.append(val)
            break

    for item in candidates:
        low = item.strip().lower()
        if low in {"c", "posix"}:
            return DEFAULT_LOCALE
        code = _extract_lang_code(item)
        if code in BUNDLED_LOCALES:
            return code
    return DEFAULT_LOCALE


def get_active_language() -> str:
    """Resolve effective language: ANDROFUS_LANG > config language > system locale > en."""
    env_override = os.environ.get("ANDROFUS_LANG", "").strip().lower()
    if env_override in BUNDLED_LOCALES:
        return env_override
    if env_override == "auto":
        return detect_system_language()

    setting = get_language_setting()
    if setting in BUNDLED_LOCALES:
        return setting
    return detect_system_language()


@functools.lru_cache(maxsize=8)
def _load_catalog(lang: str) -> dict[str, str]:
    if lang == DEFAULT_LOCALE or lang not in BUNDLED_LOCALES:
        return {}
    path = os.path.join(os.path.dirname(__file__), "locales", f"{lang}.json")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def clear_i18n_cache() -> None:
    """Clear cached translation catalogs."""
    _load_catalog.cache_clear()


def tr(text: str, **kwargs: object) -> str:
    """Translate canonical English `text` into the active language and format placeholders."""
    lang = get_active_language()
    if lang == DEFAULT_LOCALE:
        template = text
    else:
        template = _load_catalog(lang).get(text, text)

    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, ValueError, IndexError):
            try:
                return text.format(**kwargs)
            except (KeyError, ValueError, IndexError):
                return template
    return template


_ = tr
