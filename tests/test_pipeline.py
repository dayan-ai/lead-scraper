from lead_scraper.dedupe import keys_for_existing
from lead_scraper.enrichment import TemplateEnricher
from lead_scraper.models import STATUS_ENRICHMENT_FAILED, Lead
from lead_scraper.pipeline import run_pipeline
from lead_scraper.sources import CsvSource, SampleSource, SearchQuery, SourceError, SourceResult

CLOCK = iter(f"2026-12-11T00:00:{i:02d}+00:00" for i in range(60))


def clock():
    return next(CLOCK)


class ListSink:
    name = "memory"

    def __init__(self, fail=False):
        self.rows, self.fail = [], fail

    def append(self, leads):
        if self.fail:
            raise RuntimeError("quota exceeded")
        self.rows.extend(leads)
        return len(leads)


def test_end_to_end_on_the_synthetic_sample():
    messages = []
    sink = ListSink()
    report = run_pipeline(
        SampleSource(),
        SearchQuery(max_results=100),
        enricher=TemplateEnricher(),
        sink=sink,
        on_progress=messages.append,
        clock=clock,
    )
    assert report.ok
    assert report.fetched == 22 and len(report.rejected) == 1
    assert {d["matched_on"].split(":")[0] for d in report.duplicates} == {"domain", "phone"}
    assert len(report.leads) == report.fetched - len(report.duplicates) == report.saved == len(sink.rows)
    assert report.enriched == len(report.leads) and report.enrichment_failed == 0
    assert all(lead.collected_at for lead in report.leads)
    assert report.notes == ["ignored columns that may hold personal data: email, owner_name"]
    assert messages[0].startswith("Fetching") and messages[-1] == "Done."
    summary = report.summary()
    assert "leads" not in summary and summary["new_leads"] == len(report.leads) and summary["ok"] is True


def test_existing_leads_are_skipped():
    existing = keys_for_existing([Lead(business_name="Old", website="https://brightsmile-dental.example")])
    report = run_pipeline(SampleSource(), SearchQuery(keyword="dent", max_results=100), existing_keys=existing)
    assert "Bright Smile Dental Studio" not in [lead.business_name for lead in report.leads]
    assert any(d["against"] == "existing leads" for d in report.duplicates)


class BrokenSource:
    name = "broken"

    def fetch(self, query):
        raise SourceError("upstream unavailable")


def test_source_failure_is_reported_not_raised():
    report = run_pipeline(BrokenSource(), SearchQuery())
    assert not report.ok and report.errors == ["fetch: upstream unavailable"]
    assert report.leads == [] and report.finished_at


def test_save_failure_keeps_the_collected_leads():
    report = run_pipeline(CsvSource(text="business_name\nA\nB\n"), SearchQuery(), sink=ListSink(fail=True))
    assert report.errors == ["save: RuntimeError: quota exceeded"]
    assert [lead.business_name for lead in report.leads] == ["A", "B"]


class FailingEnricher:
    name = "failing"

    def enrich(self, lead):
        from dataclasses import replace

        return replace(lead, status=STATUS_ENRICHMENT_FAILED, enrichment_note="boom")


def test_enrichment_failures_are_counted_and_noted():
    report = run_pipeline(CsvSource(text="business_name\nA\n"), SearchQuery(), enricher=FailingEnricher())
    assert report.ok and report.enrichment_failed == 1
    assert "could not be enriched" in report.notes[-1]


class EmptySource:
    name = "empty"

    def fetch(self, query):
        return SourceResult(leads=())


def test_empty_result_skips_enrichment_and_saving():
    sink = ListSink()
    report = run_pipeline(EmptySource(), SearchQuery(), enricher=TemplateEnricher(), sink=sink)
    assert report.ok and report.leads == [] and sink.rows == [] and report.saved == 0
