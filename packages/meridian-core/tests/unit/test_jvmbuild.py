"""The modules of a Maven or a Gradle build (MERIDIAN-268). The build tools are not run, the test
plays them (`live/test_planted_bugs_live.py` runs them)."""

import json
import re
import shlex
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import pytest

from meridian.application.development.jvmbuild import Build, Module, build_of, fetch, modules_of
from meridian.application.development.plantedbugs import NotDone, _Bench


@dataclass
class FakeBench:
    """`play` does what the command does, and gives its exit code."""

    repo: Path
    out: Path
    play: Callable[[str], int] = lambda command: 0
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = "abc123"
    max_bugs: int = 1
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        assert (until, local_ports, sockets) == (self.deadline, False, None)
        self.asked.append(command)
        return self.play(command), ""

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]


def bench_of(tmp_path: Path, files: dict[str, str], *proof: str) -> FakeBench:
    repo, out = tmp_path / "repo", tmp_path / "out"
    out.mkdir()
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    return FakeBench(repo, out, proof_commands=proof)


def pom(*modules: str) -> str:
    return (
        f"<project><modules>{''.join(f'<module>{m}</module>' for m in modules)}</modules></project>"
    )


# -- which build


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["pom.xml"], (".", "Maven")),
        (["svc/pom.xml"], ("svc", "Maven")),
        (["svc/build.gradle"], ("svc", "Gradle")),
        (["build.gradle.kts", "settings.gradle.kts", "svc/build.gradle.kts"], (".", "Gradle")),
        # a module can have no build file
        (["settings.gradle"], (".", "Gradle")),
        (["settings.gradle", "svc/settings.gradle"], ("svc", "Gradle")),
        (["pom.xml", "svc/build.gradle"], ("svc", "Gradle")),
        (["other/pom.xml"], None),
    ],
)
def test_the_build_of_a_file(
    tmp_path: Path, files: list[str], expected: tuple[str, str] | None
) -> None:
    bench = bench_of(tmp_path, dict.fromkeys(files, "x"))
    (tmp_path / "pom.xml").write_text("above the clone")
    build = build_of(bench, "svc/src/main/java/a/A.java")
    assert (build and (str(build.folder), build.tool)) == expected


@pytest.mark.parametrize(
    ("poms", "folder"),
    [
        ({"pom.xml": pom("svc"), "svc/pom.xml": pom("core"), "svc/core/pom.xml": pom()}, "."),
        ({"pom.xml": pom(" svc/core "), "svc/core/pom.xml": pom()}, "."),
        ({"pom.xml": pom("./svc/core/pom.xml"), "svc/core/pom.xml": pom()}, "."),
        # a build of its own in the folder of another
        ({"pom.xml": pom("svc"), "svc/pom.xml": pom(), "svc/core/pom.xml": pom()}, "svc/core"),
        ({"pom.xml": pom("app"), "svc/pom.xml": pom("core"), "svc/core/pom.xml": pom()}, "svc"),
    ],
)
def test_the_root_of_a_maven_build(tmp_path: Path, poms: dict[str, str], folder: str) -> None:
    build = build_of(bench_of(tmp_path, poms), "svc/core/src/main/java/a/A.java")
    assert build == Build(PurePosixPath(folder), "Maven")


@pytest.mark.parametrize(
    ("command", "tool"), [("./gradlew test", "Gradle"), ("mvn test", "Maven"), ("", "Maven")]
)
def test_the_tests_say_which_of_two_build_tools(tmp_path: Path, command: str, tool: str) -> None:
    bench = bench_of(tmp_path, {"pom.xml": pom(), "build.gradle": ""}, command)
    build = build_of(bench, "src/main/java/a/A.java")
    assert build and build.tool == tool


# -- the modules

MAVEN = Build(PurePosixPath("svc"), "Maven")
GRADLE = Build(PurePosixPath("svc"), "Gradle")


