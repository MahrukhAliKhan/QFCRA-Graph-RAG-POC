"""
Ingest TXT files from extracted_text/ (from scripts/extract_sources.py) or INGEST_TXT_DIR.

Run extraction first:  python scripts/extract_sources.py
Then:                 python ingest_data.py
Optional:              python ingest_data.py --extract  # run extraction then ingest

Other flags:
    python ingest_data.py --skip-graph   # Skip Neo4j when not running
    DRY_RUN=True python ingest_data.py  # Skip Azure indexing, only build graph
"""
#Import necessary libraries
import argparse
import json
import os
import sys
from pathlib import Path
# Load .env BEFORE any other imports that use env vars
from dotenv import load_dotenv
load_dotenv()
# Ensure project root is in path
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
from backend.ingestion.parser import parse_txt, parse_txt_directory
from backend.ingestion.chunker import chunk_parsed_regulation
from backend.ingestion.graph_builder import build_graph_from_parsed
from backend.services.neo4j_service import get_neo4j_driver, clear_graph
from backend.ingestion.vector_indexer import index_chunks
from backend.paths import ingest_txt_dir, raw_data_dir

# DATA_DIR: directory where parsed .txt files live (default extracted_text/)
DATA_DIR = ingest_txt_dir()


def _apply_source_prefix(parsed: dict, prefix: str) -> None:
    """Prefix node IDs when ingesting multiple files to avoid Neo4j collisions."""
    if parsed.get("parts"):
        for p in parsed["parts"]:
            p["part_id"] = prefix + p.get("part_id", "")
            for s in p.get("sections", []):
                s["section_id"] = prefix + s.get("section_id", "")
                for a in s.get("articles", []):
                    a["article_id"] = prefix + a.get("article_id", "")
                    for c in a.get("clauses", []):
                        c["clause_id"] = prefix + c.get("clause_id", "")
    else:
        for ch in parsed.get("chapters", []):
            ch["chapter_id"] = prefix + ch.get("chapter_id", "")
            for art in ch.get("articles", []):
                art["article_id"] = prefix + art.get("article_id", "")
                for cl in art.get("clauses", []):
                    cl["clause_id"] = prefix + cl.get("clause_id", "")


def _count_parsed(parsed: dict) -> tuple[int, int, int, int, int]:
    """Returns (parts, sections, chapters, articles, clauses)."""
    if parsed.get("parts"):
        parts = len(parsed["parts"])
        sections = sum(len(p.get("sections", [])) for p in parsed["parts"])
        articles = sum(
            len(s.get("articles", []))
            for p in parsed["parts"]
            for s in p.get("sections", [])
        )
        clauses = sum(
            len(a.get("clauses", []))
            for p in parsed["parts"]
            for s in p.get("sections", [])
            for a in s.get("articles", [])
        )
        return parts, sections, 0, articles, clauses
    chapters = parsed.get("chapters", [])
    articles = sum(len(ch.get("articles", [])) for ch in chapters)
    clauses = sum(
        len(art.get("clauses", []))
        for ch in chapters
        for art in ch.get("articles", [])
    )
    return 0, 0, len(chapters), articles, clauses


# ingest_txt is used to ingest the TXT file
def ingest_txt(
    txt_path: Path,
    skip_graph: bool = False,
    skip_azure: bool = False,
    recreate_index: bool = False,
    dry_run: bool = False,
) -> dict:
    """Run full ingestion pipeline on a single TXT file."""
    print(f"Parsing: {txt_path.name}")
    parsed = parse_txt(txt_path)
    regulation_id = parsed.get("regulation", txt_path.stem)

    np, ns, nch, articles, clauses = _count_parsed(parsed)
    definitions = len(parsed.get("definitions", []))

    if parsed.get("parts"):
        print(f"  Parts:              {np}")
        print(f"  Sections:           {ns}")
    else:
        print(f"  Chapters:           {nch}")
    print(f"  Articles created:   {articles}")
    print(f"  Clauses created:    {clauses}")
    print(f"  Definitions:        {definitions}")

    prefix = f"{txt_path.stem}_"
    _apply_source_prefix(parsed, prefix)

    print("  Chunking (clause-based)...")
    chunks = chunk_parsed_regulation(parsed)
    print(f"  Created {len(chunks)} chunks")

    if not skip_graph:
        print("  Building Neo4j graph...")
        build_graph_from_parsed(parsed, regulation_id)
    else:
        print("  Skipping Neo4j graph (--skip-graph)")

    if not dry_run and not skip_azure:
        from backend.config import get_settings
        azure_key = (get_settings().azure_search_key or "").strip()
        if not azure_key:
            print("\n  ERROR: AZURE_SEARCH_API_KEY (or AZURE_SEARCH_KEY) is missing. Set it in .env before indexing.")
            print("  Stopping before Azure indexing. Use DRY_RUN=True or --skip-azure to skip.")
            return {"regulation_id": regulation_id, "chunks_count": len(chunks)}
        print("  Generating embeddings and indexing in Azure AI Search...")
        index_chunks(chunks, create_index=True, recreate_index=recreate_index, dry_run=False)
    elif skip_azure:
        print("  Skipping Azure indexing (--skip-azure)")
    else:
        print("  DRY_RUN: Skipping Azure AI Search indexing")
        index_chunks(chunks, create_index=False, dry_run=True)

    chunks_file = PROJECT_ROOT / "chunks.json"
    with open(chunks_file, "w", encoding="utf-8") as f:
        json.dump(
            [{k: v for k, v in c.items() if k != "embedding"} for c in chunks],
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"  Saved chunks to {chunks_file}")

    return {"regulation_id": regulation_id, "chunks_count": len(chunks)}

