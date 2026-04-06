"""Neo4j graph database service for regulation structure and relationships."""
#Import necessary libraries
from typing import Any
from neo4j import GraphDatabase
from backend.config import get_settings

#get_neo4j_driver is used to get the Neo4j driver
def get_neo4j_driver():
    """Get Neo4j driver instance."""
    settings = get_settings()
    uri = settings.neo4j_uri
    # When behind VPN with SSL inspection, use +ssc to accept self-signed certs
    if getattr(settings, "neo4j_trust_all_certificates", False):
        uri = uri.replace("neo4j+s://", "neo4j+ssc://").replace("bolt+s://", "bolt+ssc://")
    return GraphDatabase.driver(
        uri,
        auth=(settings.neo4j_user, settings.neo4j_password),
    )

# _node_to_dict is used to convert the Neo4j node to a dictionary
def _node_to_dict(node) -> dict | None:
    """Convert Neo4j Node to dict of properties."""
    if node is None:
        return None
    try:
        return dict(node)
    except Exception:
        return {k: node[k] for k in node.keys()} if hasattr(node, "keys") else {}

# run_query is used to execute the Cypher query and return the results
def run_query(driver, query: str, parameters: dict | None = None) -> list[dict[str, Any]]:
    """Execute Cypher query and return results."""
    params = parameters or {}
    with driver.session() as session:
        result = session.run(query, params)
        return [dict(record) for record in result]

# get_graph_stats is used to get the graph statistics
def get_graph_stats(driver) -> dict[str, Any]:
    """Get node counts by type."""
    query = """
    MATCH (n)
    WITH labels(n)[0] AS label, count(n) AS cnt
    RETURN label, cnt
    ORDER BY cnt DESC
    """
    rows = run_query(driver, query)
    return {r["label"]: r["cnt"] for r in rows}


# --- Clause-based (new schema) ---

def get_clause_by_id(driver, clause_id: str) -> dict | None:
    """Get clause node by ID."""
    query = """
    MATCH (c:Clause {clause_id: $clause_id})
    RETURN c.clause_id AS clause_id, c.number AS number, c.title AS title, c.text AS text
    """
    rows = run_query(driver, query, {"clause_id": clause_id})
    return rows[0] if rows else None


def get_article_and_chapter_for_clause(driver, clause_id: str) -> dict[str, Any]:
    """
    Expand graph: Article plus QFC Part/Section or legacy Chapter.
    """
    query = """
    MATCH (c:Clause {clause_id: $clause_id})<-[:HAS_CLAUSE]-(a:Article)
    OPTIONAL MATCH (sec:Section)-[:HAS_ARTICLE]->(a)
    OPTIONAL MATCH (p:Part)-[:HAS_SECTION]->(sec)
    OPTIONAL MATCH (ch:Chapter)-[:HAS_ARTICLE]->(a)
    RETURN c.title AS clause_title, c.text AS clause_text,
           a.article_id AS article_id, a.title AS article_title,
           sec.section_id AS section_id, sec.title AS section_title,
           p.part_id AS part_id, p.title AS part_title,
           ch.chapter_id AS chapter_id, ch.title AS chapter_title
    """
    rows = run_query(driver, query, {"clause_id": clause_id})
    if not rows:
        return {
            "clause_title": None,
            "clause_text": None,
            "article_title": None,
            "chapter_title": None,
            "part_title": None,
            "section_title": None,
        }
    r = rows[0]
    return {
        "clause_id": clause_id,
        "clause_title": r.get("clause_title"),
        "clause_text": r.get("clause_text"),
        "article_id": r.get("article_id"),
        "article_title": r.get("article_title"),
        "chapter_id": r.get("chapter_id"),
        "chapter_title": r.get("chapter_title"),
        "part_id": r.get("part_id"),
        "part_title": r.get("part_title"),
        "section_id": r.get("section_id"),
        "section_title": r.get("section_title"),
    }

# get_clauses_by_ids is used to get the clauses by their IDs
def get_clauses_by_ids(driver, clause_ids: list[str]) -> list[dict[str, Any]]:
    """Get multiple clauses with their Article/Chapter context."""
    results = []
    for cid in clause_ids:
        ctx = get_article_and_chapter_for_clause(driver, cid)
        if ctx.get("clause_text") is not None:
            results.append(ctx)
    return results


# --- Legacy (Rule-based) ---
# get_rule_by_id is used to get the rule by its ID
def get_rule_by_id(driver, rule_id: str) -> dict | None:
    """Get rule node by ID (legacy)."""
    query = """
    MATCH (r:Rule {rule_id: $rule_id})
    RETURN r.rule_id AS rule_id, r.title AS title, r.text AS text
    """
    rows = run_query(driver, query, {"rule_id": rule_id})
    return rows[0] if rows else None