#: The part of the debug output of Maven 3 that says how it runs the tests.
SUREFIRE = """\
[DEBUG] Configuring mojo execution 'x:maven-surefire-plugin:3.5.4:test:default-test' with ... -->
[DEBUG]   (s) additionalClasspathElements = []
[DEBUG] {args}  (s) basedir = {basedir}
[DEBUG]   (f) forkCount = 1
[DEBUG] -- end configuration --
"""
ARGS = """  (s) argLine = @{argLine} ${late}
   -javaagent:/m2/mockito-core-5.jar=a,b
   -Dname="x y"
[DEBUG]   (s) excludedGroups = slow,
      needs & db
[DEBUG]   (f) groups = quick
[DEBUG]   (s) systemPropertyVariables = {flag=on, dir=/a, b}
[DEBUG] """
AGENT = "  (s) argLine = -javaagent:/m2/x-1.0.0-runtime.jar=destfile=/a\n[DEBUG] "


async def test_the_modules_of_a_maven_build(tmp_path: Path) -> None:
    poms = {"svc/pom.xml": pom("core", "a b"), "svc/core/pom.xml": pom(), "svc/a b/pom.xml": pom()}
    bench = bench_of(tmp_path, poms)
    core = bench.repo / "svc/core/target/classes"
    app = bench.repo / "svc/a b/build/out/classes"  # a build folder of its own

    def play(command: str) -> int:
        [option] = [w for w in shlex.split(command) if w.startswith("-Dmdep.outputFile=")]
        name = option.partition("=")[2]
        for classes, text in ((core, "/m2/x.jar"), (app, f"{core}:/m2/x.jar\n"), (tmp_path, "")):
            file = Path(name.replace("${project.build.outputDirectory}", str(classes)))
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
        (bench.out / "modules-0.txt").write_text(
            SUREFIRE.format(basedir=core.parents[1], args=ARGS)
            + SUREFIRE.format(basedir=app.parents[2], args=AGENT)
            # a second run of the tests in the module, for example of slow ones
            + SUREFIRE.format(basedir=core.parents[1], args="  (s) argLine = -Dslow=1\n[DEBUG] ")
        )
        return 0

    bench.play = play
    found = {m.folder: m for m in await modules_of(bench, 0, MAVEN)}
    assert found == {
        PurePosixPath("svc/core"): Module(
            PurePosixPath("svc/core"), (str(core),), (str(core.with_name("test-classes")),),
            (str(core.with_name("test-classes")), str(core), "/m2/x.jar"),
            ("-javaagent:/m2/mockito-core-5.jar=a,b", "-Dname=x y", "-Dflag=on", "-Ddir=/a, b"),
            ("quick",), ("slow", "needs & db"),
        ),
        PurePosixPath("svc/a b"): Module(
            PurePosixPath("svc/a b"), (str(app),), (str(app.with_name("test-classes")),),
            (str(app.with_name("test-classes")), str(app), str(core), "/m2/x.jar"),
            ("-javaagent:/m2/x-1.0.0-runtime.jar=destfile=/a",),
        ),
    }  # fmt: skip
    log = f"{bench.out}/modules-0.log"
    assert bench.asked[0].replace("'", "").replace(str(bench.repo), "REPO") == (
        "mvn -X -B -T1 -f REPO/svc/pom.xml -DskipTests test"
        " org.apache.maven.plugins:maven-dependency-plugin:3.11.0:build-classpath"
        f" -Dmdep.outputFile={bench.out}/modules-0${{project.build.outputDirectory}}/class-path"
        f" > {log} 2>&1; code=$?;"
        " sed -n /Configuring mojo.*maven-surefire-plugin/,/-- end configuration --/p"
        f" {log} > {bench.out}/modules-0.txt; exit $code"
    )


