from collections.abc import Sequence
from dataclasses import replace

import pytest

from meridian.application.development.findings import (
    check_quotes,
    finding_key,
    merge_same,
    weakened_checks,
)
from meridian.application.development.languages import is_test
from meridian.application.development.ports import PROOF_COMMAND, RED_PROOF, NewFinding, Severity


def _diff(
    path: str,
    added: Sequence[tuple[int, str]] = (),
    removed: Sequence[tuple[int, str]] = (),
    deleted: bool = False,
) -> str:
    """Text shaped as `git diff -U0 --no-renames` prints it: one hunk per changed line."""
    out = [f"diff --git a/{path} b/{path}"]
    if deleted:
        out.append("deleted file mode 100644")
    out += [
        "index 1111111..2222222 100644",
        f"--- a/{path}",
        f"+++ {'/dev/null' if deleted else 'b/' + path}",
    ]
    for n, text in removed:
        out += [f"@@ -{n} +{n - 1},0 @@", f"-{text}"]
    for n, text in added:
        out += [f"@@ -{n - 1},0 +{n} @@", f"+{text}"]
    return "\n".join(out) + "\n"


@pytest.mark.parametrize(
    "added",
    [
        "@pytest.mark.skip(reason='x')", "@pytest.mark.xfail", "pytest.skip('x')",
        "x = f()  # noqa: E501", "y = g()  # type: ignore[attr]", "// eslint-disable-next-line",
        "// @ts-ignore", "it.skip('works', () => {})", "@unittest.skip('x')",
        "subprocess.call(cmd, shell=True)  # nosemgrep", "token = 'x'  # gitleaks:allow",
        't.Skip("later")', "t.SkipNow()", 't.Skipf("on %s", os)', "x() //nolint:errcheck",
        "return a + b //nomutant:all", "#[mutants::skip]", "#[cfg_attr(test, mutants::skip)]",
        '#[mutants::exclude_re("with 0")]',
        "#[ignore]", '#[ignore = "slow"]', "#[allow(dead_code)]", "#![allow(clippy::all)]",
        '#[cfg_attr(ci, ignore)]', "@Disabled", '@Disabled("later")', "@Ignore",
        "@org.junit.jupiter.api.Disabled", "@DisabledOnOs(OS.MAC)", '@SuppressWarnings("unchecked")',
        '@Suppress("UNCHECKED_CAST")', "x(); // NOPMD",
        '@file:Suppress("unused")', "s.T().Skip()", "x() // #nosec G204",
        "<skipTests>true</skipTests>", "ignoreFailures = true",
        "isIgnoreFailures = true", "ignoreFailures.set(true)", 'test("x").config(enabled = false) {',
        'xtest("x") {', "xit('works', () => {})", "//lint:ignore SA1000 later",
        "ktlint_standard_filename = disabled", "x(); // NOSONAR", "// CHECKSTYLE:OFF",
        "@DoNotMutate", "@a.b.OurCoverageIgnore", "@Generated", "@JacocoGenerated", "@a.b.JacocoGenerated class A {", "@lombok.Generated class A {",
        "// Stryker disable once all", "//stryker restore all", "/* Stryker disable all */",
    ],
)  # fmt: skip
def test_a_new_silence_is_a_finding(added: str) -> None:
    [f] = weakened_checks(_diff("src/a.py", added=[(10, added)]), {})
    assert (f.source, f.severity, f.path, f.line, f.quote) == (
        "weakened-check",
        "important",
        "src/a.py",
        10,
        added,
    )


@pytest.mark.parametrize(
    "added",
    [
        "[Ignore]", '[Ignore("later")]', '[Test, Ignore("later")]', '[Fact(Skip = "later")]', 'Skip = "later")]',
        '[Theory(DisplayName = "caps (all)", Skip = Later)]', '[InlineData(1, Skip = "later")]', '[NUnit.Framework.Ignore("later")]',
        'Assert.Ignore("later");', "Assert.Inconclusive();", 'Assert.Skip("later");', 'Assert.SkipWhen(old, "later");',
        "#pragma warning disable CS8602", '[SuppressMessage("Design", "CA1031")]', "[ExcludeFromCodeCoverage]",
        '[assembly: SuppressMessage("Design", "CA1031")]', "[System.Diagnostics.CodeAnalysis.ExcludeFromCodeCoverage]",
        "[Obsolete, ExcludeFromCodeCoverage]", "[Explicit]", '[Test, Explicit("slow")]', "[Fact][Ignore]",
        "public class A { [Ignore]",
    ],
)  # fmt: skip
def test_a_new_silence_of_csharp_is_a_finding_only_in_code_that_people_write(added: str) -> None:
    [f] = weakened_checks(_diff("src/Migrations/Init.cs", added=[(10, added)]), {})
    assert (f.path, f.line, f.quote) == ("src/Migrations/Init.cs", 10, added)
    for path in (
        "src/Migrations/20260101_Init.Designer.cs", "src/Migrations/ShopModelSnapshot.cs",
        "src/Api.g.cs", "src/Form1.designer.cs", "src/level.ts",
    ):  # fmt: skip
        assert weakened_checks(_diff(path, added=[(10, added)]), {}) == []


