import asyncio
import json

import httpx
import pytest

from app.generation_models import Review
from app.providers import ProviderConfig, ProviderError


def config():
    return ProviderConfig(provider="deepseek", model="deepseek-flash", api_key="never-print-this-secret")


def anthropic_config():
    return ProviderConfig(provider="anthropic", model="claude-sonnet-5", api_key="never-print-this-secret")


def responses_config():
    return ProviderConfig(provider="custom", protocol="responses", base_url="https://relay.example/v1",
                          model="responses-model", api_key="never-print-this-secret")


def response(content='{"verdict":"pass","issues":[]}', reason="stop"):
    return {"choices": [{"finish_reason": reason, "message": {"content": content}}], "usage": {"total_tokens": 23}}


def test_deepseek_structured_request_and_usage():
    from app.model_client import ModelClient

    def handler(request):
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        assert body["response_format"] == {"type": "json_object"}
        assert len(body["messages"]) == 2
        assert "json" in body["messages"][0]["content"].lower()
        assert "draft_self_evaluation" not in body["messages"][1]["content"]
        return httpx.Response(200, json=response())

    client = ModelClient(transport=httpx.MockTransport(handler))
    completion = asyncio.run(client.complete(config(), "review", {"instructions": "只核对原文", "candidate": {}}, Review))
    assert completion.value.verdict == "pass"
    assert completion.usage["total_tokens"] == 23


def test_audit_uses_an_isolated_prompt_and_structured_verdict():
    from app.audit import AuditVerdict
    from app.model_client import ModelClient

    def handler(request):
        body = json.loads(request.content)
        system = body["messages"][0]["content"]
        assert "claim_audit" in system
        assert "quote" in system and "evidence.text" in system
        user = json.loads(body["messages"][1]["content"])
        assert user["claim"]["id"] == "item1"
        assert user["evidence"] == [{"id": "e1", "text": "负责优惠券查询接口"}]
        return httpx.Response(200, json=response(
            '{"verdict":"misattributed","reason":"原文只负责一个接口","quote":"负责优惠券查询接口","suggestion":"改回接口范围"}'))

    completion = asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(
        config(), "audit",
        {"instructions": "逐条核对", "claim": {"id": "item1", "text": "负责整个订单服务"},
         "evidence": [{"id": "e1", "text": "负责优惠券查询接口"}]},
        AuditVerdict,
    ))
    assert completion.value.verdict == "misattributed"
    assert completion.value.quote == "负责优惠券查询接口"


def test_anthropic_native_text_response_is_normalized_for_structured_generation():
    from app.model_client import ModelClient

    def handler(request):
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "never-print-this-secret"
        body = json.loads(request.content)
        assert body["system"]
        assert all(message["role"] != "system" for message in body["messages"])
        assert "temperature" not in body
        return httpx.Response(200, json={
            "content": [{"type": "text", "text": '{"verdict":"pass","issues":[]}'}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 17, "output_tokens": 6},
        })

    completion = asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(
        anthropic_config(), "review", {"instructions": "只核对原文", "candidate": {}}, Review))

    assert completion.value.verdict == "pass"
    assert completion.usage == {"prompt_tokens": 17, "completion_tokens": 6, "total_tokens": 23}


def test_anthropic_tool_use_is_normalized_for_supervisor_delegate():
    from app.model_client import ModelClient

    def handler(request):
        body = json.loads(request.content)
        assert body["tools"][0]["name"] == "delegate_to_writer"
        assert "input_schema" in body["tools"][0]
        assert body["tool_choice"] == {"type": "tool", "name": "delegate_to_writer"}
        return httpx.Response(200, json={
            "content": [{"type": "tool_use", "id": "tool-1", "name": "delegate_to_writer",
                         "input": {"action": "revise", "issue_indices": [0], "rationale": "修正已有问题"}}],
            "stop_reason": "tool_use", "usage": {"input_tokens": 20, "output_tokens": 8},
        })

    completion = asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).delegate(
        anthropic_config(), {"issues": [{"index": 0}]}))

    assert completion.value.action == "revise"
    assert completion.value.issue_indices == [0]


def test_responses_text_is_used_by_the_real_structured_generation_path():
    from app.model_client import ModelClient

    def handler(request):
        assert request.url.path == "/v1/responses"
        body = json.loads(request.content)
        assert [row["role"] for row in body["input"]] == ["system", "user"]
        assert all(block["type"] == "input_text" for row in body["input"] for block in row["content"])
        assert body["max_output_tokens"] > 0
        assert "temperature" not in body
        return httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [
                {"type": "output_text", "text": '{"verdict":"pass","issues":[]}'},
            ]}],
            "usage": {"input_tokens": 17, "output_tokens": 6, "total_tokens": 23},
        })

    completion = asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(
        responses_config(), "review", {"instructions": "只核对原文", "candidate": {}}, Review))
    assert completion.value.verdict == "pass"
    assert completion.usage == {"prompt_tokens": 17, "completion_tokens": 6, "total_tokens": 23}


