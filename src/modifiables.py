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