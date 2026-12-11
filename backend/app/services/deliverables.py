"""Real deliverable generation and verification.

Every function in this module produces **actual bytes on disk or in memory**:

* :func:`produce_static_site` writes a complete, self-contained static website
  (HTML/CSS/JS/README/generated pytest suite) into a workspace.
* :func:`produce_documents` writes a markdown report, a CSV dataset and a
  markdown table (no spreadsheet dependency is required).
* :func:`produce_code_package` builds a deterministic zip with a sha256 manifest.
* :func:`validate_static_site` parses the generated HTML and *executes* the
  generated test suite through the existing best-effort sandbox runner.

All user-controlled text is HTML-escaped before it reaches a template. Code
execution is opt-in (``CODE_EXEC_ENABLED=true``); when it is off the validation
report honestly reports ``passed=None`` instead of claiming a fake pass.
"""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from .sandbox import ExecutionPolicy, SandboxViolation, run_sandboxed
from .tools_registry import code_exec_flag_enabled

MAX_PACKAGE_FILES = 200
MAX_PACKAGE_BYTES = 5 * 1024 * 1024
DEFAULT_PRIMARY_COLOR = "#2563eb"
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


class DeliverableError(ValueError):
    """Invalid deliverable input (oversized package, unsafe path, etc.)."""


def _text(value: Any, default: str = "", *, limit: int = 20_000) -> str:
    if value is None:
        return default
    text = str(value)
    return text[:limit] if len(text) > limit else text


def _esc(value: Any) -> str:
    """Escape every piece of user text before it enters an HTML template."""
    return html.escape(_text(value), quote=True)


def _color(value: Any) -> str:
    candidate = _text(value, DEFAULT_PRIMARY_COLOR, limit=32).strip()
    return candidate if COLOR_RE.fullmatch(candidate) else DEFAULT_PRIMARY_COLOR


def _slug(value: Any, fallback: str) -> str:
    slug = _SLUG_RE.sub("-", _text(value).strip().lower()).strip("-")[:48]
    return slug or fallback


def _safe_relative(name: str) -> str:
    """Validate a package/workspace-relative path (no traversal, no absolute)."""
    raw = str(name)
    if not raw or "\x00" in raw or "\\" in raw:
        raise DeliverableError(f"Invalid deliverable path: {raw!r}")
    parsed = PurePosixPath(raw)
    if parsed.is_absolute() or ".." in parsed.parts or parsed.drive:
        raise DeliverableError(f"Unsafe deliverable path (traversal/absolute): {raw!r}")
    normalized = parsed.as_posix().lstrip("./")
    if not normalized or normalized.startswith("/"):
        raise DeliverableError(f"Invalid deliverable path: {raw!r}")
    return normalized


def _safe_child(root: Path, name: str) -> Path:
    target = (root / _safe_relative(name)).resolve()
    if not target.is_relative_to(root.resolve()):
        raise DeliverableError(f"Path escapes workspace: {name!r}")
    return target


def _sections(spec: Mapping[str, Any]) -> list[dict[str, str]]:
    raw = spec.get("sections") or []
    if not isinstance(raw, (list, tuple)):
        raw = []
    result: list[dict[str, str]] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            item = {"body": str(item)}
        title = _text(item.get("title"), f"Section {index}", limit=500)
        body = _text(item.get("body"), "", limit=20_000)
        section_id = _slug(item.get("id") or title, f"section-{index}")
        result.append({"id": section_id, "title": title, "body": body})
    if not result:
        result.append(
            {
                "id": "about",
                "title": "About",
                "body": _text(spec.get("tagline"), "Generated with the deliverables service."),
            }
        )
    return result


