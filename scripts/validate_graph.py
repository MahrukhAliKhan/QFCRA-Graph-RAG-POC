"""
Graph validation script for Neo4j knowledge graph.

- Count nodes per label
- Ensure no orphan nodes
- Ensure each Article has clauses
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv
load_dotenv(PROJECT_ROOT / ".env")

from backend.services.neo4j_service import get_neo4j_driver, run_query


def validate_graph() -> bool:
    """Run validation checks. Returns True if all pass."""
    driver = get_neo4j_driver()
    all_ok = True

    # 1. Count nodes per label
    print("\n--- Node counts per label ---")
    query = """
    MATCH (n)
    WITH labels(n)[0] AS label, count(n) AS cnt
    RETURN label, cnt
    ORDER BY cnt DESC
    """
    rows = run_query(driver, query)
    if not rows:
        print("  No nodes in graph.")
        all_ok = False
    else:
        for r in rows:
            print(f"  {r['label']}: {r['cnt']}")

    # 2. Orphan nodes (no incoming relationships)
    print("\n--- Orphan nodes (no incoming relationships) ---")
    query = """
    MATCH (n)
    WHERE NOT ()-->(n) AND NOT n:Regulation
    RETURN labels(n)[0] AS label, count(n) AS cnt
    """
    rows = run_query(driver, query)
    orphans = [(r["label"], r["cnt"]) for r in rows if r["cnt"] > 0]
    if orphans:
        for label, cnt in orphans:
            print(f"  {label}: {cnt} orphan(s)")
        all_ok = False
    else:
        print("  None (OK)")

    # 3. Articles without clauses
    print("\n--- Articles without clauses ---")
    query = """
    MATCH (a:Article)
    WHERE NOT (a)-[:HAS_CLAUSE]->()
    RETURN a.article_id AS article_id, a.title AS title
    """
    rows = run_query(driver, query)
    if rows:
        for r in rows:
            print(f"  {r['article_id']}: {r.get('title', '')[:50]}")
        all_ok = False
    else:
        print("  None (OK)")

    # 4. Clauses without Article (orphan clauses)
    print("\n--- Clauses without Article (orphan clauses) ---")
    query = """
    MATCH (c:Clause)
    WHERE NOT (c)<-[:HAS_CLAUSE]-(:Article)
    RETURN c.clause_id AS clause_id
    LIMIT 10
    """
    rows = run_query(driver, query)
    if rows:
        for r in rows:
            print(f"  {r['clause_id']}")
        if len(rows) >= 10:
            print("  ... (showing first 10)")
        all_ok = False
    else:
        print("  None (OK)")

    driver.close()
    return all_ok


def main():
    print("Validating Neo4j graph...")
    ok = validate_graph()
    print("\n--- Validation result ---")
    print("  PASS" if ok else "  FAIL")
    print("------------------------\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
