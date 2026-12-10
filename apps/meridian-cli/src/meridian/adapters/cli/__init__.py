"""The `meridian` command (DEC-0008).

An adapter over the application layer, exactly as `meridian-api` is. It
holds no gate logic, no lint logic and no data access of its own beyond reading
and writing the counts file and opening the Binnacle store (`store.py`);
everything it does, the API can do too.

Commands: `--version`, `decisions lint`, `decisions ingest`, `docmodel show` and `serve`.

Exit codes of `decisions lint` are a contract callers branch on:

- 0: no findings.
- 1: any finding, of either severity. A `review` is cleared by acknowledging it
  in the record, so it must not be silently ignorable.
- 2: usage error, or the lint could not run: a registry or counts file that cannot be read,
  parsed or resolved, or a corpus that cannot be read (permissions, pathological nesting).

`decisions ingest` uses the same three codes: 1 for any lint or ingestion finding, and 2
also when a record's file resolves outside the fleet root, no DSN is given, the
`embeddings` extra is missing, or the store cannot be used.

`docmodel show` prints one generated artifact of the document-model declaration
(FR-1.16): exit 0 when printed, exit 2 for a usage error, an undeclared document
type or an absent declaration version.
"""

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import TextIO

import psycopg
from binnacle_core import Binnacle, BinnacleError, Embedder

from meridian.adapters.cli.store import open_store
from meridian.adapters.record_files import (
    COUNTS_FILENAME,
    FilesystemRecordSource,
    counts_finding,
    load_counts,
    load_registry,
    render_counts,
    resolve_fleet_root,
)
from meridian.application.decision_lint import lint_corpus, run_lint
from meridian.application.docmodel import (
    DeclarationError,
    describe_checks,
    format_instructions,
    load_declaration,
    output_schema,
    render_template,
)
from meridian.application.identity import operator
from meridian.application.ingestion.mapping import MappedRecord
from meridian.application.ingestion.plan import IngestPlan, PlannedLink, build_plan
from meridian.application.ingestion.run import IngestReport, ingest
from meridian.application.ports import EmbedderError
from meridian.domain.decisions import Finding
from meridian.domain.docmodel import UnknownDocumentType
from meridian.domain.registry import Registry

EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

DEFAULT_REGISTRY = "decisions-registry.yaml"

__all__ = ["EXIT_CLEAN", "EXIT_FINDINGS", "EXIT_USAGE", "build_parser", "main"]

__version__ = version("meridian-cli")


def build_parser() -> argparse.ArgumentParser:
    """The command's full argument surface.

    Exposed separately from `main` so tests address the grammar directly
    instead of through process exit codes.
    """
    parser = argparse.ArgumentParser(
        prog="meridian",
        description="Meridian — the document pipeline and portal.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subcommands = parser.add_subparsers(dest="command")

    decisions = subcommands.add_parser("decisions", help="Work with decision records.")
    decisions_commands = decisions.add_subparsers(dest="decisions_command", required=True)
    lint = decisions_commands.add_parser(
        "lint",
        help="Lint the decision records named by the registry.",
        description=(
            "Run the deterministic lints over every registered decision source. "
            "Exit 0: no findings. Exit 1: any finding, error or review. "
            "Exit 2: usage error or unusable registry."
        ),
    )
    lint.add_argument(
        "--registry",
        type=Path,
        default=Path(DEFAULT_REGISTRY),
        help=f"registry file (default: ./{DEFAULT_REGISTRY})",
    )
    lint.add_argument("--json", action="store_true", help="emit findings as a JSON array")
    lint.add_argument(
        "--update-counts",
        action="store_true",
        help="after a clean run, record each source's count in decisions-counts.json (beside the registry)",
    )
    ingest_command = decisions_commands.add_parser(
        "ingest",
        help="Write the registered decision records to the Binnacle store.",
        description=(
            "Lint, map and write every registered decision record to the store, then verify "
            "and embed. Exit 0: clean (decisions-counts.json is updated). Exit 1: any finding. "
            "Exit 2: usage error, unusable registry, no DSN, missing embeddings extra, or an "
            "unusable store."
        ),
    )
    ingest_command.add_argument(
        "--registry",
        type=Path,
        default=Path(DEFAULT_REGISTRY),
        help=f"registry file (default: ./{DEFAULT_REGISTRY})",
    )
    ingest_command.add_argument(
        "--dsn",
        help="PostgreSQL connection string (default: the MERIDIAN_DSN environment variable)",
    )
    ingest_command.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan; touch no store and need no DSN or embeddings extra",
    )
    ingest_command.add_argument("--json", action="store_true", help="emit the report as JSON")

    docmodel = subcommands.add_parser("docmodel", help="Read the document-model declaration.")
    docmodel_commands = docmodel.add_subparsers(dest="docmodel_command", required=True)
    show = docmodel_commands.add_parser(
        "show",
        help="Print one generated artifact for a document type.",
        description=(
            "Print what the declaration produces for a document type. Exit 0: printed. "
            "Exit 2: usage error, an undeclared document type, or an absent declaration "
            "version."
        ),
    )
    # Not an argparse `choices` list: the declared types come from the declaration,
    # and the error must name them from there, not from this module.
    show.add_argument("type", help="a declared document type id")
    artifact = show.add_mutually_exclusive_group(required=True)
    artifact.add_argument("--template", action="store_true", help="the markdown template (FR-1.9)")
    artifact.add_argument(
        "--checks", action="store_true", help="one line per single-document check (FR-1.13)"
    )
    artifact.add_argument(
        "--schema", action="store_true", help="the agent output schema, as JSON (FR-1.15)"
    )
    artifact.add_argument(
        "--instructions", action="store_true", help="the format instructions (FR-1.16)"
    )
    show.add_argument(
        "--declaration-version",
        type=int,
        default=None,
        help="a declaration version (default: the latest)",
    )

    serve_command = subcommands.add_parser(
        "serve",
        help="Run the Meridian API.",
        description="Run the Meridian API under uvicorn, configured by meridian.toml.",
    )
    serve_command.add_argument(
        "--config",
        type=Path,
        default=None,
        help="configuration file (default: ~/.config/meridian/meridian.toml)",
    )
    serve_command.add_argument("--host", default="127.0.0.1")
    serve_command.add_argument("--port", type=int, default=8000)
    return parser