@pytest.mark.parametrize(
    "added",
    [
        "if (x is [Token.Ignore, ..]) {", "    [Token.Ignore, ..] => 1,", "case [Token.Ignore]:",
        "Level[] all = [Level.Ignore, Level.Debug];", "Run([Level.Ignore, Level.Debug]);",
        "var n = a[Level.Ignore];",
    ],
)  # fmt: skip
def test_a_list_of_csharp_is_no_silence(added: str) -> None:
    assert weakened_checks(_diff("src/A.cs", added=[(10, added)]), {}) == []


@pytest.mark.parametrize(
    "added",
    [
        'throw XCTSkip("later")', "try XCTSkipIf(old)", "try XCTSkipUnless(isNew, \"later\")",
        'XCTExpectFailure("later")', "XCTExpectFailure {", "withKnownIssue {", 'await withKnownIssue("later", isIntermittent: true) {',
        "@Test(.disabled()) func caps() {", '@Test("caps", .disabled("later"))', '@Test(.tags(.slow), .disabled("later")) func caps() {',
        '@Suite(.disabled("later")) struct Caps {', "@Test(.disabled(if: old))", "@Test(.enabled(if: isNew))",
        '    .disabled("later"),', "    .disabled(),", "    .enabled(if: isNew)",
        "// swiftlint:disable force_cast", "x() // swiftlint:disable:this force_try", "// swift-format-ignore: NeverForceUnwrap",
        "// swift-format-ignore-file", "// xcmutate:disable:next",
    ],
)  # fmt: skip
def test_a_new_silence_of_swift_is_a_finding_only_in_swift(added: str) -> None:
    [f] = weakened_checks(_diff("Tests/ShopTests/Caps.swift", added=[(10, added)]), {})
    assert (f.path, f.line, f.quote) == ("Tests/ShopTests/Caps.swift", 10, added.strip())
    for path in ("src/a.py", "src/a.ts", "a.go", "src/a.rs", "src/A.java", "src/A.kt", "src/A.cs"):
        assert weakened_checks(_diff(path, added=[(10, added)]), {}) == []


def test_a_silence_in_generated_swift_is_no_finding() -> None:
    for name in ("shop.pb.swift", "shop.grpc.swift", "Strings.generated.swift"):
        diff = _diff(f"Sources/Shop/{name}", added=[(3, "// swiftlint:disable all")])
        assert weakened_checks(diff, {}) == []


@pytest.mark.parametrize(
    ("added", "counts"),
    [
        ("@Test(.disabled(reason))", True),
        ("@Test(.disabled { true })", True),
        ('@Test(.enabled("ci only") { isCI })', True),
        ('@Test(ConditionTrait.disabled("x"))', True),
        ('@Suite("caps (all)", .tags(.slow), .disabled(reason)) struct Caps {', True),
        ("@Test(arguments: [1, 2], .disabled(reason)) func caps(x: Int) {", True),
        ("@Test(.disabled(", True),
        ("@Test(arguments: [.on(1), .disabled(true)]) func caps(x: Mode) {", False),
        ("@Test(arguments: zip(all, .disabled(true))) func caps(x: Mode) {", False),
        ("@Test func caps() { show(.disabled(true)) }", False),
        ('@Test("a, .disabled(x)") func caps() {', False),
        ("    .disabled(reason),", False),
    ],
)
def test_each_condition_in_the_mark_of_a_swift_test_is_a_finding(added: str, counts: bool) -> None:
    found = weakened_checks(_diff("Tests/ShopTests/Caps.swift", added=[(10, added)]), {})
    assert [f.quote for f in found] == ([added] if counts else [])


@pytest.mark.parametrize(
    ("line", "counts"),
    [
        ("    func testCaps() {", True),
        ("    func testData(for: x) {", False),
        ("    private func testUser() {", False),
        ("    fileprivate func testUser() {", False),
        ("    @MainActor private static func testUser() {", False),
    ],
)
def test_only_a_function_that_xctest_runs_is_a_deleted_test(line: str, counts: bool) -> None:
    found = weakened_checks(_diff("Tests/ShopTests/Caps.swift", removed=[(4, line)]), {})
    assert [f.quote for f in found] == ([line.strip()] if counts else [])


