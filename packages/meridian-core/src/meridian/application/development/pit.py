"""Planted bugs for Java with PIT (MERIDIAN-268), an `Adapter` of `plantedbugs.py`: starts the tool
and reads its report. `jvmbuild.py` has the classes and the class paths, which PIT works on."""

import logging
import os
import re
import shlex
import tempfile
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path, PurePosixPath
from xml.etree.ElementTree import Element, ParseError, XMLPullParser

from meridian.application.development.jvmbuild import (
    Build,
    Module,
    build_of,
    fetch,
    modules_of,
)
from meridian.application.development.plantedbugs import Bench, NotDone, Target, Tried, run_each
from meridian.application.development.plantedfindings import Bug, Result

logger = logging.getLogger(__name__)

_PIT = ["org.pitest:pitest-command-line:1.31.1"]
_JUNIT_5 = "org.pitest:pitest-junit5-plugin:1.2.3"
_TESTNG = "org.pitest:pitest-testng-plugin:1.0.0"
_JUNIT_4 = "junit:junit:4.13.2"
_PLATFORM = re.compile(r"/junit-platform-engine-(\d[^/]*)\.jar$")
_RESULTS: dict[str, Result] = {
    "KILLED": "caught",
    "TIMED_OUT": "caught",
    "MEMORY_ERROR": "caught",
    "SURVIVED": "not_caught",
    "NO_COVERAGE": "no_test",
}
_NOTHING = "Skipping coverage and analysis as no mutations found"
_RED = "Mutation testing requires a green suite"
#: `mvn test` does not run these, and most need something that the sandbox does not have.
_INTEGRATION = ("*IT", "*ITCase")
_PACKAGE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.MULTILINE)
#: Also a word of a comment: a name with no class does nothing.
_TYPE = re.compile(r"\b(?:class|interface|enum|record)\s+(\w+)")
#: An annotation or a comment of the file, so with no space before it.
_GENERATED = re.compile(
    r"^@(?:\w+\.)*Generated\b|^(?://|/?\*|\s\*).*\b(?:DO NOT EDIT|@generated)\b"
    r"|^(?://|/?\*|\s\*)\s*Generated (?:by|from)\b",
    re.MULTILINE,
)
#: What PIT says too short.
_SAID = {
    "changed conditional boundary": "the limit of the comparison was changed (for example `<` to"
    " `<=`)",
    "negated conditional": "the condition was reversed",
}
_METHOD = re.compile(r"(?:[^\s/]+/)*([^\s/]+)::(\S+)")
_TEXT = 300


@dataclass(frozen=True)
class Row:
    """One bug of a report. `key` is the same in the reports of two modules."""

    key: tuple[str, ...]
    package: str
    file: str  # only its name
    line: int
    text: str
    result: Result | None


@dataclass(frozen=True)
class _Built:
    """The modules of a build, and the folder with the jars of PIT for each JUnit platform."""

    modules: Sequence[Module]
    jars: Mapping[str | None, Path]
    integration: bool  # its test command also runs the integration tests


@dataclass
class _Tests:
    """What the tests of each module said about one bug."""

    bug: Bug
    results: list[Result] = field(default_factory=list)

    def result(self, modules: int) -> Result | None:
        """None when a module that did not say it could still catch the bug."""
        if "caught" in self.results:
            return "caught"
        if len(self.results) < modules:
            return None
        return "not_caught" if "not_caught" in self.results else "no_test"


class Pit:
    language = "java"

    def takes(self, path: str) -> bool:
        return path.endswith(".java") and not path.endswith("-info.java")

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        sources = {
            path: text
            for path in dict.fromkeys(t.path for t in targets)
            if not (file := bench.repo / path).is_symlink()
            and not _GENERATED.search(text := file.read_text("utf-8", "replace", newline=""))
        }
        if not sources:
            return Tried(())
        builds = {path: build_of(bench, path) for path in sources}
        built: dict[Build | None, _Built | NotDone] = {
            None: NotDone("runner", "no Maven or Gradle module for the file")
        }
        jars: dict[str | None, Path] = {}
        # all before the first test of the agent runs: a test could change what is here
        for n, build in enumerate(dict.fromkeys(b for b in builds.values() if b)):
            try:
                modules = await modules_of(bench, n, build)
                folders = {_folder(modules, path) for path, b in builds.items() if b == build}
                for module in (m for f in folders for m in _with_tests(modules, f)):
                    if (platform := _platform(module)) not in jars:
                        jars[platform] = await _fetch(bench, build, platform)
                built[build] = _Built(modules, jars, build.tool == "Gradle")
            except NotDone as why:
                built[build] = why

        def folder_of(path: str) -> PurePosixPath:
            build = builds[path]
            of = built[build]
            known = _folder(of.modules, path) if isinstance(of, _Built) else None
            return known or (build.folder if build else PurePosixPath(path).parent)

        tried = await run_each(
            "PIT", "module", [t for t in targets if t.path in sources], folder_of,
            partial(_run, bench, sources, {path: built[b] for path, b in builds.items()}),
        )  # fmt: skip
        left_out = any(
            not b.integration and any(_integration(m) for m in b.modules)
            for b in built.values()
            if isinstance(b, _Built)
        )
        if left_out and any(b.result == "no_test" for b in tried.bugs):
            note = "PIT did not run the integration tests (`*IT`)."
            return replace(tried, note=f"{tried.note} {note}".strip())
        return tried


