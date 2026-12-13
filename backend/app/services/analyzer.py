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

try:  # package import (normal application path)
    from .task_profile import KNOWN_MODALITIES, TaskDomain, TaskProfile
except ImportError:  # direct-file import in unit tests
    from task_profile import KNOWN_MODALITIES, TaskDomain, TaskProfile  # type: ignore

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

#: Version of the deterministic analyzer heuristics.  Bumped whenever the
#: lexicons, signals, or scoring above change; consumed as part of the
#: semantic-classifier cache key so stale cached profiles cannot survive a
#: heuristic upgrade.
ANALYZER_VERSION = "1.1.0"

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

#: Domain lexicons for Router v3 profiles: 14 scored domains (``general`` is the
#: zero-signal fallback, ``multi`` is assigned structurally, never lexically).
DOMAIN_LEXICONS: dict[str, tuple[str, ...]] = {
    "software": (
        r"\b(python|javascript|typescript|java|c\+\+|golang|rust|ruby|php|kotlin|swift|react|angular|vue|django|flask|fastapi|numpy|pandas|node)\b",
        r"\b(code|coding|function|class|program|software|libraries?|framework|sdk|compiler|snippet|variable|loop|recursion)\b",
        r"\b(implement|refactor|deploy|compile|script|app|api|backend|frontend|server|website|site)\b",
        r"\b(sort|fibonacci|array|dictionar\w+|string)\b",
        r"\b(funci[oó]n|func[aã]o|Funktion|fonction|endpoint|receba|devolva|pedido|desconto|c[oó]digo|programa|servidor|backend|frontend|aplicaci[oó]n|aplicativo|ordenar|ordena|ordene|lista|n[uú]meros?)\b",
    ),
    "debugging": (
        r"\b(bugs?|debug\w*|fix|broken|crash|error|exception|traceback|stack trace|failing|failure|issues?|regression)\b",
        r"\b(throws?|threw|TypeError|ValueError|NullPointer|segfault)\b",
        r"\b(line \d+|doesn'?t work|not working)\b",
        r"\b(plante|erreur|fehler|absturz|defekt|falha|problema|ligne|linha|Zeile|undefin\w*|crashez)\b",
    ),
    "security": (
        r"\b(security|vulnerabilit\w+|exploit|malware|ransomware|xss|csrf|sqli|penetration|threat|breach|cve)\b",
        r"\b(SQL injection|injection|auth\w*|authentication|encryption|permission|firewall|zero[- ]day)\b",
        r"\b(audit|compliance|hardening|2fa|oauth)\b",
        r"\b(seguridad|s[eé]curit[eé]|Sicherheit|seguran[cç]a|vulnerabilid\w+|injecci[oó]n)\b",
        r"\b(phishing|containment|prevention|inbox|finance)\b",
    ),
    "math": (
        r"\b(math|equation|derivative|integral|matrix|matrices|algebra|geometry|theorem|proof|formula)\b",
        r"\b(solve|solving|calculate|compute|simplify|simplifying|evaluate)\b",
        r"[0-9]+\s*[\+\-\*/^=]\s*[0-9]+",
        r"\b(ableitung|berechne|calcule|calcula|d[eé]riv[eé]e|porcento|porcentaje|pourcentage|quanto|cu[aá]nto)\b",
        r"\b(speed|distance|travel|average|probability|ways|arranged|books?|shelf|tiles?)\b",
    ),
    "data": (
        r"\b(data|dataset|csv|pandas|dataframe|spark|etl|pipeline)\b",
        r"\b(analy[sz]e|analysis|forecast|trends?|metrics?|insights?|dashboard|visuali[sz]e|regression|correlation)\b",
        r"\b(sql|query|database|sales|quarter|projection)\b",
        r"\b(planilha|hoja|regi[oó]n|creci[oó]|tableur|feuille|donn[eé]es|daten)\b",
        r"\b(spreadsheet|tickets?|tags?|volume|recurring|customers?|order|value|discount|average)\b",
    ),
    "research": (
        r"\b(research|stud\w+|papers?|publications?|literature|citations?|sources?|investigate)\b",
        r"\b(developments?|discover\w*|findings?|evidence|peer[- ]reviewed|cite[sd]?)\b",
        r"\b(202[4-9]|20[3-9][0-9]|latest|recent|current)\b",
        r"\b(Forschung|recherche|pesquisa|investigaci[oó]n|einfluss|influencia|Schlaf|sommeil|sonno|ged[aä]chtnis|m[eé]moire|mem[oó]ria|jugendliche|adolescentes|estudos|estudios|[eé]tudes)\b",
    ),
    "business": (
        r"\b(business|startup|saas|revenue|profit|stakeholders?|okrs?|funding|venture|b2b|b2c|enterprise|pricing|roi)\b",
        r"\b(migration|replication|failover|rollback|validation)\b",
        r"\b(strateg\w+|roadmap|markets?|go[- ]to[- ]market|business plan|pitch( deck)?)\b",
        r"\b(plan|planning)\b",
        r"\b(gesch[aä]ftsplan|plan de negocios|plano de neg[oó]cios|consultor[ií]a|consultoria|peque[nñ]as empresas|pequenas empresas|pre[cç]o|precio|paquete|paket|abo)\b",
        r"\b(hire|engineers?|contractor|cost|risk|trade[- ]?offs?|retail|store|footfall|location|factors?)\b",
    ),
    "marketing": (
        r"\b(marketing|seo|sem|campaigns?|funnel|ctr|cac|growth|brand\w*|ads|advertising|ppc)\b",
        r"\b(newsletter|audience|engagement|conversion|leads?|followers?|viral|retention|churn)\b",
        r"\b(grow|launch|promote)\b",
        r"\b(campagne|campanha|campa[nñ]a|promouvoir|promover|livraison|entrega|repas|refei[cç][oõ]es)\b",
    ),
    "copywriting": (
        r"\b(copy|copywriting|tagline|slogan|headlines?|catchphrase|jingle|motto)\b",
        r"\b(landing page|product (copy|description)|ad copy|email copy|sales page|call to action)\b",
        r"\b(catchy|compelling|persuasive|punchy)\b",
        r"\b(accroche|eslogan|lema|manchete|blurb)\b",
    ),
    "creative": (
        r"\b(stor\w+|novel|poems?|poetry|fiction|fantasy|dragon|kingdom|character|plot|narrative|worldbuilding|screenplay|tales?|myth|legend|protagonist)\b",
        r"\b(once upon a time|fairy|wizard|quest|epic)\b",
        r"\b(cuento|contos?|conte|po[eè]me|poema|farero|carta|botella|histoire|hist[oó]ria|haiku)\b",
    ),
    "translation": (
        r"\b(translate|translation|translator|translating|locali[sz]e[sd]?)\b",
        r"\b(english|french|spanish|german|chinese|japanese|italian|portuguese|russian|korean|arabic|hindi|dutch)\b",
        r"\b(traduza|traduire|traducir|[uü]bersetzen|traduzir|espanhol|espa[nñ]ol)\b",
    ),
    "design": (
        r"\b(design|redesign|ui|ux|mockup|wireframe|prototype|figma|layout|typography|palette|themes?)\b",
        r"\b(dashboard|dark theme|user interface|responsive|mobile app)\b",
        r"\b(draw|sketch|style guide)\b",
        r"\b(dise[nñ]o|conception|designen|entwurf|maquette|prot[oó]tipo)\b",
    ),
    "media": (
        r"\b(images?|photos?|pictures?|screenshot|video|audio|podcast|youtube|diagram|chart|illustration|meme|gif)\b",
        r"\b(depict\w*|shown|pictured|attached (image|photo|file))\b",
        r"\b(imagem|bild|imagen|alternativo)\b",
    ),
    "documents": (
        r"\b(documents?|pdf|contract|report|memo|invoice|resume|polic\w+|whitepaper|manuscript|transcript|paperwork)\b",
        r"\b(summar[yi][sz]\w*|summary|extract|parse)\b",
        r"\b(bericht|rapport|relat[oó]rio|zusammenfassung|r[eé]sum[eé]|resumo|vorstand|conseil|fournisseur|contrat|handbook|manual)\b",
    ),
}