def test_a_skipped_test_target_of_an_xcode_scheme_is_a_finding() -> None:
    path = "Shop.xcodeproj/xcshareddata/xcschemes/Shop.xcscheme"
    lines = [(10, '            skipped = "NO">'), (20, '            skipped = "YES">')]
    [f] = weakened_checks(_diff(path, added=lines), {})
    assert (f.path, f.line) == (path, 20)


@pytest.mark.parametrize(
    "added",
    [
        "        .disabled(isBusy)", "        .disabled(true)", "        .disabled(!form.isValid)", "Button(\"Pay\") { pay() }.disabled(isBusy)",
        "    .disabled(cart.items.isEmpty || isBusy)", 'state = .disabled("no network")', 'case .disabled("x"): return', "return .disabled()",
        "@TestActor func load() {", "@Test func caps() {", "@Suite struct Caps {", "case enabled, disabled",
        "} catch is XCTSkip {", "// swiftlint:enable force_cast", "import Testing", "@Test(.tags(.slow))",
    ],
)  # fmt: skip
def test_a_line_of_swift_that_only_looks_like_a_silence_is_no_finding(added: str) -> None:
    for path in ("Sources/Shop/Cart.swift", "Tests/ShopTests/Caps.swift"):
        assert weakened_checks(_diff(path, added=[(10, added)]), {}) == []


@pytest.mark.parametrize(
    ("line", "counts"),
    [
        ("dotnet_diagnostic.CA1031.severity = none", True),
        ("dotnet_analyzer_diagnostic.category-Style.severity = silent", True),
        ("dotnet_code_quality_unused_parameters = non_public", True),
        ("dotnet_code_quality.CA1062.null_check_validation_methods = Check", True),
        ("csharp_style_var_elsewhere = true:suggestion", True),
        ("generated_code = true", True),
        ("csharp_style_expression_bodied_methods = false : none", True),
        ("indent_size = 2", False),
        ("[*.{js,ts}]", False),
        ("csharp_new_line_before_open_brace = all", False),
        ("# dotnet_diagnostic.CA1031.severity = none", False),
        ("", False),
    ],
)
def test_only_the_lines_of_editorconfig_that_set_a_check_count(line: str, counts: bool) -> None:
    for path in (".editorconfig", "src/Shop/.editorconfig"):
        for side in ("added", "removed"):
            found = weakened_checks(_diff(path, **{side: [(2, line)]}), {})
            assert [f.quote for f in found] == ([line] if counts else [])


@pytest.mark.parametrize(
    "added",
    [
        "s.Skip(10)", "rows.skip(1)", "@JsonIgnore", "@JsonIgnoreProperties(\"a\")", "@IgnoreExtraProperties",
        "#[allowed]", "ignore = true", "@DisabledStyle", "let ignore = 1;",
        "import org.junit.jupiter.api.Disabled", "import org.junit.Ignore", "list.Skip(10)", "t.Skip(10)",
        "@CoverageIgnored", '@Generated("x")', "@javax.annotation.Generated(", "@GeneratedValue",
        "@com.google.protobuf.Generated", "@GrpcGenerated", "@ExcludeFromJacocoGeneratedReport", "@io.grpc.stub.annotations.GrpcGenerated", "@Generated()", "ignoreFailures = false", 'test("x").config(enabled = true) {', "indent_size = 2",
        "[JsonIgnore]", "[BsonIgnoreExtraElements]", "[IgnoreDataMember]", "query.Skip(10).Take(5)", "new Page { Skip = 10 }",
        "if (page.Skip == 0)", "#pragma warning restore CS8602", "#pragma once", "using Stryker.Core;", "rows[Ignore]",
        "[Fact]", "Assert.Equal(1, 2);",
    ],
)  # fmt: skip
def test_a_line_that_only_looks_like_a_silence_is_no_finding(added: str) -> None:
    assert weakened_checks(_diff("src/a.x", added=[(10, added)]), {}) == []


