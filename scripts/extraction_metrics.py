"""
Report extraction metrics per .txt file: parts/sections (QFC), chapters (aviation), articles, clauses.

Run (from qcar_rag, venv activated):
    python scripts/extraction_metrics.py
"""
import os
import sys
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.paths import ingest_txt_dir

DATA_DIR = ingest_txt_dir()


def count_from_parsed(parsed: dict) -> dict:
    """Count structural units (QFC: parts/sections; aviation: chapters), articles, clauses, etc."""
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
        return {
            "parts": parts,
            "sections": sections,
            "chapters": 0,
            "articles": articles,
            "clauses": clauses,
            "definitions": len(parsed.get("definitions", [])),
            "annexes": len(parsed.get("annexes", [])),
        }
    chapters = len(parsed.get("chapters", []))
    articles = sum(len(ch.get("articles", [])) for ch in parsed.get("chapters", []))
    clauses = sum(
        len(art.get("clauses", []))
        for ch in parsed.get("chapters", [])
        for art in ch.get("articles", [])
    )
    return {
        "parts": 0,
        "sections": 0,
        "chapters": chapters,
        "articles": articles,
        "clauses": clauses,
        "definitions": len(parsed.get("definitions", [])),
        "annexes": len(parsed.get("annexes", [])),
    }


def main():
    print("\n" + "=" * 80)
    print("EXTRACTION METRICS PER .TXT FILE")
    print("=" * 80)

    if not DATA_DIR.exists():
        print(f"\nERROR: Data directory not found: {DATA_DIR}")
        return 1

    txt_files = sorted(DATA_DIR.glob("*.txt"))
    if not txt_files:
        print(f"\nERROR: No .txt files in {DATA_DIR}")
        return 1

    from backend.ingestion.parser import parse_txt

    rows = []
    totals = {
        "parts": 0, "sections": 0, "chapters": 0, "articles": 0, "clauses": 0,
        "definitions": 0, "annexes": 0,
    }

    with open(os.devnull, "w") as devnull:
        for f in txt_files:
            try:
                with redirect_stdout(devnull), redirect_stderr(devnull):
                    parsed = parse_txt(f)
                counts = count_from_parsed(parsed)
                rows.append((f.name, counts))
                for k in totals:
                    totals[k] += counts[k]
            except Exception as e:
                rows.append((f.name, {"error": str(e)}))

    # Print table (QFC: Parts/Sections; aviation: Chapters)
    headers = ["File", "Parts", "Sects", "Chaps", "Arts", "Cls", "Defs", "Annex"]
    col_widths = [max(len(h), 10) for h in headers]
    col_widths[0] = max(col_widths[0], max(len(r[0]) for r in rows))

    def fmt_row(cells, sep=" | "):
        return sep.join(str(c).ljust(w) for c, w in zip(cells, col_widths))

    print(f"\n{fmt_row(headers)}")
    print("-" * (sum(col_widths) + 3 * (len(headers) - 1)))

    for fname, counts in rows:
        if "error" in counts:
            print(fmt_row([fname, "-", "-", "-", "-", "-", "-", f"ERR {counts['error'][:20]}"]))
        else:
            print(
                fmt_row(
                    [
                        fname,
                        counts["parts"],
                        counts["sections"],
                        counts["chapters"],
                        counts["articles"],
                        counts["clauses"],
                        counts["definitions"],
                        counts["annexes"],
                    ]
                )
            )

    print("-" * (sum(col_widths) + 3 * (len(headers) - 1)))
    print(
        fmt_row(
            [
                "TOTAL",
                totals["parts"],
                totals["sections"],
                totals["chapters"],
                totals["articles"],
                totals["clauses"],
                totals["definitions"],
                totals["annexes"],
            ]
        )
    )

    print("\n" + "=" * 80 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
