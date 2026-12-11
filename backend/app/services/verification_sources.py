"""Bounded, SSRF-guarded verification of cited web sources.

This module is intentionally *best-effort and honest*: a source is only
"reachable" when an actual HTTP response was observed, and every failure
(network error, block, timeout, budget exhaustion) is reported as data rather
than raised.  No caller can accidentally treat a citation as verified because
a string merely looked like a URL.

Contract
--------
``check_url(url, timeout=5)``
    Returns ``{url, ok, status, final_url, checked_at, ...}``.  Never raises.
    HEAD first, GET fallback, <=64 KiB read, 1h in-process LRU cache, SSRF
    guard re-applied on every redirect hop.

``extract_citations(text)``
    Returns ``[{raw, url|None, ref|None}]`` for markdown links, bare URLs and
    ``[n]`` footnote references (deduplicated, document order).

``verify_citations(text, max_urls=8)``
    Per-citation verdicts with ``reachable``/``ok``/``status``/``error``.
    At most ``max_urls`` distinct URLs are fetched per call.

``detect_fabricated(citations, results, text='')``
    Heuristics: DOI strings whose ``doi.org`` resolution failed, and
    ``Author et al. (year)`` mentions with no reference-list entry.  Never
    performs network I/O itself; DOI lookups are skipped entirely when no
    ``doi.org`` URL was actually checked.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urljoin, urlsplit

try:  # pragma: no cover - dependency is present in the backend image
    import httpx
except ImportError:  # pragma: no cover - exercised only in a bare interpreter
    httpx = None  # type: ignore[assignment]

# Reuse the registry's SSRF blocklist when it can be imported; fall back to a
# minimal, equivalent copy so this module also works as a standalone file.
try:
    from .tools_registry import BLOCKED_NETWORKS as _UPSTREAM_BLOCKED
except Exception:  # pragma: no cover - direct-file import in unit tests
    try:
        from tools_registry import BLOCKED_NETWORKS as _UPSTREAM_BLOCKED  # type: ignore
    except Exception:
        _UPSTREAM_BLOCKED = ()

BLOCKED_NETWORKS = tuple(_UPSTREAM_BLOCKED) or tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
        "169.254.0.0/16", "0.0.0.0/8", "100.64.0.0/10", "192.0.0.0/24",
        "198.18.0.0/15", "224.0.0.0/4", "::1/128", "fc00::/7", "fe80::/10",
        "::/128",
    )
)

MAX_FETCH_BYTES = 64 * 1024
CACHE_TTL_S = 3600.0
CACHE_MAX_ENTRIES = 256
MAX_URLS_PER_CALL = 8
MAX_REDIRECTS = 5
_USER_AGENT = "ai-orchestrator-source-verifier/1.0"

_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]{1,200})\]\((https?://[^\s)]+)\)", re.I)
_BARE_URL_RE = re.compile(r"https?://[^\s<>\[\]\(\)\"']+", re.I)
_FOOTNOTE_RE = re.compile(r"\[(\d{1,3})\]")
_DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", re.I)
_ET_AL_RE = re.compile(
    r"\b([A-Z][A-Za-z'’-]+)\s+et\.?\s+al\.?\s*[,]?\s*\((\d{4})\)", re.I
)
_REFERENCE_HEADING_RE = re.compile(r"(?im)^\s*(?:references|bibliography|works cited)\b")


# --------------------------------------------------------------------------- #
# Cache and budget
# --------------------------------------------------------------------------- #

_CACHE: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
_CACHE_LOCK = threading.Lock()


def clear_cache() -> None:
    """Drop cached URL verdicts (used by tests and on config changes)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _cache_get(url: str) -> dict[str, Any] | None:
    key = str(url)
    with _CACHE_LOCK:
        item = _CACHE.get(key)
        if item is None:
            return None
        expires, payload = item
        if expires < time.monotonic():
            _CACHE.pop(key, None)
            return None
        _CACHE.move_to_end(key)
        return dict(payload)