@pytest.mark.parametrize(
    ("path", "removed", "name"),
    [
        ("refund/cap_test.go", [(4, "func TestCap(t *testing.T) {")], "TestCap"),
        ("refund/cap_test.go", [(4, "func FuzzCap(f *testing.F) {")], "FuzzCap"),
        ("refund/cap_test.go", [(4, "func (s *CapSuite) TestCap() {")], "TestCap"),
        ("tests/cap.rs", [(3, "#[test]"), (4, "fn caps() {")], "caps"),
        ("src/cap.rs", [(3, "    #[tokio::test]"), (4, "    async fn caps() {")], "caps"),
        ("src/cap.rs", [(3, "#[test]"), (4, "#[should_panic]"), (5, "fn caps() {")], "caps"),
        ("src/test/java/CapTest.java", [(3, "    @Test"), (4, "    void caps() {")], "caps"),
        ("src/test/java/CapTest.java", [(3, "@Test public void caps() {")], "caps"),
        (
            "src/test/java/CapTest.java",
            [(3, "@ParameterizedTest"), (4, "@ValueSource(ints = {1})"), (5, "void caps(int a) {")],
            "caps",
        ),
        ("src/test/kotlin/CapTest.kt", [(3, "@Test"), (4, "fun caps() = runTest {")], "caps"),
        ("src/test/kotlin/CapTest.kt", [(3, "@Test"), (4, "fun `caps a refund`() {")], "caps a refund"),
        ("src/test/kotlin/CapTest.kt", [(4, 'should("caps a refund") {')], "caps a refund"),
        ("src/test/kotlin/CapTest.kt", [(4, '    "caps a refund" {')], "caps a refund"),
        ("src/test/kotlin/CapTest.kt", [(4, '    Then("caps a refund") {')], "caps a refund"),
        ("refund/cap_test.go", [(4, '	t.Run("caps", func(t *testing.T) {')], "caps"),
        ("src/tests.rs", [(3, "#[test]"), (4, "pub(crate) fn caps() {")], "caps"),
        ("src/cap.rs", [(3, "#[test_case(1; \"one\")]"), (4, "fn caps<'a>(n: &'a str) {")], "caps"),
        ("src/test/java/CapTest.java", [(3, '@Test @DisplayName("caps (all)") void caps() {')], "caps"),
        ("Shop.Tests/Caps.cs", [(3, "    [Fact]"), (4, "    public async Task Caps()")], "Caps"),
        ("Shop.Tests/Caps.cs", [(3, "[Fact] public void Caps() {")], "Caps"),
        ("Shop.Tests/Caps.cs", [(3, '[Fact(DisplayName = "caps (all)")] public void Caps()')], "Caps"),
        ("Shop.Tests/Caps.cs", [(3, "[TestCase(new[] { 1, 2 }, 3)] public void Caps(int[] a, int b)")], "Caps"),
        ("Shop.Tests/Caps.cs", [(3, '[Test, Category("slow")]'), (4, "public void Caps()")], "Caps"),
        ("Shop.Tests/Caps.cs", [(3, '[Category("slow"), Test]'), (4, "public void Caps()")], "Caps"),
        (
            "src/CapsTests.cs",
            [(3, "[Theory]"), (4, "[InlineData(1, 2)]"), (5, "public void Caps(int a, int b) =>")],
            "Caps",
        ),
        ("src/CapsTest.cs", [(3, "[TestMethod]"), (4, "[DataRow(1)]"), (5, "public void Caps(int a)")], "Caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "@Test func caps() {")], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, '    @Test("caps (all)") func caps() async throws {')], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, '@Test(arguments: [1, 2], ["a"]) func caps(x: Int, y: String) {')], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "@Test(arguments: zip([1, 2], Array(makeAll(3)))) func caps(x: Int, y: Int) {")], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, '@Test("runs func old() \\"now\\"", .tags(.slow)) func caps() {')], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, '@Test(.tags(.slow), .bug("1"))'), (4, "func caps() {")], "caps"),
        (
            "Tests/ShopTests/Caps.swift",
            [(3, "@Test("), (4, '    "caps",'), (5, "    .tags(.slow),"), (6, "    arguments: zip(a, b)"), (7, ") func caps(x: A, y: B) {")],
            "caps",
        ),
        ("Tests/ShopTests/Caps.swift", [(3, "@Test(.tags(.slow),"), (4, '      .bug("1")) func caps() {')], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "@Test func `caps a refund (all)`() {")], "caps a refund (all)"),
        ("Tests/ShopTests/Caps.swift", [(3, "@MainActor @Test static func caps() {")], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "@available(iOS 18, *) @Test func caps() {")], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "@Test"), (4, "@MainActor"), (5, "func caps<T: Cap>(_ x: T) {")], "caps"),
        ("Tests/ShopTests/Caps.swift", [(3, "    func testCaps() throws {")], "testCaps"),
        ("Shop/CapsTests.swift", [(3, "    @available(iOS 18, *) func testCaps() {")], "testCaps"),
        ("Shop/CapsTests.swift", [(3, "    override func testCaps() {")], "testCaps"),
        ("Shop/CapsTest.swift", [(3, "    @MainActor func testCaps() async {")], "testCaps"),
        ("Tests/ShopTests/Caps.swift", [(4, "func caps() {"), (5, "    #expect(ok)"), (6, "}"), (7, "@Test")], "caps"),
        # git can start the hunk at the function and end it at the mark of the next test
        ("src/cap.rs", [(4, "fn caps() {"), (5, "    ok();"), (6, "}"), (7, "#[test]")], "caps"),
    ],
)  # fmt: skip
def test_a_deleted_test_is_a_finding_in_each_language(
    path: str, removed: list[tuple[int, str]], name: str
) -> None:
    [f] = weakened_checks(_diff(path, removed=removed), {})
    assert f.path == path and f"the test {name} is deleted" in f.scenario
    # the same test somewhere else in the change is a move
    moved = _diff(path, removed=removed) + _diff(f"new/{path}", added=removed)
    assert weakened_checks(moved, {}) == []


