"""Context Builder: assemble a token-budgeted prompt context.

Priority order (highest first):
1. project instructions
2. project description
3. conversation history (last N messages, newest-first fill)
4. retrieved memory chunks (only when the task query is meaningful)
5. user prefs (display identity only; the users table has no prefs column)

Greedy fill: segments are accepted in priority order while they fit the
``budget_tokens`` budget; the rest land in ``excluded`` with a reason.
Token estimate everywhere: ``len(text) // 4``.

Retrieved content is untrusted: it is wrapped in
``<untrusted_document name="...">...</untrusted_document>`` and control
characters are stripped. Org/project isolation is enforced at the SQL
level via :mod:`app.services.retrieval`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.retrieval import estimate_tokens, search

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

HISTORY_MESSAGE_LIMIT = 20


_WRAPPER_TAG_RE = re.compile(r"</?\s*untrusted_document\b[^>]*>", re.IGNORECASE)


def sanitize_untrusted(text: str, name: str) -> str:
    """Strip control chars and wrap retrieved text as an untrusted document."""
    clean = _CONTROL_RE.sub("", text or "")
    # V4-009: neutralize opening/closing wrapper tags in ANY case/spacing so
    # retrieved content can never break out of (or forge) the wrapper.
    clean = _WRAPPER_TAG_RE.sub(lambda m: m.group(0).replace("<", "<\\"), clean)
    safe_name = _CONTROL_RE.sub("", name or "document").replace('"', "").replace(">", "").replace("<", "")
    safe_name = safe_name.strip() or "document"
    return '<untrusted_document name="' + safe_name + '">' + clean + "</untrusted_document>"


@dataclass
class ContextBundle:
    text: str
    segments: list[dict] = field(default_factory=list)
    tokens_used: int = 0
    excluded: list[dict] = field(default_factory=list)
    memory_used: bool = False


def _segment(kind: str, text: str) -> dict:
    return {"kind": kind, "text": text, "tokens": estimate_tokens(text)}


def _user_prefs_text(user: Any) -> str:
    if user is None:
        return ""
    parts: list[str] = []
    full_name = getattr(user, "full_name", None)
    email = getattr(user, "email", None)
    if full_name:
        parts.append("User: %s" % str(full_name))
    elif email:
        parts.append("User: %s" % str(email))
    for attr in ("preferences", "prefs", "settings"):
        extra = getattr(user, attr, None)
        if isinstance(extra, dict) and extra:
            for key in sorted(extra):
                parts.append("%s: %s" % (key, extra[key]))
        elif isinstance(extra, str) and extra.strip():
            parts.append(extra.strip())
    return "\n".join(parts)


class ContextBuilder:
    @staticmethod
    def build(
        db,
        *,
        user,
        task: str,
        budget_tokens: int = 3000,
        project_id: int | None = None,
        conversation_id: int | None = None,
        include_retrieval: bool = True,
    ) -> ContextBundle:
        from app.models import Conversation, Message, Project

        budget = max(0, int(budget_tokens))
        ordered: list[dict] = []  # accepted segments in priority order
        excluded: list[dict] = []

        def _try_add(kind: str, text: str, reason_if_skipped: str = "budget_exceeded") -> None:
            seg = _segment(kind, text)
            used = sum(s["tokens"] for s in ordered)
            if seg["tokens"] + used <= budget:
                ordered.append(seg)
            else:
                excluded.append(
                    {"kind": kind, "tokens": seg["tokens"], "reason": reason_if_skipped}
                )

        # -- 1. project instructions / description (tenant-scoped lookup) --
        project = None
        if project_id is not None:
            user_org = getattr(user, "organization_id", None)
            q = db.query(Project).filter(Project.id == project_id)
            if user_org is not None:
                q = q.filter(Project.organization_id == user_org)
            else:
                q = q.filter(False)
            project = q.first()
        if project is not None:
            if project.instructions:
                _try_add("project_instructions", str(project.instructions))
            if project.description:
                _try_add("project_description", str(project.description))

        # -- 2. conversation history: newest-first fill, chronological render --
        history_selected: list[dict] = []
        if conversation_id is not None:
            user_org = getattr(user, "organization_id", None)
            cq = db.query(Conversation).filter(Conversation.id == conversation_id)
            if user_org is not None:
                cq = cq.filter(Conversation.organization_id == user_org)
            else:
                cq = cq.filter(False)
            conv = cq.first()
            if conv is not None and (project_id is None or conv.project_id in (None, project_id)):
                msgs = (
                    db.query(Message)
                    .filter(Message.conversation_id == conv.id)
                    .order_by(Message.id.desc())
                    .limit(HISTORY_MESSAGE_LIMIT)
                    .all()
                )
                used_now = sum(s["tokens"] for s in ordered)
                remaining = budget - used_now
                picked: list[dict] = []
                for m in msgs:  # newest first: keep the freshest under budget
                    body = "%s: %s" % (getattr(m, "role", "message"), (m.content or ""))
                    cost = estimate_tokens(body)
                    if cost <= remaining:
                        picked.append({"kind": "history", "text": body, "tokens": cost})
                        remaining -= cost
                    else:
                        excluded.append({"kind": "history", "tokens": cost, "reason": "budget_exceeded"})
                picked.reverse()  # render oldest -> newest
                history_selected = picked
                ordered.extend(picked)

        # -- 3. retrieved memory chunks (meaningful queries only) --
        memory_used = False
        if include_retrieval and task and sum(1 for c in task if c.isalnum()) >= 3:
            user_org = getattr(user, "organization_id", None)
            if user_org is not None:
                try:
                    hits = search(
                        db, task, int(user_org), project_id=project_id, k=8, min_score=0.15
                    )
                except Exception:
                    hits = []
                for h in hits:
                    wrapped = sanitize_untrusted(h.get("text", ""), h.get("name", "document"))
                    seg = {
                        "kind": "memory",
                        "text": wrapped,
                        "tokens": estimate_tokens(wrapped),
                        "chunk_id": h.get("chunk_id"),
                        "document_id": h.get("document_id"),
                        "score": h.get("score"),
                    }
                    used = sum(s["tokens"] for s in ordered)
                    if seg["tokens"] + used <= budget:
                        ordered.append(seg)
                        memory_used = True
                    else:
                        excluded.append(
                            {
                                "kind": "memory",
                                "tokens": seg["tokens"],
                                "reason": "budget_exceeded",
                            }
                        )
        elif include_retrieval:
            excluded.append({"kind": "memory", "tokens": 0, "reason": "query_not_meaningful"})

        # -- 4. user prefs (lowest priority) --
        prefs_text = _user_prefs_text(user)
        if prefs_text:
            _try_add("user_prefs", prefs_text)

        tokens_used = sum(s["tokens"] for s in ordered)
        lines: list[str] = []
        if task:
            lines.append("Task: %s" % task)
        for seg in ordered:
            lines.append(seg["text"])
        return ContextBundle(
            text="\n\n".join(lines),
            segments=ordered,
            tokens_used=tokens_used,
            excluded=excluded,
            memory_used=memory_used,
        )


__all__ = [
    "HISTORY_MESSAGE_LIMIT",
    "ContextBuilder",
    "ContextBundle",
    "sanitize_untrusted",
]
