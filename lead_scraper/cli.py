"""Command line:  python -m lead_scraper run [options]   (or ``lead-scraper run`` when installed)

Examples
  python -m lead_scraper run --city Lahore --category dentist  # packaged OSM database, template drafts
  python -m lead_scraper run --source sample --keyword dental --out leads.csv --report report.json
  python -m lead_scraper run --source csv --csv my_list.csv --existing last_run.csv
  python -m lead_scraper run --source csv --csv my_list.csv --keyword dental --enricher groq

Output: progress and diagnostics go to stderr through ``logging`` (``-q`` warnings only,
``-v`` debug details such as retry and failure tracebacks); the one-line summary and notes
go to stdout.

Exit status: 0 success, 1 the run reported errors, 2 bad arguments or configuration
(checked BEFORE anything is fetched, drafted or written).
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .config import Settings, SettingsError, load_settings
from .dedupe import keys_for_existing
from .enrichment import Enricher, GroqEnricher, TemplateEnricher
from .models import Lead
from .pipeline import PipelineReport, run_pipeline
from .sinks import GoogleSheetSink, SinkError, read_leads_csv, write_csv, write_json
from .sources import CsvSource, LeadSource, SampleSource, SearchQuery

logger = logging.getLogger("lead_scraper.cli")


class ConfigError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lead_scraper",
        description="Authorized-source lead pipeline: collect, validate, de-duplicate and export business leads.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the pipeline once")
    run.add_argument("--source", choices=("osm", "osm-live", "sample", "csv"), default="osm")
    run.add_argument("--csv", type=Path, help="input CSV for --source csv")
    run.add_argument("--keyword", default="", help="business type, e.g. 'dental'")
    run.add_argument("--location", default="", help="e.g. 'Austin, TX'")
    run.add_argument("--category", default="", help="OSM category, e.g. 'amenity=restaurant'")
    run.add_argument("--city", default="", help="city boundary/address filter, e.g. Lahore")
    run.add_argument("--country", default="", help="country filter, e.g. Pakistan")
    run.add_argument("--max-results", type=int, default=20, help="new leads to keep after de-duplication (1-1000)")
    run.add_argument("--enricher", choices=("none", "template", "groq"), default="template")
    run.add_argument("--existing", type=Path, help="CSV from an earlier run: skip leads already in it")
    run.add_argument("--out", type=Path, default=Path("leads.csv"))
    run.add_argument("--report", type=Path, help="also write a JSON run report")
    run.add_argument("--json-out", type=Path, help="also export the full lead records as JSON")
    run.add_argument("--sheet", action="store_true", help="also append to the Google Sheet in GOOGLE_SHEET_NAME")
    verbosity = run.add_mutually_exclusive_group()
    verbosity.add_argument("-v", "--verbose", action="store_true", help="debug details on stderr")
    verbosity.add_argument("-q", "--quiet", action="store_true", help="only warnings and errors on stderr")
    return parser


def build_source(args: argparse.Namespace, settings: Settings) -> LeadSource:
    if args.source == "osm-live":
        from .osm_live import OsmLiveSource

        return OsmLiveSource()
    if args.source == "osm":
        from .osm_data import OsmDatabaseSource

        return OsmDatabaseSource()
    if args.source == "sample":
        return SampleSource()
    if not args.csv:
        raise ConfigError("--source csv needs --csv PATH")
    return CsvSource(args.csv)


def build_enricher(args: argparse.Namespace, settings: Settings) -> Enricher | None:
    if args.enricher == "none":
        return None
    if args.enricher == "template":
        return TemplateEnricher()
    if not settings.groq_ready:
        raise ConfigError("--enricher groq needs GROQ_API_KEY (see .env.example)")
    return GroqEnricher(
        settings.groq_api_key,
        model=settings.groq_model,
        sender_company=settings.sender_company,
        min_interval=settings.groq_min_interval,
        timeout=settings.groq_timeout,
        max_drafts=settings.groq_max_drafts,
    )


def check_writable(path: Path, flag: str) -> None:
    """Fail before the run (exit 2) instead of after it when an output file cannot be written."""
    if path.is_dir():
        raise ConfigError(f"{flag}: {path} is a folder, not a file")
    folder = path.parent
    if not folder.is_dir():
        raise ConfigError(f"{flag}: folder does not exist: {folder}")
    try:
        with tempfile.TemporaryFile(dir=folder):
            pass
    except OSError as exc:
        raise ConfigError(f"{flag}: cannot write to {folder} ({exc.strerror or type(exc).__name__})") from exc


def _configure_logging(args: argparse.Namespace) -> logging.Handler:
    package_logger = logging.getLogger("lead_scraper")
    package_logger.setLevel(logging.DEBUG if args.verbose else logging.WARNING if args.quiet else logging.INFO)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s" if args.verbose else "%(message)s"))
    package_logger.addHandler(handler)
    return handler


@dataclass(frozen=True)
class RunPlan:
    source: LeadSource
    query: SearchQuery
    enricher: Enricher | None
    sink: GoogleSheetSink | None
    existing: tuple[Lead, ...]


def _prepare(args: argparse.Namespace, settings: Settings | None) -> RunPlan:
    settings = settings or load_settings()
    output_paths = [("--out", args.out)]
    if args.report:
        output_paths.append(("--report", args.report))
    if args.json_out:
        output_paths.append(("--json-out", args.json_out))
    seen_paths: dict[Path, str] = {}
    for flag, path in output_paths:
        resolved = path.resolve()
        previous_flag = seen_paths.get(resolved)
        if previous_flag:
            raise ConfigError(f"{previous_flag} and {flag} must use different output paths")
        seen_paths[resolved] = flag
    check_writable(args.out, "--out")
    if args.report:
        check_writable(args.report, "--report")
    if args.json_out:
        check_writable(args.json_out, "--json-out")
    query = SearchQuery(
        keyword=args.keyword,
        location=args.location,
        max_results=args.max_results,
        category=args.category,
        city=args.city,
        country=args.country,
    )
    source = build_source(args, settings)
    enricher = build_enricher(args, settings)
    sink = None
    existing: list[Lead] = read_leads_csv(args.existing) if args.existing else []
    if args.sheet:
        if not settings.google_sheet_name:
            raise ConfigError("--sheet needs GOOGLE_SHEET_NAME and a service-account credentials file")
        sink = GoogleSheetSink.open(settings.google_credentials_path, settings.google_sheet_name)
        sink.ensure_header()
        existing = [*existing, *sink.existing_leads()]
    return RunPlan(source, query, enricher, sink, tuple(existing))


def _print_outcome(report: PipelineReport, out: Path, written: int) -> None:
    print(
        f"source={report.source} fetched={report.fetched} rejected={len(report.rejected)} "
        f"duplicates={len(report.duplicates)} new={len(report.leads)} enriched={report.enriched} "
        f"failed={report.enrichment_failed} flagged={report.review_flagged} saved_to_sheet={report.saved} "
        f"-> {out} ({written} rows)"
    )
    for note in report.notes:
        print(f"note: {note}")
    if report.input_truncated:
        logger.warning("warning: the input was truncated; not every row was read (see the note above)")
    for error in report.errors:
        logger.error("error: %s", error)


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    args = _parser().parse_args(argv)
    handler = _configure_logging(args)
    try:
        try:
            plan = _prepare(args, settings)
        except (ConfigError, SettingsError, ValueError, SinkError, OSError) as exc:
            logger.error("error: %s", exc)
            return 2
        report = run_pipeline(
            plan.source,
            plan.query,
            enricher=plan.enricher,
            existing_keys=keys_for_existing(plan.existing),
            sink=plan.sink,
            on_progress=logger.info,
        )
        written = write_csv(report.leads, args.out)
        if args.report:
            write_json(report.summary(), args.report)
        if args.json_out:
            write_json([lead.to_row() for lead in report.leads], args.json_out)
        _print_outcome(report, args.out, written)
        return 0 if report.ok else 1
    finally:
        logging.getLogger("lead_scraper").removeHandler(handler)