@pytest.mark.parametrize(
    ("path", "removed"),
    [
        ("src/cap.rs", [(4, "fn caps() {")]),
        ("src/test/java/CapTest.java", [(4, "private Cap helper() {")]),
        ("src/test/java/CapTest.java", [(3, "@BeforeEach"), (4, "void set() {")]),
        ("refund/cap_test.go", [(4, "func helper(t *testing.T) {")]),
        ("src/refund.go", [(4, "func TestMode() bool {")]),
        ("README.md", [(3, "#[test]"), (4, "fn caps() {")]),
        (
            "src/user.entity.ts",
            [(3, "  @Property()"), (4, "  name!: string;"), (5, "  async load(id: number) {")],
        ),
        (
            "src/main/java/a/Mailer.java",
            [
                (3, '@Property(name = "mail.host")'),
                (4, "String host;"),
                (5, "public void send(String to) {"),
            ],
        ),
        ("src/test/kotlin/CapTest.kt", [(4, 'withClue("caps") {')]),
        ("Shop.Tests/Caps.cs", [(3, "[SetUp]"), (4, "public void Set() {")]),
        ("Shop.Tests/Caps.cs", [(3, "[TestClass]"), (4, "public class Caps(int a) {")]),
        ("src/Caps.cs", [(3, "[Test]"), (4, "public void Caps() {")]),
        ("Tests/ShopTests/Caps.swift", [(3, "@TestActor func load() {")]),
        ("Tests/ShopTests/Caps.swift", [(3, "@TestActor"), (4, "func load() {")]),
        (
            "Tests/ShopTests/Caps.swift",
            [(3, "override func setUp() {"), (4, "    XCTAssertTrue(testMode())")],
        ),
        (
            "Tests/ShopTests/Caps.swift",
            [(3, "@Suite(.serialized) struct Caps {"), (4, "    func helper() {")],
        ),
        ("Sources/Shop/Cart.swift", [(3, "func testMode() -> Bool {")]),
        ("src/test/java/CapTest.java", [(4, '@Property(name = "mail.host", value = "x")')]),
    ],
)
def test_a_deleted_function_that_is_no_test_is_no_finding(
    path: str, removed: list[tuple[int, str]]
) -> None:
    assert weakened_checks(_diff(path, removed=removed), {}) == []


@pytest.mark.parametrize(
    "path",
    [
        ".golangci.yml", "a/.golangci.toml", ".gremlins.yaml", "svc/.gremlins.toml", ".gremlins",
        ".cargo/mutants.toml", "clippy.toml", ".clippy.toml", "rustfmt.toml",
        "deny.toml", "checkstyle.xml", "config/checkstyle/checkstyle-suppressions.xml", "pmd.xml",
        "spotbugs-exclude.xml", "detekt.yml", "config/detekt/detekt.yml", "detekt-baseline.xml",
        "eslint.config.js", "eslint.config.mjs", "detekt.yaml", "app/lint.xml", "lint-baseline.xml",
        "config/pmd/ruleset.xml", "config/spotbugs/exclude.xml",
        "stryker-config.json", "src/stryker-config.yaml",
        ".swiftlint.yml", "Packages/Shop/.swiftlint.yml", ".swift-format", "Shop.xctestplan", "Plans/Unit.xctestplan",
        "xcmutate.yml", "xcmutate.yaml", "xcmutate.config.json", "xcmutate.accepted.json",
    ],
)  # fmt: skip
def test_a_change_to_the_rules_of_a_check_is_a_finding_in_each_language(path: str) -> None:
    [f] = weakened_checks(_diff(path, added=[(2, "x: 1")]), {})
    assert f.path == path and "changes a check" in f.scenario


