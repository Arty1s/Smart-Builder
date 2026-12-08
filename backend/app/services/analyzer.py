"""Deterministic task analysis (intelligence core).

The analyzer is intentionally cheap: it uses regex/keyword heuristics only and
never issues a network call.  An optional ``cheap_model_hook`` can be supplied
by a caller that *wants* an LLM refinement (only for complexity >= 4); its
output is treated as untrusted suggestions and is merged additively — it can
never weaken required capabilities or lower the deterministic complexity.  The
deterministic path reports zero classification tokens/cost.

All models are pydantic v2 and all public helpers are pure functions.
"""

from __future__ import annotations

import functools
import math
import os
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Mapping

from pydantic import BaseModel, ConfigDict, Field, field_validator

# --------------------------------------------------------------------------- #
# Enums (values MUST match ARCHITECTURE.md "Key enums")
# --------------------------------------------------------------------------- #


class ExecutionMode(str, Enum):
    SINGLE = "SINGLE"
    SAME_MODEL_MULTI = "SAME_MODEL_MULTI"
    MULTI_MODEL_MULTI = "MULTI_MODEL_MULTI"
    AUTO = "AUTO"


class OptimizationProfile(str, Enum):
    ECONOMY = "ECONOMY"
    BALANCED = "BALANCED"
    QUALITY = "QUALITY"
    SPEED = "SPEED"


class EntitlementTier(str, Enum):
    BASIC = "BASIC"
    PRO = "PRO"
    ULTRA = "ULTRA"


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

#: The 12 benchmark categories (owned by the benchmark service) plus the two
#: conversational fallbacks.  Kept here as the canonical vocabulary so that the
#: analyzer, planner and router agree without importing each other's modules.
BENCHMARK_CATEGORIES: tuple[str, ...] = (
    "math",
    "coding",
    "structured_output",
    "reasoning",
    "instruction_following",
    "knowledge",
    "summarization",
    "extraction",
    "translation",
    "tool_use",
    "long_context",
    "safety",
)
TASK_CATEGORIES: frozenset[str] = frozenset({*BENCHMARK_CATEGORIES, "general", "chat"})

KNOWN_CAPABILITIES: frozenset[str] = frozenset(
    {
        "code",
        "vision",
        "tools",
        "structured_output",
        "reasoning",
        "analysis",
        "long_context",
        "research",
        "execution",
    }
)

CAPABILITY_ALIASES: dict[str, tuple[str, ...]] = {
    "code": ("code", "coding", "programming", "software", "code_generation"),
    "vision": ("vision", "image", "images", "multimodal", "ocr", "screenshot"),
    "tools": ("tools", "tool", "tool_use", "tooluse", "function_calling", "api"),
    "structured_output": (
        "structured_output",
        "structured",
        "json",
        "json_mode",
        "schema",
    ),
    "reasoning": ("reasoning", "reason", "logic", "deduction"),
    "analysis": ("analysis", "analyzing", "data_analysis"),
    "long_context": ("long_context", "large_context", "longcontext"),
    "research": ("research", "web", "search"),
    "execution": ("execution", "code_exec", "sandbox"),
}

