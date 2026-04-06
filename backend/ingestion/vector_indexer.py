"""Vector indexer - generates embeddings and uploads to Azure AI Search."""
#Import necessary libraries
import os
from typing import Any
import structlog
from backend.config import get_settings
from backend.services.azure_openai import get_embeddings_sync
from backend.services.azure_search import (
    create_vector_index,
    upload_documents,
    validate_azure_search_config,
)

#logger is used to log the messages
logger = structlog.get_logger()

#BATCH_SIZE: Is the number of chunks to embed at a time
BATCH_SIZE = 10

#Index Chunks function: Generates embeddings and uploads to Azure AI Search.
def index_chunks( chunks: list[dict[str, Any]], create_index: bool = True, recreate_index: bool = False, dry_run: bool | None = None,) -> list[dict[str, Any]]:
    """
    Generate embeddings for chunks and upload to Azure AI Search.
    - Creates index if requested
    - Batches embedding generation
    - Stores in Azure AI Search
    - If dry_run=True, skips Azure indexing and only returns chunks
    """
    if dry_run is None:
        dry_run = os.environ.get("DRY_RUN", "").lower() in ("true", "1", "yes") or get_settings().dry_run

    if dry_run:
        print("  DRY_RUN=True: Skipping Azure AI Search indexing")
        return [c for c in chunks if c.get("text")]

    # Validate Azure Search config before indexing
    print("  Validating Azure Search config...")
    is_valid, errors = validate_azure_search_config()
    if not is_valid:
        for err in errors:
            print(f"  ERROR: {err}")
        raise ValueError("Azure Search config validation failed. Check .env")

    if create_index:
        create_vector_index(recreate=recreate_index)

    # Filter chunks with text
    to_embed = [c for c in chunks if c.get("text")]
    if not to_embed:
        logger.warning("no_chunks_to_embed")
        return []

    # Batch embed
    texts = [c["text"] for c in to_embed]
    all_embeddings: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        emb = get_embeddings_sync(batch)
        all_embeddings.extend(emb)

    # Attach embeddings to chunks
    for i, chunk in enumerate(to_embed):
        chunk["embedding"] = all_embeddings[i] if i < len(all_embeddings) else []

    # Prepare for Azure Search (Clause-based metadata)
    docs = []
    for c in to_embed:
        docs.append({
            "id": c["id"],
            "text": c["text"],
            "content": c["text"],
            "embedding": c.get("embedding", []),
            "article": c.get("article", ""),
            "section": c.get("section", ""),
            "chapter": c.get("chapter", ""),
            "part": c.get("part", ""),
            "type": c.get("type", "Clause"),
            "hierarchy_path": c.get("hierarchy_path", ""),
            "node_id": c.get("node_id", c.get("id", "")),
            "regulation": c.get("regulation", ""),
            "clause": c.get("clause", ""),
            "references": c.get("references", []),
        })

    upload_documents(docs)
    logger.info("indexed_chunks", count=len(docs))
    return to_embed
