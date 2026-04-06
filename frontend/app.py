"""
Streamlit Frontend - Qatar Financial Centre (QFC) Graph-RAG assistant.

Professional legal assistant UI with:
- Sea-blue (teal) + burgundy institutional palette; modern spacing, cards, and typography
- Sidebar: Upload PDF, Graph Stats, Node Counts
- Chat interface with expandable Sources
- Graph visualization (Pyvis) over Neo4j rule relationships
"""
#Import necessary libraries
import streamlit as st
import httpx
import time
from pyvis.network import Network
import networkx as nx

# Page config
st.set_page_config(
    page_title="QFC Graph-RAG Assistant",
    page_icon="⚖️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Custom CSS — sea-blue + burgundy (institutional), modern layout & depth
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Libre+Baskerville:ital,wght@0,400;0,600;0,700;1,400&family=Source+Sans+3:ital,wght@0,400;0,500;0,600;0,700;1,400&display=swap');

    :root {
        --bg: #ffffff;
        --bg-mid: #f8fafc;
        --bg-soft: #f1f5f9;
        --text: #1e293b;
        --text-muted: #64748b;
        --text-strong: #0f172a;
        --sea: #0d9488;
        --sea-dark: #0f766e;
        --sea-deep: #115e59;
        --burgundy: #861f41;
        --burgundy-dim: #6b1a34;
        --burgundy-soft: rgba(134, 31, 65, 0.09);
        --border: #e2e8f0;
        --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
        --shadow-md: 0 4px 14px rgba(15, 23, 42, 0.08);
        --radius: 12px;
        --radius-lg: 16px;
    }

    .stApp {
        font-family: 'Source Sans 3', system-ui, sans-serif !important;
        background: linear-gradient(165deg, #ffffff 0%, #f8fafc 42%, #f1f5f9 100%) !important;
    }

    [data-testid="stHeader"] {
        background: rgba(255, 255, 255, 0.92) !important;
        backdrop-filter: blur(8px);
        border-bottom: 1px solid var(--border) !important;
    }

    .main .block-container {
        padding-top: 1.75rem !important;
        padding-bottom: 3rem !important;
        padding-left: clamp(1.25rem, 4vw, 3rem) !important;
        padding-right: clamp(1.25rem, 4vw, 3rem) !important;
        max-width: 920px !important;
    }

    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #ffffff 0%, #f8fafc 55%, #f1f5f9 100%) !important;
        border-right: 1px solid var(--border) !important;
        box-shadow: 4px 0 24px rgba(17, 94, 89, 0.06);
    }

    [data-testid="stSidebar"] .block-container {
        padding-top: 1.5rem !important;
    }

    [data-testid="stSidebar"] .stMarkdown,
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {
        color: var(--text) !important;
    }

    [data-testid="stSidebar"] h2 {
        font-family: 'Libre Baskerville', Georgia, serif !important;
        font-size: 1.2rem !important;
        font-weight: 700 !important;
        color: var(--sea-deep) !important;
        letter-spacing: -0.02em !important;
        margin-bottom: 0.35rem !important;
        padding: 0 0 0.65rem 0.6rem !important;
        border-left: 3px solid var(--burgundy) !important;
        border-bottom: 2px solid rgba(13, 148, 136, 0.35) !important;
    }

    [data-testid="stSidebar"] h3 {
        font-family: 'Source Sans 3', sans-serif !important;
        font-size: 0.8rem !important;
        font-weight: 700 !important;
        text-transform: uppercase !important;
        letter-spacing: 0.06em !important;
        color: var(--text-muted) !important;
        margin-top: 1.25rem !important;
        margin-bottom: 0.5rem !important;
    }

    [data-testid="stSidebar"] hr {
        margin: 1.25rem 0 !important;
        border: none !important;
        height: 1px !important;
        background: linear-gradient(90deg, transparent, var(--border), transparent) !important;
    }

    .main [data-testid="stMarkdownContainer"] p,
    .main [data-testid="stMarkdownContainer"] li {
        color: var(--text) !important;
        line-height: 1.65 !important;
        font-size: 1.02rem !important;
    }

    .main h1 {
        font-family: 'Libre Baskerville', Georgia, serif !important;
        font-size: clamp(1.65rem, 3.5vw, 2.15rem) !important;
        font-weight: 700 !important;
        color: var(--sea-deep) !important;
        letter-spacing: -0.03em !important;
        line-height: 1.2 !important;
        margin-bottom: 0.85rem !important;
    }

    .main h2, .main h3 {
        font-family: 'Source Sans 3', sans-serif !important;
        font-weight: 700 !important;
        color: var(--sea-deep) !important;
        letter-spacing: -0.02em !important;
    }

    .main h3 {
        font-size: 1.05rem !important;
        margin-top: 2rem !important;
        margin-bottom: 0.65rem !important;
        padding-bottom: 0.35rem !important;
        border-bottom: 1px solid var(--border) !important;
    }

    /* Hero + intro (HTML blocks in app) */
    .qfc-hero-strip {
        height: 5px;
        border-radius: 999px;
        background: linear-gradient(90deg, var(--burgundy) 0%, var(--sea-deep) 45%, var(--sea) 100%);
        margin: 0 0 1.25rem 0;
        box-shadow: 0 2px 8px rgba(17, 94, 89, 0.2);
    }
    .qfc-eyebrow {
        font-family: 'Source Sans 3', sans-serif;
        font-size: 0.72rem;
        font-weight: 700;
        letter-spacing: 0.14em;
        text-transform: uppercase;
        color: var(--burgundy);
        margin: 0 0 0.35rem 0;
    }
    .qfc-intro-card {
        background: linear-gradient(135deg, #ffffff 0%, var(--bg-mid) 100%);
        border: 1px solid var(--border);
        border-radius: var(--radius-lg);
        padding: 1.15rem 1.35rem;
        margin: 0 0 1.75rem 0;
        box-shadow: var(--shadow-sm);
        border-left: 4px solid var(--sea);
    }
    .qfc-intro-card p {
        margin: 0 !important;
        font-size: 1.02rem;
        line-height: 1.65;
        color: var(--text);
    }
    .qfc-section-spacer {
        height: 2rem;
    }

    /* Bordered layout container (st.container(border=True)) */
    [data-testid="stVerticalBlockBorderWrapper"] {
        background: #ffffff !important;
        border: 1px solid var(--border) !important;
        border-radius: var(--radius-lg) !important;
        padding: 1.1rem 1.25rem 1.35rem !important;
        box-shadow: var(--shadow-md) !important;
        border-top: 3px solid var(--sea-deep) !important;
    }
    [data-testid="stVerticalBlockBorderWrapper"] h3 {
        margin-top: 0 !important;
        border-bottom: none !important;
        padding-bottom: 0 !important;
    }
    [data-testid="stVerticalBlockBorderWrapper"] [data-testid="stCaption"] {
        margin-top: -0.25rem !important;
        margin-bottom: 0.85rem !important;
        color: var(--text-muted) !important;
    }

    .stMarkdown code,
    [data-testid="stMarkdownContainer"] code {
        background: linear-gradient(180deg, rgba(13, 148, 136, 0.12), var(--burgundy-soft)) !important;
        color: var(--burgundy-dim) !important;
        border: 1px solid rgba(13, 148, 136, 0.28) !important;
        border-radius: 6px !important;
        padding: 0.15em 0.45em !important;
        font-weight: 600 !important;
        font-size: 0.92em !important;
    }

    [data-testid="stChatMessage"] {
        background: #ffffff !important;
        border-radius: var(--radius-lg) !important;
        border: 1px solid var(--border) !important;
        border-left: 4px solid var(--sea) !important;
        box-shadow: var(--shadow-md) !important;
        padding: 1.1rem 1.25rem !important;
        margin: 0.65rem 0 !important;
        color: var(--text) !important;
    }

    [data-testid="stChatMessage"] p,
    [data-testid="stChatMessage"] div,
    [data-testid="stChatMessage"] span,
    [data-testid="stChatMessage"] .stMarkdown {
        color: var(--text-strong) !important;
        font-weight: 600 !important;
        line-height: 1.55 !important;
    }

    .stButton > button {
        background: #ffffff !important;
        color: var(--sea-deep) !important;
        border: 2px solid var(--sea) !important;
        border-radius: 10px !important;
        font-weight: 700 !important;
        font-size: 0.95rem !important;
        padding: 0.45rem 1.1rem !important;
        transition: box-shadow 0.15s ease, transform 0.12s ease !important;
        box-shadow: var(--shadow-sm) !important;
    }

    .stButton > button:hover {
        background: linear-gradient(135deg, var(--sea) 0%, var(--sea-dark) 55%, var(--burgundy-dim) 100%) !important;
        color: #ffffff !important;
        border-color: var(--sea-deep) !important;
        box-shadow: 0 6px 20px rgba(13, 148, 136, 0.28) !important;
        transform: translateY(-1px);
    }

    [data-testid="stTextInput"] label p,
    [data-testid="stTextInput"] [data-testid="stWidgetLabel"] p {
        font-weight: 600 !important;
        color: var(--text-strong) !important;
        font-size: 0.9rem !important;
    }

    [data-testid="stTextInput"] input {
        background: #ffffff !important;
        border: 1.5px solid var(--border) !important;
        border-radius: 10px !important;
        color: var(--text-strong) !important;
        font-weight: 600 !important;
        font-size: 1rem !important;
        padding: 0.65rem 0.85rem !important;
        box-shadow: var(--shadow-sm) !important;
    }
    [data-testid="stTextInput"] input:focus {
        border-color: var(--sea) !important;
        outline: none !important;
        box-shadow: 0 0 0 3px rgba(13, 148, 136, 0.2) !important;
    }

    [data-testid="stBottom"],
    [data-testid="stBottomBlockContainer"] {
        background: linear-gradient(180deg, rgba(255,255,255,0.97) 0%, #ffffff 100%) !important;
        border-top: 1px solid var(--border) !important;
        box-shadow: 0 -8px 30px rgba(15, 23, 42, 0.06) !important;
        padding-top: 0.5rem !important;
    }
    [data-testid="stChatInput"] {
        border-radius: 12px !important;
    }
    [data-testid="stChatInput"] > div {
        background: var(--bg-soft) !important;
        border: 2px solid var(--border) !important;
        border-radius: 12px !important;
        box-shadow: inset 0 1px 2px rgba(255,255,255,0.8) !important;
    }
    [data-testid="stChatInput"] > div:focus-within {
        border-color: var(--sea) !important;
        box-shadow: 0 0 0 3px rgba(13, 148, 136, 0.22), inset 0 1px 2px rgba(255,255,255,0.9) !important;
    }
    [data-testid="stChatInput"] textarea {
        color: var(--text-strong) !important;
        -webkit-text-fill-color: var(--text-strong) !important;
        font-weight: 600 !important;
        font-size: 1.05rem !important;
        line-height: 1.5 !important;
        caret-color: var(--burgundy) !important;
        opacity: 1 !important;
    }
    [data-testid="stChatInput"] textarea::placeholder {
        color: #475569 !important;
        -webkit-text-fill-color: #475569 !important;
        opacity: 1 !important;
        font-weight: 600 !important;
    }

    [data-testid="stFileUploader"] section {
        border: 2px dashed rgba(13, 148, 136, 0.45) !important;
        border-radius: var(--radius) !important;
        background: linear-gradient(180deg, #ffffff, rgba(134, 31, 65, 0.04)) !important;
        padding: 0.5rem !important;
        transition: border-color 0.15s ease, box-shadow 0.15s ease !important;
    }
    [data-testid="stFileUploader"] section:hover {
        border-color: var(--burgundy) !important;
        box-shadow: var(--shadow-sm) !important;
    }
    [data-testid="stFileUploader"] label,
    [data-testid="stFileUploader"] section,
    [data-testid="stFileUploader"] small {
        color: var(--text) !important;
        font-weight: 500 !important;
    }

    [data-testid="stSidebar"] [data-testid="stMetricValue"] {
        color: var(--sea-deep) !important;
        font-weight: 700 !important;
    }
    [data-testid="stSidebar"] [data-testid="stMetricLabel"] {
        font-size: 0.8rem !important;
        color: var(--text-muted) !important;
    }

    div[data-testid="stAlert"] {
        border-radius: var(--radius) !important;
        border: 1px solid var(--border) !important;
    }

    .streamlit-expanderHeader {
        background: linear-gradient(90deg, var(--bg-soft), #ffffff) !important;
        border-radius: 10px !important;
        border: 1px solid var(--border) !important;
        color: var(--text-strong) !important;
        font-weight: 600 !important;
        box-shadow: var(--shadow-sm) !important;
    }
    [data-testid="stExpander"] details {
        border: none !important;
    }
    [data-testid="stExpander"] .stMarkdown,
    [data-testid="stExpander"] p,
    [data-testid="stExpander"] .stCaption {
        color: var(--text) !important;
    }

    .stSpinner > div {
        border-color: var(--sea) !important;
        border-top-color: var(--burgundy) !important;
    }

    hr {
        border: none !important;
        height: 1px !important;
        background: linear-gradient(90deg, transparent, var(--border), transparent) !important;
        margin: 2rem 0 !important;
    }
</style>
""", unsafe_allow_html=True)

# API base URL (set via .streamlit/secrets.toml or env)
import os
API_BASE = os.environ.get("API_BASE", "http://localhost:8000")
try:
    if hasattr(st, "secrets") and st.secrets.get("API_BASE"):
        API_BASE = st.secrets["API_BASE"]
except Exception:
    pass

# Session state
if "messages" not in st.session_state:
    st.session_state.messages = []
if "graph_stats" not in st.session_state:
    st.session_state.graph_stats = {}
if "selected_rule" not in st.session_state:
    st.session_state.selected_rule = None
if "auto_show_graph" not in st.session_state:
    st.session_state.auto_show_graph = False


def fetch_graph_stats():
    """Fetch graph node counts from API."""
    try:
        r = httpx.get(f"{API_BASE}/graph/stats", timeout=5)
        if r.status_code == 200:
            return r.json().get("node_counts", {})
    except Exception:
        pass
    return {}


def fetch_graph_neighborhood(rule_id: str):
    """Fetch graph neighborhood for a rule."""
    try:
        r = httpx.get(f"{API_BASE}/graph/{rule_id}", timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def build_pyvis_network(neighborhood: dict) -> str:
    """Build Pyvis network HTML from neighborhood data."""
    net = Network(
        height="400px",
        width="100%",
        bgcolor="#f1f5f9",
        font_color="#0f172a",
        directed=True,
    )
    net.barnes_hut(
        gravity=-8000,
        central_gravity=0.3,
        spring_length=200,
        spring_strength=0.001,
    )

    nodes_added = set()

    def add_node(nid: str, label: str, title: str, color: str = "#64748b"):
        if nid and nid not in nodes_added:
            nodes_added.add(nid)
            net.add_node(nid, label=label[:30], title=title[:200], color=color)

    rule = neighborhood.get("rule")
    chapter = neighborhood.get("chapter")
    article = neighborhood.get("article")
    siblings = neighborhood.get("siblings", [])
    refs = neighborhood.get("references", [])
    defs = neighborhood.get("definitions", [])

    if rule:
        rid = rule.get("rule_id", "rule")
        add_node(rid, rid, rule.get("text", "")[:300], "#861f41")
        # Clause schema: Part -> Section -> Article -> Clause (QFC); legacy: Chapter -> Article -> Clause
        if article:
            aid = article.get("article_id", "article")
            add_node(aid, str(aid)[:20], article.get("title", ""), "#0d9488")
            net.add_edge(aid, rid, title="HAS_CLAUSE")
            if chapter:
                cid = chapter.get("chapter_id", chapter.get("chapter_number", "chapter"))
                add_node(cid, str(cid)[:20], chapter.get("title", ""), "#115e59")
                net.add_edge(cid, aid, title="HAS_ARTICLE")
        elif chapter:
            cid = chapter.get("chapter_id", chapter.get("chapter_number", "chapter"))
            add_node(cid, str(cid)[:20], chapter.get("title", ""), "#0d9488")
            net.add_edge(rid, cid, title="BELONGS_TO")
        cid = (chapter or {}).get("chapter_id") or (chapter or {}).get("chapter_number", "chapter") if chapter else None
        aid = (article or {}).get("article_id") if article else None
        for s in siblings:
            sid = s.get("rule_id")
            if sid:
                add_node(sid, sid, s.get("text", "")[:300], "#0f766e")
                parent = aid if aid else (cid if cid else rid)
                net.add_edge(parent, sid, title="SIBLING")
        for ref in refs:
            ref_id = ref.get("rule_id")
            if ref_id:
                add_node(ref_id, ref_id, ref.get("text", "")[:300], "#0e7490")
                net.add_edge(rid, ref_id, title="REFERENCES")
        for d in defs:
            did = d.get("term", "def")
            add_node(did, did[:20], d.get("text", "")[:200], "#94a3b8")
            net.add_edge(rid, did, title="USES_TERM")

    return net.generate_html() if nodes_added else "<p style='color:#0f172a;font-weight:600'>No graph data</p>"


# Sidebar
with st.sidebar:
    st.markdown("## ⚖️ QFC Graph-RAG")
    st.caption("Hybrid Graph-RAG · Neo4j + vector search")
    st.markdown("---")
    st.markdown("### Upload PDF")
    uploaded_file = st.file_uploader("Regulation PDF", type=["pdf"], label_visibility="collapsed")
    if uploaded_file:
        if st.button("Ingest PDF"):
            with st.spinner("Parsing and indexing..."):
                try:
                    with httpx.Client(timeout=120) as client:
                        r = client.post(
                            f"{API_BASE}/ingest",
                            files={"file": (uploaded_file.name, uploaded_file.getvalue(), "application/pdf")},
                        )
                    if r.status_code == 200:
                        data = r.json()
                        st.success(f"✅ Ingested {data.get('chunks_count', 0)} chunks")
                        st.session_state.graph_stats = fetch_graph_stats()
                    else:
                        st.error(r.text[:200])
                except Exception as e:
                    st.error(str(e))

    st.markdown("---")
    st.markdown("### Graph stats")
    if st.button("Refresh Stats"):
        st.session_state.graph_stats = fetch_graph_stats()
    stats = st.session_state.graph_stats
    if stats:
        for label, cnt in stats.items():
            st.metric(label, cnt)
    else:
        st.info("Ingest a PDF to see graph stats")

# Main area
st.markdown(
    '<div class="qfc-hero-strip"></div>'
    '<p class="qfc-eyebrow">Graph-RAG · Regulatory intelligence</p>',
    unsafe_allow_html=True,
)
st.title("Qatar Financial Centre Regulation AI Assistant")
st.markdown(
    '<div class="qfc-intro-card"><p>Ask questions about QFC and QFCRA rules and regulations. '
    "Use clause IDs from the sources (e.g. <code>Art5_1</code>, or <code>233_Art5_1</code> when multiple documents are merged) "
    "for the relationship graph.</p></div>",
    unsafe_allow_html=True,
)

# Chat
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg.get("sources"):
            with st.expander("📎 Sources"):
                for s in msg["sources"]:
                    st.markdown(f"**{s.get('id', '')}** ({s.get('type', '')})")
                    st.caption(s.get("hierarchy_path", ""))
                    st.text(s.get("text", "")[:300] + ("..." if len(s.get("text", "")) > 300 else ""))

if prompt := st.chat_input("Ask about QFC / QFCRA rules..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Searching QFC regulatory context..."):
            try:
                # 120s timeout: embedding + vector search + Neo4j + LLM can be slow behind VPN
                with httpx.Client(timeout=120) as client:
                    r = client.post(f"{API_BASE}/query", json={"question": prompt})
                if r.status_code == 200:
                    data = r.json()
                    answer = data.get("answer", "")
                    sources = data.get("sources", [])
                    st.markdown(answer)
                    if sources:
                        with st.expander("📎 Sources & Related Rules"):
                            for s in sources:
                                sid = s.get("id", "")
                                st.markdown(f"**{sid}** ({s.get('type', '')})")
                                st.caption(s.get("hierarchy_path", ""))
                                st.text(s.get("text", "")[:400] + ("..." if len(s.get("text", "")) > 400 else ""))
                                if sid and "RA." in str(sid):
                                    if st.button(f"Show graph: {sid}", key=f"graph_{sid}"):
                                        st.session_state.selected_rule = sid
                                        st.session_state.auto_show_graph = True
                                        st.rerun()
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": answer,
                        "sources": sources,
                    })
                else:
                    st.error(r.text[:300])
            except Exception as e:
                st.error(str(e))

# Graph visualization
st.markdown('<div class="qfc-section-spacer"></div>', unsafe_allow_html=True)
st.markdown("---")
with st.container(border=True):
    st.markdown("### Rule relationship graph")
    st.caption(
        "Enter a clause ID from retrieved sources to explore parent article, siblings, references, and definitions."
    )
    if st.session_state.get("selected_rule") and "rule_viz" not in st.session_state:
        st.session_state.rule_viz = st.session_state.selected_rule
    rule_input = st.text_input(
        "Clause ID",
        placeholder="e.g. Art5_1 or 233_Art5_1",
        help="IDs appear in chat sources after you ask a question.",
        key="rule_viz",
    )
    rule_to_show = (rule_input or st.session_state.get("selected_rule") or "").strip()
    show_graph_clicked = st.button("Show graph", key="show_graph_btn")
    if rule_to_show and (show_graph_clicked or st.session_state.get("auto_show_graph")):
        if st.session_state.get("auto_show_graph"):
            st.session_state.auto_show_graph = False
        nb = fetch_graph_neighborhood(rule_to_show)
        if nb:
            html = build_pyvis_network(nb)
            st.components.v1.html(html, height=450, scrolling=False)
        else:
            st.warning("Rule not found or API unavailable")
