"""
Article-level Graph-RAG validation (Neo4j vs parsed TXT) using Azure OpenAI.

What it does:
1) Parses finance regulation TXT files (default QFC parser mode) into
   Part -> Section -> Article -> Clauses.
2) For each Article, fetches the corresponding Article node + Clause children
   from Neo4j (hierarchy context included).
3) Runs fast rule-based checks (missing clauses, hierarchy mismatches,
   empty clause texts, duplicates, and heuristic text-length/prefix checks).
4) Calls Azure OpenAI to audit correctness/completeness at ARTICLE LEVEL ONLY
   (optional: only when rule-based checks detect issues).
5) Writes `validation_report.json` with structured findings.

Example:
  python scripts/validate_graph_llm.py --merge
  python scripts/validate_graph_llm.py --merge --llm-only-when-issues
  python scripts/validate_graph_llm.py --merge --llm-all --max-articles 25
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

load_dotenv(PROJECT_ROOT / ".env")

from backend.ingestion.parser import parse_txt, parse_txt_directory
from backend.paths import ingest_txt_dir
from backend.services.neo4j_service import get_neo4j_driver
from backend.validation.article_graph_validator import (
    apply_source_prefix_to_parsed_qfc,
    fetch_graph_articles_batch,
    iter_expected_articles_qfc,
    rule_based_article_checks,
    validate_article_with_llm,
)


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )


def _load_expected_articles(
    data_dir: Path,
    *,
    merge: bool,
    parser_mode: str,
) -> list[dict[str, Any]]:
    os.environ["PARSER_MODE"] = parser_mode.lower().strip()

    if merge:
        parsed = parse_txt_directory(data_dir)
        if not parsed.get("parts"):
            raise RuntimeError(
                "Expected QFC-style parsed structure (missing 'parts'). "
                "Check --parser-mode or input TXT format."
            )
        return list(iter_expected_articles_qfc(parsed))

    # Per-file mode: parse each TXT and apply the same ID prefixing strategy
    # used by ingest_data.py when merge=False.
    articles: list[dict[str, Any]] = []
    txt_files = sorted(data_dir.glob("*.txt"))
    if not txt_files:
        raise FileNotFoundError(f"No TXT files found in {data_dir}")

    for txt_path in txt_files:
        parsed = parse_txt(txt_path)
        if not parsed.get("parts"):
            raise RuntimeError(
                f"Expected QFC-style parsed structure in {txt_path.name} (missing 'parts'). "
                "For legacy chapter parsing, extend this script."
            )
        prefix = f"{txt_path.stem}_"
        apply_source_prefix_to_parsed_qfc(parsed, prefix)
        articles.extend(list(iter_expected_articles_qfc(parsed)))

    return articles


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Neo4j graph vs source TXT at article level")
    parser.add_argument("--input-dir", type=Path, default=None, help="Folder containing *.txt (default: extracted_text/)")
    parser.add_argument("--merge", action="store_true", default=True, help="Use merged parsing across all TXT files")
    parser.add_argument("--no-merge", action="store_false", dest="merge", help="Parse per-file and prefix IDs")
    parser.add_argument("--parser-mode", type=str, default="qfc", help="PARSER_MODE for the parser (qfc or aviation)")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "validation_report.json", help="Output JSON path")

    parser.add_argument("--neo4j-batch-size", type=int, default=50, help="Neo4j batch size for fetching articles")
    parser.add_argument("--graph-clause-text-limit", type=int, default=1200, help="Max characters of clause text to fetch from Neo4j")

    # LLM controls
    parser.add_argument("--no-llm", action="store_true", help="Skip Azure OpenAI calls (rule-based validation only)")
    parser.add_argument("--llm-all", action="store_true", help="Call LLM for every article (expensive)")
    parser.add_argument(
        "--llm-only-when-issues",
        action="store_true",
        default=True,
        help="Call LLM only when rule-based prechecks detect issues (default).",
    )
    parser.add_argument("--max-llm-calls", type=int, default=0, help="0 means unlimited")
    parser.add_argument("--sleep-between-llm-requests", type=float, default=0.0, help="Optional delay between LLM calls")
    parser.add_argument("--llm-max-clause-text-chars", type=int, default=900, help="Truncate clause text for LLM prompt")

    parser.add_argument("--max-articles", type=int, default=0, help="0 means all articles (use for smoke tests)")

    args = parser.parse_args()

    _setup_logging()

    data_dir = args.input_dir.resolve() if args.input_dir else ingest_txt_dir()
    if not data_dir.exists():
        raise FileNotFoundError(f"Input directory not found: {data_dir}")

    start_ts = time.time()
    logging.info("Loading expected articles from TXT...")
    expected_articles = _load_expected_articles(
        data_dir,
        merge=args.merge,
        parser_mode=args.parser_mode,
    )
    if not expected_articles:
        raise RuntimeError("No expected articles found. Check parser output or input TXT format.")

    # Deduplicate by article_id (can happen if per-file mode overlaps).
    expected_by_id: dict[str, dict[str, Any]] = {}
    for art in expected_articles:
        aid = art.get("article_id")
        if aid and aid not in expected_by_id:
            expected_by_id[aid] = art

    article_ids = sorted(expected_by_id.keys())
    if args.max_articles and args.max_articles > 0:
        article_ids = article_ids[: args.max_articles]

    logging.info("Expected articles (unique): %d", len(expected_by_id))
    logging.info("Articles to process: %d", len(article_ids))

    # Fetch graph representation in batches
    logging.info("Fetching graph articles from Neo4j...")
    driver = get_neo4j_driver()
    graph_map: dict[str, dict[str, Any]] = {}
    for i in range(0, len(article_ids), args.neo4j_batch_size):
        batch_ids = article_ids[i : i + args.neo4j_batch_size]
        batch_articles = fetch_graph_articles_batch(
            driver, batch_ids, text_limit=args.graph_clause_text_limit
        )
        for ga in batch_articles:
            graph_map[ga.get("article_id")] = ga

    driver.close()

    # Validate each article
    report_articles: list[dict[str, Any]] = []
    llm_calls = 0
    issues_found_articles = 0
    total_processed = 0

    for aid in article_ids:
        total_processed += 1
        expected = expected_by_id[aid]
        graph = graph_map.get(aid)

        rule_findings = rule_based_article_checks(expected, graph)
        should_call_llm = False
        if args.no_llm:
            should_call_llm = False
        elif args.llm_all:
            should_call_llm = True
        elif args.llm_only_when_issues:
            should_call_llm = rule_findings.get("status") == "issues_found"
        else:
            should_call_llm = True

        if args.max_llm_calls and args.max_llm_calls > 0 and llm_calls >= args.max_llm_calls:
            should_call_llm = False

        article_report: dict[str, Any] = {
            "article_id": aid,
            "rule_based_status": rule_findings.get("status"),
            "rule_based_details": rule_findings.get("rule_based_details", {}),
            "missing_clauses": rule_findings.get("missing_clauses", []),
            "hierarchy_errors": rule_findings.get("hierarchy_errors", []),
            "duplicates": rule_findings.get("duplicates", []),
            "inconsistencies": rule_findings.get("inconsistencies", []),
            "summary": "",
            "status": rule_findings.get("status", "issues_found"),
            "llm": {
                "called": False,
            },
        }

        if should_call_llm:
            llm_calls += 1
            llm_result = validate_article_with_llm(
                expected,
                graph,
                rule_findings,
                max_clause_text_chars=args.llm_max_clause_text_chars,
                sleep_seconds=args.sleep_between_llm_requests,
            )

            article_report["llm"]["called"] = True
            if llm_result.get("llm_error"):
                article_report["llm"]["error"] = llm_result.get("llm_error")
            if llm_result.get("llm_parse_error"):
                article_report["llm"]["parse_error"] = llm_result.get("llm_parse_error")
            if llm_result.get("llm_raw_response"):
                article_report["llm"]["raw_response_excerpt"] = llm_result.get(
                    "llm_raw_response"
                )

            # Prefer LLM fields when present
            for key in ["missing_clauses", "hierarchy_errors", "duplicates", "inconsistencies", "summary", "status"]:
                if key in llm_result and llm_result.get(key) is not None:
                    article_report[key] = llm_result.get(key)
        else:
            article_report["llm"]["called"] = False
            article_report["summary"] = "LLM skipped (rule-based only, no significant issues detected)."

        if article_report.get("status") == "issues_found":
            issues_found_articles += 1

        report_articles.append(article_report)

    overall_missing_clauses = sum(
        len(a.get("missing_clauses", [])) for a in report_articles if a.get("status") == "issues_found"
    )

    report = {
        "metadata": {
            "input_dir": str(data_dir),
            "merge": bool(args.merge),
            "parser_mode": args.parser_mode,
            "neo4j_batch_size": args.neo4j_batch_size,
            "graph_clause_text_limit": args.graph_clause_text_limit,
            "llm_enabled": not args.no_llm,
            "llm_all": bool(args.llm_all),
            "llm_only_when_issues": bool(args.llm_only_when_issues),
            "llm_calls": llm_calls,
            "max_llm_calls": args.max_llm_calls,
            "llm_max_clause_text_chars": args.llm_max_clause_text_chars,
            "sleep_between_llm_requests": args.sleep_between_llm_requests,
            "total_wall_time_seconds": round(time.time() - start_ts, 3),
        },
        "overall_summary": {
            "total_articles_processed": total_processed,
            "articles_with_issues": issues_found_articles,
            "total_missing_clauses_across_issue_articles": overall_missing_clauses,
        },
        "articles": report_articles,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    logging.info("Validation complete.")
    logging.info("Total articles processed: %d", total_processed)
    logging.info("Articles with issues: %d", issues_found_articles)
    logging.info("LLM calls: %d", llm_calls)
    logging.info("Report saved to: %s", args.output)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