@pytest.mark.parametrize(
    ("path", "mark", "other"),
    [
        ("src/cap.rs", "#[test]", "#[tokio::test]"),
        ("src/test/java/CapTest.java", "    @Test", "    @ParameterizedTest"),
        ("Shop.Tests/Caps.cs", "    [Fact]", "    [Theory]"),
        ("Shop.Tests/Caps.cs", '    [TestCase(1, "a")]', "    [Test]"),
        ("Tests/ShopTests/Caps.swift", '@Test("caps")', "@Test(.tags(.slow))"),
    ],
)
def test_a_function_that_is_no_longer_a_test_is_a_finding(path: str, mark: str, other: str) -> None:
    [f] = weakened_checks(_diff(path, removed=[(4, mark)]), {})
    assert (f.path, f.quote) == (path, mark.strip()) and "no longer runs" in f.scenario
    assert weakened_checks(_diff(path, removed=[(4, mark)], added=[(4, other)]), {}) == []


def test_each_test_of_a_deleted_rust_module_is_a_finding() -> None:
    text = [
        "#[cfg(test)]", "mod tests {", "    use super::*;", "    #[test]", "    fn one() {",
        "        assert!(cap(1));", "    }", "    #[test]", "    fn two() {", "    }", "}",
    ]  # fmt: skip
    found = weakened_checks(_diff("src/cap.rs", removed=list(enumerate(text, 10))), {})
    assert [f.scenario.split()[2] for f in found] == ["one", "two"]


def test_a_deleted_test_function_and_file_are_findings() -> None:
    [f] = weakened_checks(_diff("tests/test_a.py", removed=[(4, "def test_one():")]), {})
    assert f.path == "tests/test_a.py" and "test_one" in f.scenario
    [g] = weakened_checks(
        _diff("tests/test_a.py", removed=[(1, "def test_one():")], deleted=True), {}
    )
    assert g.path == "tests/test_a.py" and "deleted" in g.scenario


def test_a_test_moved_in_the_same_diff_is_not_a_finding() -> None:
    diff = _diff("tests/test_a.py", removed=[(4, "def test_one():")]) + _diff(
        "tests/test_b.py", added=[(1, "def test_one():")]
    )
    assert weakened_checks(diff, {}) == []


def test_a_lower_fail_under_is_a_finding() -> None:
    base = "[tool.coverage.report]\nfail_under = 90\n"
    head = "[tool.coverage.report]\nfail_under = 80\n"
    diff = _diff("pyproject.toml", added=[(2, "fail_under = 80")], removed=[(2, "fail_under = 90")])
    found = weakened_checks(
        diff, {("base", "pyproject.toml"): base, ("head", "pyproject.toml"): head}
    )
    assert sorted((f.line, f.quote) for f in found) == [
        (2, "fail_under = 80"),
        (2, "fail_under = 90"),
    ]
    assert all("tool.coverage.report" in f.scenario for f in found)


def test_a_dependency_change_in_pyproject_is_not_a_finding() -> None:
    head = '[project]\ndependencies = [\n  "a",\n]\n'
    diff = _diff("pyproject.toml", added=[(3, '  "a",')])
    assert weakened_checks(diff, {("head", "pyproject.toml"): head}) == []


def test_only_the_lints_of_a_cargo_file_are_rules_of_a_check() -> None:
    text = '[dependencies]\nserde = "1"\n[lints.clippy]\nall = "allow"\n'
    diff = _diff("Cargo.toml", added=[(2, 'serde = "1"'), (4, 'all = "allow"')])
    [f] = weakened_checks(diff, {("head", "Cargo.toml"): text})
    assert f.line == 4 and "in [lints.clippy]" in f.scenario


def test_any_change_under_workflows_or_to_claude_md_is_a_finding() -> None:
    for path in (".github/workflows/ci.yml", "CLAUDE.md", "docs/AGENTS.md", ".gitleaks.toml",
                 "sub/.gitleaksignore", ".semgrepignore"):  # fmt: skip
        [f] = weakened_checks(_diff(path, added=[(2, "x")]), {})
        assert f.path == path and f.severity == "important"


def test_a_line_that_was_already_silenced_is_not_new() -> None:
    assert weakened_checks(_diff("src/a.py", removed=[(3, "x = f()  # noqa")]), {}) == []


