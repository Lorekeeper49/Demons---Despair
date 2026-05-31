import flet as ft
import flet_audio as fa
import asyncio
import random
import json
from pathlib import Path
from modifiables import *

class RandomizedText(ft.Text):
    def __init__(self, text:str, others:list[str], *args, page: ft.Page = None, start_min=0.5, start_max=3.0, end_min=0.1, end_max=0.3, **kwargs):
        super().__init__(value=text, *args, **kwargs)
        self.original_text = text
        self.others = others
        self.running = False
        self.start_min = start_min
        self.start_max = start_max
        self.end_min = end_min
        self.end_max = end_max
        if page:
            page.run_task(self.animate_text_loop)

    async def animate_text_loop(self):
        self.running = True
        while self.running:
            # Show original text
            self.value = self.original_text
            self.update()
            await asyncio.sleep(random.uniform(self.start_min, self.start_max))

            # Show a random "glitch" choice
            if self.others:
                self.value = random.choice(self.others)
                self.update()
                await asyncio.sleep(random.uniform(self.end_min, self.end_max))
    
    def stop(self):
        self.running = False
    
    def will_unmount(self):
        self.stop()
        super().will_unmount()

_ASSETS_DIR = Path(__file__).parent / "assets"

def resolve_audio(name: str, audio_type: str) -> str:
    """Resolve an audio filename to a Flet asset URL.
    `name`: bare filename (no extension) or a full path (contains / or \\).
    `audio_type`: subfolder inside assets/audio/ to search.
    """
    if "/" in name or "\\" in name:
        if not Path(name).exists():
            raise FileNotFoundError(f"Audio file not found: {name}")
        return name
    base = _ASSETS_DIR / "audio" / audio_type / name
    for ext in ("mp3", "ogg", "wav"):
        if base.with_suffix(f".{ext}").exists():
            return f"/audio/{audio_type}/{name}.{ext}"
    raise FileNotFoundError(
        f"Audio file not found: {name} — "
        f"check assets/audio/{audio_type}/ for a valid .mp3, .ogg, or .wav"
    )

class Sound(fa.Audio):
    def __init__(self, src, volume: float = 1.0, *args, **kwargs):
        super().__init__(src=resolve_audio(src, "sounds"), *args, volume=volume*options["sound_effects_volume"], **kwargs)
        self.true_volume = volume
        sound_effects.append(self)
    
    def change_volume(self, volume: float):
        self.true_volume = volume
        self.volume = volume*options["sound_effects_volume"]
        self.update()
    
    def change_volume_options(self):
        self.volume = self.true_volume*options["sound_effects_volume"]
        self.update()

sound_effects = []
    
def on_sound_effects_volume_change(e):
    options["sound_effects_volume"] = e.control.value
    for sound in sound_effects:
        sound.change_volume_options()
    with open("options.json", "w", encoding="utf-8") as f:
        json.dump(options, f, ensure_ascii=False, indent=4)

class Music(fa.Audio):
    def __init__(self, src, loop_start: ft.DurationValue, loop_end: ft.DurationValue, title: str, volume: float = 1.0, *args, **kwargs):
        super().__init__(src=resolve_audio(src, "music"), *args, volume=volume*options["music_volume"], **kwargs)
        self.loop_start = loop_start
        self.loop_end = loop_end
        self.title = title
        self.true_volume = volume
        BGMs.append(self)
    
    async def music_loop(self):
        while True:
            try:
                current = await self.get_current_position()
                if current.in_milliseconds >= self.loop_end:
                    # await self.pause()
                    await self.seek(self.loop_start)
                    self.update()
            except:
                pass
    
    def change_music(self, src: str, title: str):
        self.src = src
        self.title = title
        self.update()
    
    def change_loop(self, loop_start: ft.DurationValue, loop_end: ft.DurationValue):
        self.loop_start = loop_start
        self.loop_end = loop_end
    
    def change_volume(self, volume: float):
        self.true_volume = volume
        self.volume = volume*options["music_volume"]
        self.update()
    
    def change_volume_options(self):
        self.volume = self.true_volume*options["music_volume"]
        self.update()

BGMs = []

def on_music_volume_change(e):
    options["music_volume"] = e.control.value
    for music in BGMs:
        music.change_volume_options()
    with open("options.json", "w", encoding="utf-8") as f:
        json.dump(options, f, ensure_ascii=False, indent=4)

