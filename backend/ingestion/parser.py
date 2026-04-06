"""
TXT Parser for Qatar regulations.
Default (PARSER_MODE=qfc or unset): QFCRA / QFC layout — Part → Section → Article → Clause.
Set PARSER_MODE=aviation for legacy QCAA Air Transport (Chapter → Article → Clause).
Source: extracted .txt files in extracted_text/ or data/.
"""
#Import necessary libraries
import os
import re
from pathlib import Path
from typing import Any
import structlog

#logger is used to log the messages
logger = structlog.get_logger()

# Line-by-line detection patterns
PAGE_MARKER = re.compile(r"^---\s*Page\s+\d+\s*---\s*$")
CHAPTER_HEADING = re.compile(r"^(\d+)\s+(.+)$")  # "1 Guidelines for..." or "2 Guidelines for..."
ARTICLE_PATTERN = re.compile(r"^Article\s*(?:No\.?\s*)?\((\d+)\)\s*(.*)$", re.IGNORECASE)
CLAUSE_NUMERIC = re.compile(r"^(\d+)\.(\d+)\s*(.*)$")  # 1.1, 1.2, 1.3 Title
CLAUSE_DOT = re.compile(r"^(\d+)\.\s+(.+)$")  # 1. Text or 2. Text
CLAUSE_LETTER = re.compile(r"^\(([a-z])\)\s*(.*)$", re.IGNORECASE)  # (a), (b)
CLAUSE_LETTER_DOT = re.compile(r"^([a-z])\.\s+(.+)$", re.IGNORECASE)  # a. Text
DEFINITION_PATTERN = re.compile(r"^[\"']?([A-Za-z][A-Za-z0-9\s\-/]+)[\"']?\s+means\s+", re.IGNORECASE)
# Tabular format (236.txt): term on one line, definition on next line(s) - no "means"
TABULAR_TERM_PATTERN = re.compile(r"^([A-Z][a-zA-Z0-9\-]{2,30})\s*$")
TABULAR_DEFINITION_SKIP = frozenset({"Definitions", "Type", "Definition", "Related", "Internal", "References"})
# Annex: "Annex A: Title" or "10.1 Annex 1: Title" (10.x prefix for 236.txt only; avoid matching "1.13 Annex A" refs in 234)
ANNEX_PATTERN = re.compile(r"^(?:10\.\d+\s+)?Annex\s+([A-Z0-9]+)\s*[:\.]?\s*(.*)$", re.IGNORECASE)
APPENDIX_PATTERN = re.compile(r"^Appendix\s+([A-Z0-9]+)\s*[:\.]?\s*(.*)$", re.IGNORECASE)
REGULATION_TITLE = re.compile(
    r"(QCAR|QFCRA|QFC|Qatar\s+Civil\s+Aviation|Civil\s+Aviation\s+Authority|"
    r"Qatar\s+Financial|Financial\s+Centre\s+Regulatory\s+Authority)",
    re.IGNORECASE,
)
PAGE_NUMBER_LINE = re.compile(r"^(\d+)(?:\s+of\s+\d+)?\s*$")  # "3" or "3 of 26"

# _page_marker_count is used to detect short PDFs (< 3 pages) for TOC gate
def _page_marker_count(lines: list[str]) -> int:
    return sum(1 for line in lines if PAGE_MARKER.match(line))


# _structure_gate_ok is used to mirror Azure TOC skip: need Page 3 in prefix unless doc is short or gate disabled
def _structure_gate_ok(lines: list[str], line_index: int) -> bool:
    if os.environ.get("PARSER_SKIP_TOC_GATE", "").lower() in ("1", "true", "yes"):
        return True
    if _page_marker_count(lines) < 3:
        return True
    return any("--- Page 3 ---" in lines[j] for j in range(line_index + 1))


# _definitions_section_gate_ok for tabular definitions block
def _definitions_section_gate_ok(lines: list[str], line_index: int) -> bool:
    if os.environ.get("PARSER_SKIP_TOC_GATE", "").lower() in ("1", "true", "yes"):
        return True
    if _page_marker_count(lines) < 3:
        return True
    return any("--- Page 3 ---" in lines[j] for j in range(line_index))