def test_the_quote_check_drops_a_wrong_path_line_or_quote() -> None:
    lines = {"a.py": ["", "", "    return x\r"]}
    kept, dropped = check_quotes(
        [
            NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return x"),
            NewFinding("reviewer", "important", "s", path="gone.py", line=1, quote="x"),
            NewFinding("reviewer", "important", "s", path="a.py", line=99, quote="x"),
            NewFinding("reviewer", "important", "s", path="a.py", line=3, quote="return y"),
            NewFinding("reviewer", "important", "spec gap"),
        ],
        lines,
    )
    assert len(kept) == 2 and [r for _, r in dropped] == [
        "gone.py:1 is not a line at the head",
        "a.py:99 is not a line at the head",
        "the quote does not match a.py:3",
    ]


QUOTED = {"a.py": ["def f():", "    return 1", "", "def g():", "    return 2", "    pass", "pass"]}


@pytest.mark.parametrize("line", [1, 4, 5, 8, 99, 0, -3])
@pytest.mark.parametrize("quote", ["    return 1", "return 1", "\treturn 1 \r"])
def test_a_quote_of_one_line_corrects_a_wrong_line_number(line: int, quote: str) -> None:
    detail = {"proof": "P"}
    f = NewFinding("reviewer", "nit", "s", "w", path="a.py", line=line, quote=quote, detail=detail)
    assert check_quotes([f], QUOTED) == ([replace(f, line=2)], [])


@pytest.mark.parametrize(
    ("line", "quote", "why"),
    [
        (1, "pass", "the quote does not match a.py:1"),  # two lines have it
        (99, "pass", "a.py:99 is not a line at the head"),
        (1, " ", "the quote does not match a.py:1"),  # blank: line 3 is no evidence
        (99, "", "a.py:99 is not a line at the head"),
        (1, "return", "the quote does not match a.py:1"),  # only a part of a line
    ],
)
def test_a_quote_that_names_no_single_line_is_dropped(line: int, quote: str, why: str) -> None:
    f = NewFinding("reviewer", "nit", "s", path="a.py", line=line, quote=quote)
    assert check_quotes([f], QUOTED) == ([], [(f, why)])


def test_a_right_line_number_stays_when_another_line_has_the_same_text() -> None:
    f = NewFinding("reviewer", "nit", "s", path="a.py", line=7, quote="pass")
    assert check_quotes([f], QUOTED) == ([f], [])


def test_a_finding_with_no_quote_is_checked_by_its_line_only() -> None:
    good = NewFinding("decision", "nit", "s", path="a.py", line=4)
    gone = replace(good, line=99)
    why = "a.py:99 is not a line at the head"
    assert check_quotes([good, gone], QUOTED) == ([good], [(gone, why)])


def test_merge_same_keeps_one_per_place_and_source_class() -> None:
    a = NewFinding("reviewer:x", "important", "s1", why="w1", path="a.py", line=1)
    b = NewFinding("reviewer:y", "nit", "s2", why="w2", path="a.py", line=1)
    c = NewFinding("weakened-check", "important", "s3", path="a.py", line=1)
    [m1, m2] = merge_same([a, b, c])
    assert m1.scenario == "s1" and m1.why == "w1\nw2" and m2 is c


@pytest.mark.parametrize(
    ("severities", "kept"),
    [
        (("nit", "important"), 1), (("pre_existing", "nit"), 1), (("pre_existing", "important"), 1),
        (("important", "nit"), 0), (("nit", "pre_existing"), 0), (("nit", "nit"), 0),
        (("pre_existing", "nit", "important", "important"), 2),
    ],
)  # fmt: skip
def test_merge_same_keeps_the_most_severe_one(severities: tuple[Severity, ...], kept: int) -> None:
    found = [
        NewFinding("reviewer", s, f"s{n}", why=f"w{n}", path="a.py", line=1, detail={"n": n})
        for n, s in enumerate(severities)
    ]
    other = NewFinding("reviewer", "important", "other", path="b.py", line=1)
    [merged, last] = merge_same([*found, other])
    assert merged == replace(found[kept], why="\n".join(f.why for f in found)) and last is other


def test_the_most_severe_one_keeps_its_own_proof_or_takes_one() -> None:
    nit = NewFinding("reviewer", "nit", "s1", path="a.py", line=1, detail={"proof": "P1"})
    bad = replace(nit, severity="important", scenario="s2", detail={"proof_refused": "no run 2"})
    [m] = merge_same([nit, bad])
    assert (m.severity, m.scenario, m.detail) == ("important", "s2", {"proof": "P1"})
    [m] = merge_same([nit, replace(bad, detail={"proof": "P2"})])
    assert m.detail == {"proof": "P2"}


