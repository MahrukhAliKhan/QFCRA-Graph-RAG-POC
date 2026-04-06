"""
Extract plain text from PDF, DOCX, and legacy DOC files for ingestion.

- PDF: pdfplumber (text + tables as tab-separated rows), page markers --- Page N ---
  (matches parser expectations from Azure-style extraction).
- DOCX: python-docx
- DOC: Windows Word automation (pywin32) if available, else LibreOffice headless if soffice is on PATH.
"""
#Import necessary libraries
from __future__ import annotations
import pdfplumber
import win32com.client  # type: ignore
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

PAGE_MARKER_TEMPLATE = "--- Page {n} ---"

# Function to convert the tables to text
def _tables_to_text(page) -> str:
    """Append table rows as tab-separated lines (preserves columns for RAG)."""
    parts: list[str] = []
    try:
        tables = page.extract_tables() or []
    except Exception:
        return ""
    for table in tables:
        if not table:
            continue
        for row in table:
            if not row:
                continue
            cells = [str(c).strip() if c is not None else "" for c in row]
            if any(cells):
                parts.append("\t".join(cells))
    return "\n".join(parts) if parts else ""

#Function to extract the text from the PDF
def extract_pdf_text(pdf_path: Path) -> str:
    """Extract text and tables from a text-based PDF, with page markers."""

    blocks: list[str] = []
    with pdfplumber.open(pdf_path) as pdf:
        for i, page in enumerate(pdf.pages, start=1):
            blocks.append(PAGE_MARKER_TEMPLATE.format(n=i))
            text = page.extract_text() or ""
            text = text.strip()
            tbl = _tables_to_text(page)
            if tbl:
                if text:
                    text = text + "\n\n" + tbl
                else:
                    text = tbl
            blocks.append(text if text else "")
    return "\n".join(blocks).strip() + "\n"

#Function to extract the text from the DOCX
def extract_docx_text(docx_path: Path) -> str:
    """Extract text from .docx (paragraphs only; tables as tab-separated)."""
    from docx import Document

    doc = Document(docx_path)
    lines: list[str] = []
    for p in doc.paragraphs:
        t = (p.text or "").strip()
        if t:
            lines.append(t)
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                lines.append("\t".join(cells))
    return "\n".join(lines).strip() + "\n"

#Function to extract the text from the DOC via Microsoft Word (Windows)
def extract_doc_word_automation(doc_path: Path) -> str:
    """Extract .doc via Microsoft Word (Windows)."""

    word = win32com.client.Dispatch("Word.Application")
    word.Visible = False
    doc = None
    try:
        doc = word.Documents.Open(str(doc_path.resolve()))
        text = doc.Content.Text
        return str(text).strip() + "\n"
    finally:
        if doc is not None:
            doc.Close(False)
        word.Quit()

#Function to extract the text from the DOC via LibreOffice
def extract_doc_libreoffice(doc_path: Path) -> str:
    """Convert .doc to .txt via LibreOffice headless; read UTF-8 text."""
    soffice = shutil.which("soffice") or shutil.which("soffice.exe")
    if not soffice:
        raise RuntimeError(
            "Legacy .doc requires Microsoft Word (pywin32) or LibreOffice (soffice on PATH)."
        )
    with tempfile.TemporaryDirectory() as tmp:
        outdir = Path(tmp)
        subprocess.run(
            [
                soffice,
                "--headless",
                "--convert-to",
                "txt:Text",
                str(doc_path.resolve()),
                "--outdir",
                str(outdir),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
        stem = doc_path.stem
        txt_file = outdir / f"{stem}.txt"
        if not txt_file.exists():
            candidates = list(outdir.glob("*.txt"))
            if not candidates:
                raise RuntimeError("LibreOffice did not produce a .txt file.")
            txt_file = candidates[0]
        return txt_file.read_text(encoding="utf-8", errors="replace")

#Function to extract the text from the DOC
def extract_doc_text(doc_path: Path) -> str:
    """Extract legacy Word .doc: try Word COM (pywin32), then LibreOffice."""
    errs: list[str] = []
    try:
        return extract_doc_word_automation(doc_path)
    except ImportError as e:
        errs.append(f"pywin32/Word not available: {e}")
    except Exception as e:
        errs.append(f"Word automation: {e}")
    try:
        return extract_doc_libreoffice(doc_path)
    except Exception as e:
        errs.append(f"LibreOffice: {e}")
    raise RuntimeError(
        "Legacy .doc needs Microsoft Word (pip install pywin32) or LibreOffice on PATH. "
        + " | ".join(errs)
    )

#Function to extract the text from the source file
def extract_source_file(path: Path) -> str:
    """Dispatch by extension."""
    suf = path.suffix.lower()
    if suf == ".pdf":
        return extract_pdf_text(path)
    if suf == ".docx":
        return extract_docx_text(path)
    if suf == ".doc":
        return extract_doc_text(path)
    raise ValueError(f"Unsupported format: {path.name}")

#Function to get the default text name
def default_txt_name(source: Path) -> str:
    """Output .txt basename from source file."""
    safe = re.sub(r"[^\w\-.]+", "_", source.stem)
    return f"{safe}.txt"

#Function to extract the data from the folder
def extract_data_folder(
    data_dir: Path,
    out_dir: Path,
    *,
    on_file: Callable[[Path, Path], None] | None = None,
    continue_on_error: bool = True,
) -> tuple[list[Path], list[tuple[str, str]]]:
    """
    Extract all .pdf, .doc, .docx under data_dir into out_dir as .txt files.
    Returns (written paths, failures as (filename, error message)).
    If continue_on_error is False, raises on first failure.
    """
    patterns = ("*.pdf", "*.doc", "*.docx")
    files: list[Path] = []
    for pat in patterns:
        files.extend(sorted(data_dir.glob(pat)))
    if not files:
        return [], []

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    failures: list[tuple[str, str]] = []
    for src in files:
        try:
            text = extract_source_file(src)
        except Exception as e:
            msg = str(e)
            if not continue_on_error:
                raise RuntimeError(f"Failed to extract {src.name}: {e}") from e
            failures.append((src.name, msg))
            continue
        out_name = default_txt_name(src)
        dest = out_dir / out_name
        dest.write_text(text, encoding="utf-8")
        written.append(dest)
        if on_file:
            on_file(src, dest)
    return written, failures
