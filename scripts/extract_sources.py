"""
Extract text from data/*.pdf, data/*.doc, data/*.docx into extracted_text/*.txt.

Usage (from project root, venv activated):
    python scripts/extract_sources.py
    python scripts/extract_sources.py --data-dir data --out-dir extracted_text
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ingestion.extract_sources import extract_data_folder  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser(description="Extract PDF/DOC/DOCX to extracted_text/*.txt")
    p.add_argument("--data-dir", type=Path, default=PROJECT_ROOT / "data", help="Source folder")
    p.add_argument("--out-dir", type=Path, default=PROJECT_ROOT / "extracted_text", help="Output .txt folder")
    args = p.parse_args()

    data_dir = args.data_dir.resolve()
    out_dir = args.out_dir.resolve()

    if not data_dir.is_dir():
        print(f"ERROR: Data directory not found: {data_dir}")
        return 1

    def _log(src: Path, dest: Path) -> None:
        print(f"  {src.name} -> {dest.name}")

    written, failures = extract_data_folder(data_dir, out_dir, on_file=_log)
    for name, err in failures:
        print(f"  FAILED {name}: {err}")
    if not written and not failures:
        print(f"No .pdf / .doc / .docx files in {data_dir}")
        return 1
    if not written:
        return 1

    print(f"\nWrote {len(written)} file(s) under {out_dir}")
    if failures:
        print(f"({len(failures)} file(s) failed — fix Word/LibreOffice or convert .doc to .docx.)")
    print("Next: python ingest_data.py")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
