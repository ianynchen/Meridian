"""Planted bugs for a language of the JVM with PIT (MERIDIAN-268, MERIDIAN-269), an `Adapter` of `plantedbugs.py`:
starts the tool and joins the results of the modules. `pitreport.py` reads a report. `jvmbuild.py` has the classes and the class paths, which PIT
works on, and a `Source` such as `javasource.py` reads the changed files."""

import logging
import os
import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Protocol

from meridian.application.development.jvmbuild import (
    Build,
    Module,
    build_of,
    fetch,
    modules_of,
)
from meridian.application.development.pitreport import Row, read_report
from meridian.application.development.plantedbugs import Bench, NotDone, Target, Tried, run_each
from meridian.application.development.plantedfindings import Bug, Result
from meridian.application.development.sandbox import own_folder

logger = logging.getLogger(__name__)

_PIT = ["org.pitest:pitest-command-line:1.31.1"]
_JUNIT_5 = "org.pitest:pitest-junit5-plugin:1.2.3"
_TESTNG = "org.pitest:pitest-testng-plugin:1.0.0"
_JUNIT_4 = "junit:junit:4.13.2"
_PLATFORM = re.compile(r"/junit-platform-engine-(\d[^/]*)\.jar$")
_NOTHING = "Skipping coverage and analysis as no mutations found"
_RED = "Mutation testing requires a green suite"
#: `mvn test` does not run these, and most need something that the sandbox does not have.
_INTEGRATION = ("*IT", "*ITCase")
#: What PIT says too short.
_SAID = {
    "changed conditional boundary": "the limit of the comparison was changed (for example `<` to"
    " `<=`)",
    "negated conditional": "the condition was reversed",
}
_METHOD = re.compile(r"(?:[^\s/]+/)*([^\s/]+)::(\S+)")
_TEXT = 300
#: A category of JUnit 4 is the name of a class. PIT cannot read "a.Slow && !a.Db".
_CATEGORY = re.compile(r"[\w.$]+")
_NOT_ALL = "not all modules that use this code tried it"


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
    row: Row
    results: list[Result] = field(default_factory=list)

    def so_far(self) -> Result:
        order: tuple[Result, ...] = ("caught", "not_caught", "no_test")
        return next(r for r in order if r in self.results)

    def result(self, modules: int) -> Result | None:
        """None when a module that did not say it could still catch the bug."""
        found = self.so_far()
        return found if found == "caught" or len(self.results) >= modules else None


class Source(Protocol):
    """What a file of one language says."""

    @property
    def language(self) -> str: ...

    def takes(self, path: str) -> bool: ...

    def generated(self, text: str) -> bool:
        """Does it say that a tool made it?"""
        ...

    def package(self, text: str) -> str: ...

    def types(self, path: str, text: str) -> list[str]:
        """The names of the types that the compiler makes of the file, with no package."""
        ...

    def not_real(self, text: str, rows: Sequence[Row]) -> Mapping[tuple[str, ...], str]:
        """The keys of the bugs of the file that do not count. With a reason, no one knows, and the
        findings of the line stay open; "" for code that only the compiler makes."""
        ...


class Pit:
    def __init__(self, source: Source) -> None:
        self.source = source
        self.language = source.language

    def takes(self, path: str) -> bool:
        return self.source.takes(path)

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        sources = {
            path: file.read_text("utf-8", "replace", newline="")
            for path in dict.fromkeys(t.path for t in targets)
            if not (file := bench.repo / path).is_symlink()
        }
        made = _no_bugs(
            [path for path, text in sources.items() if self.source.generated(text)],
            "the file says that it is generated",
        )
        sources = {path: text for path, text in sources.items() if path not in made.not_tried}
        if not sources:
            return made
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
            partial(_run, bench, self.source, sources, {path: built[b] for path, b in builds.items()}),
        )  # fmt: skip
        left_out = any(
            not b.integration and any(_integration(m) for m in b.modules)
            for b in built.values()
            if isinstance(b, _Built)
        )
        notes = [tried.note, made.note]
        if left_out and any(b.result == "no_test" for b in tried.bugs):
            notes.append("PIT did not run the integration tests (`*IT`).")
        return replace(
            tried,
            note=" ".join(filter(None, notes)),
            not_tried={**tried.not_tried, **made.not_tried},
        )


def _no_bugs(paths: Sequence[str], why: str) -> Tried:
    """What says that these files get no bugs."""
    note = f"PIT planted no bug in {_some(paths)}: {why}." if paths else ""
    return Tried((), note=note, not_tried=dict.fromkeys(paths, why))