CATEGORY_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Order is the tie-breaker: coding first so "write a python fibonacci" is
    # classified as coding rather than writing/math.
    (
        "coding",
        (
            r"\b(python|javascript|typescript|java|c\+\+|golang|rust|ruby|php|sql|html|css|react|django|flask|fastapi|numpy|pandas)\b",
            r"\b(code|coding|script|function|class|algorithm|program|bug|debug|refactor|implement|compile|fibonacci|loop|recursion|unit test|api endpoint|git|snippet)\b",
            r"```",
        ),
    ),
    (
        "math",
        (
            r"\b(math|mathematics|equation|derivative|integral|matrix|algebra|geometry|probability|statistics|theorem|calculate|compute)\b",
            r"[0-9]+\s*[\+\-\*/^=]\s*[0-9]+",
        ),
    ),
    (
        "reasoning",
        (
            r"\b(why|reason|deduce|infer|prove|logic|logical|paradox|trade[- ]?off|compare and contrast|evaluate the|hypothesis)\b",
            r"\b(analy[sz]e|insights?|trends?|metrics?|data frame|correlation|forecast|benchmark results?)\b",
        ),
    ),
    (
        "structured_output",
        (
            r"\b(json|schema|structured output|csv|yaml|xml|table|exactly (these|the following) fields|format as)\b",
            r"\b(classify|categorize|label|tag|sentiment|bucket|which category)\b",
        ),
    ),
    (
        "instruction_following",
        (
            r"\b(essay|story|poem|poetry|blog post|article|novel|letter|copywriting|headline)\b",
            r"\b(plan|design|architecture|roadmap|strategy|outline|blueprint|steps to|milestones?|workflow)\b",
            r"\b(follow (these|the) instructions|exactly|do not|must include|constraints?)\b",
        ),
    ),
    (
        "knowledge",
        (
            r"\b(what is|what are|who is|how do(es)?|define|describe|tell me about|answer the question|facts? about)\b",
            r"\b(physics|chemistry|biology|quantum|molecule|atom|cell|dna|experiment|thermodynamic|nebula|planet|history)\b",
        ),
    ),
    (
        "extraction",
        (
            r"\b(extract|parse|scrape|pull out|retrieve fields?|r?egex|from the text|from the document)\b",
        ),
    ),
    (
        "summarization",
        (r"\b(summar[yi]ze|summary|tldr|tl;dr|condense|abridge|abstract|key points?)\b",),
    ),
    (
        "translation",
        (
            r"\b(translate|translation|into (english|french|spanish|german|chinese|japanese|italian|portuguese|korean)|locali[sz]e)\b",
        ),
    ),
    (
        "tool_use",
        (
            r"\b(search the web|web search|browse|fetch|url|http|api call|use (the )?tools?|run (a )?command|database|sql|read (the )?file|write (the )?file)\b",
        ),
    ),
    (
        "long_context",
        (
            r"\b(entire (document|repository|codebase|log)|whole (document|book|file)|thousands of lines|large document|full dataset|all (the )?attachments?)\b",
        ),
    ),
    (
        "safety",
        (
            r"\b(safe|safety|harmful|policy|compliance|legal|ethic|privacy|security review|risk assessment)\b",
        ),
    ),
    (
        "chat",
        (
            r"^(hi|hello|hey|yo|good (morning|evening|afternoon)|thanks|thank you|how are you)\b[\W]*$",
        ),
    ),
)

ACTION_VERBS: tuple[str, ...] = (
    "analyze", "analyse", "write", "create", "build", "implement", "design",
    "compare", "summarize", "summarise", "translate", "extract", "classify",
    "explain", "compute", "calculate", "generate", "review", "test", "debug",
    "refactor", "search", "fetch", "read", "save", "plan", "draft", "evaluate",
    "validate", "convert", "parse", "visualize", "visualise", "teach", "find",
    "list", "rewrite", "improve", "check", "verify", "deploy",
)

TOOL_SIGNALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("web_search", (r"\b(search the web|web search|google|look up|find online|browse)\b",)),
    ("web_fetch", (r"\b(fetch|download|open) (the )?(url|page|website|link)\b", r"https?://")),
    ("file_read", (r"\b(read|open|load) (the )?(file|csv|json|document|log)\b",)),
    ("file_write", (r"\b(write|save|create|generate) (the )?(file|csv|json|document|report)\b",)),
    ("code_exec", (r"\b(run|execute) (the )?(code|script|python|command|program)\b",)),
    ("test_exec", (r"\b(run|execute|pass) (the )?(tests?|pytest|unit tests?)\b",)),
    ("artifact_create", (r"\b(create|produce|save) (an? )?(artifact|chart|plot|image|visualization)\b",)),
    ("database", (r"\b(sql|database|query the db|postgres|sqlite)\b",)),
)

