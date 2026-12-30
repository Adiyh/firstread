"""Turns a submission's files into text with a place for every piece, so quotes can be checked."""
import base64
import hashlib
import io
import re
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader

SAMPLES = Path(__file__).parent.parent / "samples"


@dataclass
class Document:
    name: str
    content: bytes
    later: bool = False  # Added after the first submission, usually the broker's reply.

    @property
    def suffix(self) -> str:
        return Path(self.name).suffix.lower()

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()

    @cached_property
    def places(self) -> dict[str, str]:
        """"page 1", "Locations row 3" or "line 4" -> its text."""
        return _places(self.suffix, self.content)

    def as_text(self) -> str:
        return "\n".join(f"[{place}] {text}" for place, text in self.places.items())


def _row(values) -> str:
    values = list(values)
    while values and values[-1] is None:
        values.pop()
    return " | ".join("(blank)" if v is None else str(v) for v in values)


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def _places(suffix: str, content: bytes) -> dict[str, str]:
    if suffix == ".pdf":
        return {f"page {n}": page.extract_text() for n, page in enumerate(PdfReader(io.BytesIO(content)).pages, 1)}
    if suffix == ".xlsx":
        book = load_workbook(io.BytesIO(content), data_only=True)
        return {f"{sheet.title} row {n}": _row(row) for sheet in book.worksheets
                for n, row in enumerate(sheet.iter_rows(values_only=True), 1) if any(v is not None for v in row)}
    return {f"line {n}": line for n, line in enumerate(_decode(content).splitlines(), 1) if line.strip()}


def load(reference: str, uploads=()) -> list[Document]:
    """The sample files for this reference, then anything uploaded, oldest first."""
    folder = SAMPLES / reference
    samples = sorted(folder.iterdir()) if folder.is_dir() else []
    return [Document(p.name, p.read_bytes()) for p in samples] + [
        Document(u.name, u.content, u.later) for u in uploads]


def content_blocks(docs: list[Document]) -> list[dict]:
    """Every document goes as labelled text, the same text quotes are checked against.

    PDFs are also attached as they are, for layout and scans. The text means a model or
    provider that handles attachments badly still sees what a PDF says.
    """
    blocks = []
    for doc in docs:
        text = doc.as_text() if any(doc.places.values()) else "(No readable text. See the attached file.)"
        when = "\nReceived later, after our questions to the broker." if doc.later else ""
        blocks.append({"type": "text", "text": f"Document: {doc.name}{when}\n{text}"})
        if doc.suffix == ".pdf":
            data = base64.standard_b64encode(doc.content).decode()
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
