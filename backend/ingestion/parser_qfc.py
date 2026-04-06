"""
Qatar Financial Centre / QFCRA-style regulation parser.

Hierarchy: Regulation → Part → Section → Article → Clause
- PART N: Title / SECTION N: Title / Article N [- Title] / Article 24A - Title
- Sub-clauses: (1), (2), (A), (a) — primary retrieval units
"""
#Import necessary libraries
from __future__ import annotations
import os
import re
from pathlib import Path
from typing import Any
import structlog

#logger is used to log the messages
logger = structlog.get_logger()

#Compile the patterns for the page marker, part, section, article, sub-clause, TOC, definition, annex, appendix, and regulation title
PAGE_MARKER = re.compile(r"^---\s*Page\s+\d+\s*---\s*$")
PART_RE = re.compile(r"^PART\s+(\d+[A-Z]?)\s*[:\s\-–]\s*(.+)$", re.IGNORECASE)
PART_LOOSE = re.compile(r"^PART\s+(\d+[A-Z]?)\s+(.+)$", re.IGNORECASE)
SECTION_RE = re.compile(r"^SECTION\s+(\d+[A-Z]?)\s*[:\s\-–]\s*(.+)$", re.IGNORECASE)
SECTION_LOOSE = re.compile(r"^SECTION\s+(\d+[A-Z]?)\s+(.+)$", re.IGNORECASE)
# QFC: "Article 7 - Rules" / "Article 24A - Title"
ARTICLE_QFC_RE = re.compile(
    r"^Article\s+(\d+)([A-Za-z]?)\s*[-–—:\.]?\s*(.*)$",
    re.IGNORECASE,
)
# Legacy aviation: Article (1)
ARTICLE_PAREN_RE = re.compile(r"^Article\s*(?:No\.?\s*)?\((\d+)\)\s*(.*)$", re.IGNORECASE)
SUBCLAUSE_NUM = re.compile(r"^\((\d+)\)\s*(.*)$")
SUBCLAUSE_LETTER = re.compile(r"^\(([A-Za-z])\)\s*(.*)$")
# TOC: leader dots then page number
TOC_LEADER_LINE = re.compile(r"\.{3,}\s*\d+\s*$")
DEFINITION_PATTERN = re.compile(r"^[\"']?([A-Za-z][A-Za-z0-9\s\-/]+)[\"']?\s+means\s+", re.IGNORECASE)
# QFC Contract Regs / QFCRA glossary: "QFC: the Qatar Financial Centre", "QFC Authority: the ..."
DEFINITION_COLON = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9\s\-/&'’]{0,200}?):\s+(.+)$",
)
ANNEX_PATTERN = re.compile(r"^(?:10\.\d+\s+)?Annex\s+([A-Z0-9]+)\s*[:\.]?\s*(.*)$", re.IGNORECASE)
APPENDIX_PATTERN = re.compile(r"^Appendix\s+([A-Z0-9]+)\s*[:\.]?\s*(.*)$", re.IGNORECASE)
REGULATION_TITLE = re.compile(
    r"(QCAR|QFCRA|QFC|Qatar\s+Civil\s+Aviation|Civil\s+Aviation\s+Authority|"
    r"Qatar\s+Financial|Financial\s+Centre|Arbitration\s+Regulations)",
    re.IGNORECASE,
)

# Aviation-style clause (kept for mixed documents)
CLAUSE_NUMERIC = re.compile(r"^(\d+)\.(\d+)\s*(.*)$")
CLAUSE_DOT = re.compile(r"^(\d+)\.\s+(.+)$")
CLAUSE_LETTER_DOT = re.compile(r"^([a-z])\.\s+(.+)$", re.IGNORECASE)

#This function is used to strip the TOC trailing
def _strip_toc_trailing(line: str) -> str:
    """Remove dotted leaders and trailing page number from a line (TOC rows)."""
    s = line.strip()
    s = re.sub(r"\.{3,}.*$", "", s)
    s = re.sub(r"\s+\d+\s*$", "", s).strip()
    return s