def test_responses_function_call_is_used_by_the_real_delegate_path():
    from app.model_client import ModelClient

    def handler(request):
        body = json.loads(request.content)
        assert body["tools"][0]["type"] == "function"
        assert body["tools"][0]["name"] == "delegate_to_writer"
        assert "parameters" in body["tools"][0] and "function" not in body["tools"][0]
        assert body["tool_choice"] == {"type": "function", "name": "delegate_to_writer"}
        return httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "function_call", "call_id": "call-1", "name": "delegate_to_writer",
                        "arguments": '{"action":"revise","issue_indices":[0],"rationale":"修正已有问题"}'}],
            "usage": {"input_tokens": 20, "output_tokens": 8, "total_tokens": 28},
        })

    completion = asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).delegate(
        responses_config(), {"issues": [{"index": 0}]}))
    assert completion.value.action == "revise"
    assert completion.value.issue_indices == [0]


@pytest.mark.parametrize(("content", "reason"), [("  ", "stop"), ('{"verdict":', "length"),
                                                      ('{"verdict":"pass","secret":"never-print-this-secret"}', "stop")])
def test_invalid_or_truncated_json_has_safe_error_and_no_hidden_retry(content, reason):
    from app.model_client import ModelClient, ModelOutputError

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=response(content, reason))

    with pytest.raises(ModelOutputError) as caught:
        asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(config(), "review", {}, Review))
    assert "never-print-this-secret" not in str(caught.value)
    assert len(calls) == 1


def test_http_error_does_not_echo_remote_secret_or_follow_redirect():
    from app.model_client import ModelClient

    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"location": "https://elsewhere.example"}, text="never-print-this-secret")

    with pytest.raises(ProviderError) as caught:
        asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(config(), "review", {}, Review))
    assert len(calls) == 1
    assert "never-print-this-secret" not in str(caught.value)


def test_large_output_stream_is_closed_before_all_bytes_are_read():
    from app.model_client import ModelClient

    class Stream(httpx.AsyncByteStream):
        reads = 0
        closed = False

        async def __aiter__(self):
            for _ in range(50):
                self.reads += 1
                yield b"x" * 65536

        async def aclose(self):
            self.closed = True

    stream = Stream()
    with pytest.raises(ProviderError):
        asyncio.run(ModelClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=stream))).complete(
            config(), "review", {}, Review))
    assert stream.reads <= 5 and stream.closed


def test_total_model_deadline_closes_stream(monkeypatch):
    from app import model_client

    class SlowStream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            await asyncio.sleep(0.2)
            yield b" "

        async def aclose(self):
            self.closed = True

    stream = SlowStream()
    monkeypatch.setattr(model_client, "REQUEST_TIMEOUT", 0.02)
    client = model_client.ModelClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=stream)))
    with pytest.raises(ProviderError, match="超时"):
        asyncio.run(client.complete(config(), "review", {}, Review))
    assert stream.closed


def test_schema_error_has_safe_field_diagnostics_without_remote_values():
    from app.model_client import ModelClient, ModelOutputError

    bad = json.dumps({"verdict": "pass", "issues": "never-print-this-secret", "never-print-this-secret": "private material"})
    with pytest.raises(ModelOutputError) as caught:
        asyncio.run(ModelClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=response(bad)))).complete(
            config(), "review", {}, Review))
    diagnostics = caught.value.diagnostic
    assert diagnostics["category"] == "schema"
    assert any(field["path"] == "/issues" and field["type"] == "list_type" for field in diagnostics["fields"])
    assert "never-print-this-secret" not in json.dumps(diagnostics)
    assert "private material" not in json.dumps(diagnostics)


def test_schema_exposes_required_summary_id_and_request_explains_format():
    from app.generation_models import Draft
    from app.model_client import ModelClient

    schema = Draft.model_json_schema()
    assert any(definition.get("properties", {}).get("id", {}).get("const") == "__summary" for definition in schema["$defs"].values())

    def handler(request):
        body = json.loads(request.content)
        context = json.loads(body["messages"][1]["content"])
        assert context["format_examples"][0]["sections"][0]["items"][0]["fact_ids"] == ["e1"]
        assert "__summary" in body["messages"][0]["content"]
        return httpx.Response(200, json=response('{"sections":[{"id":"s1","title":"项目经历","items":[{"id":"i1","text":"原文陈述","fact_ids":["e1"]}]}]}'))

    asyncio.run(ModelClient(transport=httpx.MockTransport(handler)).complete(config(), "draft", {"evidence": [{"id": "e1", "text": "原文陈述"}]}, Draft))


def test_duplicate_ids_are_diagnosed_without_echoing_resume_text():
    from app.generation_models import Draft
    from app.model_client import ModelClient, ModelOutputError

    candidate = {"sections": [{"id": "s1", "title": "项目经历", "items": [
        {"id": "same", "text": "private resume text", "fact_ids": ["e1"]},
        {"id": "same", "text": "another private statement", "fact_ids": ["e1"]},
    ]}]}
    with pytest.raises(ModelOutputError) as caught:
        asyncio.run(ModelClient(transport=httpx.MockTransport(lambda r: httpx.Response(
            200, json=response(json.dumps(candidate))))).complete(config(), "draft", {}, Draft))
    assert caught.value.diagnostic["fields"][0]["rule"] == "unique_ids"
    assert "private" not in json.dumps(caught.value.diagnostic)


def test_review_format_examples_do_not_supply_a_canned_quality_verdict():
    from app.model_client import format_examples

    assert format_examples("review", {"evidence": [{"id": "e1"}]}) == []