def _as_json(finding: Finding) -> dict[str, str | None]:
    return {
        "code": finding.code,
        "severity": finding.severity,
        "subject": None if finding.subject is None else str(finding.subject),
        "message": finding.message,
        "origin": finding.origin,
        "source": finding.source,
    }


def _group_of(finding: Finding) -> str:
    if finding.source is not None:
        return finding.source
    if finding.subject is not None:
        return finding.subject.source
    return "(unattributed)"


def _format_human(findings: Sequence[Finding]) -> str:
    """Findings grouped by source. Groups appear in order of first finding and each group
    keeps the report's order: nothing is re-sorted. A finding with no subject shows its
    origin where the subject would be, so the line still says what it is about."""
    groups: dict[str, list[Finding]] = {}
    for finding in findings:
        groups.setdefault(_group_of(finding), []).append(finding)
    lines: list[str] = []
    for group, members in groups.items():
        lines.append(group)
        for f in members:
            subject = f.origin if f.subject is None else str(f.subject)
            lines.append(f"  {f.severity} {f.code} {subject} — {f.message}")
    return "\n".join(lines) + "\n"


def _emit(findings: Sequence[Finding], *, as_json: bool, out: TextIO) -> None:
    if as_json:
        out.write(json.dumps([_as_json(f) for f in findings], indent=2) + "\n")
    elif findings:
        out.write(_format_human(findings))
    else:
        out.write("no findings\n")


def _could_not_run(message: str) -> int:
    print(f"meridian: {message}", file=sys.stderr)
    return EXIT_USAGE


@dataclass(frozen=True)
class _Inputs:
    """What both decisions commands read before the corpus: the registry and the counts."""

    registry: Registry
    root: Path  # the resolved fleet root
    last_counts: Mapping[str, int]
    counts_file: Path


def _load_inputs(registry_file: Path, *, as_json: bool) -> _Inputs | int:
    """Read the registry and the counts file beside it.

    Returns the inputs, or the exit code (2) after printing why they cannot be used.
    """
    try:
        text = registry_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"meridian: cannot read registry {str(registry_file)!r}: {error}", file=sys.stderr)
        return EXIT_USAGE

    registry, registry_findings = load_registry(text)
    if not registry_findings:
        try:
            root, registry_findings = resolve_fleet_root(registry, registry_file)
        except OSError as error:
            return _could_not_run(f"cannot resolve fleet_root: {error}")
    if registry_findings:
        # The registry is the input, not the thing under test: nothing was linted, so
        # neither a clean pass nor a findings report can be given.
        _emit(registry_findings, as_json=as_json, out=sys.stdout if as_json else sys.stderr)
        return EXIT_USAGE

    counts_file = registry_file.with_name(COUNTS_FILENAME)
    try:
        counts_text: str | None = counts_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        counts_text = None  # first run: no floor yet
    except (OSError, UnicodeDecodeError) as error:
        counts_findings = [counts_finding(f"cannot read counts file {str(counts_file)!r}: {error}")]
        _emit(counts_findings, as_json=as_json, out=sys.stdout if as_json else sys.stderr)
        return EXIT_USAGE
    last_counts, counts_findings = load_counts(counts_text)
    if counts_findings:
        _emit(counts_findings, as_json=as_json, out=sys.stdout if as_json else sys.stderr)
        return EXIT_USAGE
    return _Inputs(registry, root, last_counts, counts_file)


