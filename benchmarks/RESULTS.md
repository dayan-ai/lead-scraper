# De-duplication benchmark — results

Command: `python -m benchmarks.dedupe_benchmark` (seed 7). Measured on 2026-12-13.

| Machine | |
|---|---|
| OS | Windows 11 (`Windows-11-10.0.26300-SP0`) |
| CPU | Intel Core i5-10310U @ 1.70 GHz, 8 logical CPUs (laptop, on battery/AC not controlled) |
| Python | CPython 3.13.6 |

## Data

`benchmarks/synthetic.py` generates fictional leads with **known** duplicate groups. Each record
carries the business (entity) it belongs to and the scenario that produced it: exact copies,
formatting variants (legal suffix, case, `&`/`and`, phone punctuation, `www.`/path, `Avenue`/`Ave`,
postcode), subdomain / `m.` / trailing-dot hosts, phone-only matches (`+1`, extension), chain
branches and franchisees that must stay **separate**, different businesses on shared hosts
(Facebook, bit.ly, g.page, Yelp, Linktree, Google Maps links) that must stay separate, near-miss
names on the same street, and a small "hard" group of true duplicates the rules cannot see (a
letter swap in the name, or a country code on a short national number).

**Caveat.** The generator was written together with the de-duplication rules, so most scenarios
exercise exactly the cases the rules were designed for. These numbers show that the rules do what
they are documented to do at scale; they are not an estimate of accuracy on real-world lists.

## Quality (pairwise)

A predicted pair is two records placed in the same group (a dropped duplicate joins the lead it
matched); a true pair is two records of the same business.

| Records | Businesses | Kept | Dropped | Precision | Recall | F1 | Businesses lost |
|---|---|---|---|---|---|---|---|
| 1,000 | 738 | 743 | 257 | 1.0000 | 0.9860 (352/357 pairs) | 0.9929 | 0 |
| 10,000 | 7,212 | 7,304 | 2,696 | 1.0000 | 0.9764 (3,807/3,899 pairs) | 0.9881 | 0 |

Per scenario (10,000 records): every true pair was found in `exact` (258), `format` (2,754),
`subdomain` (382) and `phone_format` (406); there were **0 wrong merges** in every scenario,
including `chain` (978 records), `franchise` (624), `shared_host` (1,092) and `near_miss` (460).
All missed pairs are in `hard`: 7 of 99 found (the 7 are letter swaps that left the name unchanged).
The 1,000-record run is the same picture: all 5 `hard` pairs missed, nothing else.

## Speed and memory

Median of 5 runs. "Pipeline" is `run_pipeline` on CSV text without drafts: CSV parsing,
validation, de-duplication and the result limit.

| Records | `dedupe()` | Pipeline (no drafts) | Peak memory during `dedupe()` (tracemalloc) |
|---|---|---|---|
| 1,000 | 0.070 s — 14,286 records/s | 0.143 s — 6,978 records/s | 1.10 MiB |
| 10,000 | 0.564 s — 17,730 records/s | 1.391 s — 7,189 records/s | 11.34 MiB |

Timings on this laptop vary between runs: an earlier run of the same command measured 25,285 and
15,144 records/s for `dedupe()` and 8,168 and 4,894 records/s for the pipeline (1k and 10k). Treat
the figures as an order of magnitude (thousands to tens of thousands of records per second), not
as precise values. Quality numbers are deterministic for a given seed.