def _cache_put(url: str, payload: Mapping[str, Any]) -> None:
    key = str(url)
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic() + CACHE_TTL_S, dict(payload))
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_MAX_ENTRIES:
            _CACHE.popitem(last=False)


class URLBudget:
    """Small, explicit per-validation-call URL budget."""

    def __init__(self, max_urls: int = MAX_URLS_PER_CALL) -> None:
        try:
            self.max_urls = max(0, int(max_urls))
        except (TypeError, ValueError):
            self.max_urls = MAX_URLS_PER_CALL
        self.spent_urls: list[str] = []

    def spend(self, url: str) -> bool:
        key = str(url)
        if key in self.spent_urls:
            return True  # duplicates are served from cache, not re-fetched
        if len(self.spent_urls) >= self.max_urls:
            return False
        self.spent_urls.append(key)
        return True

    @property
    def used(self) -> int:
        return len(self.spent_urls)


# --------------------------------------------------------------------------- #
# SSRF guard / HTTP fetch
# --------------------------------------------------------------------------- #


def _ip_blocked(ip: Any) -> bool:
    """Mirror of ``tools_registry.ToolRegistry._ip_blocked`` (patchable)."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if any(ip in network for network in BLOCKED_NETWORKS):
        return True
    return (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
        or ip.is_reserved
        or (isinstance(ip, ipaddress.IPv4Address) and ip.is_private)
        or (
            isinstance(ip, ipaddress.IPv6Address)
            and (ip.is_site_local or ip.is_private)
        )
    )


def validate_url(url: str) -> str:
    """Validate scheme/host, resolve DNS and re-check every resolved address."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("empty URL")
    cleaned = url.strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"unsupported URL scheme: {parsed.scheme}")
    host = parsed.hostname
    if not host:
        raise ValueError("URL has no host")
    host_l = host.lower().rstrip(".")
    if (
        host_l == "localhost"
        or host_l.endswith(".local")
        or ("." not in host_l and ":" not in host_l)
    ):
        raise ValueError(f"blocked hostname (SSRF guard): {host}")
    try:
        infos = socket.getaddrinfo(
            host, parsed.port or None, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror as exc:
        raise ValueError(f"DNS resolution failed for {host}: {exc}") from exc
    if not infos:
        raise ValueError(f"DNS resolution returned no addresses for {host}")
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError as exc:
            raise ValueError(f"unparseable resolved address: {addr}") from exc
        if _ip_blocked(ip):
            raise ValueError(
                f"blocked private/loopback/link-local address for {host}: {ip}"
            )
    return cleaned


def _outcome(
    url: str,
    *,
    ok: bool = False,
    status: int | None = None,
    final_url: str | None = None,
    checked_at: str | None = None,
    error: str | None = None,
    cached: bool = False,
    bytes_read: int = 0,
) -> dict[str, Any]:
    return {
        "url": str(url),
        "ok": bool(ok),
        "status": status,
        "final_url": final_url or str(url),
        "checked_at": checked_at or datetime.now(timezone.utc).isoformat(),
        "error": error,
        "cached": cached,
        "bytes_read": bytes_read,
    }


def _fetch(
    method: str, url: str, timeout: float, *, read_body: bool
) -> tuple[int, str, int]:
    """One request with manual, re-validated redirects and a bounded read."""
    if httpx is None:  # pragma: no cover - dependency always present in backend
        raise RuntimeError("httpx is not installed")
    current = str(url)
    for _hop in range(MAX_REDIRECTS + 1):
        target = validate_url(current)
        with httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            headers={"User-Agent": _USER_AGENT, "Accept": "*/*"},
        ) as client:
            with client.stream(method, target) as response:
                status = int(response.status_code)
                if status in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise RuntimeError(f"redirect without Location: {target}")
                    current = urljoin(target, location)
                    continue
                read = 0
                if read_body:
                    chunk_size = 65536
                    for chunk in response.iter_bytes(chunk_size=chunk_size):
                        read += len(chunk)
                        if read >= MAX_FETCH_BYTES:
                            break
                    read = min(read, MAX_FETCH_BYTES)
                return status, target, read
    raise RuntimeError("too many redirects")


