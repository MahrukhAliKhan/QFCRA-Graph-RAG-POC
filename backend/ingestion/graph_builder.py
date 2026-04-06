"""
Neo4j Graph Builder for Qatar Financial Centre (QFCRA).

QFCRA (default): Regulation → Part → Section → Article → Clause
Legacy aviation: Regulation → Chapter → Article → Clause

Also: Definition, Annex, Appendix.
"""
#Import necessary libraries
from typing import Any
import structlog
from backend.config import get_settings
from backend.services.neo4j_service import get_neo4j_driver

#logger is used to log the messages
logger = structlog.get_logger()

#Function to get the driver
def get_driver():
    return get_neo4j_driver()

#Function to merge the node
def _merge_node(tx, label: str, id_field: str, id_value: str, props: dict[str, Any]) -> None:
    set_props = {k: v for k, v in props.items() if k != id_field}
    params = {id_field: id_value, **set_props}
    param_ref = f"${id_field}"
    if set_props:
        set_clause = ", ".join(f"n.{k} = ${k}" for k in set_props)
        query = f"""
        MERGE (n:{label} {{{id_field}: {param_ref}}})
        SET {set_clause}
        """
    else:
        query = f"MERGE (n:{label} {{{id_field}: {param_ref}}})"
    tx.run(query, params)

#Function to merge the relationship
def _merge_rel(tx, from_label: str, from_id_field: str, from_id: str, to_label: str, to_id_field: str, to_id: str, rel_type: str) -> None:
    query = f"""
    MATCH (a:{from_label} {{{from_id_field}: $from_id}})
    MATCH (b:{to_label} {{{to_id_field}: $to_id}})
    MERGE (a)-[r:{rel_type}]->(b)
    """
    tx.run(query, {"from_id": from_id, "to_id": to_id})

#Function to build the QFCRA graph
def _build_qfc_graph(session, parsed: dict[str, Any], reg_id: str, stats: dict[str, int]) -> None:
    for part in parsed.get("parts", []):
        pid = part.get("part_id", "")
        if not pid:
            continue
        session.execute_write(
            lambda tx, i=pid, n=part.get("part_number", ""), t=part.get("title", ""): _merge_node(
                tx, "Part", "part_id", i, {"part_number": str(n)[:50], "title": t[:500]}
            )
        )
        session.execute_write(
            lambda tx, i=pid: _merge_rel(
                tx, "Regulation", "regulation_id", reg_id,
                "Part", "part_id", i, "HAS_PART"
            )
        )
        stats["parts"] += 1

        for sec in part.get("sections", []):
            sid = sec.get("section_id", "")
            if not sid:
                continue
            session.execute_write(
                lambda tx, i=sid, n=sec.get("section_number", ""), t=sec.get("title", ""): _merge_node(
                    tx, "Section", "section_id", i, {"section_number": str(n)[:50], "title": t[:500]}
                )
            )
            session.execute_write(
                lambda tx, s=sid, p=pid: _merge_rel(
                    tx, "Part", "part_id", p,
                    "Section", "section_id", s, "HAS_SECTION"
                )
            )
            stats["sections"] += 1

            for art in sec.get("articles", []):
                aid = art.get("article_id", "")
                if not aid:
                    continue
                session.execute_write(
                    lambda tx, i=aid, n=art.get("article_number", ""), t=art.get("title", ""): _merge_node(
                        tx, "Article", "article_id", i,
                        {"article_number": str(n)[:50], "title": t[:500]}
                    )
                )
                session.execute_write(
                    lambda tx, a=aid, s=sid: _merge_rel(
                        tx, "Section", "section_id", s,
                        "Article", "article_id", a, "HAS_ARTICLE"
                    )
                )
                stats["articles"] += 1

                for cl in art.get("clauses", []):
                    cid = cl.get("clause_id", "")
                    if not cid:
                        continue
                    session.execute_write(
                        lambda tx, i=cid, num=cl.get("number", ""), tit=cl.get("title", ""), txt=cl.get("text", ""): _merge_node(
                            tx, "Clause", "clause_id", i,
                            {"number": str(num)[:80], "title": tit[:300], "text": txt[:4000]}
                        )
                    )
                    session.execute_write(
                        lambda tx, c=cid, a=aid: _merge_rel(
                            tx, "Article", "article_id", a,
                            "Clause", "clause_id", c, "HAS_CLAUSE"
                        )
                    )
                    stats["clauses"] += 1

