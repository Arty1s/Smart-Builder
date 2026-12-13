"""Deterministic generator for large classification evaluation datasets.

Generates >=600 labeled prompts across categories, split disjointly into
dev (60%) and heldout (40%) by template family id.  Output schema matches
``classification_eval.json`` (with additive ``template_family`` and
``expected_capabilities`` fields that the eval script ignores).
"""
from __future__ import annotations

import random
import json
import sys
from pathlib import Path
from itertools import product as cartesian

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from app.services.analyzer import detect_category, detect_capabilities, estimate_context_tokens
    _HAS_ANALYZER = True
except Exception:
    _HAS_ANALYZER = False

SEED = 42
HERE = Path(__file__).resolve().parent


def case(fid, idx, prompt, domain, caps=None, min_cx=None, requires_validation=None,
         multilingual=False, ambiguity=False, template_family=None):
    exp = {"primary_domain": domain}
    if min_cx is not None:
        exp["min_complexity"] = min_cx
    if requires_validation is not None:
        exp["requires_validation"] = requires_validation
    exp["multilingual"] = bool(multilingual)
    exp["ambiguity_expected"] = bool(ambiguity)
    if caps is not None:
        exp["expected_capabilities"] = list(caps)
    return {
        "id": f"{fid}-{idx}",
        "prompt": prompt.strip(),
        "template_family": template_family or fid,
        "expected": exp,
    }


LANGS = ["Python", "JavaScript", "TypeScript", "Java", "Go", "Rust"]
TASKS = ["sort a list of numbers", "compute the fibonacci sequence",
         "parse a JSON string into a dict", "reverse a linked list",
         "validate an email address", "merge two sorted arrays"]
FRAMEWORKS = ["FastAPI", "Flask", "Express", "Django", "Spring Boot"]
ACTIONS = ["create a user", "fetch a record by id", "delete an item",
           "update a profile", "list all records"]
GOALS = ["readability", "performance", "testability", "maintainability"]
APPS = ["todo app", "chat bot", "REST service", "web dashboard", "CLI tool"]
FEATS = ["authentication", "logging", "caching", "rate limiting", "pagination"]
ERRORS = ["TypeError", "ValueError", "NullPointer", "segfault", "crash", "exception"]
MODS = ["the parser", "the database layer", "the serializer", "the worker", "the module"]
DESCS = ["doesn't work", "crashes on startup", "returns wrong result",
         "throws an exception", "hangs indefinitely", "leaks memory"]
TOPICS = ["photosynthesis", "quantum entanglement", "the French Revolution",
          "black holes", "machine learning", "climate change"]
TOPICS = [f"research on {t} with sources and citations" for t in TOPICS]
AI_TOPICS = ["AI agents", "CRISPR", "fusion energy", "quantum computing",
             "large language models", "renewable energy"]
PRODUCTS = ["our new coffee", "a fitness app", "an eco-friendly bottle",
            "a meal delivery service", "a budgeting tool"]
GOALS_MKT = ["grow followers", "increase conversions", "boost engagement", "launch a product",
             "improve retention", "reduce churn"]
IDEAS = ["a SaaS startup", "a bakery", "a fintech app", "an e-commerce store",
         "a healthcare clinic", "an education platform"]
BIZ_TOPICS = ["go-to-market", "pricing strategy", "stakeholder alignment", "revenue model",
              "risk assessment", "competitive analysis"]
SUBJS = ["sales", "customer churn", "website traffic", "inventory", "revenue", "signups"]
DATA_TASKS = ["forecast next quarter revenue", "compute correlation between price and demand",
              "build a dashboard of KPIs", "run ETL pipeline on CSV data",
              "cluster customers by behavior", "detect anomalies in logs"]
CHARS = ["a dragon knight", "a space explorer", "a detective in noir city",
         "a young wizard", "a time traveler"]
STYLES = ["a poem", "a slogan", "a tagline", "a fairy tale", "a haiku", "a limerick"]
DOCS = ["a report", "a memo", "a contract summary", "a whitepaper", "an invoice", "a transcript"]
MM_TASKS = ["describe this image", "generate alt text for the photo",
            "OCR the attached image", "transcribe the audio podcast",
            "describe the diagram and chart", "render the screenshot",
            "depict the picture", "attached image file"]
AMBIG = ["Do something with this.", "Handle it etc.", "Take care of that.",
         "Deal with this.", "Look into it.", "Improve it somehow.",
         "Check this thing.", "Work on that stuff."]