#This function is used to check if the term is a valid glossary term
def _is_valid_glossary_term(term: str) -> bool:
    """Reject structural headings and amendment-history lines mistaken for glossary terms."""
    t = term.strip()
    if len(t) < 2:
        return False
    tl = t.lower()
    if tl in frozenset(
        {
            "part", "section", "article", "schedule", "annex", "appendix", "note", "see", "page",
            "made", "commenced", "version",  # amendment history tables
        }
    ):
        return False
    if re.match(r"^(part|section|article|schedule|annex)\s+\d", t, re.IGNORECASE):
        return False
    if re.match(r"^article\s+", t, re.IGNORECASE):
        return False
    return True

#This function is used to check if the line is a TOC only line
def _is_toc_only_line(line: str) -> bool:
    s = line.strip()
    if not s or len(s) < 8:
        return False
    if TOC_LEADER_LINE.search(s):
        return True
    # Mostly dots + page
    if re.match(r"^[\w\s\-–,']+\.{4,}\s*\d+\s*$", s):
        return True
    return False

#This function is used to count the number of page markers
def _page_marker_count(lines: list[str]) -> int:
    return sum(1 for line in lines if PAGE_MARKER.match(line))

#This function is used to check if the structure gate is ok
def _structure_gate_ok(lines: list[str], line_index: int) -> bool:
    if os.environ.get("PARSER_SKIP_TOC_GATE", "").lower() in ("1", "true", "yes"):
        return True
    if _page_marker_count(lines) < 3:
        return True
    return any("--- Page 3 ---" in lines[j] for j in range(line_index + 1))

#This function is used to fallback to a flat parse
def _fallback_flat_parse(lines: list[str], regulation_id: str, source_file: str) -> dict[str, Any]:
    body_lines: list[str] = []
    for line in lines:
        if PAGE_MARKER.match(line) or _is_toc_only_line(line):
            continue
        body_lines.append(line)
    body = "\n".join(body_lines).strip()
    if not body:
        body = "\n".join(lines).strip()
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    if not paragraphs:
        paragraphs = [body] if body else [""]
    clauses: list[dict[str, Any]] = []
    for idx, para in enumerate(paragraphs, start=1):
        clauses.append({
            "clause_id": f"Art1_{idx}",
            "number": str(idx),
            "title": "",
            "text": para,
        })
    implicit_section = {
        "section_id": "S0",
        "section_number": "0",
        "title": "Document body",
        "articles": [{
            "article_id": "Art1",
            "article_number": "1",
            "article_suffix": "",
            "title": "",
            "clauses": clauses,
        }],
    }
    return {
        "regulation": regulation_id,
        "source_file": source_file,
        "parts": [{
            "part_id": "P0",
            "part_number": "0",
            "title": "Main Provisions",
            "sections": [implicit_section],
        }],
        "definitions": [],
        "annexes": [],
        "appendices": [],
    }

