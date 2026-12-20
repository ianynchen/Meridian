"""A stand-in for the `sextant` command in the scan tests: it writes known Markdown and logs
each call (argv, ANTHROPIC_API_KEY, whether `.venv` is there, what a build wrote in
`target/classes/args`) as one JSON line into the file `FAKE_SEXTANT_LOG` names.
`FAKE_SEXTANT_MODE` picks the case: ok, one-module, monorepo, no-metadata, no-module,
bad-metadata, analyze-fails, path-error, no-render, enrich-fails, partial, sleep. `render` writes a
`metadata.json` with one inbound REST endpoint, none for a `lib` or `core` folder. The error texts copy the real Sextant's (see test_systems_scan.py)."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

mode = os.environ.get("FAKE_SEXTANT_MODE", "ok")
args = sys.argv[1:]


def log(**extra: object) -> None:
    if "FAKE_SEXTANT_LOG" in os.environ:
        entry = {
            "argv": args,
            "key": os.environ.get("ANTHROPIC_API_KEY"),
            "venv": Path(".venv", "pyvenv.cfg").is_file(),
            "built": built.read_text().strip()
            if (built := Path("target/classes/args")).is_file()
            else None,
            **extra,
        }
        with open(os.environ["FAKE_SEXTANT_LOG"], "a") as file:
            file.write(json.dumps(entry) + "\n")


def fail(*lines: str) -> None:
    sys.stderr.write("\n".join(lines) + "\n")
    sys.exit(1)


def workspace() -> Path:
    return Path(args[args.index("--workspace") + 1])


if args == ["--version"]:
    print("sextant 9.9.9")
elif args[:2] == ["module", "analyze"]:
    root = Path(args[-1])
    if mode == "sleep":
        child = subprocess.Popen(["sleep", "60"])  # same process group: the kill must reach it
        log(child=child.pid)
        time.sleep(60)
    log()
    if mode == "no-module":
        fail(
            "Traceback (most recent call last):",
            '  File "sextant/application/ports/detector.py", line 269, in detect_repository',
            "sextant.application.ports.selection.NoAdapterError: no detector recognises "
            f"{root} as a repository it can read",
        )
    if mode == "analyze-fails":
        fail("resolving lib", "Error: lib (com.x:lib) failed to analyze: mvn is not on the PATH")
    if mode == "path-error":  # a traceback's last line, with the clone's local path in it
        fail(f"sextant.x.ScanError: cannot read {root}/pom.xml (in {os.getcwd()})")
    rows = [
        {"dir": ".", "module_id": "com.x:app", "analyzed": True, "results": ".sextant"},
        {"dir": "docs", "module_id": "com.x:docs", "analyzed": False, "results": "docs/.sextant"},
        {"dir": "lib", "module_id": "com.x:lib", "analyzed": True, "results": "lib/.sextant"},
    ]
    if mode == "monorepo":
        rows = [
            {"dir": d, "module_id": d, "analyzed": True, "results": f"{d}/.sextant"}
            for d in ("apps/api", "libs/core")
        ]
    (root / ".sextant").mkdir()
    if mode != "one-module":  # the repo is one module: no modules.json
        (root / ".sextant" / "modules.json").write_text(json.dumps({"modules": rows}))
elif args[:2] == ["module", "render"]:
    log()
    if mode == "no-render":  # exits 0 with no document: reading it fails in Meridian
        sys.exit(0)
    (workspace() / "render").mkdir(parents=True)
    (workspace() / "render" / "architecture.md").write_text(f"# {Path(args[2]).name}\n")
    if mode != "no-metadata":
        inbound: dict[str, object] = {} if Path(args[2]).name in ("lib", "core") else {"rest": 3}
        if mode == "bad-metadata":  # json.dumps writes the float inf as `Infinity`
            inbound = {"rest": 2, "grpc": -1, "ws": "3", "mq": True, "sse": 1.5, "x": float("inf")}
        endpoints = {"endpoints": {"inbound": inbound, "outbound": {}}}
        (workspace() / "metadata.json").write_text(json.dumps(endpoints))
elif args[:2] == ["module", "enrich"]:
    log()
    if mode == "enrich-fails":
        fail("Error: the agent gave no answer")
    if mode == "partial":
        print("refused claim 2: no such row")
        print("refused claim 5: names no endpoint")
        print("partial answer (max turns reached) — overlay reflects what exists")
    with open(workspace() / "render" / "architecture.md", "a") as file:
        file.write("\nAI: described\n")
else:
    fail(f"Error: No such command {args}")