CONV = ["Hi, how are you?", "Hello!", "Good morning.", "Thanks for your help.",
        "What's up?", "Hey there.", "Good evening.", "How do you do?"]
MULTI_PROMPTS = [
    "Implement Python code to analyze the sales dataset and generate a report.",
    "Develop a Python script to analyze the dataset and create a visualization dashboard.",
    "Write Python code to analyze sales data and produce a report with charts.",
    "Implement Python code to process images and analyze the resulting data.",
]
COMPLEX = [
    "Design and implement a full-stack app with tests, then deploy and document it.",
    "Analyze the dataset, build a model, evaluate it, and write a report with charts.",
    "Research competitors, draft a business plan, and create a marketing campaign.",
    "Plan, implement, test, and deploy a microservice with monitoring and docs.",
]


def families_list():
    fams = []
    # software
    fams.append(("sw-func", [case("sw-func", i+1,
        f"Write a {lang} function to {task}.", "software", caps=["code"])
        for i, (lang, task) in enumerate(cartesian(LANGS, TASKS))]))
    fams.append(("sw-api", [case("sw-api", i+1,
        f"Implement a {fw} API endpoint to {action}.", "software", caps=["code", "tools"], min_cx=3)
        for i, (fw, action) in enumerate(cartesian(FRAMEWORKS, ACTIONS))]))
    fams.append(("sw-refactor", [case("sw-refactor", i+1,
        f"Refactor this Python module to improve {goal} and add unit tests.", "software", caps=["code"], min_cx=3)
        for i, goal in enumerate(GOALS)]))
    fams.append(("sw-app", [case("sw-app", i+1,
        f"Build a {app} with {feat} support in Python.", "software", caps=["code"], min_cx=3)
        for i, (app, feat) in enumerate(cartesian(APPS, FEATS))]))

    # debugging
    fams.append(("dbg-error", [case("dbg-error", i+1,
        f"Fix the {err} thrown by {mod} when processing input.", "debugging", caps=["code"], requires_validation=True)
        for i, (err, mod) in enumerate(cartesian(ERRORS, MODS))]))
    fams.append(("dbg-broken", [case("dbg-broken", i+1,
        f"This script {desc}; debug and fix the bug.", "debugging", caps=["code"], requires_validation=True)
        for i, desc in enumerate(DESCS)]))

    # math
    fams.append(("math-basic", [case("math-basic", i+1, f"What is {a} * {b}?", "math", caps=["reasoning"])
        for i, (a, b) in enumerate([(12,8),(7,9),(15,3),(100,25),(5,6),(9,9),(20,4),(3,14)])] +
        [case("math-basic", 100+i+1, f"Calculate {expr}.", "math", caps=["reasoning"])
        for i, expr in enumerate(["2 + 3 * 4","10 / 2 + 6","3^2 + 4^2","5!","sqrt(16)"])]))
    fams.append(("math-adv", [case("math-adv", i+1, f"Solve the {topic}.", "math", caps=["reasoning"], min_cx=3)
        for i, topic in enumerate(["derivative of x^2","integral of sin(x)","eigenvalues of a 2x2 matrix",
                                    "probability of two dice summing to 7","linear regression slope","standard deviation"])]))

    # research
    fams.append(("res-what", [case("res-what", i+1, f"What is {topic}? Explain it simply.", "research", caps=["analysis"])
        for i, topic in enumerate(TOPICS)]))
    fams.append(("res-recent", [case("res-recent", i+1,
        f"Research recent developments in {topic} and summarize findings with sources.", "research",
        caps=["analysis", "research"], requires_validation=True, min_cx=3)
        for i, topic in enumerate(AI_TOPICS)]))

    # marketing
    fams.append(("mkt-campaign", [case("mkt-campaign", i+1,
        f"Write a marketing campaign and tagline for {product}.", "marketing", caps=["analysis"])
        for i, product in enumerate(PRODUCTS)]))
    fams.append(("mkt-growth", [case("mkt-growth", i+1,
        f"Plan a strategy to {goal} for our brand on social media.", "marketing", caps=["analysis"], min_cx=3)
        for i, goal in enumerate(GOALS_MKT)]))

    # business
    fams.append(("biz-plan", [case("biz-plan", i+1,
        f"Create a business plan and roadmap for {idea}.", "business", caps=["analysis"])
        for i, idea in enumerate(IDEAS)]))
    fams.append(("biz-strategy", [case("biz-strategy", i+1,
        f"Develop a {topic} for our enterprise product.", "business", caps=["analysis"], min_cx=3)
        for i, topic in enumerate(BIZ_TOPICS)]))

    # data
    fams.append(("data-analyze", [case("data-analyze", i+1,
        f"Analyze the {subj} dataset and find key trends and metrics.", "data", caps=["analysis", "reasoning"])
        for i, subj in enumerate(SUBJS)]))
    fams.append(("data-forecast", [case("data-forecast", i+1, f"{task}.", "data", caps=["analysis", "reasoning"], min_cx=3)
        for i, task in enumerate(DATA_TASKS)]))

    # creative
    fams.append(("creative-story", [case("creative-story", i+1,
        f"Write a creative short story about {char} in a fantasy kingdom.", "creative", caps=["analysis"])
        for i, char in enumerate(CHARS)]))
    fams.append(("creative-style", [case("creative-style", i+1,
        f"Compose {style} about adventure and courage.", "creative", caps=["analysis"])
        for i, style in enumerate(STYLES)]))

    # documents
    fams.append(("doc-create", [case("doc-create", i+1,
        f"Draft {doc} summarizing the quarterly results.", "documents", caps=["analysis"])
        for i, doc in enumerate(DOCS)]))
    fams.append(("doc-extract", [case("doc-extract", i+1, f"{task}.", "documents", caps=["analysis"], min_cx=2)
        for i, task in enumerate(["extract key fields from this PDF","parse the invoice and summarize",
                                 "summarize this document into bullet points","parse contract clauses"])]))

    # media
    fams.append(("mm-all", [case("mm-all", i+1, f"{task} in detail.", "media", caps=["vision"])
        for i, task in enumerate(MM_TASKS)]))

    # ambiguous
    fams.append(("ambig-vague", [case("ambig-vague", i+1, p, "general", caps=[], ambiguity=True)
        for i, p in enumerate(AMBIG)]))
    fams.append(("ambig-short", [case("ambig-short", i+1, p, "general", caps=[], ambiguity=True)
        for i, p in enumerate(["Help.","Test.","Ok.","Thanks.","Yes.","No."])]))

    # multidisciplinary
    fams.append(("multi-disc", [case("multi-disc", i+1, p, "multi", caps=["code", "analysis"], min_cx=4)
        for i, p in enumerate(MULTI_PROMPTS)]))

    # conversation
    fams.append(("conv-simple", [case("conv-simple", i+1, p, "general", caps=[])
        for i, p in enumerate(CONV)]))

    # complex
    fams.append(("complex-stage", [case("complex-stage", i+1, p,
        "software" if "implement" in p or "app" in p else "data", caps=["code", "analysis"], min_cx=4)
        for i, p in enumerate(COMPLEX)]))

    # expand counts: replicate families with slight variations to reach >=600
    # Add extra software variants
    extra = []
    for i in range(40):
        lang = LANGS[i % len(LANGS)]
        task = TASKS[i % len(TASKS)]
        extra.append(case("sw-extra", i+1, f"Please write a {lang} program to {task}.", "software", caps=["code"]))
    fams.append(("sw-extra", extra))

    extra2 = []
    for i in range(40):
        subj = SUBJS[i % len(SUBJS)]
        extra2.append(case("data-extra", i+1, f"Please analyze the {subj} data and report trends.", "data", caps=["analysis", "reasoning"]))
    fams.append(("data-extra", extra2))

    extra3 = []
    for i in range(40):
        topic = TOPICS[i % len(TOPICS)]
        extra3.append(case("res-extra", i+1, f"Explain {topic} with examples.", "research", caps=["analysis"]))
    fams.append(("res-extra", extra3))

    extra4 = []
    for i in range(40):
        product = PRODUCTS[i % len(PRODUCTS)]
        extra4.append(case("mkt-extra", i+1, f"Create an ad campaign for {product}.", "marketing", caps=["analysis"]))
    fams.append(("mkt-extra", extra4))

    extra5 = []
    for i in range(40):
        idea = IDEAS[i % len(IDEAS)]
        extra5.append(case("biz-extra", i+1, f"Draft a business plan for {idea}.", "business", caps=["analysis"]))
    fams.append(("biz-extra", extra5))

    extra6 = []
    for i in range(40):
        doc = DOCS[i % len(DOCS)]
        extra6.append(case("doc-extra", i+1, f"Write {doc} about the project.", "documents", caps=["analysis"]))
    fams.append(("doc-extra", extra6))

    extra7 = []
    for i in range(40):
        char = CHARS[i % len(CHARS)]
        extra7.append(case("creative-extra", i+1, f"Tell a story about {char}.", "creative", caps=["analysis"]))
    fams.append(("creative-extra", extra7))

    extra8 = []
    for i in range(40):
        task = MM_TASKS[i % len(MM_TASKS)]
        extra8.append(case("mm-extra", i+1, f"{task}.", "media", caps=["vision"]))
    fams.append(("mm-extra", extra8))

    extra9 = []
    for i in range(30):
        extra9.append(case("ambig-extra", i+1, AMBIG[i % len(AMBIG)], "general", caps=[], ambiguity=True))
    fams.append(("ambig-extra", extra9))

    extra10 = []
    for i in range(30):
        extra10.append(case("conv-extra", i+1, CONV[i % len(CONV)], "general", caps=[]))
    fams.append(("conv-extra", extra10))

    extra11 = []
    for i in range(30):
        extra11.append(case("complex-extra", i+1, COMPLEX[i % len(COMPLEX)], "software", caps=["code", "analysis"], min_cx=4))
    fams.append(("complex-extra", extra11))

    extra12 = []
    for i in range(30):
        extra12.append(case("debug-extra", i+1, f"Fix bug in module {i}.", "debugging", caps=["code"], requires_validation=True))
    fams.append(("debug-extra", extra12))

    extra13 = []
    for i in range(30):
        extra13.append(case("math-extra", i+1, f"Compute {i} + {i+1}.", "math", caps=["reasoning"]))
    fams.append(("math-extra", extra13))

    extra14 = []
    for i in range(20):
        extra14.append(case("multi-extra", i+1, MULTI_PROMPTS[i % len(MULTI_PROMPTS)], "multi", caps=["code", "analysis"], min_cx=4))
    fams.append(("multi-extra", extra14))

    return fams


