import json

page_subroute:str = "" # might need this, but not sure yet

options = {
    "music_volume": 0.5,
    "sound_effects_volume": 0.5,
    "language": "English",
}

try:
    with open("options.json", "r") as f:
        options = json.load(f)
except:
    pass


def t(key: str) -> str:
    """Return the translated string for the current language.
    Falls back to English if the key is missing in the selected language."""
    TRANSLATIONS = {}
    with open("translations.json", "r", encoding="utf-8") as f:
        TRANSLATIONS = json.load(f)
    lang = options.get("language", "English")
    lang_table = TRANSLATIONS.get(lang, TRANSLATIONS["English"])
    return lang_table.get(key, TRANSLATIONS["English"].get(key, key))

def get_language_options():
    TRANSLATIONS = {}
    with open("translations.json", "r", encoding="utf-8") as f:
        TRANSLATIONS = json.load(f)
    return list(TRANSLATIONS.keys())