def check_url(
    url: str, timeout: float = 5, *, budget: URLBudget | None = None
) -> dict[str, Any]:
    """Check that *url* resolves to a live HTTP source.  Never raises.

    HEAD is tried first; any non-success HEAD response (or transport error)
    falls back to a bounded GET.  Results are cached in-process for one hour.
    """
    if budget is not None and not budget.spend(str(url)):
        return _outcome(url, error="per-validation URL budget exhausted")
    cached = _cache_get(str(url))
    if cached is not None:
        cached = dict(cached)
        cached["cached"] = True
        return cached

    try:
        timeout_s = max(0.1, min(float(timeout), 10.0))
    except (TypeError, ValueError):
        timeout_s = 5.0

    status: int | None = None
    final_url: str | None = None
    read = 0
    try:
        validate_url(str(url))  # fail fast on obviously blocked hosts
        try:
            status, final_url, read = _fetch("HEAD", str(url), timeout_s, read_body=False)
        except Exception:  # HEAD unsupported/blocked -> GET fallback below
            status = None
        if status is None or not (200 <= status < 400):
            status, final_url, read = _fetch("GET", str(url), timeout_s, read_body=True)
        ok = 200 <= status < 400
        result = _outcome(
            url, ok=ok, status=status, final_url=final_url, bytes_read=read
        )
    except Exception as exc:  # never throw: report the failure as data
        detail = str(exc).strip() or exc.__class__.__name__
        result = _outcome(url, error=f"{exc.__class__.__name__}: {detail[:300]}")

    _cache_put(str(url), result)
    return result


# --------------------------------------------------------------------------- #
# Citations
# --------------------------------------------------------------------------- #


def extract_citations(text: str) -> list[dict[str, Any]]:
    """Extract markdown links, bare URLs and ``[n]`` refs in document order."""
    if not isinstance(text, str) or not text:
        return []
    citations: list[dict[str, Any]] = []
    seen: set[tuple[str, str | None, str | None]] = set()
    link_spans: list[tuple[int, int]] = []

    def add(raw: str, url: str | None, ref: str | None) -> None:
        key = (raw, url, ref)
        if key in seen:
            return
        seen.add(key)
        citations.append({"raw": raw, "url": url, "ref": ref})

    for match in _MARKDOWN_LINK_RE.finditer(text):
        link_spans.append(match.span())
        add(match.group(0), match.group(2).rstrip(".,;:"), None)
    for match in _BARE_URL_RE.finditer(text):
        if any(start <= match.start() < end for start, end in link_spans):
            continue
        url = match.group(0).rstrip(".,;:")
        add(match.group(0), url, None)
    for match in _FOOTNOTE_RE.finditer(text):
        if any(start <= match.start() < end for start, end in link_spans):
            continue
        add(match.group(0), None, match.group(1))
    return citations


def _coerce_verdict(
    citation: Mapping[str, Any], raw_result: Any
) -> dict[str, Any]:
    verdict: dict[str, Any] = {
        "raw": citation.get("raw"),
        "url": citation.get("url"),
        "ref": citation.get("ref"),
        "ok": False,
        "reachable": False,
        "status": None,
        "final_url": None,
        "checked_at": None,
        "error": None,
        "checked": False,
    }
    if isinstance(raw_result, Mapping):
        for key in ("ok", "status", "final_url", "checked_at", "error", "cached"):
            if key in raw_result:
                verdict[key] = raw_result[key]
    else:
        verdict["ok"] = bool(getattr(raw_result, "ok", False))
        for key in ("status", "final_url", "checked_at", "error"):
            if hasattr(raw_result, key):
                verdict[key] = getattr(raw_result, key)
    verdict["checked"] = isinstance(raw_result, (Mapping, dict)) or hasattr(
        raw_result, "ok"
    )
    verdict["ok"] = bool(verdict["ok"])
    verdict["reachable"] = verdict["ok"] and (
        verdict["status"] is None or int(verdict["status"]) < 400
    )
    return verdict