@pytest.mark.parametrize("why", ["w2", ""])
def test_the_kept_duplicate_takes_the_proof(why: str) -> None:
    first = NewFinding(
        "reviewer", "nit", "s1", why="w1", path="a.py", line=1, detail={"proof_refused": "no run 2"}
    )
    proven = replace(first, scenario="s2", why=why, detail={"proof": "P2"})
    third = replace(proven, detail={"proof": "P3"})
    [m] = merge_same([first, proven, third])
    assert (m.severity, m.scenario, m.detail) == ("nit", "s1", {"proof": "P2"})
    [own] = merge_same([third, proven])
    assert own.detail == {"proof": "P3"}
    [plain] = merge_same([first, replace(first, detail={})])
    assert plain.detail == {"proof_refused": "no run 2"}


def test_a_quote_that_is_only_part_of_the_line_is_dropped() -> None:
    f = NewFinding("reviewer", "important", "s", path="a.py", line=1, quote="x")
    kept, dropped = check_quotes([f], {"a.py": ["    y = x + 1"]})
    assert kept == [] and len(dropped) == 1


def test_merge_same_keeps_findings_without_a_place() -> None:
    a = NewFinding("reviewer", "important", "gap one")
    b = NewFinding("reviewer", "nit", "gap two")
    assert merge_same([a, b]) == [a, b]


def test_a_form_feed_in_a_line_does_not_move_the_line_numbers() -> None:
    # str.splitlines() also splits at \x0c (and \x85, \u2028, a lone \r); git does not
    diff = (
        "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n"
        "@@ -0,0 +1,2 @@\n+s = '\x0c+'\n+y = 1  # noqa\n"
    )
    [f] = weakened_checks(diff, {})
    assert (f.line, f.quote) == (2, "y = 1  # noqa")
    head = "a = 1\x0c\n[tool.ruff]\n"
    [g] = weakened_checks(
        _diff("pyproject.toml", added=[(2, "[tool.ruff]")]), {("head", "pyproject.toml"): head}
    )
    assert g.line == 2 and "in [tool.ruff]" in g.scenario


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/test/java/a/RefundTest.java", True),
        ("lib/RefundTest.kt", True),
        ("lib/RefundTests.java", True),
        ("lib/RefundIT.java", True),
        ("lib/src/integrationTest/kotlin/Fixture.kt", True),
        ("lib/src/commonTest/kotlin/Fixture.kt", True),
        ("lib/src/testFixtures/java/F.java", True),
        ("src/tests.rs", True),
        ("src/refund/tests.rs", True),
        ("src/refund_test.rs", True),
        ("pkg/testdata/refund.golden", True),
        ("src/test.rs", False),
        ("app/speedTest/index.ts", False),
        ("pkg/loadTest/main.go", False),
        ("src/main/kotlin/abTest/Model.kt", False),
        ("app/Audit.java", False),
        ("app/OpenApiSpec.java", False),
        ("app/AUDIT.java", False),
        ("src/Shop/PriceTests.cs", True),
        ("src/Shop/PriceTest.cs", True),
        ("Shop.Tests/Fixtures/Orders.cs", True),
        ("test/Shop.IntegrationTests/orders.json", True),
        ("src/Shop.UnitTests/Shop.UnitTests.csproj", True),
        ("ShopTests/Build.cs", True),
        ("test/ShopTests/data/orders.json", True),
        ("src/Shop/Latest.cs", False),
        ("src/Contests/Build.cs", False),
        ("src/Shop/Testing.cs", False),
        ("src/Shop.Testing/Clock.cs", False),
        ("refund/cap_test.go", True),
        ("spec/cap_spec.rb", True),
        ("src/__snapshots__/Foo.test.tsx.snap", True),
        ("tests/helper.py", True),
        *(
            (f"src/use.{kind}.{x}", True)
            for kind in ("test", "spec")
            for x in ("js", "jsx", "ts", "tsx", "mjs", "cjs", "mts", "cts")
        ),
        ("src/use.test.json", False),
        ("src/contest.mjs", False),
        ("src/contest.py", False),
        ("src/latest/a.py", False),
        ("app/Testing.java", False),
    ],
)
def test_is_test_knows_the_test_files_of_each_language(path: str, expected: bool) -> None:
    assert is_test(path) is expected


@pytest.mark.parametrize("source", [RED_PROOF, PROOF_COMMAND])
def test_a_red_proof_finding_is_known_by_its_test_not_by_its_text(source: str) -> None:
    def key(text: str, **detail: str) -> tuple[object, ...]:
        test = {"scenario": "SC-1", "name": "test_a", "command": text} | detail
        return finding_key(NewFinding(source, "important", text, path="tests/a.py", detail=test))

    assert key("the command `pytst` fails") == key("the command `pytest` fails")
    assert key("x") != key("x", scenario="SC-2") and key("x") != key("x", name="test_b")
