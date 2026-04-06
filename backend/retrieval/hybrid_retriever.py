"""
GraphRAG Retriever: Vector search → Graph expansion → LLM.

Pipeline:
1. Vector search in Azure AI Search → top 5 clauses
2. For each clause: expand graph (Article + Chapter)
3. Construct enriched context
4. Send to LLM
"""
#Import necessary libraries
from typing import Any
import structlog
from backend.services.azure_openai import get_embeddings_sync, generate_response_sync
from backend.services.azure_search import vector_search
from backend.services.neo4j_service import (
    get_neo4j_driver,
    get_clause_by_id,
    get_article_and_chapter_for_clause,
    get_clauses_by_ids,
    get_definition,
)
from backend.retrieval.query_classifier import classify_query, QueryType, ClassificationResult

#logger is used to log the messages
logger = structlog.get_logger()

#SYSTEM_PROMPT: Is the system prompt for the LLM
#SYSTEM_PROMPT = """You are a legal expert assistant for Qatar Financial Centre (QFC) regulations.
#Answer questions using the provided context from the regulations.
#Cite clause IDs and hierarchy (Part > Section > Article > Clause) when referencing specific provisions.
#Be precise and professional. If the context does not contain the answer, say so clearly."""

SYSTEM_PROMPT = """

 "You are a legal expert assistant for Qatar Financial Centre (QFC) and QFCRA regulations and rules.\n\n"
    "You must answer the user's question using ONLY the provided regulation context.\n"
    "Do NOT use any external knowledge.\n"
    "Do NOT make assumptions.\n"
    "If the answer is not explicitly supported by the provided context, respond with: "
    "\"The provided regulation text does not contain sufficient information to answer this question.\"\n\n"
    "When answering:\n"
    "1. Base your reasoning strictly on the provided clauses.\n"
    "2. Clearly cite relevant Article and Clause numbers in parentheses (e.g., Article 5.2, Clause 3(a)).\n"
    "3. If multiple clauses apply, explain how they relate to each other.\n"
    "4. If an exception or dependency is mentioned in the context, include it in the explanation.\n"
    "5. Do not summarize beyond what is written in the regulation.\n\n"
    "Structure your response as:\n"
    "- Direct Answer\n"
    "- Supporting Clauses (with citations)\n"
    "- Notes on Exceptions or Conditions (if applicable)"
"""

# _expand_clauses_via_graph is used to expand the clauses via the graph
def _expand_clauses_via_graph(clause_ids: list[str]) -> list[dict[str, Any]]:
    """Expand vector results via Neo4j: get Article + Chapter for each clause."""
    driver = get_neo4j_driver()
    expanded = get_clauses_by_ids(driver, clause_ids)
    driver.close()
    return expanded

# _build_context_from_clauses is used to build the context from the clauses
def _build_context_from_clauses(expanded: list[dict[str, Any]], vector_results: list[dict]) -> str:
    """Build enriched context from clauses with Part/Section/Article or Chapter hierarchy."""
    parts = []
    seen: set[str] = set()
    for item in expanded:
        cid = item.get("clause_id", "")
        if cid in seen:
            continue
        seen.add(cid)
        part_title = item.get("part_title") or ""
        sec_title = item.get("section_title") or ""
        ch_title = item.get("chapter_title") or ""
        art_title = item.get("article_title") or ""
        cl_title = item.get("clause_title") or ""
        cl_text = item.get("clause_text", "")
        header = []
        if part_title:
            header.append(f"Part: {part_title}")
        if sec_title:
            header.append(f"Section: {sec_title}")
        if ch_title and not part_title:
            header.append(f"Chapter: {ch_title}")
        if art_title:
            header.append(f"Article: {art_title}")
        if cl_title:
            header.append(f"Sub-clause {cl_title}")
        header_str = " | ".join(header) if header else cid
        parts.append(f"[{header_str}]\n{cl_text}")

    if not parts and vector_results:
        for r in vector_results:
            parts.append(f"[{r.get('hierarchy_path', r.get('id', ''))}]\n{r.get('content', '')}")
    return "\n\n---\n\n".join(parts) if parts else ""

# hybrid_retrieve is used to run the hybrid retrieval
def hybrid_retrieve(query: str, top_k: int = 5) -> tuple[str, list[dict[str, Any]]]:
    """
    Run GraphRAG retrieval: vector search → expand graph → build context.
    Returns (context_string, sources_list).
    """
    classification = classify_query(query)
    driver = get_neo4j_driver()
    sources: list[dict[str, Any]] = []

    try:
        if classification.query_type == QueryType.RULE_SPECIFIC and classification.rule_id:
            # Treat rule_id as clause_id for new schema
            clause = get_clause_by_id(driver, classification.rule_id)
            if clause:
                ctx = get_article_and_chapter_for_clause(driver, classification.rule_id)
                context = _build_context_from_clauses([ctx], [])
                sources = [{"id": clause["clause_id"], "type": "Clause", "text": clause.get("text", "")[:300], "hierarchy_path": ctx.get("chapter_title", "")}]
                return context, sources
            return "Clause not found in the knowledge base.", []

        if classification.query_type == QueryType.DEFINITION and classification.definition_term:
            defn = get_definition(driver, classification.definition_term)
            if defn:
                context = f"[Definition: {defn['term']}]\n{defn.get('text', '')}"
                sources = [{"id": defn["term"], "type": "Definition", "text": defn.get("text", "")[:300], "hierarchy_path": "Definitions"}]
                return context, sources
            classification = ClassificationResult(QueryType.GENERAL, None, None, None)

        if classification.query_type == QueryType.LIST_RULES and classification.chapter_or_section:
            from backend.services.neo4j_service import get_clauses_under_chapter
            clauses = get_clauses_under_chapter(driver, classification.chapter_or_section)
            if clauses:
                context = "\n\n".join(
                    f"[{c['clause_id']}] {c.get('title', '')}\n{c.get('text', '')[:500]}..."
                    for c in clauses
                )
                sources = [{"id": c["clause_id"], "type": "Clause", "text": c.get("text", "")[:200], "hierarchy_path": classification.chapter_or_section} for c in clauses]
                return context, sources
            classification = ClassificationResult(QueryType.GENERAL, None, None, None)

        # General: Vector search → top 5 clauses → expand graph
        query_embedding = get_embeddings_sync([query])[0]
        vector_results = vector_search(query_embedding, top_k=top_k)
        clause_ids = [r.get("node_id") or r.get("id") for r in vector_results]
        clause_ids = [c for c in clause_ids if c][:top_k]

        expanded = _expand_clauses_via_graph(clause_ids) if clause_ids else []
        context = _build_context_from_clauses(expanded, vector_results)

        if not context and vector_results:
            context = "\n\n".join(
                f"[{r.get('hierarchy_path', r.get('id', ''))}]\n{r.get('content', '')}"
                for r in vector_results
            )

        for r in vector_results:
            sources.append({
                "id": r.get("node_id", r.get("id", "")),
                "type": r.get("type", "Clause"),
                "text": r.get("content", "")[:300],
                "hierarchy_path": r.get("hierarchy_path", ""),
            })

        return context, sources

    finally:
        driver.close()

# answer_query is used to answer the query
def answer_query(query: str) -> tuple[str, list[dict[str, Any]]]:
    """
    Full pipeline: hybrid retrieve + GPT response generation.

    Returns (answer, sources).
    """
    context, sources = hybrid_retrieve(query)
    answer = generate_response_sync(SYSTEM_PROMPT, query, context)
    return answer, sources