def verify_citations(
    text: str,
    max_urls: int = MAX_URLS_PER_CALL,
    *,
    checker: Callable[..., Any] | None = None,
) -> list[dict[str, Any]]:
    """Verify each extracted citation; at most *max_urls* URLs are fetched.

    ``checker`` defaults to :func:`check_url` and can be injected in tests.
    A footnote ``[n]`` without a URL is never counted as reachable.
    """
    fetch = checker or check_url
    budget = URLBudget(max_urls)
    verdicts: list[dict[str, Any]] = []
    for citation in extract_citations(text):
        if not citation["url"]:
            verdicts.append(
                _coerce_verdict(
                    citation,
                    {
                        "ok": False,
                        "status": None,
                        "error": "footnote reference has no URL; needs a reference-list entry",
                    },
                )
            )
            continue
        if not budget.spend(citation["url"]):
            verdicts.append(
                _coerce_verdict(
                    citation,
                    {"ok": False, "status": None, "error": "URL budget exhausted"},
                )
            )
            continue
        try:
            raw_result = fetch(citation["url"])
        except Exception as exc:  # injected checkers may raise; stay bounded
            raw_result = {
                "ok": False,
                "status": None,
                "error": f"{exc.__class__.__name__}: {str(exc)[:200]}",
            }
        verdicts.append(_coerce_verdict(citation, raw_result))
    return verdicts


def detect_fabricated(
    citations: Sequence[Mapping[str, Any]] | None,
    results: Sequence[Mapping[str, Any]] | None,
    text: str = "",
) -> list[str]:
    """Heuristically flag DOI/author-year citations with no resolving source.

    This function performs **no network I/O**: DOI lookups are skipped entirely
    unless a ``doi.org`` URL was already checked in *results*.
    """
    cit_list = [c for c in (citations or []) if isinstance(c, Mapping)]
    result_list = [r for r in (results or []) if isinstance(r, Mapping)]
    source_text = text or " ".join(str(c.get("raw") or "") for c in cit_list)
    problems: list[str] = []

    dois = {match.group(0).rstrip(".").lower() for match in _DOI_RE.finditer(source_text)}
    doi_results = [
        r for r in result_list
        if "doi.org" in str(r.get("url") or "").lower()
        or "doi.org" in str(r.get("final_url") or "").lower()
    ]
    if dois and doi_results:
        for doi in sorted(dois):
            matching = [
                r for r in doi_results
                if doi in str(r.get("url") or "").lower()
                or doi in str(r.get("final_url") or "").lower()
            ]
            if matching and all(not r.get("reachable", r.get("ok")) for r in matching):
                problems.append(f"DOI {doi} did not resolve")

    et_al = [
        (match.group(1), match.group(2))
        for match in _ET_AL_RE.finditer(source_text)
    ]
    if et_al:
        if _REFERENCE_HEADING_RE.search(source_text):
            reference_text = source_text
        else:
            reference_text = " ".join(
                str(c.get("raw") or "")
                for c in cit_list
                if c.get("ref") is not None
            )
        for author, year in et_al[:8]:
            pattern = re.compile(
                rf"\b{re.escape(author)}\b[^\n]{{0,160}}\b{year}\b", re.I
            )
            if not pattern.search(reference_text):
                problems.append(
                    f'"{author} et al. ({year})" has no reference-list entry'
                )
    return problems[:10]


__all__ = [
    "BLOCKED_NETWORKS",
    "MAX_FETCH_BYTES",
    "MAX_URLS_PER_CALL",
    "URLBudget",
    "check_url",
    "clear_cache",
    "detect_fabricated",
    "extract_citations",
    "validate_url",
    "verify_citations",
]
