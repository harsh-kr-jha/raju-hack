"""The shared language catalog uses Sarvam REST language codes without -IN."""
import json
from pathlib import Path

_CATALOG = Path(__file__).with_name("raju_app") / "assets" / "languages.json"
LANGUAGES = {row["code"]: row for row in json.loads(_CATALOG.read_text(encoding="utf-8"))}
BULBUL_LANGUAGES = frozenset(code for code, row in LANGUAGES.items() if row["speech"])


def conversation_language(language):
    return "hi" if language == "hi" else "en"
