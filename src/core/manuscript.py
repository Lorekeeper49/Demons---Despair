"""Framework-agnostic manuscript loading: pull prose from a .docx or markdown/text file."""
import re
from pathlib import Path


def load_manuscript(path: str | Path) -> str:
    """
    Return the manuscript content as markdown-renderable text.

    .docx is read through python-docx: titles and headings become "#" lines, list items "- " lines,
    bold and italics are kept, tables become one line per row, and everything the author typed is
    escaped, so a literal "*snap fingers*", "[IMPROV]" or "<look>" shows exactly as written.
    .md/.txt files are already markdown and are returned as-is.
    """
    path = Path(path)
    if path.suffix.lower() == ".docx":
        return _load_docx(path)
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # a .txt from an older Windows editor


def _escape(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"([\\`*_\[\]{}#])", r"\\\1", text)
    return text.replace("|", "&#124;").replace("~", "&#126;")  # (no backslash escape for these two)


def _escape_start(line: str) -> str:
    """Keep a line that starts like a markdown list ("1. ", "- ", "+ ") or rule from turning into one."""
    return re.sub(r"^(\s*)(\d+)([.)])(?=\s|$)", r"\1\2\\\3", re.sub(r"^(\s*)([-+=])", r"\1\\\2", line))


def _run_markdown(run) -> str:
    text = run.text.replace("\t", "    ")
    core = text.strip()
    if not core:
        return text
    marker = ("**" if run.bold else "") + ("*" if run.italic else "")
    lead, trail = text[:len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    return f"{lead}{marker}{_escape(core)}{marker[::-1]}{trail}"


def _paragraph_markdown(paragraph) -> str:
    # Word splits one stretch of text into many runs; join the ones that look the same first, or
    # their markers would run into each other ("**a****b**").
    pieces: list = []
    for item in paragraph.iter_inner_content():
        for run in getattr(item, "runs", [item]):  # a hyperlink holds runs of its own
            look = (bool(run.bold), bool(run.italic))
            if pieces and pieces[-1].look == look:
                pieces[-1].text += run.text
            else:
                pieces.append(_Piece(run.text, look))
    text = "".join(_run_markdown(piece) for piece in pieces).strip()
    if not text:
        return ""
    text = "  \n".join(_escape_start(line.strip()) for line in text.split("\n"))  # a line break in a paragraph

    style = ((paragraph.style.name if paragraph.style is not None else "") or "").lower()
    if style == "title" or style.startswith("heading"):
        digits = re.search(r"\d+", style)
        level = 1 if style == "title" else min(int(digits.group()) if digits else 1, 6)
        return f"{'#' * level} {' '.join(text.split())}"
    properties = paragraph._p.pPr
    if style.startswith("list") or (properties is not None and properties.numPr is not None):
        return f"- {text}"
    return text


class _Piece:
    def __init__(self, text: str, look: tuple[bool, bool]) -> None:
        self.text, self.look = text, look
        self.bold, self.italic = look


def _load_docx(path: Path) -> str:
    from docx import Document  # heavy import, only needed for this path

    lines: list[str] = []
    for block in Document(str(path)).iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                cells = [" ".join(_escape(cell.text).split()) for cell in row.cells]
                lines.append(" — ".join(cell for cell in cells if cell))
        else:
            lines.append(_paragraph_markdown(block))
    return "\n\n".join(lines)
