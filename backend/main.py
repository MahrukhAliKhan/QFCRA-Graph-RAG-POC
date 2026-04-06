"""
FastAPI Backend for Qatar Financial Centre (QFC) hybrid Graph-RAG.

Endpoints:
- POST /ingest - Upload PDF, parse, chunk, store graph, create embeddings, store vector index
- POST /query - Classify, hybrid retrieve, return answer + sources
- GET /graph/{rule_id} - Return graph neighborhood for visualization
"""
# Import necessary libraries
import json
import tempfile
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
# Import necessary modules from backend
from backend.ingestion.parser import parse_txt
from backend.ingestion.extract_sources import extract_pdf_text
from backend.ingestion.chunker import chunk_parsed_regulation
from backend.ingestion.graph_builder import build_graph_from_chunks
from backend.ingestion.vector_indexer import index_chunks
from backend.retrieval.hybrid_retriever import answer_query, hybrid_retrieve
from backend.services.neo4j_service import get_neo4j_driver, get_graph_stats, get_graph_neighborhood, get_clause_graph_neighborhood
from backend.config import get_settings

# Create FastAPI app instance
app = FastAPI(
    title="QFC Graph-RAG API",
    description="Hybrid Graph RAG for Qatar Financial Centre (QFC) and QFCRA regulatory text: Neo4j graph + Azure AI Search + Azure OpenAI.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Define Pydantic model for query request
class QueryRequest(BaseModel):
    question: str

# Define Pydantic model for query response
class QueryResponse(BaseModel):
    answer: str
    sources: list[dict]

# Define Pydantic model for ingest response
class IngestResponse(BaseModel):
    status: str
    message: str
    chunks_count: int
    regulation_id: str

# Define Pydantic model for graph stats response
class GraphStatsResponse(BaseModel):
    node_counts: dict[str, int]

# Define ingest endpoint: Upload PDF, parse hierarchical structure, chunk by legal boundary, store in Neo4j graph, generate embeddings, store in Azure AI Search.
@app.post("/ingest", response_model=IngestResponse)
async def ingest_pdf(file: UploadFile = File(...)):
    """
    Upload PDF, parse hierarchical structure, chunk by legal boundary,
    store in Neo4j graph, generate embeddings, store in Azure AI Search.
    """
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF file required")

    # Save temporarily (cross-platform)
    temp_dir = Path(tempfile.gettempdir())
    temp_path = temp_dir / (file.filename or "upload.pdf")
    temp_path.parent.mkdir(parents=True, exist_ok=True)
    content = await file.read()
    temp_path.write_bytes(content)
    temp_txt = temp_dir / f"{temp_path.stem}_ingest.txt"

    try:
        text = extract_pdf_text(temp_path)
        temp_txt.write_text(text, encoding="utf-8")
        parsed = parse_txt(temp_txt)
        regulation_id = parsed.get("regulation", "QFC Unknown")
        chunks = chunk_parsed_regulation(parsed)

        # Store in Neo4j
        build_graph_from_chunks(chunks, regulation_id)

        # Index in Azure AI Search (embeddings + upload)
        index_chunks(chunks, create_index=True)

        # Optionally save chunks to JSON
        chunks_file = Path("chunks.json")
        with open(chunks_file, "w", encoding="utf-8") as f:
            json.dump(
                [{k: v for k, v in c.items() if k != "embedding"} for c in chunks],
                f,
                indent=2,
                ensure_ascii=False,
            )

        return IngestResponse(
            status="success",
            message="PDF ingested successfully",
            chunks_count=len(chunks),
            regulation_id=regulation_id,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        if temp_txt.exists():
            temp_txt.unlink(missing_ok=True)

# Define query endpoint: Classify query, run hybrid retrieval (vector + graph), generate answer.
@app.post("/query", response_model=QueryResponse)
async def query(request: QueryRequest):
    """
    Classify query, run hybrid retrieval (vector + graph), generate answer.
    """
    try:
        answer, sources = answer_query(request.question)
        return QueryResponse(answer=answer, sources=sources)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Define get graph endpoint: Return graph neighborhood for a rule: parent chapter, siblings, references. Used for Pyvis/NetworkX visualization in frontend.
@app.get("/graph/{rule_id}")
async def get_graph(rule_id: str):
    """
    Return graph neighborhood for a rule: parent chapter, siblings, references.
    Used for Pyvis/NetworkX visualization in frontend.
    """
    driver = get_neo4j_driver()
    try:
        # Try clause-based schema first (Art0_1_2, Ch2_2_1, etc.)
        neighborhood = get_clause_graph_neighborhood(driver, rule_id)
        if neighborhood.get("rule") is not None:
            return neighborhood
        # Fall back to legacy Rule-based schema
        return get_graph_neighborhood(driver, rule_id)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        driver.close()

# Define get graph stats endpoint: Return node counts by type for sidebar display.
@app.get("/graph/stats", response_model=GraphStatsResponse)
async def graph_stats():
    """Return node counts by type for sidebar display."""
    driver = get_neo4j_driver()
    try:
        counts = get_graph_stats(driver)
        return GraphStatsResponse(node_counts=counts)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        driver.close()

# Define health check endpoint: Return status OK.
@app.get("/health")
async def health():
    """Health check."""
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
