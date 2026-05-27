from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from datacenter_rag.config import ProviderSettings, ProvidersSettings
from datacenter_rag.utils.text import similarity


class ChatMessage(BaseModel):
    role: str
    content: str


class LLMResponse(BaseModel):
    text: str
    raw: dict[str, Any] = Field(default_factory=dict)


class RankedDocument(BaseModel):
    index: int
    score: float
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class SupportsLLM(Protocol):
    def generate(self, messages: list[ChatMessage]) -> LLMResponse:
        raise NotImplementedError


class SupportsEmbedding(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError


class SupportsReranker(Protocol):
    def rerank(self, query: str, documents: list[str]) -> list[RankedDocument]:
        raise NotImplementedError


class NullLLMClient:
    def generate(self, messages: list[ChatMessage]) -> LLMResponse:
        raise RuntimeError("LLM provider is disabled.")


class NullEmbeddingClient:
    def embed(self, texts: list[str]) -> list[list[float]]:
        raise RuntimeError("Embedding provider is disabled.")


class OpenAICompatibleLLMClient:
    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def generate(self, messages: list[ChatMessage]) -> LLMResponse:
        api_style = (self.settings.api_style or "chat_completions").strip().lower()
        if api_style == "responses":
            return self._generate_responses(messages)
        if api_style == "auto":
            try:
                return self._generate_responses(messages)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in {400, 404, 405, 415, 422}:
                    raise
            except ValueError:
                pass
        return self._generate_chat_completions(messages)

    def _generate_chat_completions(self, messages: list[ChatMessage]) -> LLMResponse:
        payload = self._build_chat_payload(messages)
        if self.settings.stream:
            return self._stream_chat_completions(payload)
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            response = client.post(
                f"{self.settings.base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        text = self._extract_chat_text(data)
        return LLMResponse(text=text, raw=data)

    def _generate_responses(self, messages: list[ChatMessage]) -> LLMResponse:
        payload = self._build_responses_payload(messages)
        if self.settings.stream:
            return self._stream_responses(payload)
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            response = client.post(
                f"{self.settings.base_url.rstrip('/')}/responses",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        text = self._extract_responses_text(data)
        return LLMResponse(text=text, raw=data)

    def _build_chat_payload(self, messages: list[ChatMessage]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": [message.model_dump() for message in messages],
            "temperature": self.settings.temperature if self.settings.temperature is not None else 0.0,
        }
        if self.settings.stream:
            payload["stream"] = True
        return payload

    def _build_responses_payload(self, messages: list[ChatMessage]) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "input": [
                {
                    "role": message.role,
                    "content": [{"type": "input_text", "text": message.content}],
                }
                for message in messages
            ],
            "temperature": self.settings.temperature if self.settings.temperature is not None else 0.0,
        }
        if self.settings.stream:
            payload["stream"] = True
        return payload

    def _stream_chat_completions(self, payload: dict[str, Any]) -> LLMResponse:
        chunks: list[str] = []
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            with client.stream(
                "POST",
                f"{self.settings.base_url.rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.settings.api_key}",
                    "Accept": "text/event-stream",
                },
                json=payload,
            ) as response:
                response.raise_for_status()
                for event_name, data_text in self._iter_sse_events(response):
                    if event_name is None:
                        event_name = ""
                    if not data_text or data_text == "[DONE]":
                        continue
                    payload_item = json.loads(data_text)
                    choices = payload_item.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                    if not isinstance(delta, dict):
                        continue
                    content = delta.get("content")
                    if isinstance(content, str):
                        chunks.append(content)
                    elif isinstance(content, list):
                        text = self._coerce_content_to_text(content)
                        if text:
                            chunks.append(text)
        text = "".join(chunks).strip()
        if not text:
            raise ValueError("Streaming chat completions response did not include text.")
        return LLMResponse(text=text, raw={"stream": True, "endpoint": "chat/completions"})

    def _stream_responses(self, payload: dict[str, Any]) -> LLMResponse:
        chunks: list[str] = []
        fallback_text = ""
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            with client.stream(
                "POST",
                f"{self.settings.base_url.rstrip('/')}/responses",
                headers={
                    "Authorization": f"Bearer {self.settings.api_key}",
                    "Accept": "text/event-stream",
                },
                json=payload,
            ) as response:
                response.raise_for_status()
                for _, data_text in self._iter_sse_events(response):
                    if not data_text or data_text == "[DONE]":
                        continue
                    payload_item = json.loads(data_text)
                    event_type = payload_item.get("type")
                    if event_type == "response.output_text.delta":
                        delta = payload_item.get("delta")
                        if isinstance(delta, str):
                            chunks.append(delta)
                    elif event_type == "response.output_text.done" and not chunks:
                        text = payload_item.get("text")
                        if isinstance(text, str):
                            fallback_text = text
                    elif event_type == "response.completed" and not chunks and not fallback_text:
                        response_payload = payload_item.get("response")
                        if isinstance(response_payload, dict):
                            try:
                                fallback_text = self._extract_responses_text(response_payload)
                            except ValueError:
                                fallback_text = ""
        text = "".join(chunks).strip() or fallback_text.strip()
        if not text:
            raise ValueError("Streaming responses API payload did not include any text content.")
        return LLMResponse(text=text, raw={"stream": True, "endpoint": "responses"})

    def _iter_sse_events(self, response: httpx.Response):
        event_name: str | None = None
        data_lines: list[str] = []

        def _flush():
            nonlocal event_name, data_lines
            if event_name is None and not data_lines:
                return None
            event = (event_name, "\n".join(data_lines))
            event_name = None
            data_lines = []
            return event

        for line in response.iter_lines():
            if line is None:
                continue
            stripped = line.strip()
            if not stripped:
                event = _flush()
                if event is not None:
                    yield event
                continue
            if stripped.startswith(":"):
                continue
            if stripped.startswith("event:"):
                event_name = stripped.split(":", 1)[1].strip()
                continue
            if stripped.startswith("data:"):
                data_lines.append(stripped.split(":", 1)[1].strip())
        event = _flush()
        if event is not None:
            yield event

    def _extract_chat_text(self, data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ValueError("Chat completions response did not include choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise ValueError("Chat completions response did not include a message payload.")
        return self._coerce_content_to_text(message.get("content"))

    def _extract_responses_text(self, data: dict[str, Any]) -> str:
        top_level_text = data.get("output_text")
        if isinstance(top_level_text, str) and top_level_text.strip():
            return top_level_text
        output = data.get("output")
        if not isinstance(output, list) or not output:
            raise ValueError("Responses API payload did not include output.")
        parts: list[str] = []
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if isinstance(content, list):
                for content_item in content:
                    text = self._extract_text_from_response_content(content_item)
                    if text:
                        parts.append(text)
        text = "\n".join(part for part in parts if part)
        if not text.strip():
            raise ValueError("Responses API payload did not include any text content.")
        return text

    def _extract_text_from_response_content(self, content_item: Any) -> str:
        if isinstance(content_item, str):
            return content_item
        if not isinstance(content_item, dict):
            return ""
        text_value = content_item.get("text")
        if isinstance(text_value, str):
            return text_value
        if isinstance(text_value, dict):
            nested = text_value.get("value")
            if isinstance(nested, str):
                return nested
        for key in ("output_text", "input_text"):
            value = content_item.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, dict):
                nested = value.get("text") or value.get("value")
                if isinstance(nested, str):
                    return nested
        return ""

    def _coerce_content_to_text(self, content: Any) -> str:
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [self._extract_text_from_response_content(item) for item in content]
            text = "\n".join(part for part in parts if part)
            if text.strip():
                return text
        raise ValueError("LLM response content did not include text.")


class OpenAICompatibleEmbeddingClient:
    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def embed(self, texts: list[str]) -> list[list[float]]:
        payload = {"model": self.settings.model, "input": texts}
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            response = client.post(
                f"{self.settings.base_url.rstrip('/')}/embeddings",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        return [item["embedding"] for item in data["data"]]


class HeuristicReranker:
    def rerank(self, query: str, documents: list[str]) -> list[RankedDocument]:
        scored = [
            RankedDocument(index=index, score=similarity(query, document), text=document)
            for index, document in enumerate(documents)
        ]
        return sorted(scored, key=lambda item: item.score, reverse=True)


class HttpJsonReranker:
    def __init__(self, settings: ProviderSettings) -> None:
        self.settings = settings

    def rerank(self, query: str, documents: list[str]) -> list[RankedDocument]:
        payload = {"model": self.settings.model, "query": query, "documents": documents}
        endpoint = self.settings.endpoint_path or "/rerank"
        with httpx.Client(timeout=self.settings.timeout_s) as client:
            response = client.post(
                f"{self.settings.base_url.rstrip('/')}{endpoint}",
                headers={"Authorization": f"Bearer {self.settings.api_key}"},
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        return [
            RankedDocument(
                index=int(item["index"]),
                score=float(item["score"]),
                text=documents[int(item["index"])],
            )
            for item in results
        ]


@dataclass
class ModelGateway:
    llm: SupportsLLM
    embedding: SupportsEmbedding
    reranker: SupportsReranker


def build_model_gateway(settings: ProvidersSettings) -> ModelGateway:
    llm = OpenAICompatibleLLMClient(settings.llm) if settings.llm.enabled else NullLLMClient()
    embedding = (
        OpenAICompatibleEmbeddingClient(settings.embedding)
        if settings.embedding.enabled
        else NullEmbeddingClient()
    )
    reranker = HttpJsonReranker(settings.reranker) if settings.reranker.enabled else HeuristicReranker()
    return ModelGateway(llm=llm, embedding=embedding, reranker=reranker)
