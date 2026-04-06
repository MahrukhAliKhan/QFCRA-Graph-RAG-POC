from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Iterable

from backend.services.azure_openai import generate_response_sync
from backend.services.neo4j_service import run_query

logger = logging.getLogger(__name__)


def _normalize_ws(s: str | None) -> str:
    if not s:
        return ""
    return " ".join(str(s).split()).strip()


def _excerpt(s: str | None, max_chars: int) -> str:
    s = str(s or "")
    s = _normalize_ws(s)
    if len(s) <= max_chars:
        return s
    return s[: max_chars - 3] + "..."


def _safe_json_loads(text: str) -> dict[str, Any] | None:
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
        return None
    except Exception:
        pass

    # Fallback: extract the first {...} block
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def _clause_duplicate_keys(clauses: list[dict[str, Any]]) -> dict[str, list[str]]:
    """
    Duplicate detection helper for clause IDs / clause numbering within a single article.

    Returns mapping: key -> clause_ids
    """
    by_number: dict[str, list[str]] = {}
    for c in clauses:
        cid = c.get("clause_id") or ""
        num = (c.get("number") or "").strip()
        if not cid:
            continue
        key = f"number:{num}" if num else "number:<empty>"
        by_number.setdefault(key, []).append(cid)
    return by_number


def iter_expected_articles_qfc(parsed: dict[str, Any]) -> Iterable[dict[str, Any]]:
    """
    Yield expected article dicts in the same hierarchy used by the QFC parser:
    Part -> Section -> Article -> Clauses.
    """
    for part in parsed.get("parts", []) or []:
        part_id = part.get("part_id", "")
        for sec in part.get("sections", []) or []:
            section_id = sec.get("section_id", "")
            for art in sec.get("articles", []) or []:
                article_id = art.get("article_id", "")
                if not article_id:
                    continue
                yield {
                    "part_id": part_id,
                    "section_id": section_id,
                    "article_id": article_id,
                    "article_number": str(art.get("article_number", "") or ""),
                    "article_title": art.get("title", "") or "",
                    "clauses": [
                        {
                            "clause_id": cl.get("clause_id", "") or "",
                            "number": cl.get("number", "") or "",
                            "title": cl.get("title", "") or "",
                            "text": cl.get("text", "") or "",
                        }
                        for cl in (art.get("clauses", []) or [])
                        if cl.get("clause_id")
                    ],
                }


def apply_source_prefix_to_parsed_qfc(parsed: dict[str, Any], prefix: str) -> None:
    """
    Apply the same prefixing strategy as scripts/ingest_data.py's _apply_source_prefix()
    for the QFC schema: Part/Section/Article/Clause IDs.
    """
    for part in parsed.get("parts", []) or []:
        part["part_id"] = prefix + str(part.get("part_id", "") or "")
        for sec in part.get("sections", []) or []:
            sec["section_id"] = prefix + str(sec.get("section_id", "") or "")
            for art in sec.get("articles", []) or []:
                art["article_id"] = prefix + str(art.get("article_id", "") or "")
                for cl in art.get("clauses", []) or []:
                    cl["clause_id"] = prefix + str(cl.get("clause_id", "") or "")


