from lead_scraper.dedupe import keys_for_existing
from lead_scraper.enrichment import TemplateEnricher
from lead_scraper.models import STATUS_ENRICHMENT_FAILED, Lead
from lead_scraper.osm_data import OSM_SOURCE_NAME, QUESTIONABLE_NAME_FLAG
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
    assert report.errors == ["save: RuntimeError (details in the log)"]  # raw exception text stays in the log
    assert [lead.business_name for lead in report.leads] == ["A", "B"]


def test_coordinate_only_osm_name_is_flagged_before_sink_persistence():
    class CoordinateSource:
        name = OSM_SOURCE_NAME

        def fetch(self, query):
            return SourceResult(leads=(Lead(business_name="31.5204, 74.3587"),))

    sink = ListSink()
    report = run_pipeline(
        CoordinateSource(),
        SearchQuery(),
        enricher=TemplateEnricher(),
        sink=sink,
    )

    assert report.ok
    assert report.leads[0].review_flags == QUESTIONABLE_NAME_FLAG
    assert sink.rows[0].review_flags == QUESTIONABLE_NAME_FLAG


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


class CarelessSource:
    """A custom LeadSource that skips validation (audit probe S1)."""

    name = "careless"

    def fetch(self, query):
        return SourceResult(
            leads=(
                Lead(business_name="", website="https://ok.example"),
                Lead(business_name="Evil\u202e Co\x1b", website="javascript:alert(1)", rating=99.0, reviews_count=-5),
                Lead(business_name="Fine Co", website="fine.example", icebreaker="pre-filled", status="Enriched"),
            )
        )


def test_leads_from_any_source_are_validated_like_csv_rows():
    report = run_pipeline(CarelessSource(), SearchQuery())
    assert report.rejected == [{"ref": "careless:item 1", "reason": "missing business name"}]
    evil, fine = report.leads
    assert evil.business_name == "Evil Co" and evil.website == ""
    assert evil.rating is None and evil.reviews_count is None and evil.source == "careless"
    assert fine.website == "https://fine.example" and fine.icebreaker == "" and fine.status == "New"


def test_max_results_counts_new_leads_after_de_duplication():
    # Audit probe P6: asking for 20 gave 17 because duplicates used up the limit.
    report = run_pipeline(SampleSource(), SearchQuery(max_results=18))
    assert len(report.duplicates) == 3 and len(report.leads) == 18 and report.over_limit == 1
    assert "1 more new lead(s) matched" in report.notes[-1]
    assert run_pipeline(SampleSource(), SearchQuery(max_results=20)).over_limit == 0


class TruncatedSource(EmptySource):
    def fetch(self, query):
        return SourceResult(leads=(Lead(business_name="A"),), notes=("cap reached",), input_truncated=True)


def test_truncated_input_is_flagged_in_the_report():
    report = run_pipeline(TruncatedSource(), SearchQuery())
    assert report.input_truncated and report.summary()["input_truncated"] is True and report.notes == ["cap reached"]


class FlaggingEnricher:
    name = "flagging"

    def __init__(self):
        self.calls = 0

    def enrich(self, lead):
        from dataclasses import replace

        self.calls += 1
        if self.calls == 1:
            return replace(lead, status="Enriched", icebreaker="Cut costs by 40%.", review_flags="figure")
        return replace(lead, enrichment_note="not drafted: AI budget of 1 leads per run reached")


def test_review_flags_and_skipped_drafts_are_counted():
    report = run_pipeline(CsvSource(text="business_name\nA\nB\n"), SearchQuery(), enricher=FlaggingEnricher())
    assert report.review_flagged == 1 and report.not_drafted == 1 and report.enriched == 1
    assert report.notes[-2:] == [
        "1 lead(s) were not drafted; see enrichment_note",
        "1 draft(s) are flagged for review; see review_flags",
    ]