# _fallback_flat_parse when no Article/Clause structure matches (e.g. finance circulars)
def _fallback_flat_parse(lines: list[str], regulation_id: str, source_file: str) -> dict[str, Any]:
    body_lines: list[str] = []
    for line in lines:
        if PAGE_MARKER.match(line):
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
    return {
        "regulation": regulation_id,
        "source_file": source_file,
        "chapters": [{
            "chapter_id": "Ch1",
            "chapter_number": "1",
            "title": "Document body",
            "articles": [{
                "article_id": "Art1",
                "article_number": "1",
                "title": "",
                "clauses": clauses,
            }],
        }],
        "definitions": [],
        "annexes": [],
        "appendices": [],
    }


# _is_chapter_line is used to detect the chapter line
def _is_chapter_line(
    line: str, next_line: str | None = None, line_after: str | None = None
) -> tuple[bool, str | None, str | None]:
    """
    Detect chapter:
    - Single line: "1 Guidelines for..." or "2 Guidelines for..."
    - Multi-line: "1" on one line, "Guidelines for..." on next (common in body)
    Skip TOC: if line_after title is page number ("3" or "3 of 26"), reject.
    Returns (is_chapter, chapter_num, title).
    """
    stripped = line.strip()
    # Single-line: "1 Guidelines for..."
    if len(stripped) >= 3:
        match = CHAPTER_HEADING.match(stripped)
        if match:
            num, rest = match.group(1), match.group(2).strip()
            if num.isdigit() and int(num) > 25:  # Likely doc number, not chapter
                return False, None, None
            if rest and len(rest) > 5 and not rest.isdigit():
                return True, num, rest
    # Multi-line: "1" or "2" alone, next line is title
    # Reject document/page numbers: "30", "3" alone (chapters rarely exceed 25)
    if stripped.isdigit() and len(stripped) <= 2 and next_line is not None:
        ch_num_int = int(stripped)
        if ch_num_int > 25:  # Likely doc number (e.g. "30" in "Instructions No. 30")
            return False, None, None
        next_stripped = next_line.strip()
        if (
            next_stripped
            and len(next_stripped) > 15
            and not next_stripped.isdigit()
            and not next_stripped.startswith("---")
            and not PAGE_NUMBER_LINE.match(next_stripped)  # skip "3" or "3 of 26"
        ):
            # Skip TOC: line after title is page number
            if line_after is not None:
                la = line_after.strip()
                if PAGE_NUMBER_LINE.match(la):
                    return False, None, None
            return True, stripped, next_stripped
    return False, None, None

# _is_article_line is used to detect the article line
def _is_article_line(line: str) -> tuple[bool, str | None, str | None]:
    """Detect Article (1), Article (2). Returns (is_article, num, title)."""
    match = ARTICLE_PATTERN.match(line.strip())
    if match:
        return True, match.group(1), match.group(2).strip() or ""
    return False, None, None


# _is_clause_line is used to detect the clause line
def _is_clause_line(line: str, next_line: str | None = None) -> tuple[bool, str | None, str | None, bool]:
    """
    Detect clause numbering: 1.1, 1.2, (a), (b), 1. Text, a. Text.
    Multi-line: "1.3" + "Grant of Commercial Licence" on next line.
    Returns (is_clause, clause_id, rest_of_line, consumed_next).
    """
    stripped = line.strip()
    if not stripped:
        return False, None, None, False

    # 1.1, 1.2, 2.3 Title (single-line or multi-line)
    m = CLAUSE_NUMERIC.match(stripped)
    if m:
        rest = m.group(3).strip()
        if rest:
            return True, f"{m.group(1)}.{m.group(2)}", rest, False
        next_stripped = (next_line or "").strip()
        if next_stripped and len(next_stripped) > 2 and not next_stripped.isdigit() and not PAGE_NUMBER_LINE.match(next_stripped):
            return True, f"{m.group(1)}.{m.group(2)}", next_stripped, True
        return False, None, None, False  # "1.1" alone in TOC

    # (a), (b)
    m = CLAUSE_LETTER.match(stripped)
    if m:
        return True, f"({m.group(1).lower()})", m.group(2).strip(), False

    # 1. Text or 2. Text (short lines like "1." alone are ambiguous)
    m = CLAUSE_DOT.match(stripped)
    if m and len(stripped) > 4:
        return True, f"{m.group(1)}.", m.group(2).strip(), False

    # a. Text
    m = CLAUSE_LETTER_DOT.match(stripped)
    if m and len(stripped) > 4:
        return True, f"{m.group(1).lower()}.", m.group(2).strip(), False

    return False, None, None, False