def fetch_graph_articles_batch(
    driver: Any,
    article_ids: list[str],
    *,
    text_limit: int,
) -> list[dict[str, Any]]:
    """
    Fetch Article + its connected Clauses + hierarchy context (Part/Section or Chapter).

    Returns a list of article dicts keyed by article_id.
    """
    if not article_ids:
        return []

    # QFC validation: fetch hierarchy via Part/Section only.
    # (Legacy Chapter-based graphs can be supported later if needed.)
    cypher = """
    UNWIND $article_ids AS aid
    MATCH (a:Article {article_id: aid})
    OPTIONAL MATCH (sec:Section)-[:HAS_ARTICLE]->(a)
    OPTIONAL MATCH (p:Part)-[:HAS_SECTION]->(sec)
    OPTIONAL MATCH (a)-[:HAS_CLAUSE]->(c:Clause)
    WITH a, sec, p, c
    RETURN
        a.article_id AS article_id,
        a.article_number AS article_number,
        a.title AS article_title,
        sec.section_id AS section_id,
        sec.section_number AS section_number,
        sec.title AS section_title,
        p.part_id AS part_id,
        p.part_number AS part_number,
        p.title AS part_title,
        collect(
            CASE WHEN c IS NULL THEN null ELSE {
                clause_id: c.clause_id,
                number: c.number,
                title: c.title,
                text: substring(coalesce(c.text, ''), 0, $text_limit)
            } END
        ) AS clauses
    """

    rows = run_query(driver, cypher, {"article_ids": article_ids, "text_limit": int(text_limit)})
    out: list[dict[str, Any]] = []
    for r in rows:
        clauses = [cl for cl in (r.get("clauses") or []) if cl and cl.get("clause_id")]
        out.append(
            {
                "article_id": r.get("article_id"),
                "article_number": r.get("article_number") or "",
                "article_title": r.get("article_title") or "",
                "part_id": r.get("part_id") or "",
                "section_id": r.get("section_id") or "",
                "clauses": clauses,
            }
        )
    return out


