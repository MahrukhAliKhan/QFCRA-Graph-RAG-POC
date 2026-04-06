"""Application configuration loaded from environment variables."""
# Import necessary libraries
from pydantic import AliasChoices, Field # AliasChoices is used to create aliases for environment variables
from pydantic_settings import BaseSettings # BaseSettings is used to create a base settings class
from functools import lru_cache #lru_cache is used to cache the settings instance


#Setting class is used to load the settings from the environment variables
class Settings(BaseSettings):
    """Application settings from environment."""

    # Azure OpenAI (accepts AZURE_OPENAI_API_KEY or AZURE_OPENAI_KEY)
    azure_openai_key: str = Field(
        default="",
        validation_alias=AliasChoices("AZURE_OPENAI_API_KEY", "AZURE_OPENAI_KEY"),
    )
    azure_openai_endpoint: str = ""
    azure_openai_api_version: str = "2024-02-15-preview"
    azure_openai_embedding_deployment: str = "text-embedding-3-large"
    azure_openai_chat_deployment: str = "gpt-4o"
    # HTTP timeout applied to Azure OpenAI requests (embeddings + chat)
    azure_openai_http_timeout_seconds: int = 120

    # Azure AI Search (accepts AZURE_SEARCH_API_KEY or AZURE_SEARCH_KEY)
    azure_search_endpoint: str = ""
    azure_search_key: str = Field(
        default="",
        validation_alias=AliasChoices("AZURE_SEARCH_API_KEY", "AZURE_SEARCH_KEY"),
    )
    # Override via AZURE_SEARCH_INDEX_NAME (e.g. qfc-vector-index for new QFC deployments)
    azure_search_index_name: str = "qfc-vector-index"

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    # Set True when behind VPN with SSL inspection (accepts self-signed certs)
    neo4j_trust_all_certificates: bool = False

    # Ingestion
    dry_run: bool = False  # DRY_RUN=True skips Azure indexing

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