# _is_definition_line is used to detect the definition line
def _is_definition_line(line: str) -> tuple[bool, str | None]:
    """Detect definition: "term" means ..."""
    match = DEFINITION_PATTERN.match(line.strip())
    if match:
        term = match.group(1).strip().strip('"\'')
        if len(term) > 2:
            return True, term
    return False, None

def parse_txt(txt_path: str | Path) -> dict[str, Any]:
    """
    Parse TXT: QFC financial regulations by default; aviation if PARSER_MODE=aviation.
    """
    mode = os.environ.get("PARSER_MODE", "qfc").lower()
    if mode == "aviation":
        return _parse_txt_aviation(txt_path)
    from backend.ingestion.parser_qfc import parse_txt_qfc

    return parse_txt_qfc(txt_path)


def _parse_txt_aviation(txt_path: str | Path) -> dict[str, Any]:
    """
    Legacy QCAA parser: Regulation → Chapter → Article → Clause.
    """
    txt_path = Path(txt_path)
    if not txt_path.exists():
        raise FileNotFoundError(f"TXT not found: {txt_path}")

    lines = txt_path.read_text(encoding="utf-8", errors="replace").splitlines()
    regulation_id = txt_path.stem
    for line in lines[:30]:
        if REGULATION_TITLE.search(line):
            regulation_id = line.strip()[:80]
            break

    result: dict[str, Any] = {
        "regulation": regulation_id,
        "source_file": str(txt_path.name),
        "chapters": [],
        "definitions": [],
        "annexes": [],
        "appendices": [],
    }

    current_chapter: dict | None = None
    current_article: dict | None = None
    current_clause: dict | None = None
    clause_buffer: list[str] = []
    definition_buffer: list[str] = []
    current_definition_term: str = ""
    in_tabular_definitions_section: bool = False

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
        if term:
            current_definition_term = term

    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if PAGE_MARKER.match(line) or not stripped:
            if PAGE_MARKER.match(line):
                in_tabular_definitions_section = False
            i += 1
            continue

        # Chapter (single-line or multi-line: "1" + next line)
        next_line = lines[i + 1] if i + 1 < len(lines) else None
        line_after = lines[i + 2] if i + 2 < len(lines) else None
        is_ch, ch_num, ch_title = _is_chapter_line(line, next_line, line_after)
        if is_ch and ch_num and ch_title and len(ch_title) > 10:
            # Skip TOC: only accept chapters after we've seen Page 3 (body content), unless short doc / env
            if not _structure_gate_ok(lines, i):
                i += 1
                continue
            flush_clause()
            flush_definition()
            current_chapter = {
                "chapter_id": f"Ch{ch_num}",
                "chapter_number": ch_num,
                "title": ch_title,
                "articles": [],
            }
            result["chapters"].append(current_chapter)
            current_article = None
            current_clause = None
            logger.info("chapter_detected", chapter_id=current_chapter["chapter_id"])
            # Multi-line: "1" + next line; single-line: "1 Guidelines..."
            step = 2 if stripped.isdigit() and len(stripped) <= 2 and next_line else 1
            i += step
            continue

        # Article
        is_art, art_num, art_title = _is_article_line(line)
        if is_art and art_num:
            # Skip preamble: only process articles after "--- Page 3 ---" (main body), unless short doc / env
            if not _structure_gate_ok(lines, i):
                i += 1
                continue
            # Create implicit chapter if none (documents like 233 have no explicit "Chapter 1")
            if not current_chapter:
                flush_clause()
                flush_definition()
                current_chapter = {
                    "chapter_id": "Ch1",
                    "chapter_number": "1",
                    "title": "Main Provisions",
                    "articles": [],
                }
                result["chapters"].append(current_chapter)
                current_article = None
                current_clause = None
                logger.info("chapter_implicit", chapter_id=current_chapter["chapter_id"])
            if current_chapter:
                flush_clause()
                flush_definition()
                current_article = {
                    "article_id": f"Art{art_num}",
                    "article_number": art_num,
                    "title": art_title,
                    "clauses": [],
                }
                current_chapter["articles"].append(current_article)
                current_clause = None
                logger.info("article_detected", article_id=current_article["article_id"])
            i += 1
            continue

        # Annex (before Clause so "10.1 Annex 1: Title" is not misparsed as clause)
        annex_m = ANNEX_PATTERN.match(stripped)
        if annex_m:
            flush_clause()
            result.setdefault("annexes", []).append({
                "annex_id": f"Annex_{annex_m.group(1)}",
                "title": annex_m.group(2).strip(),
            })
            i += 1
            continue

        # Appendix (same reason: before Clause)
        app_m = APPENDIX_PATTERN.match(stripped)
        if app_m:
            flush_clause()
            result.setdefault("appendices", []).append({
                "appendix_id": f"Appendix_{app_m.group(1)}",
                "title": app_m.group(2).strip(),
            })
            i += 1
            continue

        # Clause (1.1, 1.2, (a), 1. Text)
        clause_next = lines[i + 1] if i + 1 < len(lines) else None
        is_cl, clause_id, rest, consumed_next = _is_clause_line(line, clause_next)
        if is_cl and clause_id:
            flush_clause()
            flush_definition()
            if current_article:
                # Use sequential index to avoid duplicate clause_ids (e.g. (a) under 1. and (a) under 2.)
                clause_index = len(current_article.get("clauses", [])) + 1
                unique_clause_id = f"{current_article['article_id']}_{clause_index}"
                current_clause = {
                    "clause_id": unique_clause_id,
                    "number": clause_id,
                    "title": rest or "",
                    "text": "",
                }
                current_article["clauses"].append(current_clause)
                clause_buffer.clear()
                if rest:
                    clause_buffer.append(rest)
                logger.info("clause_detected", clause_id=current_clause["clause_id"])
            elif current_chapter and not current_chapter["articles"]:
                current_article = {
                    "article_id": f"Art0",
                    "article_number": "0",
                    "title": "",
                    "clauses": [],
                }
                current_chapter["articles"].append(current_article)
                clause_index = len(current_article.get("clauses", [])) + 1
                unique_clause_id = f"Ch{current_chapter['chapter_number']}_{clause_index}"
                current_clause = {
                    "clause_id": unique_clause_id,
                    "number": clause_id,
                    "title": rest or "",
                    "text": "",
                }
                current_article["clauses"].append(current_clause)
                clause_buffer.clear()
                if rest:
                    clause_buffer.append(rest)
            i += 2 if consumed_next else 1
            continue

        # Track tabular definitions section (236.txt: "2 Definitions" then term/definition pairs)
        if stripped == "Definitions" and _definitions_section_gate_ok(lines, i):
            in_tabular_definitions_section = True

        # Definition ("term" means ...)
        is_def, term = _is_definition_line(line)
        if is_def and term:
            flush_clause()
            flush_definition(term)
            definition_buffer = [line.strip()]
            i += 1
            continue

        # Definition tabular format (236.txt: term on line N, definition on N+1)
        if in_tabular_definitions_section:
            term_m = TABULAR_TERM_PATTERN.match(stripped)
            if term_m:
                term = term_m.group(1).strip()
                if term not in TABULAR_DEFINITION_SKIP:
                    next_ln = lines[i + 1].strip() if i + 1 < len(lines) else ""
                    if len(next_ln) > 15 and not TABULAR_TERM_PATTERN.match(next_ln):
                        flush_clause()
                        flush_definition(term)
                        definition_buffer = [next_ln]
                        i += 2
                        continue

        # Accumulate content
        if definition_buffer:
            definition_buffer.append(stripped)
        elif current_clause:
            clause_buffer.append(line)
        i += 1

    flush_clause()
    flush_definition()

    # Summary (before optional fallback)
    chapters = result.get("chapters", [])
    articles = sum(len(ch.get("articles", [])) for ch in chapters)
    clauses = sum(
        len(art.get("clauses", []))
        for ch in chapters
        for art in ch.get("articles", [])
    )
    defs = len(result.get("definitions", []))

    if clauses == 0 and os.environ.get("PARSER_NO_FALLBACK", "").lower() not in ("1", "true", "yes"):
        result = _fallback_flat_parse(lines, regulation_id, txt_path.name)
        chapters = result.get("chapters", [])
        articles = sum(len(ch.get("articles", [])) for ch in chapters)
        clauses = sum(
            len(art.get("clauses", []))
            for ch in chapters
            for art in ch.get("articles", [])
        )
        defs = len(result.get("definitions", []))
        print("\n--- Parser: used paragraph fallback (no Chapter/Article/Clause pattern matched) ---\n")

    print("\n--- Parsing Summary ---")
    print(f"Chapters created:   {len(chapters)}")
    print(f"Articles created:  {articles}")
    print(f"Clauses created:   {clauses}")
    print(f"Definitions:       {defs}")
    print("------------------------\n")

    return result