def _decisions_lint(args: argparse.Namespace) -> int:
    inputs = _load_inputs(args.registry, as_json=args.json)
    if isinstance(inputs, int):
        return inputs
    counts_file = inputs.counts_file

    try:
        report = lint_corpus(
            inputs.registry, FilesystemRecordSource(inputs.root), inputs.last_counts
        )
    except (OSError, UnicodeDecodeError, RecursionError) as error:
        # An unreadable file or directory, or YAML too deep to parse, is not a finding
        # about the corpus: the lint could not run. Exit 1 would read as "findings exist".
        return _could_not_run(f"cannot read the corpus ({type(error).__name__}): {error}")
    _emit(report.findings, as_json=args.json, out=sys.stdout)

    if report.findings:
        if args.update_counts:
            print(
                "meridian: not updating counts: the run has findings. "
                "A count taken from a corpus with problems would bless them.",
                file=sys.stderr,
            )
        return EXIT_FINDINGS

    if args.update_counts:
        try:
            counts_file.write_text(render_counts(report.counts), encoding="utf-8")
        except OSError as error:
            print(
                f"meridian: could not write counts {str(counts_file)!r}: {error}",
                file=sys.stderr,
            )
            return EXIT_USAGE
    return EXIT_CLEAN


def _fields(record: MappedRecord) -> list[str]:
    """The names of the body fields `record` maps, in a fixed order (§6)."""
    names = ["scenario", "outcome", "reasoning"]
    if record.new.consequences is not None:
        names.append("consequences")
    if "options_considered_markdown" in record.new.metadata:
        names.append("options_considered")
    if "revisit_trigger" in record.new.metadata:
        names.append("revisit_trigger")
    return names


def _link_json(link: PlannedLink) -> dict[str, str | None]:
    return {"kind": link.kind, "new": link.new, "old": link.old, "part": link.part}


def _emit_ingest(
    plan: IngestPlan, report: IngestReport | None, *, as_json: bool, out: TextIO
) -> None:
    """Print the plan and, after a real run (`report` not None), what the run did."""
    states = {} if report is None else report.states
    findings = plan.findings if report is None else report.findings
    if as_json:
        document = {
            "mode": "dry-run" if report is None else "ingest",
            "records": [
                {
                    "global_id": r.global_id,
                    "decision_id": str(r.decision_id),
                    "state": states.get(r.global_id),
                    "source": r.new.source,
                    "domain": r.new.domain,
                    "domain_defaulted": r.domain_defaulted,
                    "path": r.path,
                    "file_sha256": r.file_sha256,
                    "fields": _fields(r),
                }
                for r in plan.records
            ],
            "links": [_link_json(link) for link in plan.links],
            "recorded": [] if report is None else list(report.recorded),
            "linked": [] if report is None else [_link_json(link) for link in report.linked],
            "moved": [] if report is None else list(report.moved),
            "embedded": None if report is None else report.embedded,
            "backlog_empty": None if report is None else report.backlog_empty,
            "findings": [_as_json(f) for f in findings],
            "clean": not findings,
        }
        out.write(json.dumps(document, indent=2) + "\n")
        return
    for r in plan.records:
        defaulted = " (defaulted)" if r.domain_defaulted else ""
        out.write(
            f"{r.global_id}  {r.decision_id}  {states.get(r.global_id, '-')}  "
            f"domain={r.new.domain}{defaulted}  fields={', '.join(_fields(r))}\n"
        )
    for link in plan.links:
        part = "" if link.part is None else f"  part: {link.part}"
        out.write(f"{link.new} -> {link.old}  {link.kind}{part}\n")
    if findings:
        out.write(_format_human(findings))
    recorded, linked = (0, 0) if report is None else (len(report.recorded), len(report.linked))
    embedded = 0 if report is None else report.embedded
    backlog = ", backlog 0" if report is not None and report.backlog_empty else ""
    out.write(f"recorded {recorded}, linked {linked}, embedded {embedded}{backlog}\n")


async def _ingest_and_close(plan: IngestPlan, store: Binnacle) -> IngestReport:
    try:
        return await ingest(plan, store, operator())
    finally:
        await store.aclose()


