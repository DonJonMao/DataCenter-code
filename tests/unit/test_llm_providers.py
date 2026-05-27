import httpx

from datacenter_rag.config import ProviderSettings
from datacenter_rag.llm.providers import ChatMessage, OpenAICompatibleLLMClient


class _FakeStreamResponse:
    def __init__(self, lines: list[str], *, status_code: int = 200, url: str = "https://example.com/v1/stream"):
        self._lines = lines
        self._response = httpx.Response(status_code, request=httpx.Request("POST", url))

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        self._response.raise_for_status()

    def iter_lines(self):
        for line in self._lines:
            yield line


def test_openai_llm_client_uses_chat_completions(monkeypatch):
    calls: list[dict] = []

    def _fake_post(self, url, *, headers=None, json=None):
        calls.append({"url": url, "headers": headers, "json": json})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"summary":"供电说明","index_terms":["双路供电"],"index_string":"双路供电"}'
                        }
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    client = OpenAICompatibleLLMClient(
        ProviderSettings(
            enabled=True,
            provider="openai_compatible",
            base_url="https://example.com/v1",
            api_key="secret",
            model="demo-model",
            temperature=0.0,
        )
    )

    response = client.generate([ChatMessage(role="user", content="请提取 section index string")])

    assert response.text == '{"summary":"供电说明","index_terms":["双路供电"],"index_string":"双路供电"}'
    assert calls[0]["url"] == "https://example.com/v1/chat/completions"
    assert calls[0]["json"]["messages"] == [{"role": "user", "content": "请提取 section index string"}]


def test_openai_llm_client_uses_responses_api(monkeypatch):
    calls: list[dict] = []

    def _fake_post(self, url, *, headers=None, json=None):
        calls.append({"url": url, "headers": headers, "json": json})
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '{"summary":"安全说明","index_terms":["视频监控系统"],"index_string":"视频监控系统"}',
                            }
                        ],
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    client = OpenAICompatibleLLMClient(
        ProviderSettings(
            enabled=True,
            provider="openai_compatible",
            base_url="https://example.com/v1",
            api_key="secret",
            model="gpt-5.4",
            temperature=0.0,
            api_style="responses",
        )
    )

    response = client.generate(
        [
            ChatMessage(role="system", content="你是信息抽取助手。"),
            ChatMessage(role="user", content="请输出 JSON。"),
        ]
    )

    assert response.text == '{"summary":"安全说明","index_terms":["视频监控系统"],"index_string":"视频监控系统"}'
    assert calls[0]["url"] == "https://example.com/v1/responses"
    assert calls[0]["json"]["input"] == [
        {
            "role": "system",
            "content": [{"type": "input_text", "text": "你是信息抽取助手。"}],
        },
        {
            "role": "user",
            "content": [{"type": "input_text", "text": "请输出 JSON。"}],
        },
    ]


def test_openai_llm_client_auto_falls_back_to_chat_completions(monkeypatch):
    calls: list[str] = []

    def _fake_post(self, url, *, headers=None, json=None):
        calls.append(url)
        if url.endswith("/responses"):
            return httpx.Response(404, json={"error": "not found"}, request=httpx.Request("POST", url))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"answer":"是"}'}}]},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    client = OpenAICompatibleLLMClient(
        ProviderSettings(
            enabled=True,
            provider="openai_compatible",
            base_url="https://example.com/v1",
            api_key="secret",
            model="demo-model",
            temperature=0.0,
            api_style="auto",
        )
    )

    response = client.generate([ChatMessage(role="user", content="回答问题")])

    assert response.text == '{"answer":"是"}'
    assert calls == [
        "https://example.com/v1/responses",
        "https://example.com/v1/chat/completions",
    ]


def test_openai_llm_client_streams_chat_completions(monkeypatch):
    calls: list[dict] = []

    def _fake_stream(self, method, url, *, headers=None, json=None):
        calls.append({"method": method, "url": url, "headers": headers, "json": json})
        return _FakeStreamResponse(
            [
                'data: {"choices":[{"delta":{"role":"assistant","content":"O"}}]}',
                "",
                'data: {"choices":[{"delta":{"content":"K"}}]}',
                "",
                "data: [DONE]",
                "",
            ],
            url=url,
        )

    monkeypatch.setattr(httpx.Client, "stream", _fake_stream)
    client = OpenAICompatibleLLMClient(
        ProviderSettings(
            enabled=True,
            provider="openai_compatible",
            base_url="https://example.com/v1",
            api_key="secret",
            model="demo-model",
            temperature=0.0,
            api_style="chat_completions",
            stream=True,
        )
    )

    response = client.generate([ChatMessage(role="user", content="请只输出OK")])

    assert response.text == "OK"
    assert calls[0]["url"] == "https://example.com/v1/chat/completions"
    assert calls[0]["json"]["stream"] is True
    assert calls[0]["headers"]["Accept"] == "text/event-stream"


def test_openai_llm_client_streams_responses_api(monkeypatch):
    calls: list[dict] = []

    def _fake_stream(self, method, url, *, headers=None, json=None):
        calls.append({"method": method, "url": url, "headers": headers, "json": json})
        return _FakeStreamResponse(
            [
                "event: response.created",
                'data: {"type":"response.created","response":{"id":"resp_1","output":[]}}',
                "",
                "event: response.output_text.delta",
                'data: {"type":"response.output_text.delta","delta":"O"}',
                "",
                "event: response.output_text.delta",
                'data: {"type":"response.output_text.delta","delta":"K"}',
                "",
                "event: response.completed",
                'data: {"type":"response.completed","response":{"output":[{"content":[{"type":"output_text","text":"OK"}]}]}}',
                "",
            ],
            url=url,
        )

    monkeypatch.setattr(httpx.Client, "stream", _fake_stream)
    client = OpenAICompatibleLLMClient(
        ProviderSettings(
            enabled=True,
            provider="openai_compatible",
            base_url="https://example.com/v1",
            api_key="secret",
            model="gpt-5.4",
            temperature=0.0,
            api_style="responses",
            stream=True,
        )
    )

    response = client.generate([ChatMessage(role="user", content="请只输出OK")])

    assert response.text == "OK"
    assert calls[0]["url"] == "https://example.com/v1/responses"
    assert calls[0]["json"]["stream"] is True
    assert calls[0]["headers"]["Accept"] == "text/event-stream"