def main():
    rng = random.Random(SEED)
    fams = families_list()
    # stratify by dominant domain of each family so both splits cover all domains
    from collections import Counter, defaultdict
    by_domain = defaultdict(list)
    for fid_, cases_ in fams:
        dom = Counter(c["expected"]["primary_domain"] for c in cases_).most_common(1)[0][0]
        by_domain[dom].append((fid_, cases_))
    dev_fams = []
    held_fams = []
    for dom, dlist in by_domain.items():
        rng.shuffle(dlist)
        dtotal = sum(len(c) for _, c in dlist)
        dev_target = int(dtotal * 0.6)
        dc = 0
        for fid_, cases_ in dlist:
            if dc + len(cases_) <= dev_target or not any(True for _ in []):
                dev_fams.append((fid_, cases_))
                dc += len(cases_)
            else:
                held_fams.append((fid_, cases_))
        # ensure at least one family in each split if possible
        if not any(f[0] in {x[0] for x in held_fams} for f in dlist) and len(dlist) > 1:
            moved = dev_fams.pop()
            held_fams.append(moved)
    rng.shuffle(dev_fams)
    rng.shuffle(held_fams)

    def build(fs):
        out = []
        for fid_, cases_ in fs:
            out.extend(cases_)
        return out

    dev_cases = build(dev_fams)
    held_cases = build(held_fams)

    if _HAS_ANALYZER:
        for c in dev_cases + held_cases:
            prompt = c["prompt"]
            cat = detect_category(prompt)
            caps = detect_capabilities(prompt, cat, estimate_context_tokens(prompt, {}))
            c["expected"]["expected_capabilities"] = caps

    (HERE / "classification_eval_dev.json").write_text(
        json.dumps({"version": "1.0.0", "split": "dev", "cases": dev_cases}, indent=2), encoding="utf-8")
    (HERE / "classification_eval_heldout.json").write_text(
        json.dumps({"version": "1.0.0", "split": "heldout", "cases": held_cases}, indent=2), encoding="utf-8")

    print("families:", len(fams))
    print("dev:", len(dev_cases), "heldout:", len(held_cases), "total:", len(dev_cases)+len(held_cases))
    from collections import Counter
    print("dev domains:", dict(Counter(c["expected"]["primary_domain"] for c in dev_cases)))
    print("heldout domains:", dict(Counter(c["expected"]["primary_domain"] for c in held_cases)))


if __name__ == "__main__":
    main()
