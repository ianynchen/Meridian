"""The adapter of the planted bugs for the JVM (MERIDIAN-268, MERIDIAN-269): which classes and which tests, the command and
the read of the report of PIT. No tool is run, the test plays them, with the modules of the build
as given (`live/test_planted_bugs_live.py` runs all)."""

import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from xml.sax.saxutils import escape

import pytest

from meridian.application.development import pit
from meridian.application.development.javasource import JavaSource
from meridian.application.development.jvmbuild import Build, Module
from meridian.application.development.kotlinsource import KotlinSource
from meridian.application.development.pit import Pit
from meridian.application.development.pitreport import read_report
from meridian.application.development.plantedbugs import NotDone, Target, Tried, _Bench
from meridian.application.development.plantedfindings import Bug
from meridian.application.development.planters import ADAPTERS

CODE = """package shop;

public class Price {
    static int off(int total) {
        if (total > 100) {
            return total - 10;
        }
        return total;
    }
}
"""
CHANGE = (
    "In `if (total > 100) {`, the limit of the comparison was changed (for example `<` to `<=`)"
)
PRICE = "core/src/main/java/shop/Price.java"


def mutation(
    status: str = "SURVIVED", line: object = 5, name: str = "shop.Price", file: str = "Price.java",
    text: str = "changed conditional boundary", index: object = 1,
) -> str:  # fmt: skip
    """What PIT 1.31.1 writes."""
    return (
        f"<mutation detected='false' status='{status}' numberOfTestsRun='1'>"
        f"<sourceFile>{file}</sourceFile><mutatedClass>{name}</mutatedClass>"
        "<mutatedMethod>off</mutatedMethod><methodDescription>(I)I</methodDescription>"
        f"<lineNumber>{line}</lineNumber><mutator>x.BoundaryMutator</mutator>"
        f"<indexes><index>{index}</index></indexes><blocks><block>0</block></blocks><killingTest/>"
        f"<description>{escape(text)}</description></mutation>\n"
    )


def report(*mutations: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<mutations partial="true">\n'
        f"{''.join(mutations or [mutation()])}</mutations>\n"
    )


type Answer = tuple[int, str, str] | Exception


@dataclass
class FakeBench:
    """Each run of PIT has an answer: its exit code, its output and its report, or an error. With
    an error, `cut` is what PIT wrote before it."""

    repo: Path
    out: Path
    tool: list[Answer]
    cut: str = ""
    proof_commands: Sequence[str] = ()
    proof_paths: Sequence[str] = ()
    changed_tests: Sequence[str] = ()
    base: str = "abc123"
    max_bugs: int = 1  # not for PIT
    deadline: float = 1e9
    asked: list[str] = field(default_factory=list)
    sockets: list[Path] = field(default_factory=list)

    async def shell(
        self, command: str, until: float, *, local_ports: bool = False, sockets: Path | None = None
    ) -> tuple[int, str]:
        assert (until, local_ports) == (self.deadline, False)
        assert sockets and sockets.is_dir() and sockets.stat().st_mode & 0o777 == 0o700
        # the path of a socket in a new folder there has less than 104 characters
        assert sockets == sockets.resolve() and len(str(sockets)) < 40
        self.sockets.append(sockets)
        self.asked.append(command)
        answer = self.tool.pop(0)
        text = self.cut if isinstance(answer, Exception) else answer[2]
        if text:
            folder = Path(self.option("reportDir"))
            folder.mkdir()
            (folder / "mutations.xml").write_text(text)
        if isinstance(answer, Exception):
            raise answer
        return answer[:2]

    def option(self, name: str, n: int = -1) -> str:
        words = shlex.split(self.asked[n])
        [value] = [w.partition("=")[2] for w in words if w.startswith(f"--{name}=")]
        return value

    def read(self, name: str) -> str:
        return _Bench.read(self, name)  # type: ignore[arg-type]  # the real one: it needs `out`

    def write(self, name: str, text: str) -> None:
        _Bench.write(self, name, text)  # type: ignore[arg-type]