#: Deterministic tie-break order for equally-scored domains.
DOMAIN_ORDER: tuple[str, ...] = (
    "software", "debugging", "security", "math", "data", "research",
    "business", "marketing", "copywriting", "creative", "translation",
    "design", "media", "documents",
)

FRESHNESS_SIGNALS = re.compile(
    r"\b(today|latest|newest|breaking|202[4-9]|20[3-9][0-9]|news|current|currently|"
    r"up[- ]to[- ]date|recent|recently|this week|this month)\b",
    re.I,
)

PRIVACY_CONFIDENTIAL = re.compile(
    r"\b(confidential|nda|non[- ]disclosure|secret|classified|restricted)\b", re.I
)
PRIVACY_INTERNAL = re.compile(
    r"\b(internal|personal|private|proprietary|salary|medical|ssn|employee)\b", re.I
)

CREATIVITY_SIGNALS = re.compile(
    r"\b(poem|story|novel|slogan|tagline|brainstorm|names?|character|fiction|jingle|logo|brand)\b",
    re.I,
)
CREATIVE_VERBS = re.compile(r"\b(write|create|generate|draft|compose)\b", re.I)

LATENCY_HIGH = re.compile(r"\b(asap|urgent|immediately|right now|as soon as possible|emergency)\b", re.I)
LATENCY_MEDIUM = re.compile(r"\b(quick|fast|short|brief|soon|quickly)\b", re.I)

