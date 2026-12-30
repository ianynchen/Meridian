"""What the gate knows about each language (MERIDIAN-273): its test files, how a test starts in a
line, what silences a test or a check, and the files with the rules of its checks. A new language is
one `Language` in `LANGUAGES`, and `_FUNCTION` when its functions have a new form. The tools that
plant bugs have their own files."""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatch


@dataclass(frozen=True)
class Language:
    """The patterns search a path from the root of the repo, or a line of code. In `tests`, the
    group `name` is the name of the test."""

    code: str  # its code files
    test_file: str  # its test files that are not in a folder for tests
    test_dirs: frozenset[str] = frozenset()  # besides `_TEST_DIRS`
    tests: tuple[str, ...] = ()  # the line that starts a test, in a test file
    mark: str = ""  # an attribute or an annotation that makes the next function a test
    tests_in_code: bool = False  # a mark also counts in a file that is no test file
    silences: str = ""  # also in the build files of the language, so in each file
    silences_in: str = ""  # only in these files, when not in each file
    config: tuple[str, ...] = ()  # names of files with the rules of the checks
    config_dir: str = ""
    # names of the package manifests, lock files and tool set-up files, also those that are code
    manifests: tuple[str, ...] = ()
    runners: tuple[str, ...] = ()  # names of the config and set-up files of its test runners
    sections: Mapping[str, tuple[str, ...]] = field(default_factory=dict)  # only these have rules
    config_lines: Mapping[str, str] = field(default_factory=dict)  # only these lines have rules


