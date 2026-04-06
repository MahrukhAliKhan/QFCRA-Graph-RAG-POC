"""Azure AI Search service for vector search and metadata filtering."""
#Import necessary libraries
import os
import re
from typing import Any
from azure.core.credentials import AzureKeyCredential
from azure.core.exceptions import HttpResponseError
from azure.search.documents import SearchClient
from azure.search.documents.models import VectorizedQuery
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SimpleField,
    VectorSearch,
    HnswAlgorithmConfiguration,
    VectorSearchProfile,
)

from backend.config import get_settings

#get_search_index_client is used to get the Azure Search index client
def get_search_index_client() -> SearchIndexClient:
    """Get Azure Search index client."""
    settings = get_settings()
    return SearchIndexClient(
        endpoint=settings.azure_search_endpoint,
        credential=AzureKeyCredential(settings.azure_search_key),
    )

#get_search_client is used to get the Azure Search document client
def get_search_client() -> SearchClient:
    """Get Azure Search document client."""
    settings = get_settings()
    return SearchClient(
        endpoint=settings.azure_search_endpoint,
        index_name=settings.azure_search_index_name,
        credential=AzureKeyCredential(settings.azure_search_key),
    )

#validate_azure_search_config: Validate the Azure Search configuration before indexing.
def validate_azure_search_config() -> tuple[bool, list[str]]:
    """
    Validate Azure Search config before indexing.
    Returns (is_valid, list of error messages).
    """
    settings = get_settings()
    errors = []

    if not settings.azure_search_key or not settings.azure_search_key.strip():
        errors.append("AZURE_SEARCH_API_KEY (or AZURE_SEARCH_KEY) is missing or empty")
    else:
        print(f"  Azure Search key: present (length={len(settings.azure_search_key)} chars, masked)")

    if not settings.azure_search_endpoint or not settings.azure_search_endpoint.strip():
        errors.append("AZURE_SEARCH_ENDPOINT is missing or empty")
    else:
        endpoint = settings.azure_search_endpoint.strip()
        if not re.match(r"^https://[a-zA-Z0-9\-]+\.search\.windows\.net/?$", endpoint):
            errors.append(
                "AZURE_SEARCH_ENDPOINT should be: https://<service-name>.search.windows.net"
            )
        else:
            print(f"  Azure Search endpoint: {endpoint}")

    return len(errors) == 0, errors

#get_embedding_dimension is used to get the embedding dimension
def get_embedding_dimension() -> int:
    """text-embedding-3-large produces 3072-dimensional vectors."""
    return 3072

#delete_index is used to delete the Azure Search index
def delete_index(index_name: str | None = None) -> None:
    """Delete Azure AI Search index (use when algorithm/schema must change)."""
    settings = get_settings()
    name = index_name or settings.azure_search_index_name
    client = get_search_index_client()
    try:
        client.delete_index(name)
        print(f"  Deleted index: {name}")
    except HttpResponseError as e:
        if e.response is not None and e.response.status_code == 404:
            print(f"  Index {name} does not exist (nothing to delete)")
        else:
            raise

#create_vector_index is used to create the Azure Search vector index
def create_vector_index(index_name: str | None = None, recreate: bool = False) -> None:
    """Create Azure AI Search vector index with required schema.
    Set recreate=True to delete existing index first
    """
    settings = get_settings()
    name = index_name or settings.azure_search_index_name
    client = get_search_index_client()

    if recreate:
        delete_index(name)

    index = SearchIndex(
        name=name,
        fields=[
            SimpleField(name="id", type=SearchFieldDataType.String, key=True),
            SearchField(
                name="content",
                type=SearchFieldDataType.String,
                searchable=True,
            ),
            SearchField(
                name="embedding",
                type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                searchable=True,
                # Vector fields default to retrievable=false in newer APIs; without this, Portal / API
                # search results omit embeddings (they are still indexed for vector search).
                hidden=False,
                vector_search_dimensions=get_embedding_dimension(),
                vector_search_profile_name="default-vector-profile",
            ),
            SearchField(
                name="article",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="section",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="chapter",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="part",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="type",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="hierarchy_path",
                type=SearchFieldDataType.String,
                searchable=True,
            ),
            SearchField(
                name="rule_id",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="node_id",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="regulation",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="clause",
                type=SearchFieldDataType.String,
                filterable=True,
            ),
            SearchField(
                name="references",
                type=SearchFieldDataType.Collection(SearchFieldDataType.String),
                filterable=False,
            ),
        ],
        vector_search=VectorSearch(
            algorithms=[HnswAlgorithmConfiguration(name="hnsw-algo")],
            profiles=[VectorSearchProfile(name="default-vector-profile", algorithm_configuration_name="hnsw-algo")],
        ),
    )
    try:
        client.create_or_update_index(index)
    except HttpResponseError as e:
        err_msg = str(e).lower()
        if "algorithm name cannot be updated" in err_msg:
            print("\n  Index exists with different algorithm. Deleting and recreating...")
            delete_index(name)
            client.create_or_update_index(index)
        elif e.response is not None and e.response.status_code == 403:
            print(
                "\nAzure Search 403 Forbidden – Check if Admin key is used instead of Query key.\n"
                "  Use the Admin key from Azure Portal > Search service > Keys (not Query key)."
            )
        raise

