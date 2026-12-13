# Offline evaluation of the draft grounding checker

`lead_scraper/grounding.py` flags draft text that is not grounded in a lead's own record
(invented figures, links, e-mail addresses, phone numbers and promotional claims).
This folder measures how well that **guardrail** works, offline:

```bash
python -m evals.grounding_eval          # summary
python -m evals.grounding_eval --json   # full result, including every mismatch
```

## What the data is — and is not

- `grounding/labelled_drafts.json`: 66 **hand-written, synthetic** drafts about 5 fictional
  businesses (`.example` domains, 555-01xx numbers), each labelled with the problems a careful
  reviewer would mark. 29 are clean, 37 contain at least one problem.
- **No live model was called** to write or label these drafts. The set evaluates the checker,
  not the quality of an LLM's drafts.
- The set was written by the same person who wrote the checker, so it is not an independent
  benchmark and the scores are likely optimistic. It deliberately includes cases the checker
  is expected to miss (claims without trigger words) or flag wrongly (harmless number words).

## Result (measured with the committed set)

| Level | Precision | Recall | F1 |
|---|---|---|---|
| Draft (any flag) | 0.941 | 0.865 | 0.901 |

| Flag | Precision | Recall |
|---|---|---|
| figure | 0.882 | 1.000 |
| url | 1.000 | 1.000 |
| email | 1.000 | 1.000 |
| phone | 1.000 | 1.000 |
| claim | 1.000 | 0.583 |

The 5 missed drafts are qualitative inventions without a trigger word (for example "Your patients
clearly love the new waiting room"); the 2 false positives are harmless number words ("in two weeks",
"a half-dozen croissants"). `tests/test_grounding_eval.py` fails if draft-level recall drops below
0.86 or precision below 0.94, or if any figure/url/email/phone draft is missed.
