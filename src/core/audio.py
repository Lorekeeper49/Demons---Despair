"""Framework-agnostic audio helpers: path resolution and subtitle parsing."""
import json
import re
from pathlib import Path

_ASSETS_DIR = Path(__file__).parent.parent / "assets"


def list_audio_files(audio_type: str) -> list[str]:
    """List available track names (no extension) for a channel, e.g. list_audio_files('music')."""
    base = _ASSETS_DIR / "audio" / audio_type
    if not base.exists():
        return []
    return sorted({p.stem for p in base.iterdir() if p.suffix.lower() in (".mp3", ".ogg", ".wav")})


def resolve_audio(name: str, audio_type: str) -> Path:
    """Return the Path to an audio file, checking mp3/ogg/wav. Raises FileNotFoundError if none found."""
    base = _ASSETS_DIR / "audio" / audio_type
    stem = Path(name).stem
    for ext in ("mp3", "ogg", "wav"):
        candidate = base / f"{stem}.{ext}"
        if candidate.exists():
            return candidate
    raise FileNotFoundError(f"No audio file found for '{name}' in '{base}'")


def resolve_subtitle(src: str, audio_type: str) -> Path | None:
    """Look for a subtitle file (.srt then .json) alongside the audio file."""
    base = _ASSETS_DIR / "audio" / audio_type
    stem = Path(src).stem
    for ext in ("srt", "json"):
        candidate = base / f"{stem}.{ext}"
        if candidate.exists():
            return candidate
    return None


def parse_srt(path: Path) -> list[dict]:
    """
    Parse SRT into [{start, end, label, text}] with times in seconds.

    Expected block format (no index number):
        HH:MM:SS,ms --> HH:MM:SS,ms
        Speaker Name
        What's said

    An optional leading index line (a bare number) is skipped if present.
    """
    subtitles = []
    raw = path.read_text(encoding="utf-8")
    for block in re.split(r"\n\n+", raw.strip()):
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue

        i = 0
        # Skip optional numeric index
        if lines[0].strip().isdigit():
            i = 1

        if i >= len(lines):
            continue

        # Time line
        m = re.match(
            r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)",
            lines[i],
        )
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end   = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        i += 1

        # Speaker label
        label = lines[i].strip() if i < len(lines) else ""
        i += 1

        # Remaining lines → dialogue text
        text = " ".join(lines[i:]).strip() if i < len(lines) else ""

        if text:
            subtitles.append({"start": start, "end": end, "label": label, "text": text})
    return subtitles


def parse_subtitle_json(path: Path) -> list[dict]:
    """
    Parse a JSON subtitle file into [{start, end, label, text}] with times in seconds.

    Expected format:
        [{"start": float, "end": float, "label": "name", "text": "dialogue"}, ...]
    """
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return [
        {
            "start": float(s["start"]),
            "end":   float(s["end"]),
            "label": s.get("label", ""),
            "text":  s.get("text", ""),
        }
        for s in data
    ]


def load_subtitles(path: Path) -> list[dict]:
    if path.suffix.lower() == ".srt":
        return parse_srt(path)
    return parse_subtitle_json(path)