class Voice(fa.Audio):
    """Audio control that drives a subtitle ft.Text from a .srt or .json file.

    Subtitle formats supported
    ──────────────────────────
    SRT  (.srt)  Standard SubRip format:
        1
        00:00:00,000 --> 00:00:02,500
        Hello!

    JSON (.json) Simple array:
        [{"start": 0, "end": 2500, "text": "Hello!"}]

    Usage
    ─────
        label = ft.Text("", color="white", size=14)
        voice = Voice(src="line01", subtitle_text=label)
        page.overlay.append(voice)
        # when you want to play:
        page.run_task(voice.subtitle_loop)
    """

    _POLL_INTERVAL = 0.05  # seconds between position checks
    _VOICELINES_DIR = Path(__file__).parent / "assets" / "audio" / "voicelines"

    @classmethod
    def _resolve_subtitle(cls, src: str) -> Path:
        """Return the .srt path for src, falling back to .json if .srt is absent."""
        srt = cls._VOICELINES_DIR / f"{src}.srt"
        return srt if srt.exists() else cls._VOICELINES_DIR / f"{src}.json"

    def __init__(
        self,
        src: str,
        subtitle_text: ft.Text,
        title: str = "",
        volume: float = 1.0,
        *args,
        **kwargs,
    ):
        super().__init__(src=resolve_audio(src, "voicelines"), *args, volume=volume*options["voice_volume"], **kwargs)
        self.title = title
        self.subtitle_file = self._resolve_subtitle(src)
        self.subtitle_text = subtitle_text
        self.true_volume = volume
        # List of (start_ms, end_ms, text) once loaded
        self._subtitles: list[tuple[int, int, str]] = []
        self._loaded = False
        self._running = False

    # ── Subtitle parsing ───────────────────────────────────────────────────────

    @staticmethod
    def _srt_time_to_ms(time_str: str) -> int:
        """'HH:MM:SS,mmm' → milliseconds."""
        time_str = time_str.strip()
        h, m, rest = time_str.split(":")
        s, ms = rest.replace(",", ".").split(".")
        return int(h) * 3_600_000 + int(m) * 60_000 + int(s) * 1_000 + int(ms)

    def _parse_srt(self, text: str) -> list[tuple[int, int, str]]:
        entries = []
        for block in text.strip().split("\n\n"):
            lines = block.strip().splitlines()
            if len(lines) < 3:
                continue
            try:
                start_str, end_str = lines[1].split(" --> ")
                entries.append((
                    self._srt_time_to_ms(start_str),
                    self._srt_time_to_ms(end_str),
                    "\n".join(lines[2:]),
                ))
            except (ValueError, IndexError):
                continue
        return entries

    def _parse_json(self, text: str) -> list[tuple[int, int, str]]:
        return [
            (int(e["start"]), int(e["end"]), str(e["text"]))
            for e in json.loads(text)
        ]

    def _load_subtitles(self):
        path = self.subtitle_file  # already a Path from _resolve_subtitle
        try:
            raw = path.read_text(encoding="utf-8")
            if path.suffix.lower() == ".json":
                self._subtitles = self._parse_json(raw)
            else:
                self._subtitles = self._parse_srt(raw)
        except Exception:
            self._subtitles = []
        self._loaded = True

    # ── Subtitle loop (run as a page task) ────────────────────────────────────

    async def subtitle_loop(self):
        """Poll playback position and update subtitle_text accordingly.
        Run with page.run_task(voice.subtitle_loop).
        """
        if not self._loaded:
            self._load_subtitles()

        self._running = True
        last_text = None
        while self._running:
            try:
                pos = await self.get_current_position()
                ms = pos.in_milliseconds

                current = ""
                for start, end, text in self._subtitles:
                    if start <= ms < end:
                        current = text
                        break

                if current != last_text:
                    self.subtitle_text.value = current
                    self.subtitle_text.update()
                    last_text = current
            except Exception:
                pass

            await asyncio.sleep(self._POLL_INTERVAL)

    def stop(self):
        """Stop the subtitle loop and clear the subtitle text."""
        self._running = False
        self.subtitle_text.value = ""
        self.subtitle_text.update()

    # ── Convenience ───────────────────────────────────────────────────────────

    def change_voice(self, src: str, title: str = ""):
        """Swap to a different audio/subtitle pair without rebuilding the widget."""
        self.src = f"/audio/voicelines/{src}.mp3"
        self.subtitle_file = self._resolve_subtitle(src)
        self.title = title
        self._subtitles = []
        self._loaded = False
        self.subtitle_text.value = ""
        self.subtitle_text.update()
        self.update()

voicelines = []

def on_voice_volume_change(e):
    options["voice_volume"] = e.control.value
    for voice in voicelines:
        voice.change_volume_options()
    with open("options.json", "w", encoding="utf-8") as f:
        json.dump(options, f, ensure_ascii=False, indent=4)

# ── Voice singleton ────────────────────────────────────────────────────────────

_voice_instance: Voice | None = None

async def play_voice(
    page: ft.Page,
    voice_file: str,
    subtitle_text: ft.Text,
):
    """Play a voice line, displaying subtitles in subtitle_text.

    Subtitle file is resolved automatically: looks for
    assets/audio/voicelines/{voice_file}.srt, falls back to .json.

    Uses a singleton Voice control so page.overlay is never polluted with
    multiple audio nodes. Calling this while a line is already playing
    will interrupt it and start the new one immediately.
    """
    global _voice_instance

    if _voice_instance is None:
        _voice_instance = Voice(
            src=voice_file,
            subtitle_text=subtitle_text,
            autoplay=False,
        )
        page.overlay.append(_voice_instance)
        page.update()
    else:
        _voice_instance.stop()                          # halt old subtitle loop
        _voice_instance.subtitle_text = subtitle_text  # point at new text widget
        _voice_instance.change_voice(voice_file)

    await _voice_instance.play()
    page.run_task(_voice_instance.subtitle_loop)