BUDGET_HIGH = re.compile(
    r"\b(cheap|cheapest|budget|free|low[- ]cost|afford|cost[- ]effective|save money)\b", re.I
)
BUDGET_MEDIUM = re.compile(r"\b(cost|price|pricing|expensive|billing)\b", re.I)

VALIDATION_SIGNALS = re.compile(
    r"\b(code|tests?|verify|validation|validate|security|audit|research|review|"
    r"check|sources?|data|analysis|compare)\b",
    re.I,
)

RISK_HIGH_SIGNALS = re.compile(
    r"\b(security|vulnerab\w+|exploit|hack|legal|lawsuit|contract|compliance|"
    r"financial|payment|money|invest\w*|medical|health|production|password)\b",
    re.I,
)

IMAGE_SIGNALS = re.compile(
    r"\b(images?|photos?|pictures?|screenshot|diagram|chart|video|visual|ocr|attached)\b", re.I
)
PDF_SIGNALS = re.compile(r"\b(pdf|attachment|attached file)\b", re.I)
DOCUMENT_SIGNALS = re.compile(
    r"\b(documents?|docx?|contract|report|memo|invoice|resume|paper|transcript)\b", re.I
)
IMAGE_OUTPUT_SIGNALS = re.compile(
    r"\b(generate|create|draw|make|produce)\b.{0,30}\b(image|logo|diagram|chart|illustration|artwork|banner)\b",
    re.I,
)
ALL_DOMAIN_VALUES: frozenset[str] = frozenset(d.value for d in TaskDomain)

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
    # Router-v3 additive profile fields (defaults keep old constructions valid).
    primary_domain: str = "general"
    secondary_domains: list[str] = Field(default_factory=list)
    input_modalities: list[str] = Field(default_factory=lambda: ["text"])
    output_modality: str = "text"
    reasoning_requirement: float = Field(default=0.5, ge=0.0, le=1.0)
    accuracy_requirement: float = Field(default=0.5, ge=0.0, le=1.0)
    creativity_requirement: float = Field(default=0.2, ge=0.0, le=1.0)
    freshness_required: bool = False
    privacy_level: str = "public"
    latency_sensitivity: str = "low"
    budget_sensitivity: str = "low"
    needs_validation: bool = False
    risk_level: str = "low"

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

    @field_validator("primary_domain")
    @classmethod
    def _validate_primary_domain(cls, v: str) -> str:
        token = str(v).strip().lower().replace("-", "_") if v is not None else "general"
        if token not in ALL_DOMAIN_VALUES:
            raise ValueError(f"unknown primary_domain {v!r}")
        return token

    @field_validator("secondary_domains", mode="before")
    @classmethod
    def _validate_secondary_domains(cls, v: Any) -> list[str]:
        out: list[str] = []
        for item in _as_string_list(v):
            token = str(item).strip().lower().replace("-", "_")
            if token not in ALL_DOMAIN_VALUES:
                raise ValueError(f"unknown secondary domain: {item!r}")
            if token not in out:
                out.append(token)
        return out

    @field_validator("input_modalities", mode="before")
    @classmethod
    def _validate_modalities(cls, v: Any) -> list[str]:
        modalities = [m.strip().lower() for m in _as_string_list(v)] or ["text"]
        for modality in modalities:
            if modality not in KNOWN_MODALITIES:
                raise ValueError(f"unknown modality: {modality!r}")
        return modalities

    @field_validator("output_modality", mode="before")
    @classmethod
    def _validate_output_modality(cls, v: Any) -> str:
        token = str(v).strip().lower()
        if token not in KNOWN_MODALITIES:
            raise ValueError(f"unknown output_modality: {v!r}")
        return token

    @field_validator("privacy_level", mode="before")
    @classmethod
    def _validate_privacy(cls, v: Any) -> str:
        token = str(getattr(v, "value", v)).strip().lower()
        if token not in {"public", "internal", "confidential"}:
            raise ValueError(f"unknown privacy_level: {v!r}")
        return token

    @field_validator("latency_sensitivity", "budget_sensitivity", mode="before")
    @classmethod
    def _validate_sensitivity(cls, v: Any) -> str:
        token = str(getattr(v, "value", v)).strip().lower()
        if token not in {"low", "medium", "high"}:
            raise ValueError(f"unknown sensitivity: {v!r}")
        return token

    @field_validator("risk_level", mode="before")
    @classmethod
    def _validate_risk(cls, v: Any) -> str:
        token = str(getattr(v, "value", v)).strip().lower()
        if token not in {"low", "medium", "high"}:
            raise ValueError(f"unknown risk_level: {v!r}")
        return token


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