def parse_txt_directory(data_dir: Path) -> dict[str, Any]:
    """Parse all TXT files in directory and merge into single regulation structure."""
    txt_files = sorted(data_dir.glob("*.txt"))
    if not txt_files:
        raise FileNotFoundError(f"No TXT files in {data_dir}")

    mode = os.environ.get("PARSER_MODE", "qfc").lower()
    if mode == "aviation":
        merged: dict[str, Any] = {
            "regulation": "QCAR Air Transport",
            "source_files": [],
            "chapters": [],
            "definitions": [],
            "annexes": [],
            "appendices": [],
        }
        for txt_path in txt_files:
            parsed = _parse_txt_aviation(txt_path)
            merged["source_files"].append(parsed["source_file"])
            prefix = txt_path.stem + "_"
            for ch in parsed.get("chapters", []):
                ch_copy = dict(ch)
                ch_copy["chapter_id"] = prefix + ch_copy.get("chapter_id", "")
                ch_copy["articles"] = []
                for art in ch.get("articles", []):
                    art_copy = dict(art)
                    art_copy["article_id"] = prefix + art_copy.get("article_id", "")
                    art_copy["clauses"] = [
                        {**c, "clause_id": prefix + c.get("clause_id", "")}
                        for c in art.get("clauses", [])
                    ]
                    ch_copy["articles"].append(art_copy)
                merged["chapters"].append(ch_copy)
            merged["definitions"].extend(parsed.get("definitions", []))
            merged["annexes"].extend(parsed.get("annexes", []))
            merged["appendices"].extend(parsed.get("appendices", []))
        return merged

    merged_q: dict[str, Any] = {
        "regulation": "QFCRA Regulations",
        "source_files": [],
        "parts": [],
        "definitions": [],
        "annexes": [],
        "appendices": [],
    }
    from backend.ingestion.parser_qfc import parse_txt_qfc

    for txt_path in txt_files:
        parsed = parse_txt_qfc(txt_path)
        merged_q["source_files"].append(parsed["source_file"])
        prefix = txt_path.stem + "_"
        for part in parsed.get("parts", []):
            p_copy = dict(part)
            p_copy["part_id"] = prefix + p_copy.get("part_id", "")
            p_copy["sections"] = []
            for sec in part.get("sections", []):
                s_copy = dict(sec)
                s_copy["section_id"] = prefix + s_copy.get("section_id", "")
                s_copy["articles"] = []
                for art in sec.get("articles", []):
                    a_copy = dict(art)
                    a_copy["article_id"] = prefix + a_copy.get("article_id", "")
                    a_copy["clauses"] = [
                        {**c, "clause_id": prefix + c.get("clause_id", "")}
                        for c in art.get("clauses", [])
                    ]
                    s_copy["articles"].append(a_copy)
                p_copy["sections"].append(s_copy)
            merged_q["parts"].append(p_copy)
        merged_q["definitions"].extend(parsed.get("definitions", []))
        merged_q["annexes"].extend(parsed.get("annexes", []))
        merged_q["appendices"].extend(parsed.get("appendices", []))

    return merged_q