def _folder(modules: Sequence[Module], path: str) -> PurePosixPath | None:
    """The folder of the module of a file."""
    folders = {m.folder for m in modules}
    return next((f for f in PurePosixPath(path).parents if f in folders), None)


def _with_tests(modules: Sequence[Module], folder: PurePosixPath | None) -> list[Module]:
    """The modules whose tests can run the code of the one in `folder`, that one first. Only that
    one when there are no tests: PIT then says which lines no test runs."""
    own = [m for m in modules if m.folder == folder]
    main = {place for m in own for place in m.main}
    others = [m for m in modules if m not in own and main & set(m.class_path)]
    return [m for m in own + others if any(Path(t).is_dir() for t in m.tests)] or own


def _platform(module: Module) -> str | None:
    """The version of the JUnit platform. PIT needs its launcher in the same version."""
    return next((m[1] for x in module.class_path if (m := _PLATFORM.search(x))), None)


def _integration(module: Module) -> bool:
    return any(next(Path(t).rglob(f"{n}.class"), None) for t in module.tests for n in _INTEGRATION)


async def _fetch(bench: Bench, build: Build, platform: str | None) -> Path:
    more = [_JUNIT_5, f"org.junit.platform:junit-platform-launcher:{platform}"] if platform else []
    return await fetch(bench, build, f"pit-{platform}", [*_PIT, _TESTNG, _JUNIT_4, *more])


async def _run(
    bench: Bench, sources: Mapping[str, str], built: Mapping[str, _Built | NotDone],
    n: int, folder: PurePosixPath, files: Mapping[str, Collection[int]],
) -> Tried:  # fmt: skip
    build = built[next(iter(files))]
    if isinstance(build, NotDone):
        raise build
    modules = _with_tests(build.modules, folder)
    if not modules:
        raise NotDone("runner", "no Maven or Gradle module for the file")
    [own] = [m for m in build.modules if m.folder == folder]
    places: dict[tuple[str, str], str | None] = {}
    for path in files:
        key = _package(sources[path]), PurePosixPath(path).name
        places[key] = None if key in places else path  # of two, no one knows which

    bugs: dict[tuple[str, ...], _Tests] = {}
    left, judged, stopped = set(files), True, False
    for i, module in enumerate(modules):
        classes = [name for path in sorted(left) for name in _classes(sources[path])]
        rows, stopped = await _pit(bench, f"{n}-{i}", module, own, build, classes)
        for row in rows:
            place = places.get((row.package, row.file))
            if place is None or row.line not in files[place]:
                continue
            if row.result is None:
                judged = False
                continue
            change = _change(sources[place], row)
            tests = bugs.setdefault(row.key, _Tests(Bug(place, row.line, change, row.result)))
            tests.results.append(row.result)
        left = {b.bug.path for b in bugs.values() if "caught" not in b.results}
        if stopped or not left:
            break
    tried = [
        replace(b.bug, result=result) for b in bugs.values() if (result := b.result(len(modules)))
    ]
    if not tried and stopped:
        raise TimeoutError
    if not judged and all(b.result == "no_test" for b in tried):
        raise NotDone("tool", "the tests judged no planted bug")
    return Tried(tuple(tried), complete=not stopped)


def _package(source: str) -> str:
    return m[1] if (m := _PACKAGE.search(source)) else ""


def _classes(source: str) -> list[str]:
    """Globs for the types of a file and those in them."""
    package = _package(source)
    names = [f"{package}.{x}" if package else x for x in dict.fromkeys(_TYPE.findall(source))]
    return [glob for name in names for glob in (name, f"{name}$*")]


def _change(source: str, row: Row) -> str:
    lines = source.split("\n")
    line = " ".join(lines[row.line - 1].split())[:_TEXT] if row.line <= len(lines) else ""
    said = _SAID.get(row.text)
    if said is None:
        # the method of the line itself says nothing new
        text = _METHOD.sub(r"`\1.\2`", re.sub(r" for \S+::\S+$", "", row.text))[:_TEXT]
        said = f"PIT did this: {text[:1].lower()}{text[1:]}"
    return f"In `{line}`, {said}"