async def test_the_modules_of_a_gradle_build(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {"svc/settings.gradle": ""})
    core = {
        "folder": str(bench.repo / "svc/core"), "main": ["/c/main"], "tests": ["/c/test"],
        "jar": "/c/core.jar", "classPath": ["/c/test", "/c/main"],
        "jvmArgs": ["-Dflag=x y", "-Xmx512m"], "groups": ["quick"], "excludedGroups": ["slow"],
    }  # fmt: skip

    def play(command: str) -> int:
        assert (bench.out / "modules-1").is_dir()
        (bench.out / "modules-1/%3Acore.json").write_text(json.dumps(core))
        return 0

    bench.play = play
    assert await modules_of(bench, 1, GRADLE) == [
        Module(
            PurePosixPath("svc/core"), ("/c/main", "/c/core.jar"), ("/c/test",),
            ("/c/test", "/c/main"), ("-Dflag=x y", "-Xmx512m"), ("quick",), ("slow",),
        )
    ]  # fmt: skip
    assert shlex.split(bench.asked[0]) == [
        f"MODULES={bench.out}/modules-1", "gradle", "--no-daemon", "-q", "--console=plain",
        "--no-configuration-cache", "-p", str(bench.repo / "svc"),
        "--init-script", f"{bench.out}/modules-1.gradle", "plantedBugsModule",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("build", "wrapper", "program"),
    [
        (MAVEN, "svc/mvnw", "svc/mvnw"),
        (MAVEN, "mvnw", "mvnw"),
        (GRADLE, "svc/gradlew", "svc/gradlew"),
        (GRADLE, "mvnw", None),
    ],
)
async def test_the_wrapper_comes_before_the_program_of_the_system(
    tmp_path: Path, build: Build, wrapper: str, program: str | None
) -> None:
    bench = bench_of(tmp_path, {wrapper: "", "svc/pom.xml": pom()})
    with pytest.raises(NotDone):
        await modules_of(bench, 0, build)
    words = [w for w in shlex.split(bench.asked[0]) if "=" not in w]
    assert words[:2] == (
        ["sh", str(bench.repo / program)] if program else ["gradle", "--no-daemon"]
    )


@pytest.mark.parametrize("build", [MAVEN, GRADLE])
async def test_a_build_that_fails(tmp_path: Path, build: Build) -> None:
    bench = bench_of(tmp_path, {"svc/pom.xml": pom()})
    bench.play = lambda command: 1
    with pytest.raises(NotDone) as why:
        await modules_of(bench, 0, build)
    assert (why.value.reason, why.value.text) == (
        "baseline", f"{build.tool} cannot download or build the code",
    )  # fmt: skip


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "{}",
        '{"folder": 1}',
        '{"folder": "/", "main": 1, "tests": [], "classPath": [], "jvmArgs": []}',
    ],
)
async def test_a_list_of_another_form_cannot_be_read(tmp_path: Path, text: str) -> None:
    bench = bench_of(tmp_path, {"svc/build.gradle": ""})

    def play(command: str) -> int:
        (bench.out / "modules-0/x.json").write_text(text)
        return 0

    bench.play = play
    with pytest.raises(NotDone) as why:
        await modules_of(bench, 0, GRADLE)
    assert (why.value.reason, why.value.text) == (
        "report", "the list of the modules cannot be read",
    )  # fmt: skip


async def test_a_build_with_no_java_module(tmp_path: Path) -> None:
    """For example Android: it has no source sets of the Java plugin."""
    with pytest.raises(NotDone) as why:
        await modules_of(bench_of(tmp_path, {}), 0, GRADLE)
    assert (why.value.reason, why.value.text) == ("runner", "Gradle names no Java module")


# -- the files of a tool


@pytest.mark.parametrize("build", [MAVEN, GRADLE])
async def test_the_jars_of_a_tool_come_from_the_build_tool(tmp_path: Path, build: Build) -> None:
    bench = bench_of(tmp_path, {})

    def play(command: str) -> int:
        project = (
            bench.out / "pit" / ("pom.xml" if build is MAVEN else "build.gradle")
        ).read_text()
        assert re.search("a.b.{,30}c.{,30}1.2", project) and "x.y" in project
        (bench.out / "pit/jars").mkdir()
        (bench.out / "pit/jars/c-1.2.jar").touch()
        return 0

    bench.play = play
    assert await fetch(bench, build, "pit", ["a.b:c:1.2", "x.y:z:3"]) == bench.out / "pit/jars"
    assert str(bench.repo) not in bench.asked[0]  # with no wrapper


async def test_a_tool_that_cannot_be_downloaded(tmp_path: Path) -> None:
    bench = bench_of(tmp_path, {})
    bench.play = lambda command: 1
    with pytest.raises(NotDone) as why:
        await fetch(bench, MAVEN, "pit", ["a:b:1"])
    assert (why.value.reason, why.value.text) == ("tool", "Maven cannot download the tool")