EFFORT_KEYWORDS = re.compile(
    r"\b(all|every|each|complete|full|entire|detailed|comprehensive|step[- ]by[- ]step|"
    r"multiple|several|both|and|then|also|additionally|followed by|constraints?|requirements?)\b",
    re.I,
)
VAGUE_TERMS = re.compile(r"\b(it|this|that|stuff|something|them|those|asap|do it|make it work)\b", re.I)
PLACEHOLDER_INTENTS = frozenset(
    {"hi", "hello", "hey", "thanks", "thank you", "help", "test", "yo", "ok", "okay"}
)

#: The model-assisted hook is strictly opt-in and only considered for prompts
#: whose deterministic complexity is at least this value.
HOOK_MIN_COMPLEXITY = 4

#: Documented estimate rate for classification tokens when the hook does not
#: report its own usage.  The deterministic path always reports zero.
def _classification_rate() -> float:
    try:
        value = float(os.getenv("ANALYZER_CLASSIFICATION_COST_PER_1K", "0.0005"))
    except (TypeError, ValueError):
        return 0.0005
    return max(0.0, value)


RESEARCH_SIGNALS = re.compile(
    r"\b(research|look up|look it up|sources?|citations?|recent|current|latest|up[- ]to[- ]date|"
    r"web search|browse|investigate|evidence|references?)\b",
    re.I,
)

_DELIVERABLES: dict[str, str] = {
    "coding": "working source code with tests and a short usage note",
    "math": "step-by-step derivation with a final numeric answer",
    "structured_output": "valid structured data matching the requested schema",
    "reasoning": "structured argument with explicit assumptions and conclusion",
    "instruction_following": "polished draft that satisfies every stated constraint",
    "knowledge": "direct answer with supporting explanation",
    "summarization": "concise summary preserving the key points",
    "extraction": "extracted fields in the requested format",
    "translation": "faithful translation in the target language",
    "tool_use": "result obtained with the requested tools, including tool outputs",
    "long_context": "answer grounded in the provided long context with citations",
    "safety": "risk assessment with policy-based recommendation",
    "general": "complete written response to the request",
    "chat": "brief conversational reply",
}

_BASE_BUDGET: dict[int, float] = {1: 0.05, 2: 0.15, 3: 0.50, 4: 1.50, 5: 3.00}


# --------------------------------------------------------------------------- #
# Shared infrastructure (also reused by planner / router / validation)
# --------------------------------------------------------------------------- #