def _decisions_ingest(
    args: argparse.Namespace,
    *,
    schema_name: str = "binnacle",
    embedder: Embedder | None = None,
) -> int:
    """`decisions ingest`: lint, plan, then (unless `--dry-run`) write to the store.

    Every reason to stop is checked before the store is opened: lint findings, a blocked
    plan, no DSN, a missing `embeddings` extra. `schema_name` and `embedder` are for tests
    (a scratch schema, a fake embedder); they are not flags.
    """
    inputs = _load_inputs(args.registry, as_json=args.json)
    if isinstance(inputs, int):
        return inputs
    source = FilesystemRecordSource(inputs.root)
    try:
        run = run_lint(inputs.registry, source, inputs.last_counts)
        try:
            plan = None if run.report.findings else build_plan(run, source.read_bytes)
        except ValueError as error:
            # A record whose file resolves outside the fleet root (a symlinked repository):
            # its bytes cannot be hashed from the fleet, so the run cannot be planned.
            return _could_not_run(f"cannot hash a record: {error}")
    except (OSError, UnicodeDecodeError, RecursionError) as error:
        # As in the lint: an unreadable corpus is could-not-run, not a finding.
        return _could_not_run(f"cannot read the corpus ({type(error).__name__}): {error}")
    if plan is None:
        _emit(run.report.findings, as_json=args.json, out=sys.stdout)
        return EXIT_FINDINGS

    if args.dry_run:
        _emit_ingest(plan, None, as_json=args.json, out=sys.stdout)
        return EXIT_FINDINGS if plan.findings else EXIT_CLEAN
    if plan.blocked():
        # The runner's own blocked result, without opening a store it would not touch.
        blocked = IngestReport(plan, {}, (), (), (), 0, False, plan.findings)
        _emit_ingest(plan, blocked, as_json=args.json, out=sys.stdout)
        return EXIT_FINDINGS

    dsn = args.dsn or os.environ.get("MERIDIAN_DSN")
    if not dsn:
        return _could_not_run("no DSN: pass --dsn or set MERIDIAN_DSN")
    try:
        store = open_store(dsn, schema_name=schema_name, embedder=embedder)
    except EmbedderError as error:
        return _could_not_run(str(error))
    try:
        report = asyncio.run(_ingest_and_close(plan, store))
    except (psycopg.Error, BinnacleError) as error:
        return _could_not_run(f"cannot use the store ({type(error).__name__}): {error}")
    _emit_ingest(plan, report, as_json=args.json, out=sys.stdout)
    if not report.clean():
        return EXIT_FINDINGS

    try:
        inputs.counts_file.write_text(render_counts(run.report.counts), encoding="utf-8")
    except OSError as error:
        return _could_not_run(f"could not write counts {str(inputs.counts_file)!r}: {error}")
    return EXIT_CLEAN


def _docmodel_show(args: argparse.Namespace) -> int:
    try:
        declaration = load_declaration(args.declaration_version)
    except DeclarationError as error:
        return _could_not_run(str(error))
    try:
        if args.template:
            text = render_template(declaration, args.type)
        elif args.checks:
            text = "\n".join(describe_checks(declaration, args.type)) + "\n"
        elif args.schema:
            text = json.dumps(output_schema(declaration, args.type), indent=2) + "\n"
        else:
            text = format_instructions(declaration, args.type)
    except UnknownDocumentType as error:
        return _could_not_run(str(error))
    sys.stdout.write(text)
    return EXIT_CLEAN


def _serve(args: argparse.Namespace) -> int:
    # Imported here: the server stack is not needed by the other commands.
    from meridian.adapters.cli.config import DEFAULT_CONFIG_PATH, ConfigError, load_config
    from meridian.adapters.cli.serve import serve
    from meridian.application.development.service import DevelopmentLocked

    config_path = args.config or DEFAULT_CONFIG_PATH
    try:
        config = load_config(config_path)
    except ConfigError as error:
        return _could_not_run(str(error))
    try:
        serve(config, args.host, args.port, config_path)
    except (psycopg.Error, OSError) as error:
        return _could_not_run(f"cannot serve ({type(error).__name__}): {error}")
    except DevelopmentLocked as error:  # another serve runs the coding agents
        return _could_not_run(str(error))
    return EXIT_CLEAN


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command. Returns the process exit code.

    `--version`, `--help` and usage errors are handled by argparse, which exits directly
    (code 2 for a usage error).
    """
    args = build_parser().parse_args(argv)
    if args.command is None:
        build_parser().print_help()
        return 0
    if args.command == "decisions" and args.decisions_command == "lint":
        return _decisions_lint(args)
    if args.command == "decisions" and args.decisions_command == "ingest":
        return _decisions_ingest(args)
    if args.command == "docmodel" and args.docmodel_command == "show":
        return _docmodel_show(args)
    if args.command == "serve":
        return _serve(args)
    raise AssertionError(f"unreachable: argparse accepted an unhandled command {args.command!r}")
