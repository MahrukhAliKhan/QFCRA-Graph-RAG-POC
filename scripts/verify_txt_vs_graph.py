"""
Verify every chapter, article, clause, definition from TXT files exists in Neo4j.

Parses all TXT files (merge mode) to get expected IDs, then queries Neo4j.
Reports: missing from graph, extra in graph.

Run (from qcar_rag, venv activated):
    python scripts/verify_txt_vs_graph.py --merge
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


def _def_id(term: str) -> str:
    """Match graph_builder: DEF_{term}"""
    return f"DEF_{term.replace(' ', '_')[:50]}"


def get_all_expected_ids(merge: bool = True) -> dict:
    """Parse TXT files and return sets of all expected IDs."""
    from backend.ingestion.parser import parse_txt, parse_txt_directory

    txt_files = sorted(DATA_DIR.glob("*.txt"))
    if not txt_files:
        return {"error": "No TXT files", "chapter_ids": set(), "article_ids": set(), "clause_ids": set(), "definition_ids": set(), "annex_ids": set()}

    if merge:
        parsed = parse_txt_directory(DATA_DIR)
    else:
        parsed = {"chapters": [], "definitions": [], "annexes": []}
        for p in txt_files:
            p2 = parse_txt(p)
            pref = p.stem + "_"
            for ch in p2.get("chapters", []):
                chc = dict(ch)
                chc["chapter_id"] = pref + chc.get("chapter_id", "")
                chc["articles"] = [{"article_id": pref + a.get("article_id", ""), "clauses": [{"clause_id": pref + c.get("clause_id", "")} for c in a.get("clauses", [])]} for a in ch.get("articles", [])]
                parsed["chapters"].append(chc)
            parsed["definitions"].extend(p2.get("definitions", []))
            parsed["annexes"].extend(p2.get("annexes", []))

    chapter_ids = set()
    article_ids = set()
    clause_ids = set()

    for ch in parsed.get("chapters", []):
        cid = ch.get("chapter_id", "")
        if cid:
            chapter_ids.add(cid)
        for art in ch.get("articles", []):
            aid = art.get("article_id", "")
            if aid:
                article_ids.add(aid)
            for cl in art.get("clauses", []):
                clid = cl.get("clause_id", "")
                if clid:
                    clause_ids.add(clid)

    definition_ids = {_def_id(d.get("term", "")) for d in parsed.get("definitions", []) if d.get("term")}
    annex_ids = {a.get("annex_id", "") for a in parsed.get("annexes", []) if a.get("annex_id")}

    return {
        "chapter_ids": chapter_ids,
        "article_ids": article_ids,
        "clause_ids": clause_ids,
        "definition_ids": definition_ids,
        "annex_ids": annex_ids,
    }


def get_all_actual_ids() -> dict:
    """Query Neo4j for all actual IDs."""
    from backend.services.neo4j_service import get_neo4j_driver, run_query

    driver = get_neo4j_driver()

    rows = run_query(driver, "MATCH (c:Chapter) RETURN c.chapter_id AS id")
    chapter_ids = {r["id"] for r in rows if r["id"]}

    rows = run_query(driver, "MATCH (a:Article) RETURN a.article_id AS id")
    article_ids = {r["id"] for r in rows if r["id"]}

    rows = run_query(driver, "MATCH (c:Clause) RETURN c.clause_id AS id")
    clause_ids = {r["id"] for r in rows if r["id"]}

    rows = run_query(driver, "MATCH (d:Definition) RETURN d.definition_id AS id")
    definition_ids = {r["id"] for r in rows if r["id"]}

    rows = run_query(driver, "MATCH (a:Annex) RETURN a.annex_id AS id")
    annex_ids = {r["id"] for r in rows if r["id"]}

    driver.close()
    return {
        "chapter_ids": chapter_ids,
        "article_ids": article_ids,
        "clause_ids": clause_ids,
        "definition_ids": definition_ids,
        "annex_ids": annex_ids,
    }


def run_verify(merge: bool = True) -> bool:
    """Run verification. Returns True if nothing missing."""
    print("\n" + "=" * 70)
    print("VERIFY: Every TXT item present in Neo4j graph")
    print("=" * 70)

    if not DATA_DIR.exists():
        print(f"\nERROR: Data directory not found: {DATA_DIR}")
        return False

    txt_files = list(DATA_DIR.glob("*.txt"))
    if not txt_files:
        print(f"\nERROR: No .txt files in {DATA_DIR}")
        return False

    print(f"\nSource TXT files: {[f.name for f in txt_files]}")

    expected = get_all_expected_ids(merge=merge)
    if "error" in expected:
        print(f"  ERROR: {expected['error']}")
        return False

    print(f"\nExpected from TXT (merge={merge}):")
    print(f"  Chapters:    {len(expected['chapter_ids'])}")
    print(f"  Articles:    {len(expected['article_ids'])}")
    print(f"  Clauses:    {len(expected['clause_ids'])}")
    print(f"  Definitions: {len(expected['definition_ids'])}")
    print(f"  Annexes:     {len(expected['annex_ids'])}")

    actual = get_all_actual_ids()
    print(f"\nActual in Neo4j:")
    print(f"  Chapters:    {len(actual['chapter_ids'])}")
    print(f"  Articles:    {len(actual['article_ids'])}")
    print(f"  Clauses:    {len(actual['clause_ids'])}")
    print(f"  Definitions: {len(actual['definition_ids'])}")
    print(f"  Annexes:     {len(actual['annex_ids'])}")

    all_ok = True

    print("\n" + "-" * 70)
    print("MISSING FROM GRAPH (in TXT but not in Neo4j):")
    print("-" * 70)

    missing_ch = expected["chapter_ids"] - actual["chapter_ids"]
    if missing_ch:
        all_ok = False
        print(f"\n  Chapters ({len(missing_ch)}):")
        for x in sorted(missing_ch)[:20]:
            print(f"    - {x}")
        if len(missing_ch) > 20:
            print(f"    ... and {len(missing_ch) - 20} more")
    else:
        print("  Chapters: None (OK)")

    missing_art = expected["article_ids"] - actual["article_ids"]
    if missing_art:
        all_ok = False
        print(f"\n  Articles ({len(missing_art)}):")
        for x in sorted(missing_art)[:30]:
            print(f"    - {x}")
        if len(missing_art) > 30:
            print(f"    ... and {len(missing_art) - 30} more")
    else:
        print("  Articles: None (OK)")

    missing_cl = expected["clause_ids"] - actual["clause_ids"]
    if missing_cl:
        all_ok = False
        print(f"\n  Clauses ({len(missing_cl)}):")
        for x in sorted(missing_cl)[:30]:
            print(f"    - {x}")
        if len(missing_cl) > 30:
            print(f"    ... and {len(missing_cl) - 30} more")
    else:
        print("  Clauses: None (OK)")

    missing_def = expected["definition_ids"] - actual["definition_ids"]
    if missing_def:
        all_ok = False
        print(f"\n  Definitions ({len(missing_def)}):")
        for x in sorted(missing_def)[:20]:
            print(f"    - {x}")
        if len(missing_def) > 20:
            print(f"    ... and {len(missing_def) - 20} more")
    else:
        print("  Definitions: None (OK)")

    missing_ann = expected["annex_ids"] - actual["annex_ids"]
    if missing_ann:
        all_ok = False
        print(f"\n  Annexes ({len(missing_ann)}):")
        for x in sorted(missing_ann):
            print(f"    - {x}")
    else:
        print("  Annexes: None (OK)")

    print("\n" + "-" * 70)
    print("EXTRA IN GRAPH (in Neo4j but not in TXT - may be from older ingestion):")
    print("-" * 70)

    extra_ch = actual["chapter_ids"] - expected["chapter_ids"]
    if extra_ch:
        print(f"  Chapters: {len(extra_ch)} extra (e.g. {list(extra_ch)[:5]})")
    extra_art = actual["article_ids"] - expected["article_ids"]
    if extra_art:
        print(f"  Articles: {len(extra_art)} extra")
    extra_cl = actual["clause_ids"] - expected["clause_ids"]
    if extra_cl:
        print(f"  Clauses: {len(extra_cl)} extra")
    extra_def = actual["definition_ids"] - expected["definition_ids"]
    if extra_def:
        print(f"  Definitions: {len(extra_def)} extra")
    extra_ann = actual["annex_ids"] - expected["annex_ids"]
    if extra_ann:
        print(f"  Annexes: {len(extra_ann)} extra")
    if not (extra_ch or extra_art or extra_cl or extra_def or extra_ann):
        print("  None")

    print("\n" + "=" * 70)
    print("PASS - All TXT items present" if all_ok else "FAIL - See missing items above")
    print("=" * 70 + "\n")
    return all_ok


def main():
    parser = argparse.ArgumentParser(description="Verify every TXT item exists in Neo4j")
    parser.add_argument("--merge", action="store_true", default=True, help="Use merge mode (default)")
    parser.add_argument("--no-merge", action="store_true", dest="no_merge", help="Per-file mode")
    args = parser.parse_args()
    merge = getattr(args, "merge", True) and not getattr(args, "no_merge", False)
    ok = run_verify(merge=merge)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
