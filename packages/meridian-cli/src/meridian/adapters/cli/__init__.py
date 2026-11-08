"""The `meridian` command (DEC-0008).

An adapter over the application layer, exactly as `meridian-router` is. It
holds no gate logic, no lint logic and no data access of its own beyond reading
and writing the counts file; everything it does, the router can do too.

Commands: `--version`, and `decisions lint`.

Exit codes of `decisions lint` are a contract callers branch on:

- 0: no findings.
- 1: any finding, of either severity. A `review` is cleared by acknowledging it
  in the record, so it must not be silently ignorable.
- 2: usage error, or the lint could not run: a registry or counts file that cannot be read,
  parsed or resolved, or a corpus that cannot be read (permissions, pathological nesting).
"""

import argparse
import json
import sys
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import TextIO

from meridian.adapters.record_files import (
    COUNTS_FILENAME,
    FilesystemRecordSource,
    counts_finding,
    load_counts,
    load_registry,
    render_counts,
    resolve_fleet_root,
)
from meridian.application.decision_lint import lint_corpus
from meridian.domain.decisions import Finding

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


def _decisions_lint(args: argparse.Namespace) -> int:
    registry_file: Path = args.registry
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
        _emit(registry_findings, as_json=args.json, out=sys.stdout if args.json else sys.stderr)
        return EXIT_USAGE

    counts_file = registry_file.with_name(COUNTS_FILENAME)
    try:
        counts_text: str | None = counts_file.read_text(encoding="utf-8")
    except FileNotFoundError:
        counts_text = None  # first run: no floor yet
    except (OSError, UnicodeDecodeError) as error:
        counts_findings = [counts_finding(f"cannot read counts file {str(counts_file)!r}: {error}")]
        _emit(counts_findings, as_json=args.json, out=sys.stdout if args.json else sys.stderr)
        return EXIT_USAGE
    last_counts, counts_findings = load_counts(counts_text)
    if counts_findings:
        _emit(counts_findings, as_json=args.json, out=sys.stdout if args.json else sys.stderr)
        return EXIT_USAGE

    try:
        report = lint_corpus(registry, FilesystemRecordSource(root), last_counts)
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
    raise AssertionError(f"unreachable: argparse accepted an unhandled command {args.command!r}")