async def _pit(
    bench: Bench, name: str, module: Module, own: Module, build: _Built, classes: Sequence[str]
) -> tuple[list[Row], bool]:
    """The bugs in `classes` of the module `own`, with the tests of `module`; True when the time limit
    stopped PIT. One bug at a time, which is what PIT does with no `--threads`: the tests of two
    could share a file."""
    platform = _platform(module)
    jars, class_path = build.jars[platform], f"class-path-{name}.txt"
    bench.write(class_path, "\n".join([*_for_tests(jars, module), *module.class_path]))
    # PIT takes the agent of JaCoCo away too, but not one in quotes
    args = [_quoted(a) for a in module.jvm_args if not re.match("-javaagent:.*jacoco", a)]
    options = {
        "reportDir": bench.out / f"report-{name}",
        "outputFormats": "XML",
        "timestampedReports": "false",
        "sourceDirs": ".",  # needed, but not for XML
        "targetClasses": ",".join(classes),
        "targetTests": "*",
        **({} if build.integration else {"excludedTestClasses": ",".join(_INTEGRATION)}),
        "mutableCodePaths": ",".join(own.main),
        # the libraries of PIT are not those of the project
        "includeLaunchClasspath": "false",
        "classPathFile": bench.out / class_path,
        "failWhenNoMutations": "false",
        **({"argLine": " ".join(args)} if args else {}),
    }
    # PIT talks to its tests over a socket in the temporary folder. The path of a socket has a limit
    # of 104 characters on macOS, and the run folder is too long for it.
    with tempfile.TemporaryDirectory(prefix="pit", dir="/tmp", ignore_cleanup_errors=True) as tmp:
        sockets = Path(os.path.realpath(tmp))
        command = shlex.join(
            ["java", f"-Djava.io.tmpdir={sockets}", "-cp", f"{jars}/*",
             "org.pitest.mutationtest.commandline.MutationCoverageReport",
             *(f"--{key}={value}" for key, value in options.items())]
        )  # fmt: skip
        try:
            code, output = await bench.shell(
                f"cd {shlex.quote(str(bench.repo / module.folder))} && {command}",
                bench.deadline, sockets=sockets,
            )  # fmt: skip
            stopped = False
        except TimeoutError:
            code, output, stopped = 0, "", True
    report = f"report-{name}/mutations.xml"
    if not (code or stopped or (bench.out / report).exists()):
        if _NOTHING in output:
            return [], False
        code = -1  # also its help, after a wrong option, ends with 0
    if code:
        logger.warning("planted bugs (java): PIT failed, exit %d", code)
        if _RED in output:
            raise NotDone("baseline", "the tests fail before a bug is planted")
        if "UnsupportedClassVersionError: org/pitest/" in output:
            raise NotDone("tool", "PIT did not start, it needs Java 17")
        raise NotDone("tool", "PIT stopped on an error")
    if stopped and not (bench.out / report).exists():
        return [], True
    return read_report(bench.read(report), whole=not stopped), stopped


def _quoted(arg: str) -> str:
    """PIT takes the outer quotes away and writes the rest in an argument file of Java."""
    inner = arg.replace("\\", r"\\").replace('"', r"\"")
    return f"""'"{inner}"'"""


def _for_tests(jars: Path, module: Module) -> list[str]:
    """The jars of PIT that its child process needs next to the class path of the tests."""
    names = {Path(x).name for x in module.class_path}
    patterns = ["pitest-[0-9]*.jar", "pitest-entry-*.jar"]
    if _platform(module):
        patterns += ["pitest-junit5-plugin-*.jar", "junit-platform-launcher-*.jar"]
    if any(x.startswith("testng-") for x in names):
        patterns.append("pitest-testng-plugin-*.jar")
    if len(patterns) == 2 and not any(x.startswith("junit-4") for x in names):
        # PIT does not start with no test library; this one also runs the tests of JUnit 3
        patterns += ["junit-4*.jar", "hamcrest-core-*.jar"]
    return sorted(str(file) for p in patterns for file in jars.glob(p))


def read_report(text: str, *, whole: bool) -> list[Row]:
    """The bugs of a report. PIT writes it in parts: when it is not whole, those before its end."""
    rows = []
    parser: XMLPullParser[Element] = XMLPullParser(["end"])
    try:
        parser.feed(text)
        if whole:
            parser.close()
        for event in parser.read_events():
            bug = event[-1]
            if not isinstance(bug, Element) or bug.tag != "mutation":
                continue
            text_of = {child.tag: child.text or "" for child in bug}
            name, line = text_of["mutatedClass"], text_of["lineNumber"]
            rows.append(
                Row(
                    key=(
                        name, line, *(text_of[x] for x in ("mutatedMethod", "methodDescription")),
                        text_of["mutator"], *(x.text or "" for x in bug.iter("index")),
                    ),
                    package=name.rpartition(".")[0],
                    file=text_of["sourceFile"],
                    line=int(line),
                    text=text_of["description"],
                    result=_RESULTS.get(bug.attrib["status"]),
                )
            )  # fmt: skip
    except (ParseError, ValueError, KeyError):
        raise NotDone("report", "the report of PIT cannot be read") from None
    return rows
