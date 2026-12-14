"""Bounded native document extraction. Run binary parsers in a disposable process."""
import io
import json
import re
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path

MAX_UPLOAD = 5 * 1024 * 1024
MAX_TEXT = 180_000
MAX_PAGES = 100


class InputError(ValueError):
    def __init__(self, message, status=422):
        super().__init__(message)
        self.status = status


def validate(name, data):
    ext = Path(name).suffix.lower()[1:]
    if len(data) > MAX_UPLOAD:
        raise InputError("Choose a resume up to 5 MB.", 413)
    if not data:
        raise InputError("This file is empty. Choose another file or paste your resume.")
    if ext == "pdf" and data.startswith(b"%PDF-"):
        return ext
    if ext == "docx" and data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                items = archive.infolist()
                if len(items) > 2048 or sum(i.file_size for i in items) > 32 * 1024 * 1024:
                    raise InputError("This Word document is too large to unpack. Paste the text instead.", 413)
                if {"[Content_Types].xml", "word/document.xml"}.issubset(archive.namelist()):
                    return ext
        except zipfile.BadZipFile:
            pass
    if ext == "txt":
        try:
            value = data.decode("utf-8-sig")
        except UnicodeError:
            raise InputError("Save this text as UTF-8 or paste it into the studio.", 415) from None
        if not re.search(r"[\x00-\x08\x0b\x0e-\x1f]", value) and not data.startswith((b"%PDF-", b"PK\x03\x04")):
            if not value.strip():
                raise InputError("This file is empty. Paste your resume text.")
            return ext
    raise InputError("Choose a PDF, DOCX or UTF-8 TXT file matching its extension, or paste your resume.", 415)


def readable(text):
    return sum(c.isalnum() for c in text) >= 18


def normalize(text):
    return unicodedata.normalize("NFC", text).replace("\r\n", "\n").replace("\r", "\n").strip()


def pdf_text(page):
    """Preserve reading order while recovering spacing and wrapped prose."""
    text = page.extract_text() or ""
    if not readable(text) or len(text) > MAX_TEXT:
        return text
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Styled text runs can lose spaces in plain extraction. Use the layout
    # spacing only where both extractors agree on every non-whitespace character.
    try:
        layout = [" ".join(line.split()) for line in
                  page.extract_text(extraction_mode="layout").splitlines() if line.strip()]
    except (ValueError, KeyError, IndexError, TypeError, ZeroDivisionError):
        layout = []
    if len(lines) == len(layout):
        for i, (line, candidate) in enumerate(zip(lines, layout)):
            if len(candidate) > len(line) and "".join(line.split()) == "".join(candidate.split()):
                lines[i] = candidate

    paragraphs = []
    previous = ""
    for line in lines:
        # A line filling the column may continue with a lowercase word,
        # a number, or an acronym. Keep headings, new bullets and dates apart.
        continuation = re.match(r"(?:[a-z]|[A-Z]{2,}s?\b|\d{1,3}\s+[a-z])", line)
        if (len(previous) >= 78 and not previous.endswith((".", "!", "?", ":"))
                and continuation and not re.match(r"^[^.,]{1,28}:", line)
                and not re.search(r"[@|]|https?://", previous + " " + line)):
            paragraphs[-1] += " " + line
        else:
            paragraphs.append(line)
        previous = line
    return "\n".join(paragraphs)


def inspect_native(kind, data):
    parts = []
    missing = []
    total = 0

    def add(text, location, page=None):
        nonlocal total
        text = normalize(text)
        total += len(text) + 1
        if total > MAX_TEXT or len(parts) >= 8000:
            raise InputError("This resume is too long. Paste the sections you want to use.")
        if text:
            parts.append({"text": text, "location": location, "page": page})

    if kind == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise InputError("This PDF is locked. Paste your resume or upload an unlocked copy.")
        if len(reader.pages) > MAX_PAGES:
            raise InputError("Choose a PDF with up to 100 pages, or paste the relevant text.")
        for number, page in enumerate(reader.pages, 1):
            text = pdf_text(page)
            add(text, f"Page {number}", number)
            if not readable(text):
                missing.append(number)
    elif kind == "docx":
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        def walk(container, prefix=""):
            for index, item in enumerate(container.iter_inner_content(), 1):
                if isinstance(item, Paragraph):
                    add(item.text, f"{prefix}Paragraph {index}")
                elif isinstance(item, Table):
                    seen = set()
                    for row_num, row in enumerate(item.rows, 1):
                        for col_num, cell in enumerate(row.cells, 1):
                            if cell._tc not in seen:
                                seen.add(cell._tc)
                                walk(cell, f"{prefix}Table {index}, row {row_num}, cell {col_num}, ")
        walk(Document(io.BytesIO(data)))
    else:
        for index, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
            add(line, f"Line {index}")
    return {"parts": parts, "missing": missing}


def parse_binary(kind, data, page=None):
    args = [sys.executable, "-m", "prepbit.ingest", kind]
    if page is not None:
        args.append(str(page))
    try:
        run = subprocess.run(args, input=data, capture_output=True, timeout=20,
                             cwd=Path(__file__).resolve().parents[1])
    except subprocess.TimeoutExpired:
        raise InputError("This document took too long to read. Paste your resume text.") from None
    if run.returncode:
        message = run.stdout.decode("utf-8", errors="replace") if run.returncode == 2 else ""
        raise InputError(message or "This document could not be read. Paste your resume text.")
    return run.stdout if page is not None else json.loads(run.stdout)


if __name__ == "__main__":
    source = sys.stdin.buffer.read(MAX_UPLOAD + 1)
    try:
        if len(sys.argv) == 3:
            from pypdf import PdfReader, PdfWriter
            writer = PdfWriter()
            writer.add_page(PdfReader(io.BytesIO(source)).pages[int(sys.argv[2]) - 1],
                            excluded_keys=["/Annots", "/AA"])
            out = io.BytesIO()
            writer.write(out)
            sys.stdout.buffer.write(out.getvalue())
        else:
            sys.stdout.buffer.write(json.dumps(inspect_native(sys.argv[1], source)).encode())
    except InputError as error:
        sys.stdout.buffer.write(str(error).encode())
        sys.exit(2)
    except Exception:
        sys.exit(1)
