"""
Segmented/looping music "song" definitions — see
src/assets/audio/music/template/how the music works.txt for the format this
implements. Pure Python (no NiceGUI) so the file-resolution logic is
unit-testable without a browser.
"""
import json
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED_EXTENSIONS = ("wav", "mp3", "ogg", "opus")


@dataclass
class SongSegment:
    index: int
    path: Path
    is_loop: bool  # filename has a "-loop" marker -- see the format doc


@dataclass
class Song:
    title: str
    credits: str
    json_path: Path
    folder: Path
    segments: list[SongSegment]
    loop_starts: list[float] = field(default_factory=list)
    loop_ends: list[float] = field(default_factory=list)

    @property
    def is_single_file(self) -> bool:
        return len(self.segments) == 1


def _find_file(folder: Path, stem: str) -> Path | None:
    for ext in SUPPORTED_EXTENSIONS:
        candidate = folder / f"{stem}.{ext}"
        if candidate.exists():
            return candidate
    return None


def _any_audio_file(folder: Path, exclude: Path) -> Path:
    """Alphabetically-first supported audio file in folder, other than `exclude`."""
    candidates = sorted(
        p for p in folder.iterdir()
        if p.is_file() and p != exclude and p.suffix.lower().lstrip(".") in SUPPORTED_EXTENSIONS
    )
    if not candidates:
        raise FileNotFoundError(f"No audio file found in {folder}")
    return candidates[0]


def _resolve_segment(folder: Path, index: int, prefix: str, suffix: str) -> SongSegment:
    """
    Naming convention: "[prefix]-[index]-[suffix].[ext]" — the hyphen before
    an empty suffix is dropped. A "-loop" marker just before the extension
    (checked first) means this segment's own audio loops start-to-end.
    """
    base = f"{prefix}-{index}" + (f"-{suffix}" if suffix else "")
    loop_path = _find_file(folder, f"{base}-loop")
    if loop_path is not None:
        return SongSegment(index=index, path=loop_path, is_loop=True)
    plain_path = _find_file(folder, base)
    if plain_path is not None:
        return SongSegment(index=index, path=plain_path, is_loop=False)
    raise FileNotFoundError(f"No audio file found for segment {index} ('{base}.*') in {folder}")


def load_song(json_path: str | Path) -> Song:
    json_path = Path(json_path)
    folder = json_path.parent
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    title = data.get("title") or json_path.stem
    credits = data.get("credits", "")
    file_count = int(data.get("file_count", 1))
    prefix = data.get("file_prefix", "audio")
    suffix = data.get("file_suffix", "")
    loop_starts = [float(x) for x in data.get("loop_starts", [])]
    loop_ends = [float(x) for x in data.get("loop_ends", [])]

    if file_count == 1:
        # "the program will just look for any supported audio file that
        # exists in that folder" -- no prefix/index matching in this case.
        path = _any_audio_file(folder, exclude=json_path)
        segments = [SongSegment(index=0, path=path, is_loop=path.stem.endswith("-loop"))]
    else:
        segments = [_resolve_segment(folder, i, prefix, suffix) for i in range(file_count)]

    if loop_starts or loop_ends:
        if len(segments) != 1:
            raise ValueError("loop_starts/loop_ends only work for a single-file song (file_count 1)")
        if len(loop_starts) != len(loop_ends):
            raise ValueError("The lists for the loop starts and loop ends must both be the same length.")

    return Song(
        title=title, credits=credits, json_path=json_path, folder=folder,
        segments=segments, loop_starts=loop_starts, loop_ends=loop_ends,
    )
