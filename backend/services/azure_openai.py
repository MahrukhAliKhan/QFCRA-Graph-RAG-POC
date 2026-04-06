"""Azure OpenAI service for embeddings and chat completion."""

#Import necessary libraries
from typing import Any
from openai import AzureOpenAI
from backend.config import get_settings

#get_azure_openai_client is used to get the Azure OpenAI client
def get_azure_openai_client() -> AzureOpenAI:
    """Get configured Azure OpenAI client."""
    settings = get_settings()
    # Strip trailing slash - can cause 401/404 with some SDK versions
    endpoint = (settings.azure_openai_endpoint or "").rstrip("/")
    return AzureOpenAI(
        api_key=settings.azure_openai_key,
        api_version=settings.azure_openai_api_version,
        azure_endpoint=endpoint,
        timeout=int(getattr(settings, "azure_openai_http_timeout_seconds", 120)),
    )

#get_embeddings is used to get the embeddings
async def get_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embeddings using Azure OpenAI text-embedding-3-large."""
    if not texts:
        return []
    client = get_azure_openai_client()
    settings = get_settings()
    response = client.embeddings.create(
        model=settings.azure_openai_embedding_deployment,
        input=texts,
    )
    return [item.embedding for item in response.data]

#get_embeddings_sync is used to get the embeddings synchronously
def get_embeddings_sync(texts: list[str]) -> list[list[float]]:
    """Synchronous embedding generation."""
    if not texts:
        return []
    client = get_azure_openai_client()
    settings = get_settings()
    response = client.embeddings.create(
        model=settings.azure_openai_embedding_deployment,
        input=texts,
    )
    return [item.embedding for item in response.data]

#generate_response is used to generate the response
async def generate_response( system_prompt: str, user_message: str,  context: str = "", ) -> str:
    """Generate GPT-4o response with context."""
    client = get_azure_openai_client()
    settings = get_settings()

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
    ]
    if context:
        user_content = f"Context from regulations:\n\n{context}\n\n---\n\nUser question: {user_message}"
    else:
        user_content = user_message
    messages.append({"role": "user", "content": user_content})

    response = client.chat.completions.create(
        model=settings.azure_openai_chat_deployment,
        messages=messages,
        temperature=0.2,
        max_tokens=2048,
    )
    return response.choices[0].message.content or ""

#generate_response_sync is used to generate the response synchronously
def generate_response_sync( system_prompt: str, user_message: str, context: str = "", ) -> str:
    """Synchronous response generation."""
    client = get_azure_openai_client()
    settings = get_settings()

    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_prompt},
    ]
    if context:
        user_content = f"Context from regulations:\n\n{context}\n\n---\n\nUser question: {user_message}"
    else:
        user_content = user_message
    messages.append({"role": "user", "content": user_content})

    response = client.chat.completions.create(
        model=settings.azure_openai_chat_deployment,
        messages=messages,
        temperature=0.2,
        max_tokens=2048,
    )
    return response.choices[0].message.content or ""
