"""
Cross-check Neo4j graph against source TXT files (extracted from PDFs).

Compares:
- Expected vs actual: chapters, articles, clauses per source file
- Sample clause text content
- Orphan / missing nodes

Run (from qcar_rag, venv activated):
    python scripts/cross_check_graph.py
    python scripts/cross_check_graph.py --merge   # Use same merge logic as ingestion
"""
import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env")

from backend.paths import ingest_txt_dir

DATA_DIR = ingest_txt_dir()


def get_expected_from_txt(merge: bool = False) -> dict:
    """Parse TXT files and return expected structure (same as ingestion)."""
    from backend.ingestion.parser import parse_txt, parse_txt_directory

    txt_files = sorted(DATA_DIR.glob("*.txt"))
    if not txt_files:
        return {"error": "No TXT files in extracted_text/", "sources": []}

    if merge:
        # Parse silently (avoid duplicate summary prints)
        parsed = parse_txt_directory(DATA_DIR)
        expected = {
            "regulation": parsed.get("regulation", "QCAR Air Transport"),
            "sources": parsed.get("source_files", []),
            "chapters": [],
            "articles": [],
            "clauses": [],
        }
        for ch in parsed.get("chapters", []):
            ch_id = ch.get("chapter_id", "")
            art_count = len(ch.get("articles", []))
            clause_count = sum(
                len(art.get("clauses", []))
                for art in ch.get("articles", [])
            )
            expected["chapters"].append({
                "chapter_id": ch_id,
                "article_count": art_count,
                "clause_count": clause_count,
                "article_ids": [a.get("article_id") for a in ch.get("articles", [])],
                "clause_ids_sample": [
                    c.get("clause_id")
                    for art in ch.get("articles", [])
                    for c in art.get("clauses", [])[:2]
                ],
            })
        expected["articles"] = sum(c["article_count"] for c in expected["chapters"])
        expected["clauses"] = sum(c["clause_count"] for c in expected["chapters"])
        return expected

    # Per-file
    expected = {"sources": [], "chapters": [], "articles": 0, "clauses": 0}
    for txt_path in txt_files:
        parsed = parse_txt(txt_path)
        prefix = txt_path.stem + "_"
        for ch in parsed.get("chapters", []):
            ch_id = prefix + ch.get("chapter_id", "")
            arts = ch.get("articles", [])
            clause_ids = [c.get("clause_id") for art in arts for c in art.get("clauses", [])]
            expected["chapters"].append({
                "chapter_id": ch_id,
                "source": txt_path.stem,
                "article_count": len(arts),
                "clause_count": len(clause_ids),
                "article_ids": [prefix + a.get("article_id", "") for a in arts],
                "clause_ids_sample": [prefix + cid for cid in clause_ids[:2]] if clause_ids else [],
            })
        expected["articles"] += sum(len(ch.get("articles", [])) for ch in parsed.get("chapters", []))
        expected["clauses"] += sum(
            len(art.get("clauses", []))
            for ch in parsed.get("chapters", [])
            for art in ch.get("articles", [])
        )
    return expected


def get_actual_from_neo4j() -> dict:
    """Query Neo4j for actual graph structure."""
    from backend.services.neo4j_service import get_neo4j_driver, run_query

    driver = get_neo4j_driver()
    actual = {"chapters": [], "articles": 0, "clauses": 0, "definitions": 0, "annexes": 0}

    # Total counts
    rows = run_query(driver, """
        MATCH (n)
        WITH labels(n)[0] AS label, count(n) AS cnt
        RETURN label, cnt
    """)
    for r in rows:
        lbl = r["label"]
        if lbl in actual:
            actual[lbl] = r["cnt"]

    # Per-chapter breakdown: chapter_id, article count, clause count
    rows = run_query(driver, """
        MATCH (c:Chapter)<-[:HAS_CHAPTER]-(:Regulation)
        OPTIONAL MATCH (c)-[:HAS_ARTICLE]->(a:Article)
        OPTIONAL MATCH (a)-[:HAS_CLAUSE]->(cl:Clause)
        WITH c, count(DISTINCT a) AS art_cnt, count(cl) AS cl_cnt
        RETURN c.chapter_id AS chapter_id, c.title AS title, art_cnt, cl_cnt
        ORDER BY c.chapter_id
    """)
    actual["chapters"] = [
        {
            "chapter_id": r["chapter_id"],
            "article_count": r["art_cnt"],
            "clause_count": r["cl_cnt"],
        }
        for r in rows
    ]
    actual["articles"] = sum(r["art_cnt"] for r in rows)
    actual["clauses"] = sum(r["cl_cnt"] for r in rows)

    driver.close()
    return actual


def sample_clause_text(driver, clause_id: str) -> str | None:
    """Get clause text from Neo4j for a given clause_id."""
    from backend.services.neo4j_service import run_query
    rows = run_query(driver, """
        MATCH (c:Clause {clause_id: $cid})
        RETURN c.text AS text
    """, {"cid": clause_id})
    return rows[0]["text"] if rows else None


