import json
from pathlib import Path

_TRANSLATIONS_FILE = Path(__file__).parent.parent / "translations.json"

page_subroute:str = "" # might need this, but not sure yet
selected_character = None  # set before pushing /character_detail

options = {
    "music_volume": 0.5,
    "sound_effects_volume": 0.5,
    "voice_volume": 0.5,
    "language": "English",
}

try:
    with open("options.json", "r", encoding="utf-8") as f:
        options = json.load(f)
except:
    pass

with open(_TRANSLATIONS_FILE, "r", encoding="utf-8") as _f:
    TRANSLATIONS: dict = json.load(_f)

def t(key: str) -> str:
    lang = options.get("language", "English")
    lang_table = TRANSLATIONS.get(lang, TRANSLATIONS["English"])
    return lang_table.get(key, TRANSLATIONS["English"].get(key, key))

def get_language_options() -> list[str]:
    return list(TRANSLATIONS.keys())