#This function is used to parse the QFC/QFCRA-style regulations
def parse_txt_qfc(txt_path: str | Path) -> dict[str, Any]:
    """
    Parse QFC/QFCRA-style regulations: Part → Section → Article → (1)/(2)/(A) clauses.
    """
    txt_path = Path(txt_path)
    lines = txt_path.read_text(encoding="utf-8", errors="replace").splitlines()

    regulation_id = txt_path.stem
    for line in lines[:40]:
        if REGULATION_TITLE.search(line):
            regulation_id = line.strip()[:120]
            break

    result: dict[str, Any] = {
        "regulation": regulation_id,
        "source_file": str(txt_path.name),
        "parts": [],
        "definitions": [],
        "annexes": [],
        "appendices": [],
    }

    current_part: dict[str, Any] | None = None
    current_section: dict[str, Any] | None = None
    current_article: dict[str, Any] | None = None
    current_clause: dict[str, Any] | None = None
    clause_buffer: list[str] = []
    definition_buffer: list[str] = []
    current_definition_term: str = ""

    def ensure_part() -> dict[str, Any]:
        nonlocal current_part
        if current_part is None:
            current_part = {
                "part_id": "P0",
                "part_number": "0",
                "title": "Main Provisions",
                "sections": [],
            }
            result["parts"].append(current_part)
        return current_part

    def ensure_section() -> dict[str, Any]:
        nonlocal current_section
        p = ensure_part()
        if current_section is None:
            current_section = {
                "section_id": "S0",
                "section_number": "0",
                "title": "General",
                "articles": [],
            }
            p["sections"].append(current_section)
        return current_section

    def flush_clause() -> None:
        nonlocal clause_buffer, current_clause
        if current_clause and clause_buffer:
            text = "\n".join(clause_buffer).strip()
            if text:
                current_clause["text"] = text
            clause_buffer.clear()

    def flush_definition(term: str | None = None) -> None:
        nonlocal definition_buffer, current_definition_term
        if definition_buffer and current_definition_term:
            text = " ".join(definition_buffer).strip()
            if text:
                result["definitions"].append({"term": current_definition_term, "text": text})
            definition_buffer.clear()
        if term is not None:
            current_definition_term = term
        elif not definition_buffer:
            current_definition_term = ""

    def start_article(art_num: str, art_suffix: str, art_title: str) -> None:
        nonlocal current_article, current_clause
        flush_clause()
        sec = ensure_section()
        aid = f"Art{art_num}{art_suffix or ''}"
        current_article = {
            "article_id": aid,
            "article_number": art_num,
            "article_suffix": art_suffix or "",
            "title": art_title.strip()[:500],
            "clauses": [],
        }
        sec["articles"].append(current_article)
        current_clause = None
        logger.info("article_detected", article_id=aid)

    def append_clause_body(line: str) -> None:
        if current_clause:
            clause_buffer.append(line)

    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw
        stripped = raw.strip()

        if PAGE_MARKER.match(raw):
            flush_clause()
            flush_definition()
            i += 1
            continue

        if not stripped:
            i += 1
            continue

        if _is_toc_only_line(stripped):
            i += 1
            continue

        clean = _strip_toc_trailing(stripped)

        # PART
        pm = PART_RE.match(clean) or PART_LOOSE.match(clean)
        if pm and (len(pm.group(2).strip()) > 3 or _structure_gate_ok(lines, i)):
            flush_clause()
            flush_definition()
            pnum = pm.group(1).strip()
            ptitle = pm.group(2).strip()
            current_part = {
                "part_id": f"P{pnum}",
                "part_number": pnum,
                "title": ptitle[:500],
                "sections": [],
            }
            result["parts"].append(current_part)
            current_section = None
            current_article = None
            current_clause = None
            logger.info("part_detected", part_id=current_part["part_id"])
            i += 1
            continue

        # SECTION
        sm = SECTION_RE.match(clean) or SECTION_LOOSE.match(clean)
        if sm and (len(sm.group(2).strip()) > 3 or _structure_gate_ok(lines, i)):
            flush_clause()
            flush_definition()
            ensure_part()
            snum = sm.group(1).strip()
            stitle = sm.group(2).strip()
            current_section = {
                "section_id": f"S{snum}",
                "section_number": snum,
                "title": stitle[:500],
                "articles": [],
            }
            assert current_part is not None
            current_part["sections"].append(current_section)
            current_article = None
            current_clause = None
            logger.info("section_detected", section_id=current_section["section_id"])
            i += 1
            continue

        # Article (QFC style)
        am = ARTICLE_QFC_RE.match(clean)
        if am:
            art_num, suff, rest = am.group(1), am.group(2) or "", am.group(3) or ""
            if _structure_gate_ok(lines, i):
                flush_definition()
                start_article(art_num, suff, rest)
            i += 1
            continue

        # Article (aviation parentheses)
        ap = ARTICLE_PAREN_RE.match(clean)
        if ap and _structure_gate_ok(lines, i):
            flush_definition()
            start_article(ap.group(1), "", ap.group(2) or "")
            i += 1
            continue

        # Annex / Appendix
        ax = ANNEX_PATTERN.match(stripped)
        if ax:
            flush_clause()
            result.setdefault("annexes", []).append({
                "annex_id": f"Annex_{ax.group(1)}",
                "title": ax.group(2).strip(),
            })
            i += 1
            continue
        apx = APPENDIX_PATTERN.match(stripped)
        if apx:
            flush_clause()
            result.setdefault("appendices", []).append({
                "appendix_id": f"Appendix_{apx.group(1)}",
                "title": apx.group(2).strip(),
            })
            i += 1
            continue

        # Sub-clause (1) / (2)
        sn = SUBCLAUSE_NUM.match(stripped)
        if sn and current_article:
            flush_clause()
            idx = len(current_article["clauses"]) + 1
            label = f"({sn.group(1)})"
            cid = f"{current_article['article_id']}_{idx}"
            current_clause = {
                "clause_id": cid,
                "number": label,
                "title": sn.group(2).strip()[:300],
                "text": "",
            }
            current_article["clauses"].append(current_clause)
            clause_buffer.clear()
            if sn.group(2).strip():
                clause_buffer.append(sn.group(2).strip())
            logger.info("clause_detected", clause_id=cid)
            i += 1
            continue

        # Sub-clause (A) / (a)
        sl = SUBCLAUSE_LETTER.match(stripped)
        if sl and current_article:
            flush_clause()
            idx = len(current_article["clauses"]) + 1
            letter = sl.group(1)
            label = f"({letter})"
            cid = f"{current_article['article_id']}_{idx}"
            current_clause = {
                "clause_id": cid,
                "number": label,
                "title": sl.group(2).strip()[:300],
                "text": "",
            }
            current_article["clauses"].append(current_clause)
            clause_buffer.clear()
            if sl.group(2).strip():
                clause_buffer.append(sl.group(2).strip())
            logger.info("clause_detected", clause_id=cid)
            i += 1
            continue

        # Legacy 1.1 / (a) / 1. text (when no Article header yet, or mixed docs)
        clause_next = lines[i + 1] if i + 1 < len(lines) else None
        mnum = CLAUSE_NUMERIC.match(stripped)
        if mnum and current_article:
            rest = mnum.group(3).strip()
            flush_clause()
            flush_definition()
            idx = len(current_article["clauses"]) + 1
            label = f"{mnum.group(1)}.{mnum.group(2)}"
            cid = f"{current_article['article_id']}_{idx}"
            current_clause = {
                "clause_id": cid,
                "number": label,
                "title": rest[:300] if rest else "",
                "text": "",
            }
            current_article["clauses"].append(current_clause)
            clause_buffer.clear()
            if rest:
                clause_buffer.append(rest)
            i += 2 if (not rest and clause_next and len((clause_next or "").strip()) > 2) else 1
            continue

        # Definition — "term" means ... (legacy)
        dm = DEFINITION_PATTERN.match(stripped)
        if dm:
            term = dm.group(1).strip().strip('"\'')
            if len(term) > 2:
                flush_clause()
                flush_definition(term)
                definition_buffer = [stripped]
                i += 1
                continue

        # Definition — Term: gloss text (QFC / QFCRA Article 140 style). One line per term only
        # (avoids pulling "Endnotes" / history into the previous definition).
        dcol = DEFINITION_COLON.match(stripped)
        if dcol:
            term = dcol.group(1).strip()
            rest = dcol.group(2).strip()
            if _is_valid_glossary_term(term) and rest:
                flush_clause()
                flush_definition()
                result["definitions"].append({"term": term, "text": rest})
                logger.info("definition_colon", term=term[:80])
                i += 1
                continue

        if definition_buffer:
            definition_buffer.append(stripped)
        elif current_article and current_clause is None:
            idx = len(current_article["clauses"]) + 1
            cid = f"{current_article['article_id']}_{idx}"
            current_clause = {
                "clause_id": cid,
                "number": "(body)",
                "title": "",
                "text": "",
            }
            current_article["clauses"].append(current_clause)
            clause_buffer.append(stripped)
        elif current_clause:
            clause_buffer.append(raw)

        i += 1

    flush_clause()
    flush_definition()

    # Count clauses
    def count_clauses() -> int:
        n = 0
        for p in result.get("parts", []):
            for s in p.get("sections", []):
                for a in s.get("articles", []):
                    n += len(a.get("clauses", []))
        return n

    n_clauses = count_clauses()
    if n_clauses == 0 and os.environ.get("PARSER_NO_FALLBACK", "").lower() not in ("1", "true", "yes"):
        result = _fallback_flat_parse(lines, regulation_id, txt_path.name)
        print("\n--- Parser: paragraph fallback (no Part/Section/Article structure matched) ---\n")

    np = len(result.get("parts", []))
    ns = sum(len(p.get("sections", [])) for p in result.get("parts", []))
    na = sum(
        len(s.get("articles", []))
        for p in result.get("parts", [])
        for s in p.get("sections", [])
    )
    nc = count_clauses()

    print("\n--- Parsing Summary (QFC) ---")
    print(f"Parts:     {np}")
    print(f"Sections:  {ns}")
    print(f"Articles:  {na}")
    print(f"Clauses:   {nc}")
    print(f"Definitions: {len(result.get('definitions', []))}")
    print("-------------------------------\n")

    return result