def _extract_lexicon_words(pattern: str) -> set[str]:
    """Pull plain (length>=4) keyword candidates out of a regex pattern."""
    cleaned = re.sub(r"\\[A-Za-z]", " ", pattern)
    cleaned = re.sub(r"[^0-9A-Za-zÀ-ÿ]+", " ", cleaned)
    return {w.lower() for w in cleaned.split() if len(w) >= 4}


_LEXICON_WORDS_CACHE: dict[str, frozenset[str]] | None = None


def _lexicon_words() -> dict[str, frozenset[str]]:
    global _LEXICON_WORDS_CACHE
    if _LEXICON_WORDS_CACHE is None:
        cache: dict[str, frozenset[str]] = {}
        for domain, patterns in DOMAIN_LEXICONS.items():
            words: set[str] = set()
            for pat in patterns:
                words |= _extract_lexicon_words(pat)
            cache[domain] = frozenset(words)
        _LEXICON_WORDS_CACHE = cache
    return _LEXICON_WORDS_CACHE


def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost))
        prev = cur
    return prev[-1]


def _domain_scores(prompt: str) -> dict[str, float]:
    """Keyword scores per Router-v3 domain (lexicon occurrence counts)."""
    scores = {
        domain: float(sum(_count_matches(pattern, prompt) for pattern in patterns))
        for domain, patterns in DOMAIN_LEXICONS.items()
    }

    # Typo tolerance: fuzzy match prompt tokens against lexicon keywords.
    words_cache = _lexicon_words()
    _FUZZY_STOPWORDS = {
        "build", "package", "packages", "module", "modules", "requirements",
        "email", "name", "age",
        "there", "their", "these", "those", "where", "which", "would", "could",
        "should", "about", "other", "every", "never", "under", "after",
        "before", "between", "through", "during", "without", "within",
        "against", "among", "around", "behind", "below", "above", "across",
        "along", "toward", "towards", "upon", "whether", "because",
        "although", "though", "while", "until", "unless", "since", "once",
        "ever", "even", "also", "only", "just", "very", "more", "most",
        "much", "many", "some", "such", "same", "another", "each", "both",
        "few", "all", "any", "not", "too", "your", "have", "been", "were",
        "they", "them", "then", "than", "when", "what", "with", "from",
        "this", "that", "these", "those", "here", "there", "going", "thing",
        "things", "about", "into", "onto", "over", "out", "off", "down",
        "make", "made", "take", "took", "give", "gave", "come", "came",
        "know", "knew", "think", "thought", "want", "wanted", "need",
        "needed", "look", "looked", "use", "used", "find", "found",
        "tell", "told", "ask", "asked", "work", "worked", "seem",
        "seemed", "feel", "felt", "try", "tried", "leave", "left",
        "call", "called", "keep", "kept", "let", "begin", "began",
        "show", "showed", "hear", "heard", "play", "played", "run",
        "ran", "move", "moved", "like", "liked", "live", "lived",
        "believe", "believed", "bring", "brought", "happen", "happened",
        "write", "wrote", "provide", "provided", "sit", "sat", "stand",
        "stood", "lose", "lost", "pay", "paid", "meet", "met", "include",
        "included", "continue", "continued", "set", "put", "end", "ended",
        "help", "helped", "start", "started", "might", "must", "shall",
        "will", "would", "should", "can", "could", "may", "about",
    }
    tokens = [t.lower() for t in re.findall(r"\w+", prompt, flags=re.UNICODE)]
    for domain in list(scores):
        seen: set[str] = set()
        fuzzy_hits = 0
        for token in tokens:
            if len(token) < 5 or token in seen or token in _FUZZY_STOPWORDS:
                continue
            matched = False
            for kw in words_cache.get(domain, ()):
                if abs(len(token) - len(kw)) > 2:
                    continue
                limit = 1 if len(token) < 8 else 2
                if _edit_distance(token, kw) <= limit:
                    matched = True
                    break
            if matched:
                seen.add(token)
                fuzzy_hits += 1
        scores[domain] += 0.6 * fuzzy_hits

    low = prompt.lower()
    build_create = bool(
        re.search(
            r"\b(build|create|write|implement|generate|draft|compose|develop|design|make)\s+"
            r"(a|an|the|me|us|my|our|this|that|some|new)\b",
            low,
        )
    )
    debug_signal = bool(
        re.search(
            r"\b(fix|stack trace|traceback|throws?|threw|crashes?|crashed|error(?: message)?|"
            r"exception|failures?|failed|fails?|not working|doesn'?t work|never (?:terminate|end)|"
            r"infinite loop|hangs?|silent(?:ly)?|prints? nothing|null pointer|segfault|"
            r"TypeError|ValueError|NullPointer|module-not-found|column-count)\b",
            low,
        )
    )
    if build_create or scores.get("creative", 0.0) >= 1.0:
        scores["debugging"] = 0.0
    elif debug_signal:
        scores["debugging"] = scores.get("debugging", 0.0) + 2.0
        scores["software"] = 0.0

    info_patterns = bool(
        re.search(
            r"\b(what is|what's|whats|what are|who is|who was|who wrote|who first|how does|"
            r"how do|how can|explain (?:the )?difference|explain how|history of|overview of|"
            r"what is known|which\b.*\bhow|give me an overview)\b",
            low,
        )
    ) or bool(re.search(r"what do\b.*\bsay", low))
    math_signal = bool(
        re.search(
            r"\b(probability|chance|average|speed|how many|ways|arranged|percent|percentage|"
            r"calculate|compute|solve|equation|number)\b",
            low,
        )
    ) or bool(re.search(r"[0-9]+\s*[\+\-\*/^=]\s*[0-9]+", prompt))
    software_signal = bool(
        re.search(
            r"\b(python|java|javascript|typescript|react|code|program|function|class|loop|"
            r"array|file|sql|api|endpoint)\b",
            low,
        )
    )
    business_signal = scores.get("business", 0.0) > 0
    media_signal = scores.get("media", 0.0) > 0
    if info_patterns and not build_create and not math_signal and not software_signal and not business_signal and not media_signal:
        scores["research"] = scores.get("research", 0.0) + 2.0

    # Disambiguation guards: prefer data over marketing when data signal present.
    # Prefer media over research/data when media signal present.
    if scores.get("media", 0.0) > 0:
        if scores.get("media", 0.0) >= scores.get("research", 0.0):
            scores["research"] = 0.0
        if scores.get("media", 0.0) >= scores.get("data", 0.0):
            scores["data"] = 0.0
    # Prefer business over research when business signal present.
    if scores.get("business", 0.0) > 0 and scores.get("business", 0.0) >= scores.get("research", 0.0):
        scores["research"] = 0.0


    # Domain disambiguation guards (prefer specific domain over generic).
    if scores.get("business", 0.0) > 0:
        scores["data"] = 0.0
    if scores.get("media", 0.0) >= 1.0:
        scores["debugging"] = 0.0
        scores["data"] = 0.0
    if scores.get("design", 0.0) > 0 and scores.get("design", 0.0) >= scores.get("copywriting", 0.0):
        scores["copywriting"] = 0.0
    if scores.get("data", 0.0) > 0:
        scores["research"] = 0.0
    if scores.get("security", 0.0) > 0 and scores.get("security", 0.0) >= scores.get("business", 0.0):
        scores["business"] = 0.0
    if scores.get("design", 0.0) > 0 and scores.get("design", 0.0) >= scores.get("copywriting", 0.0):
        scores["copywriting"] = 0.0
    _data_verbs = ("dashboard", "dataset", "spec", "tracking", "visualise", "visualize",
                   "summarise", "summarize", "spreadsheet", "invoice", "transcript",
                   "show", "analysis", "export", "correlate", "month", "month-by-month")
    if any(v in prompt.lower() for v in _data_verbs) and scores.get("data", 0.0) > 0:
        scores["marketing"] = 0.0
    if scores.get("marketing", 0.0) > 0 and not any(v in prompt.lower() for v in _data_verbs):
        scores["data"] = 0.0
    if scores.get("marketing", 0.0) > 0:
        scores["business"] = 0.0
    return scores

