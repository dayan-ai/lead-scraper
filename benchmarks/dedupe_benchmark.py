"""De-duplication benchmark on synthetic data with known duplicate groups.

    python -m benchmarks.dedupe_benchmark                 # 1k and 10k records, summary
    python -m benchmarks.dedupe_benchmark --json out.json # also write the full result

Quality   pairwise precision / recall / F1: a predicted pair is two records that end up in the
          same group (a dropped duplicate joins the group of the lead it matched); a true pair is
          two records of the same entity. Also reported: distinct businesses lost (an entity
          with no record kept) and per-scenario pair recall and wrong merges.
Speed     records per second for ``dedupe()`` alone and for the pipeline without drafts
          (CSV parsing, validation, de-duplication), median of several runs.
Memory    peak memory allocated by Python during ``dedupe()`` (tracemalloc).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import platform
import statistics
import sys
import time
import tracemalloc
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import comb
from typing import Any

from lead_scraper.dedupe import DedupeResult, dedupe
from lead_scraper.models import FIELD_NAMES
from lead_scraper.pipeline import run_pipeline
from lead_scraper.sources import CsvSource, SearchQuery

from .synthetic import LabelledLead, generate

SIZES = (1_000, 10_000)
REPEATS = 5


@dataclass(frozen=True)
class PairScore:
    predicted_pairs: int
    true_pairs: int
    correct_pairs: int

    @property
    def precision(self) -> float:
        return self.correct_pairs / self.predicted_pairs if self.predicted_pairs else 1.0

    @property
    def recall(self) -> float:
        return self.correct_pairs / self.true_pairs if self.true_pairs else 1.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0


def predicted_groups(records: Sequence[LabelledLead], result: DedupeResult) -> list[list[int]]:
    """Record indexes grouped as de-duplication grouped them (kept lead + the duplicates that matched it)."""
    index_of = {id(record.lead): i for i, record in enumerate(records)}
    groups: dict[int, list[int]] = {index_of[id(lead)]: [index_of[id(lead)]] for lead in result.unique}
    for duplicate in result.duplicates:
        if duplicate.match is None:
            raise ValueError("benchmark records must not be compared against existing leads")
        groups[index_of[id(duplicate.match)]].append(index_of[id(duplicate.lead)])
    return list(groups.values())


def score_pairs(records: Sequence[LabelledLead], groups: Sequence[Sequence[int]]) -> PairScore:
    entity_sizes = Counter(record.entity for record in records)
    correct = sum(comb(n, 2) for group in groups for n in Counter(records[i].entity for i in group).values())
    return PairScore(
        predicted_pairs=sum(comb(len(group), 2) for group in groups),
        true_pairs=sum(comb(n, 2) for n in entity_sizes.values()),
        correct_pairs=correct,
    )


def quality(records: Sequence[LabelledLead]) -> dict[str, Any]:
    result = dedupe([record.lead for record in records])
    groups = predicted_groups(records, result)
    overall = score_pairs(records, groups)
    kept_entities = {records[group[0]].entity for group in groups}
    lost = len({record.entity for record in records} - kept_entities)
    by_scenario: dict[str, dict[str, int]] = defaultdict(lambda: {"records": 0, "true_pairs": 0, "found_pairs": 0})
    group_of = {i: g for g, members in enumerate(groups) for i in members}
    members_by_entity: dict[str, list[int]] = defaultdict(list)
    for i, record in enumerate(records):
        members_by_entity[record.entity].append(i)
        by_scenario[record.scenario]["records"] += 1
    for members in members_by_entity.values():
        stats = by_scenario[records[members[0]].scenario]
        stats["true_pairs"] += comb(len(members), 2)
        stats["found_pairs"] += sum(comb(n, 2) for n in Counter(group_of[i] for i in members).values())
    wrong: Counter[str] = Counter()
    for group in groups:
        for i in group[1:]:
            if records[i].entity != records[group[0]].entity:
                wrong[records[i].scenario] += 1
    for scenario, stats in by_scenario.items():
        stats["wrong_merges"] = wrong[scenario]
    return {
        "records": len(records),
        "entities": len(members_by_entity),
        "kept": len(result.unique),
        "dropped": len(result.duplicates),
        "pairwise": {
            "precision": round(overall.precision, 4),
            "recall": round(overall.recall, 4),
            "f1": round(overall.f1, 4),
            "predicted_pairs": overall.predicted_pairs,
            "true_pairs": overall.true_pairs,
            "correct_pairs": overall.correct_pairs,
        },
        "distinct_businesses_lost": lost,
        "by_scenario": dict(sorted(by_scenario.items())),
    }


def _median_seconds(fn: Callable[[], object], repeats: int = REPEATS) -> float:
    timings = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        timings.append(time.perf_counter() - start)
    return statistics.median(timings)


def _as_csv(records: Sequence[LabelledLead]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(FIELD_NAMES), lineterminator="\n")
    writer.writeheader()
    writer.writerows(record.lead.to_row() for record in records)
    return buffer.getvalue()


def performance(records: Sequence[LabelledLead]) -> dict[str, Any]:
    leads = [record.lead for record in records]
    text = _as_csv(records)
    query = SearchQuery(max_results=1_000)
    dedupe_seconds = _median_seconds(lambda: dedupe(leads))
    pipeline_seconds = _median_seconds(lambda: run_pipeline(CsvSource(text=text), query))
    tracemalloc.start()
    baseline = tracemalloc.get_traced_memory()[0]
    dedupe(leads)
    peak = tracemalloc.get_traced_memory()[1] - baseline
    tracemalloc.stop()
    return {
        "dedupe_seconds_median": round(dedupe_seconds, 4),
        "dedupe_records_per_second": round(len(leads) / dedupe_seconds),
        "pipeline_seconds_median": round(pipeline_seconds, 4),
        "pipeline_records_per_second": round(len(leads) / pipeline_seconds),
        "dedupe_peak_memory_mib": round(peak / (1024 * 1024), 2),
        "repeats": REPEATS,
    }


def machine() -> dict[str, Any]:
    cpu = platform.processor()
    if sys.platform == "win32":
        try:
            import winreg

            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
            cpu = str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except OSError:
            pass
    return {
        "os": platform.platform(),
        "cpu": cpu,
        "logical_cpus": os.cpu_count(),
        "python": f"{platform.python_implementation()} {platform.python_version()}",
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="De-duplication benchmark on synthetic labelled data.")
    parser.add_argument("--json", help="write the full result to this file")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)
    result: dict[str, Any] = {"machine": machine(), "seed": args.seed, "runs": []}
    for size in SIZES:
        records = generate(size, seed=args.seed)
        run: dict[str, Any] = {"size": size, "quality": quality(records), "performance": performance(records)}
        result["runs"].append(run)
        q, p = run["quality"], run["performance"]
        print(
            f"{size:>6} records: precision {q['pairwise']['precision']:.4f} recall {q['pairwise']['recall']:.4f} "
            f"f1 {q['pairwise']['f1']:.4f} | businesses lost {q['distinct_businesses_lost']} | "
            f"dedupe {p['dedupe_records_per_second']:,} rec/s, pipeline {p['pipeline_records_per_second']:,} rec/s | "
            f"peak {p['dedupe_peak_memory_mib']} MiB"
        )
    print(json.dumps(result["machine"]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