#Function to build the aviation graph
def _build_aviation_graph(session, parsed: dict[str, Any], reg_id: str, stats: dict[str, int]) -> None:
    for ch in parsed.get("chapters", []):
        ch_id = ch.get("chapter_id", "")
        if not ch_id:
            continue
        session.execute_write(
            lambda tx, cid=ch_id, num=ch.get("chapter_number", ""), tit=ch.get("title", ""): _merge_node(
                tx, "Chapter", "chapter_id", cid,
                {"chapter_number": num, "title": tit[:500]}
            )
        )
        session.execute_write(
            lambda tx, cid=ch_id: _merge_rel(
                tx, "Regulation", "regulation_id", reg_id,
                "Chapter", "chapter_id", cid, "HAS_CHAPTER"
            )
        )
        stats["chapters"] += 1

        for art in ch.get("articles", []):
            art_id = art.get("article_id", "")
            if not art_id:
                continue
            session.execute_write(
                lambda tx, aid=art_id, num=art.get("article_number", ""), tit=art.get("title", ""): _merge_node(
                    tx, "Article", "article_id", aid,
                    {"article_number": num, "title": tit[:500]}
                )
            )
            session.execute_write(
                lambda tx, aid=art_id, cid=ch_id: _merge_rel(
                    tx, "Chapter", "chapter_id", cid,
                    "Article", "article_id", aid, "HAS_ARTICLE"
                )
            )
            stats["articles"] += 1

            for cl in art.get("clauses", []):
                cl_id = cl.get("clause_id", "")
                if not cl_id:
                    continue
                session.execute_write(
                    lambda tx, cid=cl_id, num=cl.get("number", ""), tit=cl.get("title", ""), txt=cl.get("text", ""): _merge_node(
                        tx, "Clause", "clause_id", cid,
                        {"number": num, "title": tit[:300], "text": txt[:4000]}
                    )
                )
                session.execute_write(
                    lambda tx, cid=cl_id, aid=art_id: _merge_rel(
                        tx, "Article", "article_id", aid,
                        "Clause", "clause_id", cid, "HAS_CLAUSE"
                    )
                )
                stats["clauses"] += 1

#Function to get the definition node id
def _definition_node_id(reg_id: str, index: int) -> str:
    """Stable unique id per parsed definition row (same term may appear more than once)."""
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in reg_id)[:80]
    return f"{safe}_def_{index}"

#Function to build the definitions and annexes graph
def _definitions_annexes(session, parsed: dict[str, Any], reg_id: str, stats: dict[str, int]) -> None:
    for idx, defn in enumerate(parsed.get("definitions", [])):
        term = defn.get("term", "")
        text = defn.get("text", "")
        if not term:
            continue
        def_id = _definition_node_id(reg_id, idx)
        session.execute_write(
            lambda tx, did=def_id, t=term, txt=text, i=idx, rid=reg_id: _merge_node(
                tx, "Definition", "definition_id", did,
                {"term": t, "text": txt[:2000], "definition_index": i, "regulation_id": rid},
            )
        )
        session.execute_write(
            lambda tx, did=def_id: _merge_rel(
                tx, "Regulation", "regulation_id", reg_id,
                "Definition", "definition_id", did, "DEFINES"
            )
        )
        stats["definitions"] += 1

    for ann in parsed.get("annexes", []):
        ann_id = ann.get("annex_id", "")
        if not ann_id:
            continue
        session.execute_write(
            lambda tx, aid=ann_id, tit=ann.get("title", ""): _merge_node(
                tx, "Annex", "annex_id", aid, {"title": tit[:500]}
            )
        )
        session.execute_write(
            lambda tx, aid=ann_id: _merge_rel(
                tx, "Regulation", "regulation_id", reg_id,
                "Annex", "annex_id", aid, "HAS_ANNEX"
            )
        )
        stats["annexes"] += 1

    for app in parsed.get("appendices", []):
        app_id = app.get("appendix_id", "")
        if not app_id:
            continue
        session.execute_write(
            lambda tx, aid=app_id, tit=app.get("title", ""): _merge_node(
                tx, "Appendix", "appendix_id", aid, {"title": tit[:500]}
            )
        )
        session.execute_write(
            lambda tx, aid=app_id: _merge_rel(
                tx, "Regulation", "regulation_id", reg_id,
                "Appendix", "appendix_id", aid, "HAS_APPENDIX"
            )
        )
        stats["appendices"] += 1

#Function to build the graph from the parsed data
def build_graph_from_parsed(parsed: dict[str, Any], regulation_id: str | None = None) -> None:
    reg_id = regulation_id or parsed.get("regulation", "QFCRA")
    driver = get_driver()

    stats: dict[str, int] = {
        "clauses": 0, "articles": 0, "chapters": 0, "parts": 0, "sections": 0,
        "definitions": 0, "annexes": 0, "appendices": 0,
    }

    with driver.session() as session:
        session.execute_write(
            lambda tx: _merge_node(tx, "Regulation", "regulation_id", reg_id, {"name": reg_id})
        )

        if parsed.get("parts"):
            _build_qfc_graph(session, parsed, reg_id, stats)
        else:
            _build_aviation_graph(session, parsed, reg_id, stats)

        _definitions_annexes(session, parsed, reg_id, stats)

    driver.close()
    logger.info("graph_built", **stats)
    print("\n--- Graph Build Completed ---")
    if stats.get("parts", 0) or stats.get("sections", 0):
        print(f"Parts:      {stats['parts']}")
        print(f"Sections:   {stats['sections']}")
    if stats.get("chapters", 0):
        print(f"Chapters:   {stats['chapters']}")
    print(f"Articles:   {stats['articles']}")
    print(f"Clauses:    {stats['clauses']}")
    print(f"Definitions: {stats['definitions']}")
    print(f"Annexes:    {stats['annexes']}")
    print(f"Appendices:  {stats['appendices']}")
    print("------------------------\n")

#Function to build the graph from the chunks
def build_graph_from_chunks(chunks: list[dict[str, Any]], regulation_id: str = "QFCRA") -> None:
    raise NotImplementedError("Use build_graph_from_parsed(parse_txt(...)) for TXT pipeline")
