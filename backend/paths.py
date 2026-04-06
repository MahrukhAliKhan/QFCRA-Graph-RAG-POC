"""Project paths for ingestion (single place for TXT input directory)."""
import os
from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def ingest_txt_dir() -> Path:
    """Directory of .txt files for parse/chunk/graph (default: extracted_text/)."""
    override = os.environ.get("INGEST_TXT_DIR", "").strip()
    if override:
        return Path(override)
    return project_root() / "extracted_text"


def raw_data_dir() -> Path:
    """Original PDF/DOC/DOCX before extraction (default: data/)."""
    override = os.environ.get("RAW_DATA_DIR", "").strip()
    if override:
        return Path(override)
    return project_root() / "data"