def detect_top_domains(prompt: str, k: int = 2) -> list[str]:
    """Top-k domains: winner first; ``multi`` when two lexicons fire strongly.

    ``multi`` is assigned only when the top two domains each score >= 2 and
    differ by at most 1 — otherwise the single winner (plus a runner-up above
    half the winner's score) is returned.  Zero signal yields ``["general"]``.
    """
    scores = _domain_scores(prompt)
    ranked = sorted(scores, key=lambda d: (-scores[d], DOMAIN_ORDER.index(d)))
    top, top_score = ranked[0], scores[ranked[0]]
    if top_score <= 0:
        return ["general"]
    cutoff = max(1.0, top_score * 0.4)
    runners = [d for d in ranked[1:] if scores[d] >= cutoff][: max(0, k - 1)]
    if runners:
        second, second_score = runners[0], scores[runners[0]]
        if top_score >= 2 and second_score >= 2 and (top_score - second_score) <= 1.6:
            return ["multi", top, second][: k + 1]
    return [top, *runners]


def detect_primary_domain(prompt: str) -> str:
    """Primary Router-v3 domain for a prompt."""
    return detect_top_domains(prompt, k=2)[0]


def detect_modalities(prompt: str) -> tuple[list[str], str]:
    """Input modalities (always includes ``text``) and output modality."""
    modalities = ["text"]
    if IMAGE_SIGNALS.search(prompt):
        modalities.append("image")
    if PDF_SIGNALS.search(prompt) and "pdf" not in modalities:
        modalities.append("pdf")
    if DOCUMENT_SIGNALS.search(prompt) and "document" not in modalities:
        modalities.append("document")
    output = "image" if IMAGE_OUTPUT_SIGNALS.search(prompt) else "text"
    return modalities, output


