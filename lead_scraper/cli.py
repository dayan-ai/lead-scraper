"""Command line:  python -m lead_scraper run [options]

Examples
  python -m lead_scraper run                                   # synthetic sample, template drafts
  python -m lead_scraper run --keyword dental --out leads.csv --report report.json
  python -m lead_scraper run --source csv --csv my_list.csv --existing last_run.csv
  python -m lead_scraper run --source csv --csv my_list.csv --keyword dental --enricher groq

Exit status: 0 success, 1 the run reported errors, 2 bad arguments or configuration.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .config import Settings, load_settings
from .dedupe import keys_for_existing
from .enrichment import Enricher, GroqEnricher, TemplateEnricher
from .pipeline import run_pipeline
from .sinks import GoogleSheetSink, SinkError, read_leads_csv, write_csv, write_json
from .sources import CsvSource, LeadSource, SampleSource, SearchQuery


class ConfigError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m lead_scraper", description="Collect, de-duplicate and export business leads."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the pipeline once")
    run.add_argument("--source", choices=("sample", "csv"), default="sample")
    run.add_argument("--csv", type=Path, help="input CSV for --source csv")
    run.add_argument("--keyword", default="", help="business type, e.g. 'dental'")
    run.add_argument("--location", default="", help="e.g. 'Austin, TX'")
    run.add_argument("--max-results", type=int, default=20)
    run.add_argument("--enricher", choices=("none", "template", "groq"), default="template")
    run.add_argument("--existing", type=Path, help="CSV from an earlier run: skip leads already in it")
    run.add_argument("--out", type=Path, default=Path("leads.csv"))
    run.add_argument("--report", type=Path, help="also write a JSON run report")
    run.add_argument("--sheet", action="store_true", help="also append to the Google Sheet in GOOGLE_SHEET_NAME")
    return parser


def build_source(args: argparse.Namespace, settings: Settings) -> LeadSource:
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


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = settings or load_settings()
    try:
        query = SearchQuery(keyword=args.keyword, location=args.location, max_results=args.max_results)
        source = build_source(args, settings)
        enricher = build_enricher(args, settings)
        sink = None
        existing = read_leads_csv(args.existing) if args.existing else []
        if args.sheet:
            if not settings.google_sheet_name:
                raise ConfigError("--sheet needs GOOGLE_SHEET_NAME and a service-account credentials file")
            sink = GoogleSheetSink.open(settings.google_credentials_path, settings.google_sheet_name)
            sink.ensure_header()
            existing += sink.existing_leads()
    except (ConfigError, ValueError, SinkError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = run_pipeline(
        source,
        query,
        enricher=enricher,
        existing_keys=keys_for_existing(existing),
        sink=sink,
        on_progress=lambda msg: print(msg, file=sys.stderr),
    )
    written = write_csv(report.leads, args.out)
    if args.report:
        write_json(report.summary(), args.report)

    print(
        f"source={report.source} fetched={report.fetched} rejected={len(report.rejected)} "
        f"duplicates={len(report.duplicates)} new={len(report.leads)} enriched={report.enriched} "
        f"failed={report.enrichment_failed} saved_to_sheet={report.saved} -> {args.out} ({written} rows)"
    )
    for note in report.notes:
        print(f"note: {note}")
    for error in report.errors:
        print(f"error: {error}", file=sys.stderr)
    return 0 if report.ok else 1
