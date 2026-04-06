"""
Generate embeddings and upload to Azure AI Search (no Neo4j).

Use this when the graph is already built and you only need to index vectors.
Run from project root with venv activated:
    python scripts/index_vectors.py
    python scripts/index_vectors.py --merge
    python scripts/index_vectors.py --recreate-index   # Delete index first if algorithm error
"""

import argparse
import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env")

from backend.ingestion.parser import parse_txt_directory
from backend.ingestion.chunker import chunk_parsed_regulation
from backend.ingestion.vector_indexer import index_chunks
from backend.paths import ingest_txt_dir

DATA_DIR = ingest_txt_dir()
CHUNKS_FILE = PROJECT_ROOT / "chunks.json"


def main():
    parser = argparse.ArgumentParser(
        description="Generate embeddings and upload to Azure AI Search (no Neo4j)"
    )
    parser.add_argument("--merge", action="store_true", help="Merge all TXTs into single regulation")
    parser.add_argument("--recreate-index", action="store_true", help="Delete index first (fixes algorithm error)")
    parser.add_argument("--from-chunks", action="store_true", help="Use existing chunks.json (skip parse/chunk)")
    args = parser.parse_args()

    if args.from_chunks and CHUNKS_FILE.exists():
        print(f"Loading chunks from {CHUNKS_FILE}")
        with open(CHUNKS_FILE, encoding="utf-8") as f:
            chunks = json.load(f)
        if not chunks:
            print("  chunks.json is empty. Run full ingestion first.")
            return 1
        print(f"  Loaded {len(chunks)} chunks")
    else:
        if not DATA_DIR.exists():
            print(f"Data directory not found: {DATA_DIR}")
            return 1
        txt_files = sorted(DATA_DIR.glob("*.txt"))
        if not txt_files:
            print(f"No TXT files in {DATA_DIR}")
            return 1

        print(f"Parsing {len(txt_files)} TXT file(s)...")
        parsed = parse_txt_directory(DATA_DIR)
        if parsed.get("parts"):
            np = len(parsed["parts"])
            ns = sum(len(p.get("sections", [])) for p in parsed["parts"])
            na = sum(
                len(s.get("articles", []))
                for p in parsed["parts"]
                for s in p.get("sections", [])
            )
            nc = sum(
                len(a.get("clauses", []))
                for p in parsed["parts"]
                for s in p.get("sections", [])
                for a in s.get("articles", [])
            )
            print(f"  Parts: {np}  Sections: {ns}  Articles: {na}  Clauses: {nc}")
        else:
            print(f"  Chapters: {len(parsed.get('chapters', []))}")
            print(f"  Articles: {sum(len(ch.get('articles', [])) for ch in parsed.get('chapters', []))}")
            print(f"  Clauses: {sum(len(art.get('clauses', [])) for ch in parsed.get('chapters', []) for art in ch.get('articles', []))}")

        print("  Chunking...")
        chunks = chunk_parsed_regulation(parsed)
        print(f"  Created {len(chunks)} chunks")

        # Save chunks for reference
        with open(CHUNKS_FILE, "w", encoding="utf-8") as f:
            json.dump(
                [{k: v for k, v in c.items() if k != "embedding"} for c in chunks],
                f,
                indent=2,
                ensure_ascii=False,
            )
        print(f"  Saved to {CHUNKS_FILE}")

    print("\n  Generating embeddings and indexing in Azure AI Search...")
    index_chunks(
        chunks,
        create_index=True,
        recreate_index=args.recreate_index,
        dry_run=False,
    )
    print(f"\nDone: {len(chunks)} chunks indexed.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
