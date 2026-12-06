"""Hangul pronunciation and Korean translation of foreign-language paragraphs (Claude API).

Only the recognised text is sent (never audio or video). Results are stored on the paragraphs
(pron, trans), so a paragraph that already has them is not sent again.
"""
from __future__ import annotations

import json
from typing import Any, Callable

from .model import LANG_NAMES, MAIN_LANG, Paragraph

BATCH = 25

SYSTEM = """당신은 한국 방송 편집팀의 통번역가입니다. 영상 원본의 음성 인식 결과(외국어 문단)를 받아
각 문단마다 두 가지를 만듭니다.

1. pronunciation: 원문을 소리 나는 대로 한글로 적은 것. 편집자가 영상을 들으며 따라 읽을 수 있어야 합니다.
   - 국립국어원 외래어 표기법을 기본으로 하되, 실제 들리는 발음에 가깝게 적습니다.
   - 영어: 단어 사이 띄어쓰기를 유지합니다. (예: "Thank you so much" -> "땡큐 소 머치")
   - 중국어: 한어병음 기준 중국어 표기법을 따르고 음절 사이는 붙여 적되 단어 단위로 띄웁니다. (예: "你好，我们开始吧" -> "니하오, 워먼 카이스 바")
   - 일본어: 일본어 표기법을 기준으로 하되 들리는 대로 적습니다. (예: "ありがとうございます" -> "아리가토 고자이마스")
   - 그 밖의 언어: 외래어 표기법이 있으면 따르고, 없으면 들리는 소리에 가장 가깝게 적습니다.
   - 원문의 문장부호(쉼표, 마침표, 물음표)는 같은 자리에 둡니다.
2. translation: 자연스러운 한국어 번역. 방송 자막처럼 간결하고 구어체로, 존댓말/반말은 원문의 어조를 따릅니다.
   고유명사는 한국에서 통용되는 표기를 씁니다.

음성 인식 결과라 오탈자나 잘못 들은 단어가 있을 수 있습니다. 앞뒤 문맥으로 의미를 짐작해 번역하되,
pronunciation은 주어진 원문 그대로를 소리 나는 대로 적습니다. 모든 id에 대해 빠짐없이 답합니다."""

SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "pronunciation": {"type": "string"},
                    "translation": {"type": "string"},
                },
                "required": ["id", "pronunciation", "translation"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


def needs_work(p: Paragraph) -> bool:
    return (not p.silence and bool(p.words) and p.lang not in (None, MAIN_LANG)
            and not (p.pron and p.trans))


def build_request(batch: list[Paragraph], context: dict[int, tuple[str, str]]) -> str:
    """User message: the paragraphs to annotate with one neighbour before/after for context."""
    lines = ["다음 문단들의 pronunciation과 translation을 만드세요.", ""]
    for p in batch:
        before, after = context.get(p.id, ("", ""))
        item: dict[str, Any] = {"id": p.id, "language": LANG_NAMES.get(p.lang or "", p.lang),
                                "text": p.text}
        if before:
            item["previous_context"] = before
        if after:
            item["next_context"] = after
        lines.append(json.dumps(item, ensure_ascii=False))
    return "\n".join(lines)


def parse_items(text: str) -> dict[int, tuple[str, str]]:
    data = json.loads(text)
    out: dict[int, tuple[str, str]] = {}
    for it in data.get("items", []):
        out[int(it["id"])] = (str(it.get("pronunciation", "")).strip(),
                              str(it.get("translation", "")).strip())
    return out


def _context(paras: list[Paragraph]) -> dict[int, tuple[str, str]]:
    talk = [p for p in paras if not p.silence and p.words]
    ctx: dict[int, tuple[str, str]] = {}
    for i, p in enumerate(talk):
        before = talk[i - 1].text if i > 0 and talk[i - 1].file == p.file else ""
        after = talk[i + 1].text if i + 1 < len(talk) and talk[i + 1].file == p.file else ""
        ctx[p.id] = (before[-300:], after[:300])
    return ctx


def call_claude(client, model: str, user: str) -> str:
    """One request; returns the JSON text. Raises RuntimeError (Korean) on a refusal/cut-off."""
    resp = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": "medium",
                       "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude가 이 문단들의 처리를 거절했습니다")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("응답이 너무 길어 잘렸습니다")
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def make_client(api_key: str):
    import anthropic  # lazy: the app runs without it (no pronunciation/translation)
    return anthropic.Anthropic(api_key=api_key, max_retries=4, timeout=300.0)


def error_text(exc: BaseException) -> str:
    try:
        import anthropic
    except ImportError:
        return str(exc)
    if isinstance(exc, anthropic.AuthenticationError):
        return "API 키가 올바르지 않습니다"
    if isinstance(exc, anthropic.PermissionDeniedError):
        return "API 키에 권한이 없습니다"
    if isinstance(exc, anthropic.RateLimitError):
        return "요청이 너무 많아 제한되었습니다. 잠시 후 다시 시도하세요"
    if isinstance(exc, anthropic.APIConnectionError):
        return "인터넷에 연결할 수 없습니다"
    if isinstance(exc, anthropic.APIStatusError):
        return f"Claude API 오류 ({exc.status_code}): {getattr(exc, 'message', exc)}"
    return str(exc) or type(exc).__name__


def annotate(paras: list[Paragraph], client, model: str,
             progress: Callable[[float], None] | None = None,
             saved: Callable[[], None] | None = None,
             call: Callable[[Any, str, str], str] = call_claude) -> list[str]:
    """Fill pron/trans of every foreign paragraph that lacks them. Returns Korean warnings.
    `saved()` is called after each batch so finished work survives a later failure."""
    todo = [p for p in paras if needs_work(p)]
    if not todo:
        return []
    ctx = _context(paras)
    warnings: list[str] = []
    done = 0
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        try:
            got = parse_items(call(client, model, build_request(batch, ctx)))
        except Exception as exc:  # noqa: BLE001 - report and keep the rest of the note
            msg = error_text(exc)
            warnings.append(f"발음·번역을 만들지 못한 문단 {len(batch)}개: {msg}")
            if "API 키" in msg or "인터넷" in msg:
                rest = len(todo) - i - len(batch)
                if rest:
                    warnings.append(f"나머지 문단 {rest}개도 건너뜁니다")
                break
            continue
        missing = 0
        for p in batch:
            if p.id in got and all(got[p.id]):
                p.pron, p.trans = got[p.id]
            else:
                missing += 1
        if missing:
            warnings.append(f"발음·번역 응답에서 빠진 문단 {missing}개")
        done += len(batch)
        if saved:
            saved()
        if progress:
            progress(done / len(todo))
    return warnings