@dataclass
class SiteScaffold:
    """Render a static site from a (possibly hostile) spec dictionary."""

    spec: dict[str, Any] = field(default_factory=dict)

    @property
    def business_name(self) -> str:
        return _text(self.spec.get("business_name"), "Example Business", limit=200)

    @property
    def tagline(self) -> str:
        return _text(self.spec.get("tagline"), "", limit=1_000)

    @property
    def contact_email(self) -> str:
        return _text(self.spec.get("contact_email"), "hello@example.com", limit=200)

    @property
    def primary_color(self) -> str:
        return _color(self.spec.get("primary_color"))

    def render(self) -> dict[str, str]:
        """Return ``{relative_path: utf8_content}`` for the whole site."""
        sections = _sections(self.spec)
        name = _esc(self.business_name)
        tagline = _esc(self.tagline)
        email = _esc(self.contact_email)
        color = self.primary_color

        head = [
            "<!DOCTYPE html>",
            '<html lang="en">',
            "<head>",
            '  <meta charset="utf-8">',
            '  <meta name="viewport" content="width=device-width, initial-scale=1">',
            f"  <title>{name}</title>",
            '  <meta name="description" content="' + tagline + '">',
            '  <link rel="stylesheet" href="styles.css">',
            "</head>",
            "<body>",
            '  <a class="skip-link" href="#main">Skip to content</a>',
            '  <header class="site-header">',
            '    <div class="brand">' + name + "</div>",
            '    <button class="nav-toggle" type="button" aria-controls="site-nav" '
            'aria-expanded="false" aria-label="Toggle navigation">Menu</button>',
            '    <nav aria-label="Primary">',
            '      <ul id="site-nav" class="nav-list">',
        ]
        for section in sections:
            head.append(
                f'        <li><a href="#{_esc(section["id"])}">{_esc(section["title"])}</a></li>'
            )
        head.extend(
            [
                '        <li><a href="#contact">Contact</a></li>',
                "      </ul>",
                "    </nav>",
                "  </header>",
                '  <main id="main">',
                '    <section class="hero" id="top">',
                f"      <h1>{name}</h1>",
                f"      <p class=\"tagline\">{tagline}</p>",
                "    </section>",
            ]
        )
        for section in sections:
            sid = _esc(section["id"])
            body_html = _esc(section["body"]).replace("\n", "<br>")
            head.extend(
                [
                    f'    <section id="{sid}" aria-labelledby="{sid}-title">',
                    f'      <h2 id="{sid}-title">{_esc(section["title"])}</h2>',
                    f"      <p>{body_html}</p>",
                    "    </section>",
                ]
            )
        head.extend(
            [
                '    <section id="contact" aria-labelledby="contact-title">',
                '      <h2 id="contact-title">Contact</h2>',
                '      <form id="contact-form" novalidate>',
                '        <label for="field-name">Name</label>',
                '        <input id="field-name" name="name" type="text" required>',
                '        <label for="field-email">Email</label>',
                '        <input id="field-email" name="email" type="email" required>',
                '        <label for="field-message">Message</label>',
                '        <textarea id="field-message" name="message" rows="4" required></textarea>',
                '        <p id="form-error" class="form-error" role="alert"></p>',
                '        <p id="form-status" class="form-status" role="status"></p>',
                '        <button type="submit">Send message</button>',
                "      </form>",
                "    </section>",
                "  </main>",
                "  <footer>",
                f'    <p>Contact: <a href="mailto:{email}">{email}</a></p>',
                "  </footer>",
                '  <script src="app.js" defer></script>',
                "</body>",
                "</html>",
                "",
            ]
        )

        css = f""":root {{
  --primary: {color};
  --ink: #101827;
  --muted: #4b5563;
  --bg: #f8fafc;
}}

* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 16px/1.6 system-ui, -apple-system, Segoe UI, sans-serif;
       color: var(--ink); background: var(--bg); }}
a {{ color: var(--primary); }}
.skip-link {{ position: absolute; left: -9999px; }}
.skip-link:focus {{ left: 8px; top: 8px; background: #fff; padding: 8px; }}
.site-header {{ display: flex; align-items: center; justify-content: space-between;
                gap: 1rem; padding: 1rem 5%; background: var(--primary); color: #fff; }}
.site-header a {{ color: #fff; text-decoration: none; }}
.brand {{ font-weight: 700; font-size: 1.2rem; }}
.nav-list {{ display: flex; gap: 1rem; list-style: none; margin: 0; padding: 0; }}
.nav-toggle {{ display: none; background: transparent; border: 1px solid currentColor;
               color: inherit; border-radius: 6px; padding: .4rem .7rem; }}
main {{ max-width: 64rem; margin: 0 auto; padding: 1rem 5% 3rem; }}
section {{ padding: 1.5rem 0; border-bottom: 1px solid #e5e7eb; }}
.hero h1 {{ font-size: clamp(2rem, 5vw, 3.25rem); margin-bottom: .25rem; }}
.tagline {{ color: var(--muted); font-size: 1.15rem; }}
form {{ display: grid; gap: .5rem; max-width: 32rem; }}
input, textarea {{ padding: .6rem; border: 1px solid #cbd5e1; border-radius: 6px;
                   font: inherit; }}
button[type="submit"] {{ background: var(--primary); color: #fff; border: 0;
                         border-radius: 6px; padding: .65rem 1rem; cursor: pointer; }}
.form-error {{ color: #b91c1c; min-height: 1.4em; }}
.form-status {{ color: #166534; min-height: 1.4em; }}
footer {{ padding: 1.5rem 5%; background: #0f172a; color: #e2e8f0; }}
footer a {{ color: #93c5fd; }}

@media (max-width: 700px) {{
  .site-header {{ flex-wrap: wrap; }}
  .nav-toggle {{ display: inline-block; }}
  .nav-list {{ display: none; width: 100%; flex-direction: column; gap: .5rem; }}
  .nav-list.is-open {{ display: flex; }}
}}
"""

        js = """"use strict";
(function () {
  // Accessible navigation toggle (no external dependencies).
  var toggle = document.querySelector(".nav-toggle");
  var nav = document.getElementById("site-nav");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      var open = nav.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }

  // Client-side form validation with inline, accessible error reporting.
  var form = document.getElementById("contact-form");
  if (!form) { return; }
  var error = document.getElementById("form-error");
  var status = document.getElementById("form-status");
  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var email = form.querySelector('input[name="email"]');
    var message = form.querySelector('textarea[name="message"]');
    var problem = "";
    if (!email || !/^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$/.test(email.value.trim())) {
      problem = "Enter a valid email address.";
    } else if (!message || message.value.trim().length < 3) {
      problem = "Enter a message of at least 3 characters.";
    }
    if (error) { error.textContent = problem; }
    if (status) { status.textContent = ""; }
    if (!problem) {
      form.reset();
      if (status) { status.textContent = "Message validated locally."; }
    }
  });
})();
"""

        readme = f"""# {_text(self.business_name, 'Example Business', limit=200)} — generated site

This directory contains a real, self-contained static site produced by the
deliverables service. No build step or network access is required.

## Files

- `index.html` — semantic HTML5 with a viewport meta tag and contact form.
- `styles.css` — responsive stylesheet (mobile navigation at <= 700px).
- `app.js` — navigation toggle and client-side form validation.
- `assets/` — placeholder directory for images and other static assets.
- `tests/test_site.py` — generated smoke tests asserting the files above.
- `README.md` — this file.

## Verify

From this directory run:

    python -m pytest -q tests

User-supplied text in this site is HTML-escaped by the generator.
"""

        test_source = "\n".join(
            [
                '"""Generated smoke tests — verify the real files on disk."""',
                "from html import escape",
                "from pathlib import Path",
                "",
                "ROOT = Path(__file__).resolve().parents[1]",
                f"BUSINESS_NAME = {self.business_name!r}",
                f"TAGLINE = {self.tagline!r}",
                f"SECTIONS = {[(s['id'], s['title']) for s in sections]!r}",
                "",
                "",
                "def _index():",
                '    return (ROOT / "index.html").read_text(encoding="utf-8")',
                "",
                "",
                "def test_generated_files_exist():",
                '    for name in ("index.html", "styles.css", "app.js", "README.md",',
                '               "assets/.gitkeep", "tests/test_site.py"):',
                "        assert (ROOT / name).is_file(), name",
                "",
                "",
                "def test_title_is_escaped_and_viewport_present():",
                "    text = _index()",
                '    assert "<title>" + escape(BUSINESS_NAME) + "</title>" in text',
                '    assert \'name="viewport"\' in text',
                "",
                "",
                "def test_sections_are_rendered():",
                "    text = _index()",
                '    assert text.count("<section") >= 1 + len(SECTIONS)',
                "    for section_id, title in SECTIONS:",
                '        assert \'id="\' + escape(section_id) + \'"\' in text',
                "        assert escape(title) in text",
                "",
                "",
                "def test_semantic_tags_present():",
                "    text = _index()",
                '    for tag in ("<header", "<nav", "<main", "<section", "<footer", "<form"):',
                "        assert tag in text, tag",
                "",
                "",
                "def test_navigation_and_validation_scripts_present():",
                "    text = _index()",
                '    assert \'class="nav-toggle"\' in text',
                '    assert \'id="form-error"\' in text',
                "    script = (ROOT / \"app.js\").read_text(encoding=\"utf-8\")",
                '    assert "aria-expanded" in script',
                '    assert "addEventListener" in script and "email" in script',
                "    css = (ROOT / \"styles.css\").read_text(encoding=\"utf-8\")",
                '    assert "@media" in css',
                "",
                "",
                "def test_raw_markup_payload_is_not_injected():",
                "    text = _index()",
                '    assert "<script>alert(1)</script>" not in text',
                "",
                "",
            ]
        )

        return {
            "index.html": "\n".join(head),
            "styles.css": css,
            "app.js": js,
            "README.md": readme,
            "assets/.gitkeep": "# Placeholder for static assets.\n",
            "tests/test_site.py": test_source,
        }


