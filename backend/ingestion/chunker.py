"""
Chunking for Qatar Financial Center (QFCRA)

QFCRA (default): Part → Section → Article → Clause — one embedding chunk per sub-clause
((1), (2), (A), …). Oversized clauses split by paragraph (~500 tokens).

Legacy aviation: Chapter → Article → Clause (same clause-level chunking).
"""
#Import necessary libraries
from typing import Any
import structlog

#logger is used to log the messages
logger = structlog.get_logger()

CHARS_PER_TOKEN = 4   number of characters per token
MAX_TOKENS_PER_CHUNK = 500   maximum number of tokens per chunk

#_token_count: function to count the number of tokens in a text
def _token_count(text: str) -> int:
    return max(1, len(text) // CHARS_PER_TOKEN)

#_split_by_paragraph: function to split the text by paragraphs
def _split_by_paragraph(text: str, max_tokens: int = MAX_TOKENS_PER_CHUNK) -> list[str]:
    if _token_count(text) <= max_tokens:
        return [text] if text.strip() else []
    parts = []
    current = []
    current_tokens = 0
    for para in text.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        t = _token_count(para)
        if current_tokens + t > max_tokens and current:
            parts.append("\n\n".join(current))
            current = [para]
            current_tokens = t
        else:
            current.append(para)
            current_tokens += t
    if current:
        parts.append("\n\n".join(current))
    return parts

#build_hierarchy_path: function to build the hierarchy path
def build_hierarchy_path( regulation: str, part: str, section: str, article: str, clause: str, ) -> str:
    parts = [p for p in (regulation, part, section, article, clause) if p]
    return " > ".join(parts) if parts else ""

#_chunks_from_qfc: function to chunk the text from the QFCRA
def _chunks_from_qfc(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    regulation = parsed.get("regulation", "QFCRA")

    for part in parsed.get("parts", []):
        pid = part.get("part_id", "")
        p_label = f"Part {part.get('part_number', '')}".strip()

        for sec in part.get("sections", []):
            sid = sec.get("section_id", "")
            s_label = f"Section {sec.get('section_number', '')}".strip()

            for art in sec.get("articles", []):
                aid = art.get("article_id", "")
                art_title = art.get("title", "")
                art_num = art.get("article_number", "")
                suff = art.get("article_suffix", "") or ""
                art_display = f"Article {art_num}{suff}"
                if art_title:
                    art_display = f"{art_display} - {art_title}"

                for cl in art.get("clauses", []):
                    cl_id = cl.get("clause_id", "")
                    cl_num = cl.get("number", "")
                    cl_title = cl.get("title", "")
                    cl_text = cl.get("text", "")

                    if not cl_id:
                        continue

                    full_text = f"{cl_num} {cl_title}\n{cl_text}".strip() if cl_title else cl_text
                    if not full_text.strip():
                        full_text = cl_title or cl_num or cl_id

                    hierarchy_path = build_hierarchy_path(
                        regulation, p_label, s_label, art_display, cl_num
                    )

                    sub_chunks = _split_by_paragraph(full_text)
                    for idx, sub_text in enumerate(sub_chunks):
                        chunk_id = f"{cl_id}_{idx}" if len(sub_chunks) > 1 else cl_id
                        chunks.append({
                            "id": chunk_id,
                            "node_id": cl_id,
                            "type": "Clause",
                            "regulation": regulation,
                            "part": pid,
                            "section": sid,
                            "chapter": pid,
                            "article": aid,
                            "clause": cl_num,
                            "hierarchy_path": hierarchy_path,
                            "text": sub_text,
                            "title": cl_title,
                            "embedding": [],
                        })

    return chunks

#_chunks_from_aviation_chapters: function to chunk the text from the aviation chapters
def _chunks_from_aviation_chapters(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    regulation = parsed.get("regulation", "QCAR")

    for ch in parsed.get("chapters", []):
        ch_id = ch.get("chapter_id", "")
        ch_title = ch.get("title", "")
        ch_label = ch_title or ch_id

        for art in ch.get("articles", []):
            art_id = art.get("article_id", "")
            art_title = art.get("title", "")
            anum = art.get("article_number", "")
            suff = art.get("article_suffix", "") or ""
            art_display = f"Article {anum}{suff}"
            if art_title:
                art_display = f"{art_display} - {art_title}"

            for cl in art.get("clauses", []):
                cl_id = cl.get("clause_id", "")
                cl_num = cl.get("number", "")
                cl_title = cl.get("title", "")
                cl_text = cl.get("text", "")

                if not cl_id:
                    continue

                full_text = f"{cl_num} {cl_title}\n{cl_text}".strip() if cl_title else cl_text
                if not full_text.strip():
                    full_text = cl_title or cl_num or cl_id

                hierarchy_path = build_hierarchy_path(
                    regulation, ch_label, "", art_display, cl_num
                )

                sub_chunks = _split_by_paragraph(full_text)
                for idx, sub_text in enumerate(sub_chunks):
                    chunk_id = f"{cl_id}_{idx}" if len(sub_chunks) > 1 else cl_id
                    chunks.append({
                        "id": chunk_id,
                        "node_id": cl_id,
                        "type": "Clause",
                        "regulation": regulation,
                        "part": "",
                        "section": "",
                        "chapter": ch_id,
                        "article": art_id,
                        "clause": cl_num,
                        "hierarchy_path": hierarchy_path,
                        "text": sub_text,
                        "title": cl_title,
                        "embedding": [],
                    })

    return chunks

#chunk_parsed_regulation: function to chunk the parsed regulation
def chunk_parsed_regulation(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """
    One chunk per sub-clause ((1), (2), (A), …) with metadata for vector + graph.
    """
    if parsed.get("parts"):
        chunks = _chunks_from_qfc(parsed)
    else:
        chunks = _chunks_from_aviation_chapters(parsed)

    logger.info("chunked_regulation", total_chunks=len(chunks), regulation=parsed.get("regulation", ""))
    return chunks
