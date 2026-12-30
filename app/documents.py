"""Reads a submission's files into text with a place for every piece, so quotes can be checked."""
import base64
import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader

SAMPLES = Path(__file__).parent.parent / "samples"


@dataclass
class Document:
    name: str
    path: Path
    places: dict[str, str]  # "page 1" or "Locations row 3" or "line 4" -> its text

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def as_text(self) -> str:
        return "\n".join(f"[{place}] {text}" for place, text in self.places.items())


def _cell(value) -> str:
    return "(blank)" if value is None else str(value)


def _places(path: Path) -> dict[str, str]:
    if path.suffix == ".pdf":
        return {f"page {n}": page.extract_text() for n, page in enumerate(PdfReader(path).pages, 1)}
    if path.suffix == ".xlsx":
        book = load_workbook(path, data_only=True)
        return {f"{sheet.title} row {n}": " | ".join(map(_cell, row))
                for sheet in book for n, row in enumerate(sheet.iter_rows(values_only=True), 1) if any(row)}
    lines = path.read_text(encoding="utf-8").splitlines()
    return {f"line {n}": line for n, line in enumerate(lines, 1) if line.strip()}


def names(reference: str) -> list[str]:
    folder = SAMPLES / reference
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def load(reference: str) -> list[Document]:
    paths = [SAMPLES / reference / name for name in names(reference)]
    return [Document(p.name, p, _places(p)) for p in paths]


def content_blocks(docs: list[Document]) -> list[dict]:
    """Every document goes as labelled text, the same text quotes are checked against.

    PDFs are also attached as they are, for layout and scans. The text means a model or
    provider that handles attachments badly still sees what a PDF says.
    """
    blocks = []
    for doc in docs:
        text = doc.as_text() if any(doc.places.values()) else "(No readable text. See the attached file.)"
        blocks.append({"type": "text", "text": f"Document: {doc.name}\n{text}"})
        if doc.path.suffix == ".pdf":
            data = base64.standard_b64encode(doc.path.read_bytes()).decode()
            blocks.append({"type": "file", "file": {
                "filename": doc.name, "file_data": f"data:application/pdf;base64,{data}"}})
    return blocks


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def find_quote(docs: list[Document], name: str, quote: str) -> str | None:
    """The place in the named document where the quote really appears, or None."""
    wanted = _plain(quote)
    if not wanted:
        return None
    for doc in docs:
        if doc.name == name:
            return next((place for place, text in doc.places.items() if wanted in _plain(text)), None)
    return None