def rule_based_article_checks(expected: dict[str, Any], graph: dict[str, Any] | None) -> dict[str, Any]:
    """
    Basic checks to avoid unnecessary LLM calls.

    Returns an issues dict with fields that map to the desired JSON report:
    missing_clauses, hierarchy_errors, duplicates, inconsistencies, status.
    """
    expected_clauses = expected.get("clauses") or []
    expected_clause_ids = [c.get("clause_id") for c in expected_clauses if c.get("clause_id")]

    expected_set = set(expected_clause_ids)
    expected_clause_count = len(expected_clause_ids)
    expected_num_dupes = len(expected_clause_ids) - len(set(expected_clause_ids))

    if graph is None:
        return {
            "missing_clauses": sorted(expected_set),
            "hierarchy_errors": [
                f"Article missing from graph: {expected.get('article_id')}"
            ],
            "duplicates": [],
            "inconsistencies": [],
            "rule_based_details": {
                "count_expected": expected_clause_count,
                "count_graph": 0,
                "expected_clause_id_dupe_count": expected_num_dupes,
            },
            "status": "issues_found",
        }

    graph_clauses = graph.get("clauses") or []
    graph_clause_ids = [c.get("clause_id") for c in graph_clauses if c.get("clause_id")]
    graph_set = set(graph_clause_ids)

    missing = sorted(expected_set - graph_set)
    extra = sorted(graph_set - expected_set)

    duplicates: list[str] = []
    # Duplicate clause IDs in graph (should not happen with MERGE, but still validate)
    if len(graph_clause_ids) != len(set(graph_clause_ids)):
        duplicates.append("duplicate_clause_id_in_graph")

    # Duplicate clause numbers within the article
    by_number = _clause_duplicate_keys(graph_clauses)
    dup_numbers = [k for k, ids in by_number.items() if len(ids) > 1]
    for k in dup_numbers[:10]:
        duplicates.append(f"duplicate_clause_number: {k}")

    hierarchy_errors: list[str] = []
    expected_part = expected.get("part_id") or ""
    expected_sec = expected.get("section_id") or ""
    graph_part = graph.get("part_id") or ""
    graph_sec = graph.get("section_id") or ""

    if expected_part and not graph_part:
        hierarchy_errors.append(f"part_id missing in graph: expected={expected_part}")
    elif expected_part and graph_part and expected_part != graph_part:
        hierarchy_errors.append(f"part_id mismatch: expected={expected_part} graph={graph_part}")
    if expected_sec and not graph_sec:
        hierarchy_errors.append(f"section_id missing in graph: expected={expected_sec}")
    elif expected_sec and graph_sec and expected_sec != graph_sec:
        hierarchy_errors.append(f"section_id mismatch: expected={expected_sec} graph={graph_sec}")

    expected_article_num = _normalize_ws(expected.get("article_number"))
    graph_article_num = _normalize_ws(graph.get("article_number"))
    if expected_article_num and graph_article_num and expected_article_num != graph_article_num:
        hierarchy_errors.append(
            f"article_number mismatch: expected={expected_article_num} graph={graph_article_num}"
        )

    expected_title = _normalize_ws(expected.get("article_title"))
    graph_title = _normalize_ws(graph.get("article_title"))
    if expected_title and graph_title and expected_title != graph_title:
        # Title changes can be legitimate; LLM will decide severity, but we flag it.
        hierarchy_errors.append("article_title mismatch")

    # Empty nodes
    empty_graph_clauses = [
        c.get("clause_id")
        for c in graph_clauses
        if not _normalize_ws(c.get("text"))
    ]

    inconsistencies: list[str] = []
    if missing:
        inconsistencies.append("missing_clauses")
    if extra:
        inconsistencies.append("extra_clauses_in_graph")
    if empty_graph_clauses:
        inconsistencies.append("empty_clause_text_in_graph")

    # Heuristic text mismatch for matching clause IDs
    expected_by_id = {c.get("clause_id"): c for c in expected_clauses if c.get("clause_id")}
    mismatched_texts: list[str] = []
    for cid in sorted(expected_set & graph_set):
        raw = _normalize_ws(expected_by_id.get(cid, {}).get("text"))
        graph_text = _normalize_ws(
            next((c.get("text") for c in graph_clauses if c.get("clause_id") == cid), "")
        )
        if not raw or not graph_text:
            continue
        raw_len = len(raw)
        graph_len = len(graph_text)
        length_ratio = abs(raw_len - graph_len) / max(raw_len, graph_len)
        raw_prefix = raw[:180]
        graph_prefix = graph_text[:180]
        if length_ratio >= 0.75 or raw_prefix != graph_prefix:
            mismatched_texts.append(cid)
    if mismatched_texts:
        inconsistencies.append("clause_text_inconsistency")

    rule_based_details = {
        "count_expected": expected_clause_count,
        "count_graph": len(graph_clause_ids),
        "missing_count": len(missing),
        "extra_count": len(extra),
        "empty_graph_clause_count": len(empty_graph_clauses),
        "expected_clause_id_dupe_count": expected_num_dupes,
        "text_mismatch_clause_count": len(mismatched_texts),
    }

    status = "ok"
    if missing or hierarchy_errors or duplicates or empty_graph_clauses or mismatched_texts:
        status = "issues_found"

    return {
        "missing_clauses": missing,
        "hierarchy_errors": hierarchy_errors,
        "duplicates": duplicates,
        "inconsistencies": [
            # Keep this compact; LLM can produce detailed inconsistencies.
            *sorted(set(inconsistencies)),
            *([f"mismatched_text_clause_ids:{mismatched_texts[:20]}"] if mismatched_texts else []),
        ],
        "rule_based_details": rule_based_details,
        "status": status,
    }


def _prepare_article_for_llm(
    expected: dict[str, Any],
    graph: dict[str, Any] | None,
    *,
    max_clause_text_chars: int,
) -> dict[str, Any]:
    def map_clause(c: dict[str, Any]) -> dict[str, Any]:
        return {
            "clause_id": c.get("clause_id"),
            "number": c.get("number"),
            "title": _excerpt(c.get("title"), 120),
            "text_excerpt": _excerpt(c.get("text"), max_clause_text_chars),
        }

    expected_payload = {
        "article_id": expected.get("article_id"),
        "article_number": expected.get("article_number"),
        "article_title": _excerpt(expected.get("article_title"), 240),
        "part_id": expected.get("part_id"),
        "section_id": expected.get("section_id"),
        "clauses": [map_clause(c) for c in (expected.get("clauses") or [])],
    }

    graph_payload = None
    if graph is not None:
        graph_payload = {
            "article_id": graph.get("article_id"),
            "article_number": graph.get("article_number"),
            "article_title": _excerpt(graph.get("article_title"), 240),
            "part_id": graph.get("part_id"),
            "section_id": graph.get("section_id"),
            "clauses": [map_clause(c) for c in (graph.get("clauses") or [])],
        }

    return {"expected": expected_payload, "graph": graph_payload}