_PYTHON = Language(
    code=r"\.py$",
    manifests=("pyproject.toml", "setup.py", "requirements*.txt", "uv.lock", "poetry.lock"),
    runners=("pytest.ini",),
    test_file=r"(^|/)(test_[^/]*|[^/]*_test)\.py$",
    tests=(r"^\s*(?:async\s+)?def (?P<name>test_\w+)",),
    silences=r"@pytest\.mark\.(skip|xfail)|pytest\.(skip|xfail)\(|#\s*noqa|#\s*type:\s*ignore"
    r"|@unittest\.skip",
    config=("pyproject.toml", "ruff.toml", "setup.cfg", "tox.ini", ".coveragerc"),
    sections={
        "pyproject.toml": ("tool.ruff", "tool.pytest.ini_options", "tool.coverage", "tool.mypy")
    },
)
_IT = r"""^\s*(?:it|test)\((['"])(?P<name>.+?)\1"""
_JAVASCRIPT = Language(
    code=r"\.[mc]?[jt]sx?$",
    manifests=(
        "package.json",
        "package-lock.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "yarn.lock",
        "vite.config.*",
    ),
    runners=(
        "vitest.*config.*",
        "vitest.workspace.*",
        "jest.*config.*",
        "playwright.*config.*",
        "cypress.*config.*",
        "karma.conf.*",
        ".mocharc*",
        "vitest.setup.*",
        "jest.setup.*",
        "global-setup.*[jt]s",
        "global-teardown.*[jt]s",
        "globalSetup.*[jt]s",
        "globalTeardown.*[jt]s",
    ),
    test_file=r"\.(test|spec)\.[mc]?[jt]sx?$",
    test_dirs=frozenset({"__tests__", "__snapshots__"}),
    tests=(_IT,),
    silences=r"eslint-disable|@ts-(ignore|nocheck)|\b(it|test|describe)\.skip\b"
    r"|\bx(?:test|it|describe)\("
    # StrykerJS and Stryker.NET
    r"|(?i:/[/*]\s*Stryker\s*(?:disable|restore)\b)",
    config=("biome.json", "tsconfig.json", ".eslintrc*", "eslint.config.*"),
)
_GO = Language(
    code=r"\.go$",
    manifests=("go.mod", "go.sum", "go.work", "go.work.sum"),
    test_file=r"_test\.go$",
    test_dirs=frozenset({"testdata"}),
    tests=(
        r"^func (?:\([^)]*\) )?(?P<name>(?:Test|Fuzz|Example|Benchmark)\w*)\(",
        r"^\s*\w+\.Run\(\"(?P<name>.+?)\"",
    ),
    silences=r"\b(?:[tbf]|T\(\))\.Skip(?:f|Now)?\((?!\d)|//\s*nolint\b|//\s*lint:ignore\b"
    r"|//nomutant:",
    config=(".golangci.*", ".gremlins", ".gremlins.*"),
)
_RUST = Language(
    code=r"\.rs$",
    manifests=("Cargo.toml", "Cargo.lock"),
    test_file=r"(^|/)(tests|[^/]*_tests?)\.rs$",
    mark=r"^\s*#\[(?:\w+::)*(?:test|rstest|test_case|wasm_bindgen_test|quickcheck)\b",
    tests_in_code=True,
    silences=r"#!?\[\s*(?:ignore|allow|expect)\b|#!?\[\s*cfg_attr\([^\]]*\b(?:ignore|allow)\b"
    r"|\bmutants::(?:skip|exclude_re)\b",
    config=(
        "Cargo.toml",
        "clippy.toml",
        ".clippy.toml",
        "rustfmt.toml",
        ".rustfmt.toml",
        "deny.toml",
        "mutants.toml",
    ),
    sections={"Cargo.toml": ("lints", "workspace.lints")},
)
#: Java and Kotlin have the same test libraries and build tools.
_JVM_MARK = (
    r"^\s*@(?:[\w.]+\.)?(?:Test|ParameterizedTest|RepeatedTest|TestFactory|TestTemplate"
    r"|Property(?!\(\s*name\b))\b"
)
#: The last part is a source set of Gradle: `src/integrationTest/java`, `src/commonTest/kotlin`.
_JVM_TEST_FILE = (
    r"(Tests?|[a-z0-9]IT)\.(java|kt)$"
    r"|(^|/)src/\w*[a-z]Test/(?:java|kotlin|groovy|scala|resources)/"
)
_JAVA = Language(
    code=r"\.java$",
    manifests=(
        "pom.xml",
        "build.gradle*",
        "settings.gradle*",
        "gradle.properties",
        "gradle.lockfile",
        "libs.versions.toml",
    ),
    test_file=_JVM_TEST_FILE,
    test_dirs=frozenset({"testFixtures"}),
    mark=_JVM_MARK,
    silences=r"@(?:file:)?(?:[\w.]+\.)?(?:Disabled(?:(?:On|If|In|For)\w*)?|Ignore"
    r"|Suppress(?:Warnings|FBWarnings|Lint)?|\w*(?:DoNotMutate|CoverageIgnore))\b"
    # PIT leaves this code out. A tool that makes code gives its name as an argument, and TypeORM
    # has `@Generated()`
    r"|@(?!com\.google\.protobuf\.)(?:[\w.]+\.)?(?!Grpc)\w*Generated\b(?!\s*\()"
    r"|\bNOPMD\b|\bNOSONAR\b|CHECKSTYLE:OFF"
    r"|<(?:skipTests|maven\.test\.skip|testFailureIgnore)>\s*true"
    r"|\b(?:ignore|isIgnore)Failures(?:\s*=\s*|\.set\(\s*)true",
    config=("checkstyle*.xml", "pmd*.xml", "spotbugs*.xml", "lint.xml", "lint-baseline.xml"),
    config_dir=r"(^|/)config/(?:checkstyle|pmd|spotbugs)/",
)
_KOTEST = (
    r"^\s*(?:(?:should|context|describe|feature|scenario|expect|given|then|Given|When|Then|And)\()?"
    r"\"(?P<name>.+?)\"\)?(?:\.config\(.*\))?\s*(?:-\s*)?\{"
)
_KOTLIN = Language(
    code=r"\.kt$",
    test_file=_JVM_TEST_FILE,
    tests=(
        _IT,
        _KOTEST,
    ),
    mark=_JVM_MARK,
    # with those of Java: the silences of all languages count in each file
    silences=r"ktlint-disable|\bktlint_\w+\s*=\s*disabled|\.config\([^)]*\benabled\s*=\s*false"
    r"|\bx(?:test|it|should|context|describe)\(",
    config=("detekt*.y*ml", "detekt*.xml"),
    config_dir=r"(^|/)config/detekt/",
)
#: The start of an attribute, also after another one in the same brackets: `[Test, Ignore("x")]`.
#: `x is [Token.Ignore, ..]` and `[Token.Ignore, ..] => 1` are lists.
_CS_ATTRIBUTE = r"(?:^|(?<=[\]{};]))\s*\[(?!.*\]\s*=>)(?:\w+:\s*)?(?:[^\]]*,\s*)?(?:[\w.]+\.)?"
_CSHARP = Language(
    code=r"\.cs$",
    manifests=("*.csproj", "*.sln", "*.slnx", "Directory.*.props", "packages.lock.json"),
    test_file=r"Tests?\.cs$|(^|/)(?:[^/]*Tests|[^/]+\.\w*Test)/",
    mark=rf"^\s*{_CS_ATTRIBUTE}(?:\w*Fact|\w*Theory|Test|TestCase\w*|\w*TestMethod)\s*[\](,]",
    silences=rf"{_CS_ATTRIBUTE}(?:Ignore|Explicit|SuppressMessage|ExcludeFromCodeCoverage)\s*[\](,]"
    r"|\bSkip\s*=\s*\"|\[\w*(?:Fact|Theory)\(.*\bSkip\s*="
    r"|\bAssert\.(?:Ignore|Inconclusive|Skip(?:When|Unless)?)\("
    r"|#\s*pragma\s+warning\s+disable\b",
    # not what a tool makes: `dotnet ef migrations add` writes a pragma in each `*.Designer.cs`
    silences_in=r"(?<!\.g)(?<!\.[Dd]esigner)(?<!ModelSnapshot)\.cs$",
    config=("stryker-config.*", ".editorconfig"),
    config_lines={
        ".editorconfig": r"^\s*(?:dotnet_(?:diagnostic\.|analyzer_diagnostic\.|code_quality)|generated_code\b)"
        r"|^\s*[^#;\s].*:\s*(?:none|silent|suggestion|warning|error)\s*$"
    },
)
_SWIFT = Language(
    code=r"\.swift$",
    manifests=("Package.swift", "Package@swift-*.swift", "Package.resolved"),
    test_file=r"Tests?\.swift$",
    # what XCTest runs: no parameters, not private
    tests=(
        r"^\s*(?:(?!(?:file)?private\b)@?\w+(?:\([^)]*\))?\s+)*func (?P<name>test\w*)\s*\(\s*\)",
    ),
    mark=r"^\s*(?:@[\w.]+(?:\([^)]*\))?\s+)*@(?:Testing\.)?Test\b",
    silences=r"\bXCTSkip(?:If|Unless)?\s*\(|\b(?:XCTExpectFailure|withKnownIssue)\s*[({]"
    # a trait is an argument; `.disabled(isBusy)` is SwiftUI, `x = .disabled("y")` is a value
    r"|(?:^|(?<=[(,]))\s*\.(?:disabled\((?=\s*(?:\)|#*\"|if:))|enabled\(\s*if:)"
    # in the brackets of the mark itself each condition is a trait, but not in a list or a call there
    r"|@(?:Testing\.)?(?:Test|Suite)\((?:\"(?:\\.|[^\"\\])*\"|\[[^\]]*\]"
    r"|\((?:\"(?:\\.|[^\"\\])*\"|\([^()]*\)|[^()\"])*\)|[^\"()\[\]])*?"
    r"(?<=[(,])\s*(?:ConditionTrait)?\.(?:disabled|enabled)\s*[({]"
    r"|swiftlint:disable|swift-format-ignore|xcmutate:disable"
    r"|\bskipped\s*=\s*\"YES\"",
    # `.disabled()` is an ordinary call in other languages; a scheme of Xcode can skip tests;
    # swift-protobuf writes `swiftlint:disable all` in what it makes
    silences_in=r"(?<!\.pb)(?<!\.grpc)(?<!\.generated)\.swift$|\.xcscheme$",
    config=(
        ".swiftlint.yml",
        ".swift-format",
        "*.xctestplan",
        "xcmutate.y*ml",
        "xcmutate.config.json",
        "xcmutate.accepted.json",
    ),
)
_RUBY = Language(
    code=r"\.rb$", test_file=r"_spec\.rb$", manifests=("Gemfile", "Gemfile.lock", "*.gemspec")
)