# Max documents per HTTP request (embeddings are large; one huge batch hits "Request Entity Too Large")
_DEFAULT_UPLOAD_BATCH = 32


def upload_documents(documents: list[dict[str, Any]]) -> None:
    """
    Upload documents to Azure AI Search in small batches.

    Azure rejects single requests whose JSON body exceeds a size limit (often when
    thousands of chunks × 3072-dim embeddings are sent at once). The SDK can also
    throw a confusing ``error_map`` TypeError when retrying after that failure.

    Set env ``AZURE_SEARCH_UPLOAD_BATCH`` to tune (e.g. 16 for very large chunk text).
    """
    client = get_search_client()
    try:
        batch_size = max(1, int(os.environ.get("AZURE_SEARCH_UPLOAD_BATCH", str(_DEFAULT_UPLOAD_BATCH))))
    except ValueError:
        batch_size = _DEFAULT_UPLOAD_BATCH

    batch: list[dict[str, Any]] = []
    for doc in documents:
        batch.append({
            "id": doc["id"],
            "content": doc.get("text", doc.get("content", "")),
            "embedding": doc.get("embedding", []),
            "article": doc.get("article", ""),
            "section": doc.get("section", ""),
            "chapter": doc.get("chapter", ""),
            "part": doc.get("part", ""),
            "type": doc.get("type", ""),
            "hierarchy_path": doc.get("hierarchy_path", ""),
            "rule_id": doc.get("id", "") if doc.get("type") == "Rule" else "",
            "node_id": doc.get("node_id", doc.get("id", "")),
            "regulation": doc.get("regulation", ""),
            "clause": doc.get("clause", ""),
            "references": doc.get("references", []),
        })

    if not batch:
        return

    total = len(batch)
    for start in range(0, total, batch_size):
        sub = batch[start : start + batch_size]
        try:
            client.upload_documents(documents=sub)
        except HttpResponseError as e:
            if e.response is not None and e.response.status_code == 403:
                print(
                    "\nAzure Search 403 Forbidden – Check if Admin key is used instead of Query key.\n"
                    "  Use the Admin key from Azure Portal > Search service > Keys (not Query key)."
                )
            raise
        if total > batch_size:
            print(f"  Uploaded {min(start + batch_size, total)}/{total} documents...")

#vector_search is used to perform the vector similarity search
def vector_search(  query_embedding: list[float], top_k: int = 5, filter_expr: str | None = None,) -> list[dict[str, Any]]:
    """Perform vector similarity search."""
    client = get_search_client()
    vector_query = VectorizedQuery(
        vector=query_embedding,
        k_nearest_neighbors=top_k,
        fields="embedding",
    )
    results = client.search(
        search_text=None,
        vector_queries=[vector_query],
        filter=filter_expr,
        select=[
            "id", "content", "type", "article", "section", "chapter", "part",
            "hierarchy_path", "rule_id", "node_id", "regulation", "clause", "references",
        ],
    )
    docs = []
    for item in results:
        docs.append({
            "id": item.get("id"),
            "content": item.get("content"),
            "type": item.get("type"),
            "article": item.get("article"),
            "section": item.get("section"),
            "chapter": item.get("chapter"),
            "part": item.get("part"),
            "hierarchy_path": item.get("hierarchy_path"),
            "rule_id": item.get("rule_id"),
            "node_id": item.get("node_id", item.get("id")),
            "regulation": item.get("regulation"),
            "clause": item.get("clause"),
            "references": item.get("references", []),
            "score": getattr(item, "search_score", 0) or 0,
        })
    return docs