def _some(paths: Sequence[str]) -> str:
    more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
    return ", ".join(paths[:3]) + more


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
    bench: Bench, source: Source, sources: Mapping[str, str], built: Mapping[str, _Built | NotDone],
    n: int, folder: PurePosixPath, files: Mapping[str, Collection[int]],
) -> Tried:  # fmt: skip
    build = built[next(iter(files))]
    if isinstance(build, NotDone):
        raise build
    modules = _with_tests(build.modules, folder)
    if not modules:
        raise NotDone("runner", "no Maven or Gradle module for the file")
    [own] = [m for m in build.modules if m.folder == folder]
    named: dict[tuple[str, str], list[str]] = {}
    for path in files:
        named.setdefault((source.package(sources[path]), PurePosixPath(path).name), []).append(path)
    twins = _no_bugs(
        [path for paths in named.values() if len(paths) > 1 for path in paths],
        "two files of the module have this package and name",
    )
    places = {key: paths[0] for key, paths in named.items() if len(paths) == 1}
    if not places:
        return twins

    bugs: dict[tuple[str, ...], _Tests] = {}
    left, judged, stopped = set(places.values()), True, False
    left_out: dict[tuple[str, int], str] = {}
    not_real: dict[tuple[str, ...], str] = {}
    for i, module in enumerate(modules):
        classes = [
            name
            for path in sorted(left)
            for name in _classes(source.package(sources[path]), source.types(path, sources[path]))
        ]
        try:
            rows, stopped = await _pit(bench, f"{n}-{i}", module, own, build, classes)
        except NotDone as why:
            if module is own:
                raise
            name = "root module" if module.folder == PurePosixPath() else f"module {module.folder}"
            raise NotDone(why.reason, f"in the {name}: {why.text}") from None
        if stopped and not i and rows and (last := places.get((rows[-1].package, rows[-1].file))):
            # its last class is not complete, and no one knows what is not there
            left_out = {(last, line): "the time limit" for line in files[last]}
        for row in rows:
            place = places.get((row.package, row.file))
            if place is None or row.line not in files[place]:
                continue
            if row.result is None:
                judged = False
                continue
            change = _change(sources[place], row)
            tests = bugs.setdefault(row.key, _Tests(Bug(place, row.line, change, row.result), row))
            tests.results.append(row.result)
        not_real = _not_real(source, sources, bugs)
        left = {
            b.bug.path
            for key, b in bugs.items()
            if "caught" not in b.results and not_real.get(key) != ""
        }
        if stopped or not left:
            break
    tried: list[Bug] = []
    lost: dict[str, list[Bug]] = {}
    for key, b in bugs.items():
        result = b.result(len(modules))
        if reason := not_real.get(key, "" if result else _NOT_ALL):
            lost.setdefault(reason, []).append(b.bug)
        elif result and key not in not_real:
            tried.append(replace(b.bug, result=result))
    if not tried and stopped:
        raise TimeoutError
    if not judged and all(b.result == "no_test" for b in tried):
        raise NotDone("tool", "the tests judged no planted bug")
    notes = []
    for reason, those in lost.items():
        said = "1 bug" if len(those) == 1 else f"{len(those)} bugs"
        does = "does" if len(those) == 1 else "do"
        paths = list(dict.fromkeys(b.path for b in those))
        notes.append(f"{said} of {_some(paths)} {does} not count: {reason}.")
    return Tried(
        tuple(tried),
        complete=not stopped,
        note=" ".join(filter(None, [*notes, twins.note])),
        not_tried=twins.not_tried,
        left_out=left_out
        | {(b.path, b.line): reason for reason, those in lost.items() for b in those},
    )


def _not_real(
    source: Source, sources: Mapping[str, str], bugs: Mapping[tuple[str, ...], _Tests]
) -> dict[tuple[str, ...], str]:
    rows: dict[str, list[Row]] = {}
    for b in bugs.values():
        rows.setdefault(b.bug.path, []).append(replace(b.row, result=b.so_far()))
    return {
        key: why
        for path, own in rows.items()
        for key, why in source.not_real(sources[path], own).items()
    }


def _classes(package: str, types: Sequence[str]) -> list[str]:
    """Globs for the types of a file and those in them."""
    names = [f"{package}.{x}" if package else x for x in types]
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
        **_groups(module),
    }
    # PIT talks to its tests over a socket in the temporary folder. The path of a socket has a limit
    # of 104 characters on macOS, and the run folder is too long for it.
    async with own_folder(Path("/tmp"), "pit") as tmp:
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
        logger.warning("planted bugs (jvm): PIT failed, exit %d", code)
        if _RED in output:
            raise NotDone("baseline", "the tests fail before a bug is planted")
        if "UnsupportedClassVersionError: org/pitest/" in output:
            raise NotDone("tool", "PIT did not start, it needs Java 17")
        raise NotDone("tool", "PIT stopped on an error")
    if stopped and not (bench.out / report).exists():
        return [], True
    return read_report(bench.read(report), whole=not stopped), stopped


def _groups(module: Module) -> dict[str, str]:
    """JUnit 5 reads an expression of tags itself. For JUnit 4, PIT sees only the categories of a
    class: with the included ones it would leave out a test with its category on a method, and with
    an expression all tests."""
    groups = {"includedGroups": module.groups, "excludedGroups": module.excluded_groups}
    if not _platform(module) and not _testng(module):
        del groups["includedGroups"]
        if not all(_CATEGORY.fullmatch(x) for x in module.excluded_groups):
            return {}
    return {option: ",".join(names) for option, names in groups.items() if names}


def _testng(module: Module) -> bool:
    return any(Path(x).name.startswith("testng-") for x in module.class_path)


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
    if _testng(module):
        patterns.append("pitest-testng-plugin-*.jar")
    if len(patterns) == 2 and not any(x.startswith("junit-4") for x in names):
        # PIT does not start with no test library; this one also runs the tests of JUnit 3
        patterns += ["junit-4*.jar", "hamcrest-core-*.jar"]
    return sorted(str(file) for p in patterns for file in jars.glob(p))