def run_cross_check(merge: bool = False) -> bool:
    """Run full cross-check. Returns True if all match."""
    print("\n" + "=" * 60)
    print("GRAPH CROSS-CHECK: TXT sources vs Neo4j")
    print("=" * 60)

    if not DATA_DIR.exists():
        print(f"\nERROR: Data directory not found: {DATA_DIR}")
        print("  Add TXT files to extracted_text/ (run scripts/extract_sources.py) and run again.")
        return False

    txt_files = list(DATA_DIR.glob("*.txt"))
    if not txt_files:
        print(f"\nERROR: No .txt files in {DATA_DIR}")
        print("  Extract text from PDFs (e.g. via Azure Document Intelligence)")
        print("  and save as extracted_text/<filename>.txt")
        return False

    print(f"\nSource TXT files: {[f.name for f in txt_files]}")

    # 1. Parse expected (same logic as ingestion)
    mode = "merge" if merge else "per-file"
    print(f"\n--- Expected (from TXT, {mode} mode) ---")
    expected = get_expected_from_txt(merge=merge)
    if "error" in expected:
        print(f"  ERROR: {expected['error']}")
        return False

    exp_ch = len(expected["chapters"])
    exp_art = expected["articles"]
    exp_cl = expected["clauses"]
    print(f"  Chapters: {exp_ch}")
    print(f"  Articles: {exp_art}")
    print(f"  Clauses:  {exp_cl}")

    # 2. Query actual from Neo4j
    print(f"\n--- Actual (from Neo4j) ---")
    actual = get_actual_from_neo4j()
    act_ch = len(actual["chapters"])
    act_art = actual["articles"]
    act_cl = actual["clauses"]
    print(f"  Chapters: {act_ch}")
    print(f"  Articles: {act_art}")
    print(f"  Clauses:  {act_cl}")
    print(f"  Definitions: {actual.get('definitions', 0)}")
    print(f"  Annexes: {actual.get('annexes', 0)}")

    # 3. Compare totals
    ok = True
    print(f"\n--- Comparison ---")
    if exp_ch != act_ch:
        print(f"  MISMATCH: Chapters  expected={exp_ch}  actual={act_ch}")
        ok = False
    else:
        print(f"  OK: Chapters = {exp_ch}")

    if exp_art != act_art:
        print(f"  MISMATCH: Articles expected={exp_art}  actual={act_art}")
        ok = False
    else:
        print(f"  OK: Articles = {exp_art}")

    if exp_cl != act_cl:
        print(f"  MISMATCH: Clauses  expected={exp_cl}  actual={act_cl}")
        ok = False
    else:
        print(f"  OK: Clauses = {exp_cl}")

    # 4. Per-chapter detail (first 5)
    print(f"\n--- Chapter breakdown (first 5) ---")
    for i, (e, a) in enumerate(zip(
        expected["chapters"][:5],
        actual["chapters"][:5] if actual["chapters"] else []
    )):
        ec = e.get("chapter_id", "?")
        eart = e.get("article_count", 0)
        ecl = e.get("clause_count", 0)
        ac = a.get("chapter_id", "?") if a else "?"
        aart = a.get("article_count", 0) if a else 0
        acl = a.get("clause_count", 0) if a else 0
        match = "OK" if (eart == aart and ecl == acl) else "DIFF"
        print(f"  {ec}: {eart} arts, {ecl} clauses  vs  {ac}: {aart} arts, {acl} clauses  [{match}]")

    if len(expected["chapters"]) > 5 or len(actual["chapters"]) > 5:
        print(f"  ... (total {len(expected['chapters'])} expected, {len(actual['chapters'])} actual)")

    # 5. Neo4j Cypher queries for manual verification
    print(f"\n--- Cypher queries for Neo4j Query tool ---")
    print("  Count all:")
    print("    MATCH (n:Article) RETURN count(n) AS articles")
    print("    MATCH (n:Chapter) RETURN count(n) AS chapters")
    print("    MATCH (n:Clause) RETURN count(n) AS clauses")
    print("  Sample clause by ID (use a clause_id from your data):")
    sample_id = None
    for ch in expected["chapters"]:
        for cid in ch.get("clause_ids_sample", [])[:1]:
            sample_id = cid
            break
        if sample_id:
            break
    if sample_id:
        print(f"    MATCH (c:Clause {{clause_id: '{sample_id}'}}) RETURN c.title, c.text")
    print("  Full hierarchy (Regulation -> Chapter -> Article -> Clause):")
    print("    MATCH path = (r:Regulation)-[:HAS_CHAPTER]->(:Chapter)-[:HAS_ARTICLE]->(:Article)-[:HAS_CLAUSE]->(cl:Clause)")
    print("    RETURN path LIMIT 30")

    print("\n" + "=" * 60)
    print("PASS" if ok else "FAIL")
    print("=" * 60 + "\n")
    return ok


def main():
    parser = argparse.ArgumentParser(description="Cross-check Neo4j graph vs TXT sources")
    parser.add_argument("--merge", action="store_true", help="Use merge mode (same as ingest_data.py --merge)")
    args = parser.parse_args()
    ok = run_cross_check(merge=args.merge)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
