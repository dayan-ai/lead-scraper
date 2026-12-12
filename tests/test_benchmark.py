"""The benchmark's generator labels and its evaluator must agree (benchmarks/)."""

from collections import Counter

from benchmarks.dedupe_benchmark import predicted_groups, quality, score_pairs
from benchmarks.synthetic import LabelledLead, generate
from lead_scraper.dedupe import dedupe, domain_key
from lead_scraper.models import Lead


def labelled(name, entity, scenario="fixed", **fields):
    return LabelledLead(Lead(business_name=name, **fields), entity, scenario)


def test_evaluator_scores_a_tiny_fixed_case_exactly():
    records = [
        labelled("Acme", "a", website="https://acme.example", address="1 Main St, Austin"),
        labelled("Acme, LLC", "a", website="www.acme.example"),  # same business: one true pair
        labelled("Acme", "b", website="https://acme.example", address="9 Elm St, Dallas"),  # a branch
        labelled("Shop One", "c", website="https://bit.ly/one"),
        labelled("Shop Two", "d", website="https://bit.ly/two"),
        labelled("Twin", "e", phone="(512) 555-0101"),
        labelled("Twin Co", "f", phone="512-555-0101"),  # a distinct business wrongly sharing a phone
    ]
    result = dedupe([r.lead for r in records])
    groups = predicted_groups(records, result)
    assert sorted(map(sorted, groups)) == [[0, 1], [2], [3], [4], [5, 6]]
    score = score_pairs(records, groups)
    assert (score.predicted_pairs, score.true_pairs, score.correct_pairs) == (2, 1, 1)
    assert score.precision == 0.5 and score.recall == 1.0
    assert quality(records)["distinct_businesses_lost"] == 1  # entity "f" has no kept record


def test_generator_labels_follow_the_scenarios():
    records = generate(400, seed=3)
    assert len(records) == 400 and records == generate(400, seed=3)  # deterministic
    by_entity = Counter(r.entity for r in records)
    for record in records:
        if record.scenario in ("chain", "franchise", "shared_host", "near_miss", "unique"):
            assert by_entity[record.entity] == 1, record  # every one of these is its own business
    chains: dict[str, list[Lead]] = {}
    for record in records:
        if record.scenario == "chain":
            chains.setdefault(record.entity.split("-")[0], []).append(record.lead)
    for branches in chains.values():  # branches share a website but never an address
        assert len({b.website for b in branches}) == 1 and len({b.address for b in branches}) == len(branches)
    shared = [r.lead for r in records if r.scenario == "shared_host"]
    assert shared and all(domain_key(lead.website) == "" for lead in shared)