def validate_article_with_llm(
    expected: dict[str, Any],
    graph: dict[str, Any] | None,
    rule_findings: dict[str, Any],
    *,
    max_clause_text_chars: int,
    sleep_seconds: float = 0.0,
) -> dict[str, Any]:
    """
    Call Azure OpenAI to validate a single article.
    Returns parsed JSON (or error info).
    """
    if sleep_seconds > 0:
        time.sleep(sleep_seconds)

    payload = _prepare_article_for_llm(
        expected, graph, max_clause_text_chars=max_clause_text_chars
    )
    precheck = {
        "missing_clauses": rule_findings.get("missing_clauses", []),
        "hierarchy_errors": rule_findings.get("hierarchy_errors", []),
        "duplicates": rule_findings.get("duplicates", []),
        "inconsistencies": rule_findings.get("inconsistencies", []),
        "rule_based_details": rule_findings.get("rule_based_details", {}),
        "status": rule_findings.get("status", "issues_found"),
    }

    system_prompt = (
        "You are auditing a finance regulation knowledge-graph for correctness and completeness.\n"
        "You will be given:\n"
        "1) Expected article structure parsed from source TXT\n"
        "2) Actual article representation retrieved from the graph database (Neo4j)\n"
        "Your task is to validate at ARTICLE LEVEL ONLY.\n"
        "Do NOT validate other articles or the full document.\n\n"
        "Rules:\n"
        "- Detect missing clauses: expected clause IDs absent from the graph.\n"
        "- Detect incorrect hierarchy: part_id/section_id/article_id mismatch.\n"
        "- Detect duplicates: duplicate clause IDs or duplicate clause numbers with different IDs.\n"
        "- Detect inconsistencies between source text and graph clause text/title.\n"
        "- Base findings strictly on the provided inputs.\n\n"
        "Return EXACTLY ONE valid JSON object (no markdown, no trailing text) with keys:\n"
        "{\n"
        "  \"missing_clauses\": [<clause_id>...],\n"
        "  \"hierarchy_errors\": [<string>...],\n"
        "  \"duplicates\": [<string>...],\n"
        "  \"inconsistencies\": [<string>...],\n"
        "  \"summary\": \"<short summary>\",\n"
        "  \"status\": \"ok\" | \"issues_found\"\n"
        "}\n"
    )

    user_message = json.dumps(
        {
            "article_level_validation": payload,
            "rule_based_precheck": precheck,
            "instructions": "You must produce the JSON output only.",
        },
        ensure_ascii=False,
    )

    try:
        resp = generate_response_sync(system_prompt, user_message, context="")
        parsed = _safe_json_loads(resp)
        if not parsed:
            return {
                "status": "issues_found",
                "llm_raw_response": _excerpt(resp, 4000),
                "llm_parse_error": "Unable to parse JSON from LLM response.",
                "missing_clauses": rule_findings.get("missing_clauses", []),
                "hierarchy_errors": rule_findings.get("hierarchy_errors", []),
                "duplicates": rule_findings.get("duplicates", []),
                "inconsistencies": rule_findings.get("inconsistencies", []),
                "summary": "LLM returned non-JSON output; using rule-based findings.",
            }
        return parsed
    except Exception as e:
        logger.exception("LLM validation failed")
        return {
            "status": "issues_found",
            "llm_error": str(e),
            "missing_clauses": rule_findings.get("missing_clauses", []),
            "hierarchy_errors": rule_findings.get("hierarchy_errors", []),
            "duplicates": rule_findings.get("duplicates", []),
            "inconsistencies": rule_findings.get("inconsistencies", []),
            "summary": "LLM call failed; using rule-based findings.",
        }

