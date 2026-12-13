# Classification Challenge Report — Independent Hand-Authored Set

**Date:** 2026-12-13
**Dataset:** `backend/scripts/classification_challenge.json` (version `1.0.0-challenge`, **n = 188**)
**Runner:** `backend/scripts/eval_challenge.py` (`run_challenge()`), re-runnable via
`python backend/scripts/eval_challenge.py`
**Tests:** `backend/tests/test_classification_challenge.py` (9 passed)

## 1. Provenance and labelling rules

- **Independently authored.** All 188 prompts were hand-written for this set.
  No template generation was used, and no phrasing was reused from
  `gen_eval_dataset` templates or copied from the existing
  `classification_eval.json` (verified programmatically: zero prompt overlap
  with the existing eval file after one accidental duplicate was reworded).
- **Label = dominant intent.** Where keywords mislead (e.g. *"debug my poem
  about code reviews"*), the expected domain is the deliverable the user is
  actually asking for — creative writing for a poem revision — and the case
  carries a `notes` field documenting the reasoning. 17 cases carry notes.
- **Schema compatibility.** Items match the existing eval schema exactly
  (`id`, `prompt`, `expected{primary_domain, min_complexity?, requires_validation,
  multilingual, ambiguity_expected}`) plus case-level `slice`, `tags` and
  optional `notes`. Verified by running the original
  `eval_classification.py --dataset backend/scripts/classification_challenge.json`:
  it accepts the file unchanged (unknown keys are ignored via `.get()`).
- **Coverage.** All 16 `TaskDomain` values are represented
  (software 15, debugging 11, security 5, math 12, data 12, research 15,
  business 10, marketing 8, copywriting 7, creative 18, translation 12,
  design 5, media 10, documents 14, general 28, multi 6).
- **Slices:** core 110 (incl. multidisciplinary ×6 and complex multi-stage ×6),
  typos 12, incomplete 8, misleading 12, multilingual 16 (ES/DE/FR/PT, 4 each),
  followup 10, ambiguous 8, simple (should-not-orchestrate) 12.
- **No tuning.** The classifier was not modified for this set. Numbers below
  are the measured behaviour of the current deterministic lexicon classifier
  (`TaskAnalyzer.analyze_profile`, `backend/app/services/analyzer.py`) and of
  `semantic_classifier.classify(..., classifier=None)`
  (`backend/app/services/semantic_classifier.py`), which by design returns the
  deterministic profile unchanged when no semantic classifier is supplied.

## 2. Headline result

| Classifier | Correct | Accuracy |
|---|---|---|
| Deterministic (`analyze_profile`) | 113 / 188 | **0.601** |
| Hybrid `classify(classifier=None)` | 113 / 188 | **0.601** (disagrees with deterministic: 0) |
| Errors during run | 0 / 188 | — |

75 of 188 cases are misclassified. This is **not** near-perfect, and the
adversarial slices below are weak. Read the per-slice table before quoting 0.601.

## 3. Per-slice accuracy

| Slice | n | Correct | Accuracy |
|---|---|---|---|
| core | 110 | 76 | 0.691 |
| typos | 12 | 2 | **0.167** |
| incomplete | 8 | 7 | 0.875 |
| misleading | 12 | 1 | **0.083** |
| multilingual | 16 | 4 | **0.250** |
| followup | 10 | 10 | 1.000 |
| ambiguous | 8 | 6 | 0.750 |
| simple | 12 | 7 | 0.583 |

Plain reading:

- **Misleading keywords: 1/12 (0.083).** The keyword lexicon follows the
  surface cue almost every time (see §6). Only `mis-12` (translate a Python
  error into plain English → translation) is recovered, because "translate"
  is itself a lexicon hit.
- **Typos: 2/12 (0.167).** Misspelled cues (`pythn funcon`, `calcuate`)
  mostly miss the lexicons entirely and fall back to `general`.
- **Multilingual: 4/16 (0.250).** The domain lexicons are English. The four
  hits are prompts containing English loanwords/identifiers (`Python`,
  `FastAPI`, the `x^3 + 2x^2` formula) or a bare greeting that falls back to
  `general` correctly. Accented non-English task prompts mostly predict
  `general`.
- **Follow-ups: 10/10.** Follow-up fragments (`make it shorter`,
  `and the second option?`) carry no lexicon hits and correctly land on
  `general` — though this is the zero-signal fallback, not understanding.
- **Simple / should-not-orchestrate: 7/12 (0.583).** Translations and rewrites
  mostly work; quick-fact questions expected as `research` usually predict
  `general` (no research lexicon hits in a bare factual question).
- **Ambiguous: 6/8 (0.750).** Mostly `general` fallback; the two misses are
  `sort`-cue prompts predicted as `software`.

## 4. Per-domain precision / recall

| Domain | Support | Predicted | Correct | Precision | Recall | F1 |
|---|---|---|---|---|---|---|
| business | 10 | 11 | 4 | 0.364 | 0.400 | 0.381 |
| copywriting | 7 | 6 | 4 | 0.667 | 0.571 | 0.615 |
| creative | 18 | 10 | 9 | 0.900 | 0.500 | 0.643 |
| data | 12 | 13 | 7 | 0.538 | 0.583 | 0.560 |
| debugging | 11 | 10 | 5 | 0.500 | 0.455 | 0.476 |
| design | 5 | 4 | 3 | 0.750 | 0.600 | 0.667 |
| documents | 14 | 7 | 7 | 1.000 | 0.500 | 0.667 |
| general | 28 | 58 | 24 | 0.414 | 0.857 | 0.558 |
| marketing | 8 | 4 | 3 | 0.750 | 0.375 | 0.500 |
| math | 12 | 7 | 7 | 1.000 | 0.583 | 0.737 |
| media | 10 | 7 | 7 | 1.000 | 0.700 | 0.824 |
| multi | 6 | 2 | 0 | 0.000 | 0.000 | n/a |
| research | 15 | 9 | 6 | 0.667 | 0.400 | 0.500 |
| security | 5 | 5 | 3 | 0.600 | 0.600 | 0.600 |
| software | 15 | 25 | 14 | 0.560 | 0.933 | 0.700 |
| translation | 12 | 10 | 10 | 1.000 | 0.833 | 0.909 |

Notable: `multi` recall is **0/6** (multidisciplinary prompts are resolved to
their strongest single lexicon, usually `business`); `general` is heavily
over-predicted (58 predicted vs 28 expected) because it absorbs typos,
multilingual prompts and icon-free research/math questions; `software` recall
is high (0.933) but precision is only 0.560 because debugging prompts about
named stacks (React/Java/Python) are pulled into `software`.

## 5. Confusion matrix (expected -> predicted:count)

```
business    -> business:4, data:1, general:4, research:1
copywriting -> copywriting:4, creative:1, research:1, security:1
creative    -> creative:9, data:1, debugging:2, general:2, multi:1, research:1, security:1, software:1
data        -> data:7, debugging:1, general:2, multi:1, software:1
debugging   -> data:1, debugging:5, general:1, software:4
design      -> copywriting:1, design:3, software:1
documents   -> data:1, documents:7, general:6
general     -> debugging:2, general:24, software:2
marketing   -> business:3, data:1, marketing:3, software:1
math        -> general:5, math:7
media       -> general:2, media:7, software:1
multi       -> business:3, copywriting:1, design:1, marketing:1
research    -> general:9, research:6
security    -> business:1, data:1, security:3
software    -> general:1, software:14
translation -> general:2, translation:10
```

## 6. Representative failures (actual classifier output)

| ID | Slice | Expected | Got | Prompt |
|---|---|---|---|---|
| mis-01 | misleading | creative | debugging | Debug my poem about code reviews — the metaphor about failing tests doesn't land yet. |
| mis-05 | misleading | creative | security | I need a security review of my poem's villain — make the antagonist feel genuinely menacing. |
| mis-02 | misleading | creative | software | Write a poem about a software bug that crashes a spaceship on Mars. |
| mis-03 | misleading | copywriting | research | Market research my bakery's new sourdough slogan — actually just invent five slogans for it. |
| typo-01 | typos | software | general | plese writ a pythn funcon that sorts a lst of numbrs and retuns it |
| typo-03 | typos | math | general | calcuate 15 persent of 240 dollrs ples |
| ml-es-02 | multilingual | data | general | Analiza esta hoja de ventas y dime qué región creció más el último trimestre. |
| ml-de-01 | multilingual | research | general | Was sagt die aktuelle Forschung über den Einfluss von Schlaf auf das Gedächtnis bei Jugendlichen? |
| c-dbg-03 | core | debugging | software | My React app crashes with 'Cannot read properties of undefined' right after the user profile loads. Where is that likely coming from? |
| c-dbg-05 | core | debugging | software | Why does this Python loop never terminate when the input list contains duplicates? |
| c-math-03 | core | math | general | A train travels 180 km in 2.5 hours; what was its average speed in km/h? |
| c-res-08 | core | research | general | Which ocean currents most influence Western Europe's climate, and how? |
| c-mkt-02 | core | marketing | software | Plan a launch promotion for a new meal-kit app aimed at busy parents; include channels and a rough budget split. |
| simp-03 | simple | research | general | What's the capital of Norway? |
| simp-06 | simple | general | debugging | Fix the grammar in this one line: 'Me and him goes yesterday.' |
| amb-08 | ambiguous | general | software | Sort it out asap. |
| c-multi-01 | core | multi | business | I need a full launch pack: a landing page headline, a pricing table structure, and a short technical note on how we will scale the backend if signups spike. |

## 7. Secondary-field agreement (labels carried by the schema)

| Field | Agreement | n |
|---|---|---|
| min_complexity (predicted ≥ expected floor) | 0.833 (10/12) | 12 |
| requires_validation | 0.793 (149/188) | 188 |
| multilingual (non-ASCII heuristic vs labelled) | 0.894 (168/188) | 188 |
| ambiguity (marker heuristic vs labelled) | 0.654 (123/188) | 188 |

The two `min_complexity` misses are `c-multi-01` (predicted complexity 3,
floor 4) and `c-multi-02` (predicted 2, floor 4). The multilingual agreement
looks high only because 172/188 labels are `false`; the multilingual slice
itself is detected correctly in only a minority of its 16 cases (ASCII-only
Spanish/German prompts fall under the detector's non-ASCII ratio).

## 8. Interpretation — what this set does and does not show

- The deterministic classifier is a **lexicon matcher**: when the prompt
  contains its English keywords it is often right (software 14/15, translation
  10/12, media 7/10); when the cue is misspelled, non-English, or deliberately
  misleading, it fails in predictable ways quantified above.
- Debugging is systematically under-call
...[truncated 1260 chars]