def produce_static_site(spec: dict[str, Any], workspace: Path) -> list[Path]:
    """Write a real static site into ``workspace``; return every written path."""
    root = Path(workspace).resolve()
    root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for relative, content in sorted(SiteScaffold(spec or {}).render().items()):
        target = _safe_child(root, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.resolve().is_relative_to(root):
            raise DeliverableError(f"Path escaped workspace: {relative!r}")
        target.write_text(content, encoding="utf-8")
        written.append(target)
    return written


def _md_cell(value: Any) -> str:
    return _text(value).replace("|", "\\|").replace("\n", "<br>")


def produce_documents(kind: str, spec: dict[str, Any]) -> dict[str, str]:
    """Produce a markdown report, CSV dataset and markdown table as real text."""
    spec = spec or {}
    slug = _slug(kind, "report")
    sections = _sections(spec)
    name = _text(spec.get("business_name"), "Example Business", limit=200)
    tagline = _text(spec.get("tagline"), "", limit=1_000)
    label = "Business" if "business" in slug else "Research" if "research" in slug else "Report"

    report = [
        f"# {name} — {label}",
        "",
        "Generated by the deliverables service. Citation markers below are "
        "**placeholders**: no source has been verified.",
        "",
        "## Executive summary",
        "",
        tagline or f"This {label.lower()} report covers {len(sections)} section(s).",
        "",
        "## Findings",
        "",
    ]
    for index, section in enumerate(sections, start=1):
        report.extend(
            [
                f"### {index}. {section['title']}",
                "",
                section["body"] or "_No body provided._",
                "",
                f"Citation placeholder [{index}] — replace with a verified source.",
                "",
            ]
        )
    report.extend(["## References", ""])
    for index in range(1, len(sections) + 1):
        report.append(f"[{index}]: Citation placeholder — unverified; verify before use.")
    report.append("")

    csv_buffer = io.StringIO(newline="")
    writer = csv.writer(csv_buffer, lineterminator="\n")
    writer.writerow(["section_id", "title", "body"])
    writer.writerow(["meta", name, tagline])
    for section in sections:
        writer.writerow([section["id"], section["title"], section["body"]])

    table = [
        f"# {name} — data table",
        "",
        "| section_id | title | body |",
        "| --- | --- | --- |",
        f"| meta | {_md_cell(name)} | {_md_cell(tagline)} |",
    ]
    for section in sections:
        table.append(
            f"| {_md_cell(section['id'])} | {_md_cell(section['title'])} | "
            f"{_md_cell(section['body'])} |"
        )
    table.append("")

    return {
        f"{slug}_report.md": "\n".join(report),
        f"{slug}_dataset.csv": csv_buffer.getvalue(),
        f"{slug}_table.md": "\n".join(table),
    }


def _tail(value: str, limit: int = 4_000) -> str:
    text = str(value or "")
    return text[-limit:]


def produce_code_package(files: Mapping[str, str | bytes]) -> bytes:
    """Build a deterministic zip archive plus a sha256 ``manifest.json``."""
    if len(files) > MAX_PACKAGE_FILES:
        raise DeliverableError(
            f"Too many files: {len(files)} > {MAX_PACKAGE_FILES}"
        )
    prepared: list[tuple[str, bytes]] = []
    seen: set[str] = set()
    total = 0
    for original, content in sorted(files.items()):
        name = _safe_relative(original)
        if name in seen:
            raise DeliverableError(f"Duplicate deliverable path: {name!r}")
        seen.add(name)
        if name == "manifest.json":
            raise DeliverableError("manifest.json is reserved")
        data = (
            bytes(content)
            if isinstance(content, (bytes, bytearray))
            else str(content).encode("utf-8")
        )
        total += len(data)
        if total > MAX_PACKAGE_BYTES:
            raise DeliverableError(
                f"Deliverable package exceeds {MAX_PACKAGE_BYTES} byte limit"
            )
        prepared.append((name, data))

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "file_count": len(prepared),
        "total_bytes": total,
        "files": {
            name: {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
            for name, data in prepared
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in prepared:
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
        info = zipfile.ZipInfo("manifest.json", date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, json.dumps(manifest, sort_keys=True, indent=2))
    return buffer.getvalue()


class _SiteParser(HTMLParser):
    """Minimal structural parser for generated HTML (no lxml dependency)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.in_title = False
        self.viewport = False
        self.sections = 0
        self.tags: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.add(tag)
        if tag == "title":
            self.in_title = True
        if tag == "section":
            self.sections += 1
        if tag == "meta":
            attributes = {str(k).lower(): (v or "") for k, v in attrs}
            if attributes.get("name", "").lower() == "viewport":
                self.viewport = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)

    @property
    def title(self) -> str:
        return "".join(self.title_parts).strip()


def validate_static_site(workspace: Path) -> dict[str, Any]:
    """Statically check the site and execute its pytest suite in the sandbox.

    When ``CODE_EXEC_ENABLED`` is false the execution check has ``passed=None``
    and the overall result is ``None`` — never a fabricated green result.
    """
    root = Path(workspace).resolve()
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool | None, evidence: str, **extra: Any) -> None:
        entry: dict[str, Any] = {"name": name, "passed": passed, "evidence": evidence}
        entry.update(extra)
        checks.append(entry)

    index = root / "index.html"
    if not index.is_file():
        add("index_html_exists", False, "index.html is missing")
        parser = None
    else:
        add("index_html_exists", True, f"{index.stat().st_size} bytes")
        parser = _SiteParser()
        try:
            parser.feed(index.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            add("html_parse", False, f"index.html could not be parsed: {exc}")
            parser = None

    if parser is not None:
        add(
            "title_present",
            bool(parser.title),
            f"title={parser.title[:120]!r}",
        )
        add(
            "viewport_meta_present",
            parser.viewport,
            "meta name=viewport found" if parser.viewport else "meta name=viewport missing",
        )
        add(
            "sections_present",
            parser.sections >= 1,
            f"section elements: {parser.sections}",
        )
        required = {"html", "head", "body", "header", "nav", "main", "section", "footer"}
        missing = sorted(required - parser.tags)
        add(
            "semantic_tags_present",
            not missing,
            "all required semantic tags present"
            if not missing
            else "missing semantic tags: " + ", ".join(missing),
        )

    companions = ["styles.css", "app.js", "README.md", "assets/.gitkeep", "tests/test_site.py"]
    missing_files = [name for name in companions if not (root / name).is_file()]
    add(
        "companion_files_present",
        not missing_files,
        "all companion files present"
        if not missing_files
        else "missing files: " + ", ".join(missing_files),
    )

    code_execution_enabled = bool(code_exec_flag_enabled())
    if not code_execution_enabled:
        add(
            "sandbox_pytest",
            None,
            "code execution disabled: generated pytest suite was NOT run",
            reason="code execution disabled",
            stdout_tail="",
            stderr_tail="",
        )
    else:
        tests_dir = root / "tests"
        if not tests_dir.is_dir():
            add(
                "sandbox_pytest",
                False,
                "tests/ directory missing: cannot execute generated suite",
                stdout_tail="",
                stderr_tail="",
            )
        else:
            policy = ExecutionPolicy(
                storage_root=root,
                workdir=root,
                timeout_s=60,
                allow_network=False,
                input_paths=(tests_dir,),
            )
            try:
                result = run_sandboxed(
                    [sys.executable, "-m", "pytest", "-q", str(tests_dir)],
                    policy,
                )
                stdout_tail = _tail(result.get("stdout", ""))
                stderr_tail = _tail(result.get("stderr", ""))
                passed = bool(result.get("ok")) and not bool(result.get("timed_out"))
                evidence = (
                    f"exit_code={result.get('exit_code')} timed_out={result.get('timed_out')} "
                    f"stdout_tail={stdout_tail!r} stderr_tail={stderr_tail!r}"
                )
                add(
                    "sandbox_pytest",
                    passed,
                    evidence,
                    stdout_tail=stdout_tail,
                    stderr_tail=stderr_tail,
                    exit_code=result.get("exit_code"),
                    timed_out=result.get("timed_out"),
                )
            except SandboxViolation as exc:
                add(
                    "sandbox_pytest",
                    False,
                    f"sandbox violation: {exc}",
                    stdout_tail="",
                    stderr_tail=str(exc),
                )

    values = [check["passed"] for check in checks]
    overall: bool | None
    if any(value is False for value in values):
        overall = False
    elif any(value is None for value in values):
        overall = None
    else:
        overall = True

    report: dict[str, Any] = {
        "checks": checks,
        "passed": overall,
        "code_execution_enabled": code_execution_enabled,
    }
    if not code_execution_enabled:
        report["reason"] = "code execution disabled"
    return report


__all__ = [
    "SiteScaffold",
    "DeliverableError",
    "produce_static_site",
    "produce_documents",
    "produce_code_package",
    "validate_static_site",
    "MAX_PACKAGE_FILES",
    "MAX_PACKAGE_BYTES",
]