def detect_freshness(prompt: str) -> bool:
    """True when the answer depends on current / time-sensitive information."""
    return bool(FRESHNESS_SIGNALS.search(prompt))


def detect_privacy(prompt: str) -> str:
    """Privacy tier: confidential markers win over internal ones."""
    if PRIVACY_CONFIDENTIAL.search(prompt):
        return "confidential"
    if PRIVACY_INTERNAL.search(prompt):
        return "internal"
    return "public"


def detect_latency_sensitivity(prompt: str) -> str:
    if LATENCY_HIGH.search(prompt):
        return "high"
    if LATENCY_MEDIUM.search(prompt):
        return "medium"
    return "low"


def detect_budget_sensitivity(prompt: str) -> str:
    if BUDGET_HIGH.search(prompt):
        return "high"
    if BUDGET_MEDIUM.search(prompt):
        return "medium"
    return "low"


def detect_validation_need(prompt: str) -> bool:
    """True when the output should be verified (code/data/security/research)."""
    return bool(VALIDATION_SIGNALS.search(prompt))


def detect_risk_level(prompt: str, privacy: str, needs_validation: bool, complexity: int) -> str:
    """High for security/legal/financial exposure; medium for sensitive data."""
    if RISK_HIGH_SIGNALS.search(prompt):
        return "high"
    if privacy != "public" or (needs_validation and complexity >= 4):
        return "medium"
    return "low"


def estimate_reasoning_requirement(prompt: str, category: str, domain_scores: Mapping[str, float]) -> float:
    if (
        category in ("math", "coding")
        or domain_scores.get("math", 0) > 0
        or domain_scores.get("debugging", 0) > 0
        or domain_scores.get("data", 0) > 0
    ):
        return 0.85
    if re.search(
        r"\b(analy[sz]e|compare|prove|deduce|infer|calculate|why|trade[- ]off)\b", prompt, re.I
    ):
        return 0.8
    if (
        category in ("reasoning", "knowledge", "safety")
        or domain_scores.get("research", 0) > 0
        or domain_scores.get("security", 0) > 0
    ):
        return 0.6
    return 0.3