LANGUAGES = (_PYTHON, _JAVASCRIPT, _GO, _RUST, _JAVA, _KOTLIN, _CSHARP, _SWIFT, _RUBY)

_TEST_DIRS = frozenset({"tests", "test", "spec"}).union(*(x.test_dirs for x in LANGUAGES))
#: For the scanners of the gate, which read each language.
_SCANNERS = r"nosemgrep|gitleaks:allow|#\s*nosec\b"
_SILENCES = re.compile(
    "|".join([_SCANNERS, *(x.silences for x in LANGUAGES if x.silences and not x.silences_in)])
)
#: The marks before a function in its line are `@A("x")`, `#[a]` and `[A("x")]`. In Swift the
#: arguments of a mark can have brackets and end in this line, but `func` is always before the name.
_FUNCTION = re.compile(
    r"^(?:(?:[^\"]|\"(?:\\.|[^\"\\])*\")*?\bfunc\s+"
    r"|\s*(?:(?:@[\w.]+(?:\((?:\"[^\"]*\"|[^()\"])*\))?|#\[[^\]]*\]"
    r"|\[(?:\"(?:\\.|[^\"\\])*\"|\[[^\]]*\]|[^\[\]\"])*\])\s*)*(?:pub\([^)]*\)\s+)?"
    r"(?:(?!\[)[\w<>\[\]?,.]+\s+)+)(`[^`]+`|\w+)\s*(?:<[^>]*>)?\s*\("
)


