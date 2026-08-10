"""Framework-agnostic manuscript loading: pull prose from a .docx or markdown/text file."""
from pathlib import Path


def load_manuscript(path: str | Path) -> str:
    """
    Return the manuscript content as markdown-renderable text.

    .docx is read paragraph-by-paragraph via python-docx (heading styles become
    "#"-prefixed lines so ui.markdown renders them as headings); .md/.txt files
    are already markdown and are returned as-is.
    """
    path = Path(path)
    if path.suffix.lower() == ".docx":
        return _load_docx(path)
    return path.read_text(encoding="utf-8")


def _load_docx(path: Path) -> str:
    from docx import Document  # heavy import, only needed for this path

    document = Document(str(path))
    lines: list[str] = []
    for paragraph in document.paragraphs:
        text = paragraph.text.strip()
        if not text:
            lines.append("")
            continue
        style = (paragraph.style.name or "").lower()
        if style.startswith("heading"):
            level = "".join(c for c in style if c.isdigit()) or "1"
            lines.append(f"{'#' * min(int(level), 6)} {text}")
        else:
            lines.append(text)
    return "\n\n".join(lines)