# get_graph_neighborhood is used to get the graph neighborhood for a rule
def get_graph_neighborhood(driver, rule_id: str, depth: int = 2) -> dict[str, Any]:
    """
    Get graph neighborhood for a rule (legacy).
    For Clause schema, use get_article_and_chapter_for_clause.
    """
    query = """
    MATCH (r:Rule {rule_id: $rule_id})
    OPTIONAL MATCH (r)-[:BELONGS_TO]->(c:Chapter)
    OPTIONAL MATCH (c)-[:HAS_RULE]->(sibling:Rule)
    WHERE sibling.rule_id <> $rule_id
    OPTIONAL MATCH (r)-[:REFERENCES]->(ref:Rule)
    OPTIONAL MATCH (r)-[:USES_TERM]->(d:Definition)
    WITH r, c, collect(DISTINCT sibling) AS siblings, collect(DISTINCT ref) AS refs, collect(DISTINCT d) AS defs
    RETURN r, c, siblings, refs, defs
    """
    rows = run_query(driver, query, {"rule_id": rule_id})
    if not rows:
        return {"rule": None, "chapter": None, "siblings": [], "references": [], "definitions": []}

    row = rows[0]
    r = row.get("r")
    c = row.get("c")
    siblings = [s for s in (row.get("siblings") or []) if s]
    refs = [r for r in (row.get("refs") or []) if r]
    defs = [d for d in (row.get("defs") or []) if d]

    return {
        "rule": _node_to_dict(r),
        "chapter": _node_to_dict(c),
        "siblings": [_node_to_dict(s) for s in siblings],
        "references": [_node_to_dict(ref) for ref in refs],
        "definitions": [_node_to_dict(d) for d in defs],
    }

# get_rules_under_chapter is used to get the rules under a chapter
def get_rules_under_chapter(driver, chapter_id: str) -> list[dict]:
    """Get all rules under a chapter (legacy)."""
    query = """
    MATCH (c:Chapter)-[:HAS_RULE]->(r:Rule)
    WHERE c.chapter_id = $chapter_id OR c.chapter_number = $chapter_id
       OR c.chapter_id CONTAINS $chapter_id OR c.chapter_number CONTAINS $chapter_id
    RETURN r.rule_id AS rule_id, r.title AS title, r.text AS text
    ORDER BY r.rule_id
    """
    return run_query(driver, query, {"chapter_id": chapter_id})


def get_clause_graph_neighborhood(driver, clause_id: str) -> dict[str, Any]:
    """
    Get graph neighborhood for a clause: Article, Part/Section or Chapter, sibling clauses.
    """
    query = """
    MATCH (c:Clause {clause_id: $clause_id})<-[:HAS_CLAUSE]-(a:Article)
    OPTIONAL MATCH (sec:Section)-[:HAS_ARTICLE]->(a)
    OPTIONAL MATCH (p:Part)-[:HAS_SECTION]->(sec)
    OPTIONAL MATCH (ch:Chapter)-[:HAS_ARTICLE]->(a)
    OPTIONAL MATCH (a)-[:HAS_CLAUSE]->(sib:Clause)
    WHERE sib.clause_id <> $clause_id
    WITH c, a, sec, p, ch, collect(DISTINCT sib) AS siblings
    RETURN c, a, sec, p, ch, siblings
    """
    rows = run_query(driver, query, {"clause_id": clause_id})
    if not rows:
        return {"rule": None, "chapter": None, "article": None, "siblings": [], "references": [], "definitions": []}

    row = rows[0]
    c = row.get("c")
    a = row.get("a")
    ch = row.get("ch")
    sec = row.get("sec")
    part = row.get("p")
    siblings = [s for s in (row.get("siblings") or []) if s]

    def clause_to_rule_dict(node):
        if node is None:
            return None
        return {
            "rule_id": node.get("clause_id", ""),
            "title": node.get("title", ""),
            "text": node.get("text", ""),
        }

    ch_dict = None
    if ch:
        ch_dict = {"chapter_id": ch.get("chapter_id", ""), "chapter_number": ch.get("chapter_number", ""), "title": ch.get("title", "")}

    return {
        "rule": clause_to_rule_dict(c),
        "chapter": ch_dict,
        "part": _node_to_dict(part) if part else None,
        "section": _node_to_dict(sec) if sec else None,
        "article": _node_to_dict(a) if a else None,
        "siblings": [clause_to_rule_dict(s) for s in siblings],
        "references": [],
        "definitions": [],
    }


# get_clauses_under_chapter is used to get the clauses under a chapter
def get_clauses_under_chapter(driver, chapter_id: str) -> list[dict]:
    """Get all clauses under a chapter (new schema)."""
    query = """
    MATCH (c:Chapter)-[:HAS_ARTICLE]->(a:Article)-[:HAS_CLAUSE]->(cl:Clause)
    WHERE c.chapter_id = $chapter_id OR c.chapter_number = $chapter_id
    RETURN cl.clause_id AS clause_id, cl.number AS number, cl.title AS title, cl.text AS text
    ORDER BY cl.clause_id
    """
    return run_query(driver, query, {"chapter_id": chapter_id})

# get_definition is used to get the definition by its term
def get_definition(driver, term: str) -> dict | None:
    """Get definition by term. If several nodes share the same term, prefer the last in ingest order (glossary)."""
    query = """
    MATCH (d:Definition {term: $term})
    RETURN d.term AS term, d.text AS text, d.definition_id AS definition_id
    ORDER BY coalesce(d.definition_index, -1) DESC
    LIMIT 1
    """
    rows = run_query(driver, query, {"term": term})
    return rows[0] if rows else None

# clear_graph is used to clear the graph
def clear_graph(driver) -> None:
    """Clear all nodes and relationships (for re-ingestion)."""
    run_query(driver, "MATCH (n) DETACH DELETE n")