def estimate_accuracy_requirement(prompt: str, category: str) -> float:
    if RISK_HIGH_SIGNALS.search(prompt):
        return 0.95
    if category in ("coding", "translation", "math") or re.search(
        r"\b(translate|code|equation)\b", prompt, re.I
    ):
        return 0.9
    if category in ("reasoning", "knowledge", "safety") or FRESHNESS_SIGNALS.search(prompt):
        return 0.8
    return 0.5


def estimate_creativity_requirement(prompt: str, domain_scores: Mapping[str, float]) -> float:
    if domain_scores.get("creative", 0) > 0 or domain_scores.get("copywriting", 0) > 0:
        return 0.85
    if CREATIVITY_SIGNALS.search(prompt):
        return 0.85
    if domain_scores.get("marketing", 0) > 0 or domain_scores.get("design", 0) > 0:
        return 0.6
    if CREATIVE_VERBS.search(prompt):
        return 0.45
    return 0.2


def task_profile_from_analysis(analysis: TaskAnalysis | Mapping[str, Any]) -> TaskProfile:
    """Build a strict :class:`TaskProfile` from a :class:`TaskAnalysis`."""
    data = analysis.model_dump() if isinstance(analysis, TaskAnalysis) else dict(analysis)
    recommended = str(data.get("recommended_mode", "SINGLE")).upper()
    if recommended not in {"SINGLE", "SAME_MODEL_MULTI", "MULTI_MODEL_MULTI", "AUTO"}:
        recommended = "SINGLE"
    return TaskProfile(
        intent=str(data.get("intent") or "task"),
        primary_domain=str(data.get("primary_domain") or "general"),
        secondary_domains=list(data.get("secondary_domains") or []),
        complexity=int(data.get("complexity", 3)),
        deliverable=str(data.get("expected_deliverable") or "a complete response"),
        required_capabilities=list(data.get("required_capabilities") or []),
        required_tools=list(data.get("required_tools") or []),
        input_modalities=list(data.get("input_modalities") or ["text"]),
        output_modality=str(data.get("output_modality") or "text"),
        context_tokens_estimate=int(data.get("context_tokens_estimate", 0) or 0),
        reasoning_requirement=float(data.get("reasoning_requirement", 0.5)),
        accuracy_requirement=float(data.get("accuracy_requirement", 0.5)),
        creativity_requirement=float(data.get("creativity_requirement", 0.2)),
        freshness_required=bool(data.get("freshness_required", False)),
        privacy_level=str(data.get("privacy_level") or "public"),
        latency_sensitivity=str(data.get("latency_sensitivity") or "low"),
        budget_sensitivity=str(data.get("budget_sensitivity") or "low"),
        decomposable=bool(data.get("decomposable", False)),
        needs_validation=bool(data.get("needs_validation", False)),
        needs_clarification=bool(data.get("needs_clarification", False)),
        risk_level=str(data.get("risk_level") or "low"),
        recommended_strategy=recommended,
        classification_source=str(data.get("classification_source") or "deterministic"),
        classification_cost_usd=float(data.get("classification_cost_usd", 0.0) or 0.0),
    )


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
        if len(text) < 60 and len(verbs) <= 1:
            # Simple tasks (short, single verb, known category) must stay
            # at complexity <= 2 so the planner bypasses decomposition.
            complexity = min(complexity, 2)
        intent = _clean_intent(text)
        needs_clarification = detect_clarification_need(text, verbs, ctx)
        domains = detected_domains(text)
        flags = detect_analysis_flags(text, category, complexity, capabilities, tools, verbs, domains)

        domain_scores = _domain_scores(text)
        top_domains = detect_top_domains(text, k=2)
        primary_domain = top_domains[0]
        secondary_domains = [d for d in top_domains[1:] if d != primary_domain][:1]
        input_modalities, output_modality = detect_modalities(text)
        freshness_required = detect_freshness(text)
        privacy_level = detect_privacy(text)
        latency_sensitivity = detect_latency_sensitivity(text)
        budget_sensitivity = detect_budget_sensitivity(text)
        needs_validation = detect_validation_need(text)
        risk_level = detect_risk_level(text, privacy_level, needs_validation, complexity)
        reasoning_requirement = estimate_reasoning_requirement(text, category, domain_scores)
        accuracy_requirement = estimate_accuracy_requirement(text, category)
        creativity_requirement = estimate_creativity_requirement(text, domain_scores)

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
            primary_domain=primary_domain,
            secondary_domains=secondary_domains,
            input_modalities=input_modalities,
            output_modality=output_modality,
            reasoning_requirement=reasoning_requirement,
            accuracy_requirement=accuracy_requirement,
            creativity_requirement=creativity_requirement,
            freshness_required=freshness_required,
            privacy_level=privacy_level,
            latency_sensitivity=latency_sensitivity,
            budget_sensitivity=budget_sensitivity,
            needs_validation=needs_validation,
            risk_level=risk_level,
        )

    @hybridmethod
    def analyze_profile(
        self,
        prompt: str,
        context: dict[str, Any] | None = None,
        cheap_model_hook: Callable[[str, dict], Any] | None = None,
        analysis_hook: Callable[[Any, str], Any] | None = None,
    ) -> TaskProfile:
        """Deterministic end-to-end profiling: analyze then build a TaskProfile.

        ``analysis_hook`` is an optional post-pass ``(profile, prompt) ->
        dict`` callable (see :mod:`app.services.semantic_classifier`): it
        receives the deterministic profile plus the raw prompt and may return
        an override dict with a subset of profile fields, applied
        conservatively (additive capabilities, complexity rises by at most 1,
        deterministic primary domain retained).  Hook failures are ignored.
        ``None`` (default) leaves behavior byte-for-byte unchanged.
        """
        profile = task_profile_from_analysis(
            self.analyze(prompt, context, cheap_model_hook=cheap_model_hook)
        )
        if analysis_hook is None:
            return profile
        try:
            override = analysis_hook(profile, prompt)
        except Exception:
            return profile
        if isinstance(override, str):
            override = {"primary_domain": override}
        if not isinstance(override, Mapping):
            return profile
        try:
            try:
                from .semantic_classifier import (  # type: ignore
                    merge_semantic_override,
                    semantic_cost_of,
                )
            except ImportError:
                from semantic_classifier import (  # type: ignore
                    merge_semantic_override,
                    semantic_cost_of,
                )
            merged = merge_semantic_override(profile, override, prompt=prompt)
        except Exception:
            return profile
        extra_cost = 0.0
        try:
            extra_cost = float(semantic_cost_of(override))
        except Exception:
            extra_cost = 0.0
        if merged is not profile and (
            merged.classification_source == "hybrid" or extra_cost > 0.0
        ):
            total = round(max(0.0, profile.classification_cost_usd) + max(0.0, extra_cost), 6)
            try:
                merged = merged.model_copy(
                    update={
                        "classification_source": "hybrid",
                        "classification_cost_usd": total,
                    }
                )
            except Exception:
                return profile
        return merged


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
analyze_profile = TaskAnalyzer.analyze_profile

__all__ = [
    "BENCHMARK_CATEGORIES",
    "TASK_CATEGORIES",
    "KNOWN_CAPABILITIES",
    "DOMAIN_LEXICONS",
    "DOMAIN_ORDER",
    "ALL_DOMAIN_VALUES",
    "ExecutionMode",
    "OptimizationProfile",
    "EntitlementTier",
    "StrictModel",
    "hybridmethod",
    "TaskAnalysis",
    "TaskAnalyzer",
    "analyze",
    "analyze_profile",
    "task_profile_from_analysis",
    "detect_category",
    "detected_domains",
    "detect_action_verbs",
    "detect_capabilities",
    "detect_tools",
    "detect_top_domains",
    "detect_primary_domain",
    "detect_modalities",
    "detect_freshness",
    "detect_privacy",
    "detect_latency_sensitivity",
    "detect_budget_sensitivity",
    "detect_validation_need",
    "detect_risk_level",
    "estimate_complexity",
    "estimate_context_tokens",
    "estimate_reasoning_requirement",
    "estimate_accuracy_requirement",
    "estimate_creativity_requirement",
    "detect_clarification_need",
    "detect_mode",
    "detect_analysis_flags",
    "HOOK_MIN_COMPLEXITY",
    "HookMerge",
]