# main is used to ingest the TXT files
def main():
    global DATA_DIR
    parser = argparse.ArgumentParser(description="Ingest TXT files from extracted_text/ (or --input-dir)")
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=None,
        help="Folder containing .txt files (default: extracted_text/ or INGEST_TXT_DIR)",
    )
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Run PDF/DOC/DOCX extraction from data/ into extracted_text/ before ingest",
    )
    parser.add_argument("--skip-graph", action="store_true", help="Skip Neo4j when not running")
    parser.add_argument("--skip-azure", action="store_true", help="Skip embeddings and Azure indexing")
    parser.add_argument("--recreate-index", action="store_true", help="Delete Azure index first (fixes algorithm error)")
    parser.add_argument("--dry-run", action="store_true", help="Skip Azure indexing")
    parser.add_argument("--merge", action="store_true", help="Merge all TXTs into single regulation")
    parser.add_argument("--clear-graph", action="store_true", help="Clear Neo4j graph before building (use when re-ingesting)")
    args = parser.parse_args()

    if args.extract:
        from backend.ingestion.extract_sources import extract_data_folder

        raw = raw_data_dir()
        out = ingest_txt_dir()
        print(f"Extracting from {raw} -> {out}\n")
        written, failures = extract_data_folder(raw, out, on_file=lambda s, d: print(f"  {s.name} -> {d.name}"))
        for name, err in failures:
            print(f"  FAILED {name}: {err}")
        if not written:
            print(f"No successful extractions from {raw}")
            return 1
        print(f"Extracted {len(written)} file(s).")
        if failures:
            print(f"Warning: {len(failures)} source file(s) failed extraction.\n")
        else:
            print()

    DATA_DIR = Path(args.input_dir).resolve() if args.input_dir else ingest_txt_dir()

    dry_run = args.dry_run or os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes")

    if not DATA_DIR.exists():
        print(f"Creating directory: {DATA_DIR}")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        print("  Run: python scripts/extract_sources.py  then re-run ingest.")
        return 1

    txt_files = sorted(DATA_DIR.glob("*.txt"))
    if not txt_files:
        print(f"No TXT files found in {DATA_DIR}")
        print("  Run: python scripts/extract_sources.py  (reads data/*.pdf, *.doc, *.docx)")
        return 1

    if args.merge:
        # Parse all TXTs and merge into single regulation
        print(f"Merging {len(txt_files)} TXT file(s) from {DATA_DIR}\n")
        parsed = parse_txt_directory(DATA_DIR)
        regulation_id = parsed.get("regulation", "QFCRA Regulations")

        np, ns, nch, articles, clauses = _count_parsed(parsed)
        definitions = len(parsed.get("definitions", []))

        if parsed.get("parts"):
            print(f"  Parts:              {np}")
            print(f"  Sections:           {ns}")
        else:
            print(f"  Chapters:           {nch}")
        print(f"  Articles created:   {articles}")
        print(f"  Clauses created:    {clauses}")
        print(f"  Definitions:        {definitions}")

        print("  Chunking (clause-based)...")
        chunks = chunk_parsed_regulation(parsed)
        print(f"  Created {len(chunks)} chunks")

        if not args.skip_graph:
            if args.clear_graph:
                print("  Clearing Neo4j graph...")
                driver = get_neo4j_driver()
                clear_graph(driver)
                driver.close()
            print("  Building Neo4j graph...")
            build_graph_from_parsed(parsed, regulation_id)
        else:
            print("  Skipping Neo4j graph (--skip-graph)")

        if not dry_run and not args.skip_azure:
            from backend.config import get_settings
            azure_key = (get_settings().azure_search_key or "").strip()
            if not azure_key:
                print("\n  ERROR: AZURE_SEARCH_API_KEY (or AZURE_SEARCH_KEY) is missing.")
                return 1
            print("  Generating embeddings and indexing in Azure AI Search...")
            index_chunks(chunks, create_index=True, recreate_index=args.recreate_index, dry_run=False)
        elif args.skip_azure:
            print("  Skipping Azure indexing (--skip-azure). Run: python scripts/index_vectors.py --merge")
        else:
            print("  DRY_RUN: Skipping Azure AI Search indexing")
            index_chunks(chunks, create_index=False, dry_run=True)

        chunks_file = PROJECT_ROOT / "chunks.json"
        with open(chunks_file, "w", encoding="utf-8") as f:
            json.dump(
                [{k: v for k, v in c.items() if k != "embedding"} for c in chunks],
                f,
                indent=2,
                ensure_ascii=False,
            )
        print(f"  Saved chunks to {chunks_file}")

        print(f"\nDone: {len(chunks)} chunks for {regulation_id}\n")
    else:
        # Process each TXT separately
        print(f"Ingesting {len(txt_files)} TXT(s) from {DATA_DIR}\n")
        for txt_path in txt_files:
            try:
                result = ingest_txt(
                    txt_path,
                    skip_graph=args.skip_graph,
                    skip_azure=args.skip_azure,
                    recreate_index=args.recreate_index,
                    dry_run=dry_run,
                )
                print(f"\nDone: {result['chunks_count']} chunks for {result['regulation_id']}\n")
            except Exception as e:
                print(f"\nError ingesting {txt_path.name}: {e}")
                raise

    print("Ingestion complete. Run: python start_app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
