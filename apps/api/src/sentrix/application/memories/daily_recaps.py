"""Build a day's recap from valid photo observations, never from a previous recap."""

import json
import re
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from typing import Any, Protocol

from sentrix.domain.assistant.models import ChatMessage, ChatRole
from sentrix.domain.assistant.ports import ChatModel, StructuredChatModel

PROMPT = """你是每日照片回顾整理器。只能根据给定sources中的有效图片观察和事件关联总结。
旧事件摘要只能帮助组织，不得成为新增事实的唯一依据；优先核对原始caption/activity/ocr_text。
缺少观察的素材不提供视觉事实。只描述有记录的活动，不声称这是当天全部经历，不推断偏好、关系或心理。
保留时间的原始时区，不编造地点、姓名、日期；一天可能跨多个时区或地点。
只返回JSON：title（30字内）、summary（600字内）。不输出任何未给出的证据ID。"""


RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "daily_recap",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "summary": {"type": "string"}},
            "required": ["title", "summary"],
            "additionalProperties": False,
        },
    },
}


def parse_recap(raw: str) -> tuple[str, str]:
    text = raw.strip()
    try:
        begin, end = text.find("{"), text.rfind("}")
        parsed = json.loads(text[begin : end + 1] if begin >= 0 and end > begin else text)
    except json.JSONDecodeError:
        # Accept only the explicit two-field plain format; never repair arbitrary
        # quotes, infer missing content, or treat a truncated JSON body as valid.
        match = re.fullmatch(r"title:[ \t]*([^\n]+)\nsummary:[ \t]*(.+)", text, flags=re.DOTALL)
        if match is None:
            raise ValueError("invalid_recap_format") from None
        parsed = {"title": match[1], "summary": match[2]}
    if not isinstance(parsed, dict):
        raise ValueError("invalid_recap_object")
    title, summary = parsed.get("title"), parsed.get("summary")
    if not isinstance(title, str) or not title.strip() or not isinstance(summary, str) or not summary.strip():
        raise ValueError("empty_or_invalid_recap")
    return title.strip()[:30], summary.strip()[:600]


class RecapRepository(Protocol):
    def queue(self, scope_id: str) -> int: ...
    def pending(self, scope_id: str) -> list[dict[str, Any]]: ...
    def start(self, job: dict[str, Any]) -> bool: ...
    def publish(self, job: dict[str, Any], title: str, summary: str, model: str) -> bool: ...
    def fail(self, job: dict[str, Any], error: str) -> None: ...


class BuildDailyRecaps:
    def __init__(
        self,
        repository: RecapRepository,
        model: ChatModel,
        *,
        generation_guard: Callable[[str], AbstractContextManager[None]] = lambda _: nullcontext(),
    ) -> None:
        self.repo = repository
        self.model = model
        self.guard = generation_guard

    def _summarize(self, evidence: dict[str, Any], job: dict[str, Any]) -> tuple[str, str]:
        started = time.perf_counter()
        messages = (
            ChatMessage(role=ChatRole.SYSTEM, content=PROMPT),
            ChatMessage(role=ChatRole.USER, content=json.dumps(evidence, ensure_ascii=False)),
        )
        for attempt in range(2):
            reply = (
                self.model.complete_structured(messages, (), response_format=RESPONSE_FORMAT)
                if isinstance(self.model, StructuredChatModel)
                else self.model.complete(messages, ())
            )
            record = getattr(self.repo, "record_call", None)
            if record is not None:
                record(job, messages, reply, time.perf_counter() - started)
            try:
                if reply.finish_reason == "length":
                    raise ValueError("truncated_recap")
                return parse_recap(reply.content)
            except ValueError:
                if attempt:
                    raise
                # Regenerate from the same authoritative evidence, not the malformed
                # output. This format retry is bounded and audited separately.
                messages = (
                    ChatMessage(
                        role=ChatRole.SYSTEM,
                        content=PROMPT + "\n上次格式无效。必须返回含 title 和 summary 两个字符串的合法JSON，"
                        "正文引号须转义。",
                    ),
                    messages[1],
                )
                started = time.perf_counter()
        raise ValueError("invalid_recap_format")

    def _generate(self, evidence: dict[str, Any], job: dict[str, Any]) -> tuple[str, str]:
        # Keep every source in the persisted snapshot. Bound each model request by
        # batching, rather than silently omitting the last photos of a busy day.
        sources = [
            {
                k: s[k]
                for k in (
                    "asset_id",
                    "observation_id",
                    "captured_at",
                    "caption",
                    "activity",
                    "place",
                    "ocr_text",
                )
            }
            for s in evidence["sources"]
            if s.get("caption")
        ]
        while True:
            groups: list[list[dict[str, Any]]] = []
            current: list[dict[str, Any]] = []
            size = 0
            for source in sources:
                length = len(json.dumps(source, ensure_ascii=False))
                if length > 5500:
                    raise ValueError("single_photo_evidence_exceeds_recap_budget")
                if current and size + length > 6000:
                    groups.append(current)
                    current, size = [], 0
                current.append(source)
                size += length
            if current:
                groups.append(current)
            if len(groups) == 1:
                return self._summarize({"local_date": evidence["local_date"], "sources": groups[0]}, job)
            reduced = []
            for group in groups:
                title, summary = self._summarize(
                    {"local_date": evidence["local_date"], "sources": group}, job
                )
                reduced.append({"caption": summary, "title": title, "kind": "intermediate_derived_recap"})
            sources = reduced

    def execute(self, scope_id: str, *, queue: bool = True) -> dict[str, int]:
        if queue:
            self.repo.queue(scope_id)
        done = failed = 0
        for job in self.repo.pending(scope_id):
            if not self.repo.start(job):
                continue
            try:
                with self.guard(scope_id):
                    evidence = json.loads(job["evidence_json"])
                    if not any(s.get("caption") for s in evidence["sources"]):
                        raise ValueError("no_valid_caption_evidence")
                    title, summary = self._generate(evidence, job)
                    if not self.repo.publish(job, title, summary, "daily_recap"):
                        raise ValueError("recap_evidence_changed")
                    done += 1
            except Exception as error:
                self.repo.fail(job, str(error))
                failed += 1
        return {"completed": done, "failed": failed}