def is_test(path: str) -> bool:
    return any(re.search(x.test_file, path) for x in LANGUAGES) or any(
        f in _TEST_DIRS for f in path.split("/")[:-1]
    )


def is_config(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(
        any(fnmatch(name, p) for p in x.config) or (x.config_dir and re.search(x.config_dir, path))
        for x in LANGUAGES
    )


def is_manifest(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch(name, p) for x in LANGUAGES for p in x.manifests)


def is_runner_config(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch(name, p) for x in LANGUAGES for p in x.runners)


def check_sections(path: str) -> tuple[str, ...]:
    """The sections with the rules of the checks, for a config file that also has other things."""
    name = path.rsplit("/", 1)[-1]
    return next((x.sections[name] for x in LANGUAGES if name in x.sections), ())


def sets_check(path: str, text: str) -> bool:
    """If a line of a config file can set a rule of a check."""
    name = path.rsplit("/", 1)[-1]
    return all(re.search(x.config_lines.get(name, ""), text) for x in LANGUAGES)


def silence(path: str, text: str) -> str | None:
    """The part of a line that silences a test or a check."""
    own = (x.silences for x in LANGUAGES if x.silences_in and re.search(x.silences_in, path))
    m = _SILENCES.search(text) or next(filter(None, (re.search(p, text) for p in own)), None)
    return m[0].strip() if m else None


def tests_in(
    path: str, lines: Iterable[tuple[int, str]]
) -> tuple[dict[int, str], list[tuple[int, str]]]:
    """In the added or the removed lines of a file: the names of the tests by the number of their
    line, and the marks of a test whose function is not in these lines."""
    found: dict[int, str] = {}
    loose: list[tuple[int, str]] = []
    language = next((x for x in LANGUAGES if re.search(x.code, path)), None)
    if language is None:
        return found, loose
    test_file = is_test(path)
    marks = language.mark if test_file or language.tests_in_code else ""
    mark: tuple[int, str] | None = None  # of a function that did not come yet
    first: tuple[int, str] | None = None  # the function before the first mark of the block
    seen, last = False, 0  # a mark in the block; the line before

    def end() -> None:
        if mark and first:  # git can start a block at the function, and end it at the next mark
            found[first[0]] = first[1]
        elif mark:
            loose.append(mark)

    for n, text in lines:
        if n != last + 1:
            end()
            mark = first = None
            seen = False
        last = n
        if marks:
            if re.search(marks, text):
                mark, seen = mark or (n, text), True
            if (mark or not (seen or first)) and (m := _FUNCTION.match(text)):
                name = m[1].strip("`")
                if mark:
                    found[n], mark = name, None
                    continue
                first = n, name
        if test_file:
            for pattern in language.tests:
                if m := re.search(pattern, text):
                    found[n] = m["name"]
    end()
    return found, loose