JUPITER = ("/m2/junit-jupiter-api-5.13.4.jar", "/m2/junit-platform-engine-1.13.4.jar")


class Repo:
    """A Maven or a Gradle build with modules that a test names."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.repo, self.out = tmp_path / "repo", tmp_path / "out"
        self.out.mkdir()
        self.builds: dict[Build, list[Module] | NotDone] = {}
        self.fetched: list[tuple[str, list[str]]] = []

        async def modules_of(bench: object, n: int, build: Build) -> list[Module]:
            if isinstance(found := self.builds[build], NotDone):
                raise found
            return found

        async def fetch(bench: object, build: Build, name: str, artifacts: Sequence[str]) -> Path:
            self.fetched.append((name, list(artifacts)))
            folder = self.out / name / "jars"
            folder.mkdir(parents=True)
            for a in artifacts:
                _, artifact, version = a.split(":")
                (folder / f"{artifact}-{version}.jar").touch()
            for more in ("pitest-1.31.1", "pitest-entry-1.31.1", "asm-9.11.1", "hamcrest-core-1.3"):
                (folder / f"{more}.jar").touch()
            return folder

        monkeypatch.setattr(pit, "modules_of", modules_of)
        monkeypatch.setattr(pit, "fetch", fetch)
        self.file(PRICE, CODE)

    def file(self, path: str, text: str) -> None:
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text)

    def module(
        self, folder: str, *uses: str, jars: Sequence[str] = JUPITER,
        tests: Sequence[str] = ("T",), jvm_args: tuple[str, ...] = (),
    ) -> Module:  # fmt: skip
        """`uses`: the other modules on its class path; `tests`: the names of its test classes."""
        target = self.repo / folder / "target"
        for name in tests:
            self.file(f"{folder}/target/test-classes/shop/{name}.class", "")
        own = [str(target / "test-classes"), str(target / "classes")]
        others = [str(self.repo / u / "target/classes") for u in uses]
        return Module(PurePosixPath(folder), (own[1],), (own[0],), (*own, *others, *jars), jvm_args)

    def bench(
        self, *modules: Module, tool: Sequence[Answer] = (), gradle: bool = False
    ) -> FakeBench:
        """The modules are those of one build at the root."""
        self.file("settings.gradle" if gradle else "pom.xml", "<module>core</module>")
        build = Build(PurePosixPath(), "Gradle" if gradle else "Maven")
        self.builds[build] = list(modules)
        return FakeBench(self.repo, self.out, list(tool))


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    return Repo(tmp_path, monkeypatch)


ONE = [Target(PRICE, (5,))]


def results(tried: Tried) -> list[tuple[str, int, str]]:
    return [(b.path, b.line, b.result) for b in tried.bugs]


# -- which files


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (PRICE, True),
        ("core/src/main/java/shop/package-info.java", False),
        ("core/src/main/java/module-info.java", False),
        ("core/src/main/kotlin/shop/Price.kt", False),
        ("pom.xml", False),
    ],
)
def test_the_files_that_it_takes(path: str, expected: bool) -> None:
    assert Pit(JavaSource()).takes(path) is expected


def test_it_is_in_the_list_of_adapters() -> None:
    assert [a.language for a in ADAPTERS if a.takes(PRICE)] == ["java"]


# -- the command


async def test_pit_runs_the_tests_of_the_module_on_the_changed_classes(repo: Repo) -> None:
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())])
    tried = await Pit(JavaSource()).run(bench, ONE)

    assert tried == Tried((Bug(PRICE, 5, CHANGE, "not_caught"),))
    jars = repo.out / "pit-1.13.4/jars"
    [sockets], [command] = bench.sockets, bench.asked
    assert not sockets.exists()
    assert shlex.split(command) == [
        "cd", str(repo.repo / "core"), "&&", "java", f"-Djava.io.tmpdir={sockets}",
        "-cp", f"{jars}/*", "org.pitest.mutationtest.commandline.MutationCoverageReport",
        f"--reportDir={repo.out}/report-0-0", "--outputFormats=XML", "--timestampedReports=false",
        "--sourceDirs=.", "--targetClasses=shop.Price,shop.Price$*", "--targetTests=*",
        "--excludedTestClasses=*IT,*ITCase", f"--mutableCodePaths={repo.repo}/core/target/classes",
        "--includeLaunchClasspath=false", f"--classPathFile={repo.out}/class-path-0-0.txt",
        "--failWhenNoMutations=false",
    ]  # fmt: skip
    # what the tests see of PIT, and the launcher that belongs to the JUnit of the project
    assert (repo.out / "class-path-0-0.txt").read_text().split("\n") == [
        *(f"{jars}/{name}.jar" for name in (
            "junit-platform-launcher-1.13.4", "pitest-1.31.1", "pitest-entry-1.31.1",
            "pitest-junit5-plugin-1.2.3",
        )),
        f"{repo.repo}/core/target/test-classes", f"{repo.repo}/core/target/classes", *JUPITER,
    ]  # fmt: skip


async def test_gradle_runs_also_the_tests_with_the_name_of_an_integration_test(repo: Repo) -> None:
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())], gradle=True)
    await Pit(JavaSource()).run(bench, ONE)
    assert "--excludedTestClasses" not in bench.asked[0]


async def test_the_tests_get_their_jvm_arguments(repo: Repo) -> None:
    """For example the agent of Mockito, which cannot start itself in the sandbox. With that of
    JaCoCo, PIT cannot run a bug."""
    core = repo.module("core", jvm_args=(
        "-javaagent:/a.jar=b,c", "-javaagent:/x/org.jacoco.agent-0.8.14.jar=d", '-Dx=y "z"',
    ))  # fmt: skip
    bench = repo.bench(core, tool=[(0, "", report())])
    await Pit(JavaSource()).run(bench, ONE)
    # PIT takes the outer quotes away, and writes the rest in an argument file of Java
    assert bench.option("argLine") == r"""'"-javaagent:/a.jar=b,c"' '"-Dx=y \"z\""'"""


@pytest.mark.parametrize(
    ("jars", "groups", "included", "excluded"),
    [
        (JUPITER, ("a & !b", "c"), "a & !b,c", "a & !b,c"),  # JUnit 5 reads the expression
        (["/m2/junit-4.13.2.jar"], ("shop.Slow", "shop.All$Db"), None, "shop.Slow,shop.All$Db"),
        (
            ["/m2/junit-4.13.2.jar"],
            ("shop.Slow", "shop.A && !shop.B"),
            None,
            None,
        ),  # PIT cannot read it
        (["/m2/testng-7.11.0.jar"], ("slow",), "slow", "slow"),
        (JUPITER, (), None, None),
    ],
)
async def test_the_groups_of_the_build(
    repo: Repo, jars: Sequence[str], groups: tuple[str, ...],
    included: str | None, excluded: str | None,
) -> None:  # fmt: skip
    """PIT does not see a category of JUnit 4 on a method, so the included ones are not passed on."""
    core = replace(repo.module("core", jars=jars), groups=groups, excluded_groups=groups)
    bench = repo.bench(core, tool=[(0, "", report())])
    await Pit(JavaSource()).run(bench, ONE)
    words = shlex.split(bench.asked[0])
    found = [w for w in words if re.match("--(in|ex)cludedGroups", w)]
    assert found == [
        *([f"--includedGroups={included}"] if included else []),
        *([f"--excludedGroups={excluded}"] if excluded else []),
    ]


@pytest.mark.parametrize(
    ("jars", "names"),
    [
        (["/m2/junit-4.13.2.jar"], []),
        (["/m2/testng-7.11.0.jar"], ["pitest-testng-plugin-1.0.0"]),
        # with no tests, PIT still has to say which lines no test runs; JUnit 4 runs those of JUnit 3
        ([], ["hamcrest-core-1.3", "junit-4.13.2"]),
        (["/m2/junit-3.8.1.jar"], ["hamcrest-core-1.3", "junit-4.13.2"]),
    ],
)
async def test_the_plugin_of_pit_for_each_test_library(
    repo: Repo, jars: list[str], names: list[str]
) -> None:
    bench = repo.bench(repo.module("core", jars=jars), tool=[(0, "", report())])
    await Pit(JavaSource()).run(bench, ONE)
    class_path = (repo.out / "class-path-0-0.txt").read_text()
    own = [Path(x).stem for x in class_path.split("\n") if f"{repo.out}/pit" in x]
    assert own == sorted([*names, "pitest-1.31.1", "pitest-entry-1.31.1"])
    [(_, artifacts)] = repo.fetched
    assert not any("launcher" in a or "junit5" in a for a in artifacts)


async def test_all_types_of_a_file_get_bugs(repo: Repo) -> None:
    repo.file(PRICE, f"/* a class of */\n{CODE}record Tax(int n) {{}}\nenum Kind {{ A }}\n")
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())])
    await Pit(JavaSource()).run(bench, ONE)
    assert set(bench.option("targetClasses").split(",")) >= {
        "shop.Price",
        "shop.Tax",
        "shop.Kind$*",
    }


async def test_a_file_with_no_package(repo: Repo) -> None:
    path = "core/src/main/java/Main.java"
    repo.file(path, "class Main {\n    int x() { return 1; }\n}\n")
    text = report(mutation(line=2, name="Main", file="Main.java", text="removed negation"))
    bench = repo.bench(repo.module("core"), tool=[(0, "", text)])
    tried = await Pit(JavaSource()).run(bench, [Target(path, (2,))])
    assert bench.option("targetClasses") == "Main,Main$*"
    assert results(tried) == [(path, 2, "not_caught")]


@pytest.mark.parametrize(
    "head",
    [
        "// Generated by the protocol buffer compiler.  DO NOT EDIT!\n// source: a.proto\n",
        "/**\n * This class is made by x. DO NOT EDIT.\n */\n",
        "/**\n * Generated by the shop when an order is paid.\n */\n",
        "@JacocoGenerated\n", "@Generated(\"x\")\n", "@javax.annotation.processing.Generated(\"x\")\n",
        "// Generated from A.g4 by ANTLR 4.13.2\n",
    ],
)  # fmt: skip
async def test_a_generated_file_gets_no_bugs(repo: Repo, head: str) -> None:
    """The note names it, and its findings stay open: the comment can be one of a person. With no
    other file, nothing runs."""
    repo.file(PRICE, CODE.replace("public class", f"{head}public class"))
    bench = repo.bench()
    assert await Pit(JavaSource()).run(bench, ONE) == Tried(
        (), note=f"PIT planted no bug in {PRICE}: the file says that it is generated.",
        not_tried={PRICE: "the file says that it is generated"},
    )  # fmt: skip
    assert (bench.asked, repo.fetched) == ([], [])


async def test_the_note_names_three_generated_files(repo: Repo) -> None:
    paths = [f"core/src/main/java/shop/M{i}.java" for i in range(5)]
    for path in paths:
        repo.file(path, "package shop;\n\n@Generated\nclass M {}\n")
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())])
    tried = await Pit(JavaSource()).run(bench, [*ONE, *(Target(p, (4,)) for p in paths)])
    assert results(tried) == [(PRICE, 5, "not_caught")]
    assert list(tried.not_tried) == paths
    assert tried.note == (
        f"PIT planted no bug in {', '.join(paths[:3])} and 2 more: the file says that it is generated."
    )


async def test_code_that_makes_code_is_not_generated(repo: Repo) -> None:
    """Also not a file with a generated method, which PIT leaves out itself."""
    more = '    String s = "// Generated by x";\n    @Generated\n    void x() {}\n}\n'
    repo.file(PRICE, CODE[: CODE.rindex("}")] + more)
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())])
    assert (await Pit(JavaSource()).run(bench, ONE)).bugs


# -- the tests of other modules


async def test_the_tests_of_another_module_can_catch_a_bug(repo: Repo) -> None:
    """Only the modules that have the changed classes on the class path, and only for the files with
    a bug that no test caught yet."""
    tax = "core/src/main/java/shop/Tax.java"
    repo.file(tax, "package shop;\n\nclass Tax {\n    int x() { return 1; }\n}\n")
    in_tax = mutation("KILLED", 4, "shop.Tax", "Tax.java")
    first = report(mutation(), mutation("NO_COVERAGE", 6), mutation("NO_COVERAGE", 8), in_tax)
    second = report(mutation("KILLED"), mutation("NO_COVERAGE", 6), mutation(line=8))
    bench = repo.bench(
        repo.module("app", "core"), repo.module("other"), repo.module("core"),
        repo.module("empty", "core", tests=()), tool=[(0, "", first), (0, "", second)],
    )  # fmt: skip
    tried = await Pit(JavaSource()).run(bench, [Target(PRICE, (5, 6, 8)), Target(tax, (4,))])

    assert sorted(results(tried)) == [
        (PRICE, 5, "caught"), (PRICE, 6, "no_test"), (PRICE, 8, "not_caught"), (tax, 4, "caught"),
    ]  # fmt: skip
    assert [shlex.split(c)[1] for c in bench.asked] == [
        str(repo.repo / "core"), str(repo.repo / "app"),
    ]  # fmt: skip
    assert "shop.Tax" in bench.option("targetClasses", 0)
    assert bench.option("targetClasses", 1) == "shop.Price,shop.Price$*"
    assert bench.option("mutableCodePaths", 1) == f"{repo.repo}/core/target/classes"


async def test_other_modules_are_not_needed_when_all_bugs_are_caught(repo: Repo) -> None:
    text = report(mutation("KILLED"), mutation("NO_COVERAGE", 8))  # line 8 did not change
    bench = repo.bench(repo.module("core"), repo.module("app", "core"), tool=[(0, "", text)])
    assert results(await Pit(JavaSource()).run(bench, ONE)) == [(PRICE, 5, "caught")]


async def test_a_module_with_no_tests_at_all(repo: Repo) -> None:
    text = report(mutation("NO_COVERAGE"))
    bench = repo.bench(repo.module("core", tests=()), tool=[(0, "", text)])
    assert results(await Pit(JavaSource()).run(bench, ONE)) == [(PRICE, 5, "no_test")]


async def test_a_module_whose_tests_are_in_another_one(repo: Repo) -> None:
    bench = repo.bench(
        repo.module("core", tests=()), repo.module("tests", "core"),
        tool=[(0, "", report(mutation("KILLED")))],
    )  # fmt: skip
    assert results(await Pit(JavaSource()).run(bench, ONE)) == [(PRICE, 5, "caught")]


async def test_a_note_says_that_no_integration_test_ran(repo: Repo) -> None:
    """Such a test can run the line."""
    core = repo.module("core", tests=("PriceIT",))
    bench = repo.bench(core, tool=[(0, "", report(mutation("NO_COVERAGE")))])
    tried = await Pit(JavaSource()).run(bench, ONE)
    assert tried.note == "PIT did not run the integration tests (`*IT`)."


# -- the place of a bug


async def test_two_files_with_one_name(repo: Repo) -> None:
    """The class says which one; of two that have also the same class, no one knows."""
    tax, twin = "core/src/main/java/tax/Price.java", "core/src/extra/java/shop/Price.java"
    repo.file(tax, CODE.replace("package shop", "package tax"))
    repo.file(twin, CODE)
    text = report(mutation(), mutation(name="tax.Price$Inner"), mutation(name="else.Price"))
    bench = repo.bench(repo.module("core"), tool=[(0, "", text)])
    tried = await Pit(JavaSource()).run(bench, [Target(p, (5,)) for p in (PRICE, tax, twin)])
    assert results(tried) == [(tax, 5, "not_caught")]
    why = "two files of the module have this package and name"
    assert tried.not_tried == {PRICE: why, twin: why}
    assert tried.note == f"PIT planted no bug in {PRICE}, {twin}: {why}."


async def test_only_two_files_with_one_name(repo: Repo) -> None:
    """Nothing is left to try."""
    twin = "core/src/extra/java/shop/Price.java"
    repo.file(twin, CODE)
    bench = repo.bench(repo.module("core"))
    tried = await Pit(JavaSource()).run(bench, [*ONE, Target(twin, (5,))])
    assert (tried.bugs, list(tried.not_tried), bench.asked) == ((), [PRICE, twin], [])


async def test_the_same_class_in_two_modules(repo: Repo) -> None:
    other = "app/src/main/java/shop/Price.java"
    repo.file(other, CODE)
    answers = [(0, "", report()), (0, "", report(mutation("KILLED")))]
    bench = repo.bench(repo.module("core"), repo.module("app"), tool=answers)
    tried = await Pit(JavaSource()).run(bench, [Target(PRICE, (5,)), Target(other, (5,))])
    assert results(tried) == [(PRICE, 5, "not_caught"), (other, 5, "caught")]


# -- the report


@pytest.mark.parametrize(
    ("status", "result"),
    [
        ("KILLED", "caught"),
        ("TIMED_OUT", "caught"),
        ("MEMORY_ERROR", "caught"),
        ("SURVIVED", "not_caught"),
        ("NO_COVERAGE", "no_test"),
        ("NON_VIABLE", None),
        ("RUN_ERROR", None),
        ("STARTED", None),
        ("NOT_STARTED", None),
    ],
)
def test_the_result_of_each_status(status: str, result: str | None) -> None:
    [row] = read_report(report(mutation(status)), whole=True)
    assert row.result == result


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("negated conditional", "the condition was reversed"),
        ("Replaced integer addition with subtraction",
         "PIT did this: replaced integer addition with subtraction"),
        ("replaced int return with 0 for shop/Price::off", "PIT did this: replaced int return with 0"),
        ('replaced return value with "" for shop/Price$In::lambda$x$0',
         'PIT did this: replaced return value with ""'),
        ("removed call to java/util/List::add", "PIT did this: removed call to `List.add`"),
    ],
)  # fmt: skip
async def test_the_text_of_a_change(repo: Repo, text: str, said: str) -> None:
    bench = repo.bench(repo.module("core"), tool=[(0, "", report(mutation(text=text)))])
    [bug] = (await Pit(JavaSource()).run(bench, ONE)).bugs
    assert bug.change == f"In `if (total > 100) {{`, {said}"


async def test_two_bugs_of_one_line(repo: Repo) -> None:
    """The same change at two places of `a > 1 && b > 2`."""
    text = report(mutation(index=1), mutation("KILLED", index=9))
    bench = repo.bench(repo.module("core"), tool=[(0, "", text)])
    assert len((await Pit(JavaSource()).run(bench, ONE)).bugs) == 2


@pytest.mark.parametrize(
    "text",
    [
        "", "[]", report()[:-20], report(mutation(line="x")), report(mutation(line="")),
        report("<mutation status='KILLED'/>"), report("<mutation/>"), report(mutation(index="x")),
        '<!DOCTYPE a [<!ENTITY b "c">]><a>&d;</a>',
    ],
)  # fmt: skip
def test_a_text_of_another_form_cannot_be_read(text: str) -> None:
    with pytest.raises(NotDone) as why:
        read_report(text, whole=True)
    assert (why.value.reason, why.value.text) == ("report", "the report of PIT cannot be read")


# -- the bugs that the source does not count

KOTLIN = "core/src/main/kotlin/shop/Price.kt"
FALSE = "removed call to kotlin/jvm/internal/Intrinsics::checkNotNull"


def in_kotlin(status: str, line: int, text: str = "x", index: int = 1) -> str:
    return mutation(status, line, "shop.PriceKt", "Price.kt", text, index)


async def test_a_bug_in_the_code_of_the_compiler_is_no_bug(repo: Repo) -> None:
    """The tests of another module do not run for it, and nothing is said."""
    repo.file(KOTLIN, "package shop\n\nfun off(s: String?) = s!!.length\n")
    text = report(in_kotlin("KILLED", 3), in_kotlin("SURVIVED", 3, FALSE, 2))
    bench = repo.bench(repo.module("core"), repo.module("app", "core"), tool=[(0, "", text)])
    tried = await Pit(KotlinSource()).run(bench, [Target(KOTLIN, (3,))])
    assert (results(tried), tried.note, tried.left_out) == ([(KOTLIN, 3, "caught")], "", {})
    assert bench.option("targetClasses") == "shop.PriceKt,shop.PriceKt$*"


async def test_a_bug_in_an_inline_function_has_no_result(repo: Repo) -> None:
    """A test in Java can run it, so the tests of all modules say if it counts."""
    repo.file(KOTLIN, "package shop\n\ninline fun off(n: Int) = n + 1\nfun off(s: String) = 1\n")
    first = report(in_kotlin("NO_COVERAGE", 3), in_kotlin("NO_COVERAGE", 3, index=2),
                   in_kotlin("SURVIVED", 4))  # fmt: skip
    second = report(in_kotlin("SURVIVED", 3), in_kotlin("NO_COVERAGE", 3, index=2),
                    in_kotlin("KILLED", 4))  # fmt: skip
    bench = repo.bench(
        repo.module("core"), repo.module("app", "core"), tool=[(0, "", first), (0, "", second)]
    )
    tried = await Pit(KotlinSource()).run(bench, [Target(KOTLIN, (3, 4))])
    assert results(tried) == [(KOTLIN, 3, "not_caught"), (KOTLIN, 4, "caught")]
    why = "the compiler copies the code of an `inline` function to each call"
    assert tried.left_out == {(KOTLIN, 3): why}
    assert tried.note == f"1 bug of {KOTLIN} does not count: {why}."


# -- no result

RED = (
    'Exception in thread "main" org.pitest.help.PitHelpError: 1 tests did not pass without mutation'
    " when calculating line coverage. Mutation testing requires a green suite.\n"
)
OLD = "java.lang.UnsupportedClassVersionError: org/pitest/mutationtest/commandline/MutationCoverageReport"


@pytest.mark.parametrize(
    ("answer", "reason", "text"),
    [
        ((1, RED, ""), "baseline", "the tests fail before a bug is planted"),
        (
            (1, "Coverage generation minion exited abnormally!", ""),
            "tool",
            "PIT stopped on an error",
        ),
        # an option that it does not know: the exit code is 0
        ((0, ">>>> x is not a recognized option", ""), "tool", "PIT stopped on an error"),
        ((1, OLD, ""), "tool", "PIT did not start, it needs Java 17"),
        ((0, "", "no XML"), "report", "the report of PIT cannot be read"),
        ((0, "", report(mutation("RUN_ERROR"))), "tool", "the tests judged no planted bug"),
        (
            (0, "", report(mutation("RUN_ERROR"), mutation("NO_COVERAGE", index=2))),
            "tool",
            "the tests judged no planted bug",
        ),
        (TimeoutError(), "time", "the time limit"),
    ],
)
async def test_no_result_is_not_done(repo: Repo, answer: Answer, reason: str, text: str) -> None:
    bench = repo.bench(repo.module("core"), tool=[answer])
    with pytest.raises(NotDone) as why:
        await Pit(JavaSource()).run(bench, ONE)
    assert (why.value.reason, why.value.text) == (reason, text)
    assert not any(s.exists() for s in bench.sockets)


async def test_classes_with_no_place_for_a_bug(repo: Repo) -> None:
    """PIT then writes no report."""
    said = "PIT >> INFO : Skipping coverage and analysis as no mutations found"
    bench = repo.bench(repo.module("core"), tool=[(0, said, "")])
    assert await Pit(JavaSource()).run(bench, ONE) == Tried(())


async def test_red_tests_of_another_module(repo: Repo) -> None:
    """They could have caught the bug, so no one knows."""
    bench = repo.bench(
        repo.module("core"), repo.module("app", "core"), tool=[(0, "", report()), (1, RED, "")]
    )
    with pytest.raises(NotDone) as why:
        await Pit(JavaSource()).run(bench, ONE)
    assert why.value.text == "in the module app: the tests fail before a bug is planted"


async def test_the_time_limit_keeps_the_bugs_that_were_tried(repo: Repo) -> None:
    """PIT writes its report in parts, so the end can be in the middle of a bug."""
    bench = repo.bench(repo.module("core"), tool=[TimeoutError()])
    bench.cut = report(mutation(), mutation("KILLED", 6), mutation(line=8))[:-150]
    tried = await Pit(JavaSource()).run(bench, [Target(PRICE, (5, 6, 8))])
    assert results(tried) == [(PRICE, 5, "not_caught"), (PRICE, 6, "caught")]
    assert not tried.complete
    # the bugs of the last file are not all in the report
    assert tried.left_out == dict.fromkeys([(PRICE, 5), (PRICE, 6), (PRICE, 8)], "the time limit")


async def test_the_time_limit_in_the_tests_of_another_module(repo: Repo) -> None:
    """A bug that they did not try can still be one that they catch."""
    bench = repo.bench(
        repo.module("core"), repo.module("app", "core"), repo.module("web", "core"),
        tool=[(0, "", report(mutation("KILLED"), mutation(line=6), mutation(line=8))), TimeoutError()],
    )  # fmt: skip
    bench.cut = report(mutation("KILLED", 6), mutation(line=8))
    tried = await Pit(JavaSource()).run(bench, [Target(PRICE, (5, 6, 8))])
    assert results(tried) == [(PRICE, 5, "caught"), (PRICE, 6, "caught")]
    assert not tried.complete
    assert tried.left_out == {(PRICE, 8): "not all modules that use this code tried it"}
    assert tried.note == (
        f"1 bug of {PRICE} does not count: not all modules that use this code tried it."
    )


async def test_a_bug_that_stops_the_tests_of_another_module(repo: Repo) -> None:
    """With no time limit, it has no result too."""
    bench = repo.bench(repo.module("core"), repo.module("app", "core"), tool=[
        (0, "", report(mutation("KILLED"), mutation(line=6))), (0, "", report(mutation("RUN_ERROR", 6))),
    ])  # fmt: skip
    tried = await Pit(JavaSource()).run(bench, [Target(PRICE, (5, 6))])
    assert (results(tried), tried.complete) == ([(PRICE, 5, "caught")], True)
    assert list(tried.left_out) == [(PRICE, 6)]


async def test_a_file_with_no_build_is_not_done(repo: Repo) -> None:
    with pytest.raises(NotDone) as why:
        await Pit(JavaSource()).run(FakeBench(repo.repo, repo.out, []), ONE)
    assert (why.value.reason, why.value.text) == (
        "runner", "no Maven or Gradle module for the file",
    )  # fmt: skip


async def test_a_build_that_fails_keeps_the_result_of_the_other(repo: Repo) -> None:
    other = "tools/src/main/java/shop/Price.java"
    repo.file(other, CODE)
    repo.file("tools/pom.xml", "")
    broken = NotDone("baseline", "Maven cannot download or build the code")
    repo.builds[Build(PurePosixPath("tools"), "Maven")] = broken
    bench = repo.bench(repo.module("core"), tool=[(0, "", report())])
    tried = await Pit(JavaSource()).run(bench, [Target(other, (5,)), *ONE])
    assert results(tried) == [(PRICE, 5, "not_caught")]
    assert tried.not_tried == {other: broken.text}
    assert tried.note == f"PIT gave no result for tools ({broken.text})."


async def test_the_jars_of_each_junit_come_one_time(repo: Repo) -> None:
    new = ("/m2/junit-platform-engine-6.0.0.jar",)
    path = "app/src/main/java/shop/Price.java"
    repo.file(path, CODE)
    bench = repo.bench(
        repo.module("core"), repo.module("app", jars=new), repo.module("web", "core", jars=new),
        repo.module("far", jars=("/m2/junit-platform-engine-5.0.0.jar",)),
        tool=[(0, "", report())] * 3,
    )  # fmt: skip
    await Pit(JavaSource()).run(bench, [*ONE, Target(path, (5,))])
    assert sorted(name for name, _ in repo.fetched) == ["pit-1.13.4", "pit-6.0.0"]
    launchers = [a for _, artifacts in repo.fetched for a in artifacts if "launcher" in a]
    assert sorted(re.findall(r"[\d.]+$", a)[0] for a in launchers) == ["1.13.4", "6.0.0"]
