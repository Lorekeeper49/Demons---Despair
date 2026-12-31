import json
from core.paths import data_path, user_path

_TRANSLATIONS_FILE = data_path("translations.json")
_OPTIONS_FILE = user_path("options.json")

options: dict = {
    "music_volume": 0.5,
    "ambience_volume": 0.5,
    "sound_effects_volume": 0.5,
    "voice_volume": 0.5,
    "language": "English",
    "table_url": "",  # the table last joined (both apps' Tables screen starts with it)
    "table_audio": True,  # whether a player hears what the DM plays (core/table_audio.py)
    "enemy_speed": "normal",  # how fast CPU turns play: a key of core.battle_setup.ENEMY_SPEEDS
}

try:
    with open(_OPTIONS_FILE, "r", encoding="utf-8") as _f:
        options.update(json.load(_f))
except Exception:
    pass


def save_options() -> None:
    with open(_OPTIONS_FILE, "w", encoding="utf-8") as f:
        json.dump(options, f, indent=2)


with open(_TRANSLATIONS_FILE, "r", encoding="utf-8") as _f:
    TRANSLATIONS: dict = json.load(_f)


def t(key: str) -> str:
    lang = options.get("language", "English")
    lang_table = TRANSLATIONS.get(lang, TRANSLATIONS["English"])
    return lang_table.get(key, TRANSLATIONS["English"].get(key, key))


def get_language_options() -> list[str]:
    return list(TRANSLATIONS.keys())
