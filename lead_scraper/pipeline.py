"""Fetch -> validate -> de-duplicate -> limit -> (optionally) draft outreach notes -> save.

``run_pipeline`` never raises for an expected failure: it returns a
``PipelineReport`` whose ``errors`` say what went wrong and at which step, so
the CLI and the dashboard can show partial results (e.g. leads that were
collected and enriched but could not be saved).

Every lead from every source is re-validated here with the same rules as CSV
ingestion (``models.validate_lead``), so a custom ``LeadSource`` cannot pass an
unsafe URL, an empty name or an out-of-range rating into the outputs.
``max_results`` is applied AFTER de-duplication: asking for 20 gives up to 20
new leads.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Protocol

from .dedupe import KnownKeys, dedupe
from .enrichment import Enricher
from .models import STATUS_ENRICHED, STATUS_ENRICHMENT_FAILED, STATUS_NEW, Lead, LeadValidationError, validate_lead
from .osm_data import OSM_SOURCE_NAME, QUESTIONABLE_NAME_FLAG, is_coordinate_only_name
from .sinks import SinkError
from .sources import LeadSource, SearchQuery, SourceError

logger = logging.getLogger(__name__)

Progress = Callable[[str], object]


class Sink(Protocol):
    name: str

    def append(self, leads: Sequence[Lead]) -> int: ...


@dataclass
class PipelineReport:
    source: str
    query: dict[str, Any]
    enricher: str
    sink: str
    started_at: str
    finished_at: str = ""
    fetched: int = 0
    input_truncated: bool = False
    rejected: list[dict[str, str]] = field(default_factory=list)
    duplicates: list[dict[str, str]] = field(default_factory=list)
    over_limit: int = 0
    enriched: int = 0
    enrichment_failed: int = 0
    not_drafted: int = 0  # skipped by the enricher (AI budget reached or drafting stopped after failures)
    review_flagged: int = 0  # drafts with grounding flags (figures, links, contacts, claims, truncation)
    saved: int = 0
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    leads: list[Lead] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> dict[str, Any]:
        """JSON-friendly report without the lead rows themselves."""
        data = asdict(self)
        data.pop("leads")
        data["new_leads"] = len(self.leads)
        data["ok"] = self.ok
        return data


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _fetch_valid(source: LeadSource, query: SearchQuery, report: PipelineReport) -> list[Lead] | None:
    try:
        result = source.fetch(query)
    except SourceError as exc:
        report.errors.append(f"fetch: {exc}")
        return None
    report.fetched = len(result.leads)
    report.input_truncated = result.input_truncated
    report.rejected = [{"ref": r.ref, "reason": r.reason} for r in result.rejected]
    report.notes.extend(result.notes)
    valid: list[Lead] = []
    for index, lead in enumerate(result.leads, start=1):
        try:
            valid.append(validate_lead(lead, source=source.name))
        except LeadValidationError as exc:
            report.rejected.append({"ref": lead.source_ref or f"{source.name}:item {index}", "reason": str(exc)})
    return valid


def _enrich(leads: list[Lead], enricher: Enricher, report: PipelineReport, say: Progress) -> list[Lead]:
    enriched = []
    for index, lead in enumerate(leads, start=1):
        say(f"Drafting notes {index}/{len(leads)}: {lead.business_name}")
        enriched.append(enricher.enrich(lead))
    report.enriched = sum(1 for lead in enriched if lead.status == STATUS_ENRICHED)
    report.enrichment_failed = sum(1 for lead in enriched if lead.status == STATUS_ENRICHMENT_FAILED)
    report.not_drafted = sum(1 for lead in enriched if lead.status == STATUS_NEW)
    report.review_flagged = sum(1 for lead in enriched if lead.review_flags)
    if report.enrichment_failed:
        report.notes.append(f"{report.enrichment_failed} lead(s) could not be enriched; see enrichment_note")
    if report.not_drafted:
        report.notes.append(f"{report.not_drafted} lead(s) were not drafted; see enrichment_note")
    if report.review_flagged:
        report.notes.append(f"{report.review_flagged} draft(s) are flagged for review; see review_flags")
    return enriched


def _save(leads: list[Lead], sink: Sink, report: PipelineReport, say: Progress) -> None:
    say(f"Saving {len(leads)} lead(s) to {sink.name}...")
    try:
        report.saved = sink.append(leads)
    except SinkError as exc:  # a message written to be shown to the user
        report.errors.append(f"save: {exc}")
    except Exception as exc:  # noqa: BLE001 -- keep the collected leads; report the save failure
        logger.warning("saving to %s failed", sink.name, exc_info=True)
        report.errors.append(f"save: {type(exc).__name__} (details in the log)")


def run_pipeline(
    source: LeadSource,
    query: SearchQuery,
    *,
    enricher: Enricher | None = None,
    existing_keys: KnownKeys | None = None,
    sink: Sink | None = None,
    on_progress: Progress | None = None,
    clock: Callable[[], str] = _now,
) -> PipelineReport:
    say = on_progress or (lambda _msg: None)
    report = PipelineReport(
        source=source.name,
        query=asdict(query),
        enricher=enricher.name if enricher else "none",
        sink=sink.name if sink else "none",
        started_at=clock(),
    )
    say(f"Fetching from {source.name}...")
    fetched = _fetch_valid(source, query, report)
    if fetched is None:
        report.finished_at = clock()
        return report
    say(f"Fetched {report.fetched} lead(s); {len(report.rejected)} record(s) rejected.")

    deduped = dedupe(fetched, existing_keys)
    report.duplicates = [
        {"business_name": d.lead.business_name, "matched_on": d.matched_on, "against": d.against} for d in deduped.duplicates
    ]
    unique = list(deduped.unique)
    report.over_limit = max(0, len(unique) - query.max_results)
    if report.over_limit:
        report.notes.append(f"{report.over_limit} more new lead(s) matched beyond the requested limit")
    say(f"{len(unique)} new, {len(report.duplicates)} duplicate(s) skipped.")

    collected_at = clock()
    leads = [replace(lead, collected_at=collected_at) for lead in unique[: query.max_results]]
    if enricher and leads:
        leads = _enrich(leads, enricher, report, say)
    if source.name == OSM_SOURCE_NAME:
        leads = [
            replace(
                lead,
                review_flags="; ".join(filter(None, (lead.review_flags, QUESTIONABLE_NAME_FLAG))),
            )
            if is_coordinate_only_name(lead.business_name)
            else lead
            for lead in leads
        ]
    if sink and leads:
        _save(leads, sink, report, say)
    report.leads = leads
    report.finished_at = clock()
    say("Done." if report.ok else "Finished with errors: " + "; ".join(report.errors))
    return report