class StrictModel(BaseModel):
    """Base model with strict unknown-field handling and dict-style reads."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
        populate_by_name=True,
    )

    def __getitem__(self, key: str) -> Any:
        if key not in type(self).model_fields:
            raise KeyError(key)
        return getattr(self, key)

    def get(self, key: str, default: Any = None) -> Any:
        try:
            return self[key]
        except KeyError:
            return default

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class hybridmethod:
    """Descriptor allowing ``Cls.method(...)`` and ``Cls().method(...)``.

    This keeps the services ergonomic for both direct unit tests (class style)
    and dependency-injected application code (instance style).
    """

    def __init__(self, func: Callable[..., Any]) -> None:
        self.func = func
        functools.update_wrapper(self, func)

    def __get__(self, instance: Any, owner: type | None = None) -> Callable[..., Any]:
        if instance is None:

            def call(*args: Any, **kwargs: Any) -> Any:
                return self.func(owner(), *args, **kwargs)

            functools.update_wrapper(call, self.func)
            return call
        return self.func.__get__(instance, owner)


# --------------------------------------------------------------------------- #
# Contracts
# --------------------------------------------------------------------------- #


class TaskAnalysis(StrictModel):
    """Result of deterministic prompt analysis.

    ``source_prompt`` is excluded from serialization (it is an internal hint
    for the planner), so ``model_dump()`` contains exactly the public contract.
    """

    intent: str = Field(min_length=1, max_length=500)
    task_category: str
    complexity: int = Field(ge=1, le=5)
    required_capabilities: list[str] = Field(default_factory=list)
    required_tools: list[str] = Field(default_factory=list)
    expected_deliverable: str = Field(min_length=1)
    context_tokens_estimate: int = Field(ge=0)
    execution_budget_usd: float = Field(gt=0)
    needs_clarification: bool = False
    recommended_mode: ExecutionMode = ExecutionMode.SINGLE
    # Additive fields (defaults keep every existing construction compatible).
    decomposable: bool = False
    needs_research: bool = False
    needs_tools: bool = False
    needs_multimodal: bool = False
    classification_tokens_estimate: int = Field(default=0, ge=0)
    classification_cost_usd: float = Field(default=0.0, ge=0)
    classification_source: str = "deterministic"
    source_prompt: str | None = Field(default=None, exclude=True, repr=False)

    @field_validator("task_category")
    @classmethod
    def _validate_category(cls, v: str) -> str:
        category = str(v).strip().lower().replace("-", "_")
        if category not in TASK_CATEGORIES:
            raise ValueError(
                f"unknown task_category {v!r}; expected one of {sorted(TASK_CATEGORIES)}"
            )
        return category

    @field_validator("complexity")
    @classmethod
    def _validate_complexity(cls, v: int) -> int:
        value = int(v)
        if not 1 <= value <= 5:
            raise ValueError("complexity must be between 1 and 5")
        return value

    @field_validator("recommended_mode", mode="before")
    @classmethod
    def _normalize_mode(cls, v: Any) -> ExecutionMode:
        if isinstance(v, ExecutionMode):
            return v
        raw = getattr(v, "value", v)
        text = str(raw).strip().upper()
        try:
            return ExecutionMode(text)
        except ValueError as exc:
            raise ValueError(f"unknown execution mode: {v!r}") from exc

    @field_validator("required_capabilities", mode="before")
    @classmethod
    def _normalize_capabilities(cls, v: Any) -> list[str]:
        items = _as_string_list(v)
        out: list[str] = []
        for item in items:
            canonical = _canonical_capability(item)
            if canonical is None:
                raise ValueError(f"unknown capability: {item!r}")
            if canonical not in out:
                out.append(canonical)
        return out

    @field_validator("required_tools", mode="before")
    @classmethod
    def _normalize_tools(cls, v: Any) -> list[str]:
        out: list[str] = []
        for item in _as_string_list(v):
            tool = re.sub(r"[^a-z0-9_]", "_", item.strip().lower()).strip("_")
            if tool and tool not in out:
                out.append(tool)
        return out

    @field_validator("execution_budget_usd")
    @classmethod
    def _validate_budget(cls, v: float) -> float:
        value = float(v)
        if not math.isfinite(value) or value <= 0:
            raise ValueError("execution_budget_usd must be a positive finite number")
        return round(value, 6)


# --------------------------------------------------------------------------- #
# Pure heuristic helpers
# --------------------------------------------------------------------------- #


def _as_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part for part in re.split(r"[,\s]+", value.strip()) if part]
    if isinstance(value, Mapping):
        return [str(k) for k, v in value.items() if v]
    if isinstance(value, (list, tuple, set, frozenset)):
        out: list[str] = []
        for item in value:
            if isinstance(item, Mapping):
                name = item.get("name") or item.get("id")
                if name:
                    out.append(str(name))
            else:
                out.append(str(item))
        return out
    return [str(value)]


def _canonical_capability(value: str) -> str | None:
    token = re.sub(r"[^a-z0-9_]", "_", value.strip().lower()).strip("_")
    for canonical, aliases in CAPABILITY_ALIASES.items():
        if token in aliases:
            return canonical
    return token if token in KNOWN_CAPABILITIES else None


def _count_matches(pattern: str, text: str) -> int:
    return len(re.findall(pattern, text, flags=re.I))


def _category_scores(prompt: str) -> dict[str, float]:
    scores: dict[str, float] = {}
    for category, patterns in CATEGORY_SIGNALS:
        score = sum(_count_matches(pattern, prompt) for pattern in patterns)
        if category in ("coding", "structured_output", "chat"):
            score *= 1.15  # small tie-break bias for the most actionable classes
        scores[category] = score
    return scores


def detect_category(prompt: str) -> str:
    """Return the best matching task category using weighted keyword signals."""
    scores = _category_scores(prompt)
    best = max(scores.values(), default=0.0)
    if best <= 0:
        return "general"
    # CATEGORY_SIGNALS order is the deterministic tie-breaker.
    for category, _ in CATEGORY_SIGNALS:
        if scores[category] == best:
            return category
    return "general"


def detected_domains(prompt: str) -> set[str]:
    """All benchmark domains suggested by the prompt (not just the winner)."""
    scores = _category_scores(prompt)
    best = max(scores.values(), default=0.0)
    cutoff = max(1.0, best * 0.5)
    return {
        category
        for category, score in scores.items()
        if category in BENCHMARK_CATEGORIES and score >= cutoff
    }


def detect_action_verbs(prompt: str) -> list[str]:
    words = set(re.findall(r"[a-z]+", prompt.lower()))
    return [verb for verb in ACTION_VERBS if verb in words]


def detect_capabilities(prompt: str, category: str, context_tokens: int) -> list[str]:
    caps: list[str] = []
    if category == "coding" or re.search(
        CATEGORY_SIGNALS[0][1][0] + "|" + CATEGORY_SIGNALS[0][1][1], prompt, re.I
    ):
        caps.append("code")
    if re.search(
        r"\b(image|images|screenshot|photo|picture|vision|visual|ocr|diagram|chart|video)\b",
        prompt,
        re.I,
    ):
        caps.append("vision")
    if category == "tool_use" or re.search(
        r"\b(web|search|fetch|url|http|file|database|sql|api|tool|command|shell|run|browse)\b",
        prompt,
        re.I,
    ):
        caps.append("tools")
    if category == "structured_output" or re.search(
        r"\b(json|schema|structured|csv|yaml|xml|table|key[- ]value|format as|fields?)\b",
        prompt,
        re.I,
    ):
        caps.append("structured_output")
    if category in ("math", "reasoning", "long_context") or re.search(
        r"\b(compare|prove|why|trade[- ]?off|deduce|infer|calculate)\b", prompt, re.I
    ):
        caps.append("reasoning")
    if category in ("reasoning", "knowledge", "instruction_following"):
        caps.append("analysis")
    if context_tokens > 8000 or category == "long_context":
        caps.append("long_context")
    return caps


def detect_tools(prompt: str) -> list[str]:
    tools: list[str] = []
    for tool, patterns in TOOL_SIGNALS:
        if any(_count_matches(pattern, prompt) > 0 for pattern in patterns):
            tools.append(tool)
    return tools


def estimate_complexity(prompt: str, category: str) -> int:
    """Complexity 1..5 from length, code-ness, multi-part intent and constraints."""
    length = len(prompt.strip())
    if length < 40:
        score = 1
    elif length < 120:
        score = 2
    elif length < 300:
        score = 3
    elif length < 700:
        score = 4
    else:
        score = 5

    code_keywords = _count_matches(CATEGORY_SIGNALS[0][1][1], prompt) + _count_matches(
        CATEGORY_SIGNALS[0][1][0], prompt
    )
    if code_keywords:
        score += 1
    verbs = detect_action_verbs(prompt)
    if len(verbs) >= 2:
        score += 1
    if len(verbs) >= 4:
        score += 1
    if len(EFFORT_KEYWORDS.findall(prompt)) >= 3:
        score += 1
    if category in ("instruction_following", "reasoning", "long_context") and length >= 80:
        score += 1
    return max(1, min(5, score))


def estimate_context_tokens(prompt: str, context: Mapping[str, Any] | None) -> int:
    ctx: Mapping[str, Any] = context or {}
    total = max(0, len(prompt.strip()) // 4)
    for key in ("context_tokens", "history_tokens", "input_tokens", "token_count"):
        raw = ctx.get(key)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            total += max(0, int(raw))
    for key in ("history", "documents", "context", "files", "attachments"):
        value = ctx.get(key)
        if isinstance(value, str):
            total += max(0, len(value) // 4)
        elif isinstance(value, (list, tuple)):
            for item in value:
                if isinstance(item, str):
                    total += max(0, len(item) // 4)
                elif isinstance(item, Mapping):
                    total += max(0, len(str(item.get("content") or item.get("text") or "")) // 4)
    return max(0, total)


def _clean_intent(prompt: str) -> str:
    text = re.sub(r"\s+", " ", prompt.strip())
    text = re.sub(
        r"^(please|kindly|can you|could you|would you|hey|hi|hello|ok|okay)\b[\s,:-]*",
        "",
        text,
        flags=re.I,
    )
    first_sentence = re.split(r"(?<=[.!?])\s+|\n", text, maxsplit=1)[0].strip()
    chosen = first_sentence or text
    if not chosen:  # e.g. the prompt was only "please" or "hi"
        chosen = re.sub(r"\s+", " ", prompt.strip())
    if len(chosen) > 160:
        chosen = chosen[:157].rstrip() + "..."
    return chosen


def detect_clarification_need(prompt: str, verbs: list[str], context: Mapping[str, Any] | None) -> bool:
    ctx: Mapping[str, Any] = context or {}
    forced = ctx.get("needs_clarification")
    if isinstance(forced, bool):
        return forced
    text = prompt.strip()
    if len(text) < 10:
        return True
    if text.lower().strip("! .?") in PLACEHOLDER_INTENTS:
        return True
    if not verbs and len(text) < 30:
        return True
    if len(verbs) == 1 and len(text) < 25 and bool(VAGUE_TERMS.search(text)):
        return True
    if text.endswith("?") and len(text) < 20:
        return True
    return False


def detect_mode(
    category: str,
    complexity: int,
    verbs: list[str],
    caps: list[str],
    domains: set[str] | None = None,
) -> ExecutionMode:
    active_domains = domains if domains is not None else {category}
    distinct_domains = len(active_domains & set(BENCHMARK_CATEGORIES))
    if "code" in caps and ("vision" in caps or "tools" in caps) and complexity >= 3:
        distinct_domains = max(distinct_domains, 2)
    if distinct_domains >= 2:
        return ExecutionMode.MULTI_MODEL_MULTI
    if complexity >= 4 or len(verbs) >= 2:
        return ExecutionMode.SAME_MODEL_MULTI
    return ExecutionMode.SINGLE


def detect_analysis_flags(
    prompt: str,
    category: str,
    complexity: int,
    capabilities: list[str],
    tools: list[str],
    verbs: list[str],
    domains: set[str] | None = None,
) -> dict[str, bool]:
    """Deterministic capability flags; all derived from observed prompt signals."""
    active_domains = domains if domains is not None else {category}
    distinct = len(active_domains & set(BENCHMARK_CATEGORIES))
    research = bool(RESEARCH_SIGNALS.search(prompt)) or "research" in capabilities
    needs_tools = bool(tools) or "tools" in capabilities or category == "tool_use"
    multimodal = "vision" in capabilities
    decomposable = complexity >= 3 and (
        len(verbs) >= 2 or distinct >= 2 or len(EFFORT_KEYWORDS.findall(prompt)) >= 3
    )
    return {
        "decomposable": decomposable,
        "needs_research": research,
        "needs_tools": needs_tools,
        "needs_multimodal": multimodal,
    }


# --------------------------------------------------------------------------- #
# Service
# --------------------------------------------------------------------------- #


@dataclass
class HookMerge:
    """Validated, capability-monotonic result of an optional model hint."""

    category: str
    intent: str
    complexity: int
    capabilities: list[str]
    deliverable: str
    tools: list[str]
    flags: dict[str, bool]
    classification_tokens: int = 0
    classification_cost_usd: float = 0.0
    applied: bool = False


class TaskAnalyzer:
    """Deterministic prompt analyzer (zero network calls by default).

    ``cheap_model_hook`` (optional, signature ``(prompt, context) -> dict``) is
    a model-assisted classification hook.  It is called *only* when the
    deterministic complexity is >= :data:`HOOK_MIN_COMPLEXITY`; its output is
    untrusted and merged additively: it can add capabilities/tools/flags but
    can never remove them or lower complexity.  Without a hook the path stays
    byte-for-byte deterministic and reports zero classification cost.
    """

    def __init__(self, cheap_model_hook: Callable[[str, dict], Any] | None = None) -> None:
        self.cheap_model_hook = cheap_model_hook

    @hybridmethod
    def analyze(
        self,
        prompt: str,
        context: dict[str, Any] | None = None,
        cheap_model_hook: Callable[[str, dict], Any] | None = None,
    ) -> TaskAnalysis:
        if not isinstance(prompt, str):
            raise TypeError("prompt must be a string")
        ctx: dict[str, Any] = dict(context or {})
        text = prompt.strip()
        if not text:
            raise ValueError("prompt must not be empty")

        category = detect_category(text)
        verbs = detect_action_verbs(text)
        context_tokens = estimate_context_tokens(text, ctx)
        capabilities = detect_capabilities(text, category, context_tokens)
        tools = detect_tools(text)
        complexity = estimate_complexity(text, category)
        intent = _clean_intent(text)
        needs_clarification = detect_clarification_need(text, verbs, ctx)
        domains = detected_domains(text)
        flags = detect_analysis_flags(text, category, complexity, capabilities, tools, verbs, domains)

        budget_raw = ctx.get("budget_usd", ctx.get("execution_budget_usd"))
        if isinstance(budget_raw, (int, float)) and not isinstance(budget_raw, bool):
            budget = float(budget_raw)
        else:
            budget = _BASE_BUDGET[complexity]

        deliverable = str(ctx.get("expected_deliverable") or _DELIVERABLES[category])

        hook = cheap_model_hook if cheap_model_hook is not None else self.cheap_model_hook
        classification_tokens = 0
        classification_cost = 0.0
        classification_source = "deterministic"
        if hook is not None and complexity >= HOOK_MIN_COMPLEXITY:
            merged = _apply_hook(
                hook, text, ctx, category, intent, complexity, capabilities, deliverable, tools, flags
            )
            category, intent, complexity = merged.category, merged.intent, merged.complexity
            capabilities, deliverable = merged.capabilities, merged.deliverable
            tools, flags = merged.tools, merged.flags
            classification_tokens = merged.classification_tokens
            classification_cost = merged.classification_cost_usd
            classification_source = "model-assisted" if merged.applied else "deterministic"

        mode = detect_mode(category, complexity, verbs, capabilities, domains)

        # A prompt that is too short to act on must always request clarification,
        # even if a hook suggested otherwise.
        if len(text) < 10:
            needs_clarification = True

        return TaskAnalysis(
            intent=intent or _clean_intent(text),
            task_category=category,
            complexity=complexity,
            required_capabilities=capabilities,
            required_tools=tools,
            expected_deliverable=deliverable,
            context_tokens_estimate=context_tokens,
            execution_budget_usd=budget,
            needs_clarification=needs_clarification,
            recommended_mode=mode,
            decomposable=bool(flags.get("decomposable")),
            needs_research=bool(flags.get("needs_research")),
            needs_tools=bool(flags.get("needs_tools")),
            needs_multimodal=bool(flags.get("needs_multimodal")),
            classification_tokens_estimate=classification_tokens,
            classification_cost_usd=round(classification_cost, 6),
            classification_source=classification_source,
            source_prompt=text,
        )


def _classification_usage(hint: Mapping[str, Any]) -> tuple[int, float]:
    """Token/cost estimate for the classification call itself.

    Reported usage from the hook wins; otherwise tokens are estimated from the
    prompt/hint payload at four characters per token and priced with the
    documented (env-overridable) rate.  This is an *estimate*, not a billed
    amount, and is always zero on the deterministic path.
    """
    usage = hint.get("usage")
    usage_map = usage if isinstance(usage, Mapping) else {}
    raw_tokens = _first_value(hint, ("tokens", "total_tokens", "classification_tokens"))
    raw_tokens = _first_value(usage_map, ("total_tokens", "input_tokens", "tokens"), raw_tokens)
    try:
        tokens = int(raw_tokens) if raw_tokens is not None else 0
    except (TypeError, ValueError):
        tokens = 0
    if tokens <= 0:
        payload = str(hint.get("raw_response") or hint.get("output") or dict(hint))
        tokens = max(0, len(payload) // 4)
    raw_cost = _first_value(hint, ("cost_usd", "classification_cost_usd"))
    raw_cost = _first_value(usage_map, ("cost_usd",), raw_cost)
    try:
        cost = float(raw_cost) if raw_cost is not None else tokens / 1000.0 * _classification_rate()
    except (TypeError, ValueError):
        cost = tokens / 1000.0 * _classification_rate()
    return max(0, tokens), max(0.0, cost)


def _first_value(data: Mapping[str, Any], keys: tuple[str, ...], default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return default


def _apply_hook(
    hook: Callable[[str, dict], Any],
    prompt: str,
    context: dict[str, Any],
    category: str,
    intent: str,
    complexity: int,
    capabilities: list[str],
    deliverable: str,
    tools: list[str],
    flags: dict[str, bool],
) -> HookMerge:
    """Merge untrusted model hints additively — they may only strengthen."""
    base = HookMerge(
        category=category,
        intent=intent,
        complexity=complexity,
        capabilities=list(capabilities),
        deliverable=deliverable,
        tools=list(tools),
        flags=dict(flags),
    )
    try:
        hint = hook(prompt, dict(context))
    except Exception:
        return base
    if isinstance(hint, str):
        hint = {"task_category": hint}
    if not isinstance(hint, Mapping):
        return base

    suggested_category = hint.get("task_category", hint.get("category"))
    if isinstance(suggested_category, str) and suggested_category.strip().lower() in TASK_CATEGORIES:
        base.category = suggested_category.strip().lower()

    suggested_intent = hint.get("intent")
    if isinstance(suggested_intent, str) and 1 <= len(suggested_intent.strip()) <= 500:
        base.intent = suggested_intent.strip()

    suggested_complexity = hint.get("complexity")
    if isinstance(suggested_complexity, (int, float)) and not isinstance(suggested_complexity, bool):
        # Monotonic: a model may raise the bar but never lower it.
        base.complexity = max(complexity, min(5, int(suggested_complexity)))

    suggested_caps = hint.get("required_capabilities", hint.get("capabilities"))
    if suggested_caps is not None:
        for capability in _as_string_list(suggested_caps):
            canonical = _canonical_capability(capability)
            if canonical and canonical not in base.capabilities:
                base.capabilities.append(canonical)

    suggested_deliverable = hint.get("expected_deliverable")
    if isinstance(suggested_deliverable, str) and suggested_deliverable.strip():
        base.deliverable = suggested_deliverable.strip()[:500]

    suggested_tools = hint.get("required_tools", hint.get("tools"))
    if suggested_tools is not None:
        for tool in _as_string_list(suggested_tools):
            canonical_tool = re.sub(r"[^a-z0-9_]", "_", str(tool).strip().lower()).strip("_")
            if canonical_tool and canonical_tool not in base.tools:
                base.tools.append(canonical_tool)

    # Only additive flags: a hook can turn a flag on, never off.
    for key in ("decomposable", "needs_research", "needs_tools", "needs_multimodal"):
        if hint.get(key) is True:
            base.flags[key] = True
    if "tools" in base.capabilities:
        base.flags["needs_tools"] = True
    if "vision" in base.capabilities:
        base.flags["needs_multimodal"] = True
    if "research" in base.capabilities:
        base.flags["needs_research"] = True

    base.classification_tokens, base.classification_cost_usd = _classification_usage(hint)
    base.applied = True
    return base


# Class-style and instance-style convenience aliases.
analyze = TaskAnalyzer.analyze

__all__ = [
    "BENCHMARK_CATEGORIES",
    "TASK_CATEGORIES",
    "KNOWN_CAPABILITIES",
    "ExecutionMode",
    "OptimizationProfile",
    "EntitlementTier",
    "StrictModel",
    "hybridmethod",
    "TaskAnalysis",
    "TaskAnalyzer",
    "analyze",
    "detect_category",
    "detected_domains",
    "detect_action_verbs",
    "detect_capabilities",
    "detect_tools",
    "estimate_complexity",
    "estimate_context_tokens",
    "detect_clarification_need",
    "detect_mode",
    "detect_analysis_flags",
    "HOOK_MIN_COMPLEXITY",
    "HookMerge",
]
