import json

import pytest

try:  # the anthropic SDK's HTTP library
    import httpx2 as httpx
except ImportError:  # older SDKs
    import httpx

from previewnote import korean
from previewnote.model import Paragraph
from tests.helpers import sample_data, words


def foreign(n):
    return [Paragraph(100 + i, 0, i, i + 1, "1:1", "en", words(f"hello number{i}", i)) for i in range(n)]


def answer(ids):
    return json.dumps({"items": [{"id": i, "pronunciation": f"헬로 {i}", "translation": f"안녕 {i}"}
                                 for i in ids]})


def test_needs_work_and_request():
    paras = sample_data().paragraphs
    assert [p.id for p in paras if korean.needs_work(p)] == []  # #3 already has both
    paras[2].trans = ""
    assert [p.id for p in paras if korean.needs_work(p)] == [3]
    req = korean.build_request([paras[2]], korean._context(paras))
    item = json.loads(req.splitlines()[-1])
    assert item["id"] == 3 and item["language"] == "영어"
    assert item["previous_context"].startswith("안녕하세요") and item["next_context"].startswith("그럼")


def test_annotate_batches_and_saves():
    paras = foreign(korean.BATCH + 3)
    calls, saves, prog = [], [], []

    def call(client, model, user):
        ids = [json.loads(l)["id"] for l in user.splitlines()[2:]]
        calls.append(ids)
        return answer(ids[:-1] if len(calls) == 2 else ids)  # second batch misses one

    w = korean.annotate(paras, None, "m", progress=prog.append, saved=lambda: saves.append(1), call=call)
    assert [len(c) for c in calls] == [korean.BATCH, 3]
    assert paras[0].pron == "헬로 100" and paras[0].trans == "안녕 100"
    assert paras[-1].pron is None or paras[-1].pron == ""
    assert len(saves) == 2 and prog[-1] == 1.0
    assert any("빠진 문단 1개" in x for x in w)


def test_annotate_stops_on_connection_error():
    paras = foreign(korean.BATCH * 2)
    import anthropic
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def call(client, model, user):
        raise anthropic.APIConnectionError(request=req)

    w = korean.annotate(paras, None, "m", call=call)
    assert "인터넷" in w[0] and "나머지 문단 25개" in w[1]


def test_call_claude_request_shape():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["beta"] = request.headers.get("anthropic-beta", "")
        return httpx.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": answer([1])}],
            "stop_reason": "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1}})

    import anthropic
    client = anthropic.Anthropic(api_key="test", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    out = korean.call_claude(client, "claude-opus-5-5", "hi")
    assert korean.parse_items(out) == {1: ("헬로 1", "안녕 1")}
    b = seen["body"]
    assert b["model"] == "claude-opus-5-5" and b["fallbacks"] == "default"
    assert b["output_config"]["format"]["type"] == "json_schema"
    assert "server-side-fallback-2026-07-01" in seen["beta"]


def test_refusal_raises():
    class R:
        stop_reason = "refusal"
        content = []

    class C:
        class beta:
            class messages:
                @staticmethod
                def create(**kw):
                    return R()

    with pytest.raises(RuntimeError, match="거절"):
        korean.call_claude(C, "m", "x")


def test_error_text_auth():
    import anthropic
    resp = httpx.Response(401, request=httpx.Request("POST", "https://x"))
    assert korean.error_text(anthropic.AuthenticationError("bad", response=resp, body=None)) == "API 키가 올바르지 않습니다"
