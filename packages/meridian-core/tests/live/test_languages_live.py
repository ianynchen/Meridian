"""A repo of each language builds and tests in the sandbox of a run: real `srt`, real registries.

It calls no model. It skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
import sys
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from xcode_app import APP, IOS, MAC

from meridian.application.development.ports import DevRunRow
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import (
    Permissions,
    Workspaces,
    swift_temp_globs,
    xcode_temp_globs,
)

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)

GO = {
    "go.mod": "module example.com/refund\ngo 1.24\nrequire github.com/google/uuid v1.6.0\n",
    "refund.go": 'package refund\n\nimport "github.com/google/uuid"\n\n'
    "func ID() string { return uuid.NewString() }\n",
    "refund_test.go": 'package refund\n\nimport "testing"\n\n'
    'func TestID(t *testing.T) {\n\tif ID() == "" {\n\t\tt.Fatal("empty")\n\t}\n}\n',
}
RUST = {
    "Cargo.toml": '[package]\nname = "refund"\nversion = "0.1.0"\nedition = "2021"\n'
    '[dependencies]\nitoa = "1"\n',
    "src/lib.rs": "pub fn text(n: i64) -> String { itoa::Buffer::new().format(n).to_string() }\n"
    '#[test]\nfn five() { assert_eq!(text(5), "5"); }\n',
}


JAVA = {
    "pom.xml": """<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>
<groupId>e</groupId><artifactId>refund</artifactId><version>1</version>
<properties><maven.compiler.release>21</maven.compiler.release></properties>
<dependencies><dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId>
<version>5.11.4</version><scope>test</scope></dependency></dependencies>
<build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId><version>3.5.2</version></plugin>
</plugins></build></project>""",
    # `@TempDir`: a Java program must be able to make a temporary file
    "src/test/java/RefundTest.java": "import java.nio.file.*;\nimport org.junit.jupiter.api.Test;\n"
    "import org.junit.jupiter.api.io.TempDir;\nclass RefundTest {\n  @TempDir Path dir;\n"
    '  @Test void t() throws Exception { Files.writeString(dir.resolve("a"), "x"); }\n}\n',
}
KOTLIN = {
    "settings.gradle.kts": 'rootProject.name = "refund"\n',
    "build.gradle.kts": 'plugins { kotlin("jvm") version "2.3.0" }\nrepositories { mavenCentral() }\n'
    'dependencies { testImplementation(kotlin("test")) }\ntasks.test { useJUnitPlatform() }\n'
    "java {\n  sourceCompatibility = JavaVersion.VERSION_21\n"
    "  targetCompatibility = JavaVersion.VERSION_21\n}\nkotlin { compilerOptions { jvmTarget.set("
    "org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_21) } }\n",
    "src/main/kotlin/Refund.kt": "fun allowed(a: Int, p: Int): Boolean = a <= p\n",
    "src/test/kotlin/RefundTest.kt": "import kotlin.test.*\n"
    "class RefundTest { @Test fun t() { assertTrue(allowed(1, 2) && !allowed(3, 2)) } }\n",
}


KOTLIN_MAVEN = {
    "pom.xml": JAVA["pom.xml"]
    .replace(
        "<dependencies>",
        "<dependencies><dependency><groupId>org.jetbrains.kotlin</groupId>"
        "<artifactId>kotlin-test-junit5</artifactId><version>2.3.0</version></dependency>",
    )
    .replace(
        "<build><plugins>",
        "<build><sourceDirectory>src/main/kotlin</sourceDirectory>"
        "<testSourceDirectory>src/test/kotlin</testSourceDirectory><plugins><plugin>"
        "<groupId>org.jetbrains.kotlin</groupId><artifactId>kotlin-maven-plugin</artifactId>"
        "<version>2.3.0</version><configuration><jvmTarget>21</jvmTarget></configuration>"
        "<executions><execution><id>c</id><goals><goal>compile</goal></goals></execution>"
        "<execution><id>t</id><goals><goal>test-compile</goal></goals></execution></executions>"
        "</plugin>",
    ),
    **{k: v for k, v in KOTLIN.items() if k.endswith(".kt")},
}


NODE = {
    "package.json": '{"name": "refund", "version": "1.0.0", "scripts": {"test": "vitest run"},'
    ' "devDependencies": {"vitest": "5.1.0", "vite": "8.3.6"}}',
    "refund.test.ts": 'import { expect, test } from "vitest";\n'
    "const allowed = (a: number, p: number): boolean => a <= p;\n"
    'test("t", () => expect(allowed(1, 2) && !allowed(3, 2)).toBe(true));\n',
}


def csharp(packages: dict[str, str], test: str, head: str = "") -> dict[str, str]:
    """A solution of two projects: with one process MSBuild builds both and does not hang."""
    project = (
        '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><TargetFramework>net11.0</TargetFramework>'
    )
    references = "".join(
        f'<PackageReference Include="{name}" Version="{version}" />'
        for name, version in packages.items()
    )
    return {
        "Shop.slnx": '<Solution><Project Path="Shop/Shop.csproj" />'
        '<Project Path="Shop.Tests/Shop.Tests.csproj" /></Solution>\n',
        "Shop/Shop.csproj": f"{project}</PropertyGroup></Project>\n",
        "Shop/Price.cs": "public static class Price {\n"
        "  public static int Off(int total) => total > 100 ? total - 10 : total;\n}\n",
        "Shop.Tests/Shop.Tests.csproj": f"{project}{head}</PropertyGroup><ItemGroup>{references}"
        '<ProjectReference Include="../Shop/Shop.csproj" /></ItemGroup></Project>\n',
        "Shop.Tests/PriceTests.cs": test,
    }


TEST_SDK = {"Microsoft.NET.Test.Sdk": "18.13.0"}
XUNIT_TEST = (
    "using Xunit;\npublic class PriceTests {\n"
    "  [Fact] public void Off() { Assert.Equal(191, Price.Off(201)); }\n}\n"
)
XUNIT = csharp({**TEST_SDK, "xunit": "2.9.3", "xunit.runner.visualstudio": "4.0.2"}, XUNIT_TEST)
XUNIT_V3 = csharp({"xunit.v3": "4.0.4"}, XUNIT_TEST, "<OutputType>Exe</OutputType>")
NUNIT = csharp(
    {**TEST_SDK, "NUnit": "5.0.0", "NUnit3TestAdapter": "6.4.0"},
    "using NUnit.Framework;\npublic class PriceTests {\n"
    "  [Test] public void Off() { Assert.That(Price.Off(201), Is.EqualTo(191)); }\n}\n",
)
MSTEST = csharp(
    {**TEST_SDK, "MSTest.TestFramework": "4.5.3", "MSTest.TestAdapter": "4.5.3"},
    "using Microsoft.VisualStudio.TestTools.UnitTesting;\n[TestClass] public class PriceTests {\n"
    "  [TestMethod] public void Off() { Assert.AreEqual(191, Price.Off(201)); }\n}\n",
)
#: A dependency from GitHub, one test of XCTest and one of Swift Testing.
SWIFT = {
    "Package.swift": """// swift-tools-version: 6.0
import PackageDescription
let package = Package(
  name: "Shop",
  dependencies: [.package(url: "https://github.com/apple/swift-collections.git", from: "1.1.0")],
  targets: [
    .target(name: "Shop",
            dependencies: [.product(name: "OrderedCollections", package: "swift-collections")]),
    .testTarget(name: "ShopTests", dependencies: ["Shop"]),
  ])
""",
    "Sources/Shop/Price.swift": "import OrderedCollections\n"
    "public func off(_ total: Int) -> Int {\n"
    "  OrderedSet([total - 10, total])[total > 100 ? 0 : 1]\n}\n",
    "Tests/ShopTests/PriceTests.swift": "import XCTest\n@testable import Shop\n"
    "final class PriceTests: XCTestCase { func testOff() { XCTAssertEqual(off(201), 191) } }\n",
    "Tests/ShopTests/SmallTests.swift": "import Testing\n@testable import Shop\n"
    "@Test func small() { #expect(off(100) == 100) }\n",
}
#: Two packages with the same name: they share the build folder of the run.
SWIFT_TWO = {f"{part}/{name}": text for part in ("app", "lib") for name, text in SWIFT.items()}
SWIFT_TEST = "swift test --disable-sandbox"
#: What `Workspaces.permissions` gives a repo of the tool.
PERMISSIONS = {
    "gradle": Permissions(local_ports=True),
    "dotnet": Permissions(local_ports=True, certificates=True),
    "swift": Permissions(swift_temp=swift_temp_globs()),
    "xcode": Permissions(swift_temp=swift_temp_globs() + xcode_temp_globs()),
}


def make_run() -> DevRunRow:
    return DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="c", work_order="w1", title="t", repo_id=uuid4(), branch="meridian/w1",
        base_ref="main", base_sha=None, head_sha=None, state="gate",
        tier_start="standard", tier_now="standard", session_id=None, report={},
        gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
        created_at=datetime.now(UTC), started_at=None, ended_at=None,
        rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
    )  # fmt: skip


async def in_sandbox(
    tmp_path: Path, files: Mapping[str, str | bytes], command: str, permissions: Permissions,
    *, git_read_only: bool = False, seconds: int = 120,
) -> tuple[Workspaces, UUID, int, str]:  # fmt: skip
    """`command` in the sandbox of a new run with `files`: its exit code and its output."""
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    for name, text in files.items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())

    with tempfile.TemporaryDirectory() as own:
        settings = workspaces.srt_settings(
            run, Path(own), allowed_domains=DEFAULT_DOMAINS, permissions=permissions,
            git_read_only=git_read_only,
        )  # fmt: skip
        code, out = await shell(
            command, srt=exe("srt"), settings=settings, folder=folder, hide=(),
            deadline=asyncio.get_running_loop().time() + seconds, lines=60,
        )  # fmt: skip
    return workspaces, run.id, code, out


@pytest.mark.parametrize(
    ("tool", "files", "command"),
    [
        ("go", GO, "go mod tidy && go test ./..."),
        ("cargo", RUST, "cargo test -q"),
        ("uvx", {}, "uvx --from iniconfig==2.1.0 python -c 'import iniconfig'"),
        ("npm", NODE, "npm install --no-audit --no-fund && npm test"),
        ("pnpm", NODE, "pnpm install && pnpm test"),
        ("mvn", JAVA, "mvn -q -B test"),
        ("gradle", KOTLIN, "gradle --no-daemon -q test"),
        ("mvn", KOTLIN_MAVEN, "mvn -q -B test"),
        ("dotnet", XUNIT, "dotnet test"),
        ("dotnet", NUNIT, "dotnet test"),
        ("dotnet", MSTEST, "dotnet test"),
        ("dotnet", XUNIT_V3, "dotnet run --project Shop.Tests"),
        ("swift", SWIFT, SWIFT_TEST),
        ("swift", SWIFT_TWO, f"{SWIFT_TEST} --package-path app && {SWIFT_TEST} --package-path lib"),
        ("swift", SWIFT, "swift build --disable-sandbox -c release"),
    ],
    ids=["go", "rust", "python", "npm", "pnpm", "java", "kotlin-gradle", "kotlin-maven",
         "csharp-xunit", "csharp-nunit", "csharp-mstest", "csharp-xunit-v3", "swift", "swift-two", "swift-release"],
)  # fmt: skip
async def test_a_repo_with_a_dependency_builds_and_tests(
    tmp_path: Path, tool: str, files: dict[str, str], command: str
) -> None:
    if not shutil.which(tool):
        pytest.skip(f"no {tool}")
    workspaces, run_id, code, out = await in_sandbox(
        tmp_path, files, command, PERMISSIONS.get(tool, Permissions())
    )

    assert code == 0, out
    await workspaces.remove(run_id)
    # a read-only cache would stay for ever
    assert not workspaces.folder(run_id).root.exists()


async def test_a_command_cannot_read_a_secret_file_or_the_keychain(tmp_path: Path) -> None:
    secret = tmp_path / "etc" / "github.token"
    secret.parent.mkdir()
    secret.write_text("only-a-test-value\n")
    link = tmp_path / "link.token"
    link.symlink_to(secret)
    workspaces = Workspaces(tmp_path / "work", (link,))
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    own = tmp_path / "own"
    own.mkdir()
    settings = workspaces.srt_settings(
        run, own, allowed_domains=(), permissions=Permissions(certificates=True)
    )

    async def output(command: str) -> str:
        _, out = await shell(
            command, srt=exe("srt"), settings=settings, folder=folder, hide=(),
            deadline=asyncio.get_running_loop().time() + 60, lines=40,
        )  # fmt: skip
        return out

    assert "ready" in await output("echo ready")
    assert "only-a-test-value" not in await output(f"cat {link}; cat {secret}")
    if sys.platform == "darwin":
        out = await output("ls ~/Library/Keychains && echo open")
        assert "open" not in out.split() and "not permitted" in out


swift = pytest.mark.skipif(
    not shutil.which("swift") or not swift_temp_globs(), reason="no swift, or not macOS"
)


@swift
async def test_a_reviewer_runs_both_kinds_of_swift_tests(tmp_path: Path) -> None:
    workspaces, run_id, code, out = await in_sandbox(
        tmp_path, SWIFT, SWIFT_TEST, PERMISSIONS["swift"], git_read_only=True
    )
    assert code == 0, out
    assert "Executed 1 test, with 0 failures" in out  # XCTest
    assert "Test run with 1 test in 0 suites passed" in out  # Swift Testing
    # only the lock file is new in the clone: the build folder is in the cache
    left = {p.name for p in workspaces.folder(run_id).repo.iterdir()}
    assert left == {"Package.swift", "Package.resolved", "Sources", "Tests"}


@swift
async def test_swift_cannot_build_with_the_switch_off(tmp_path: Path) -> None:
    # when this test is red, Swift does not need the permission any more: remove it
    _, _, code, out = await in_sandbox(tmp_path, SWIFT, SWIFT_TEST, Permissions())
    assert code != 0 and "unable to write manifest" in out


xcode = pytest.mark.skipif(
    not Path("/Applications/Xcode.app").exists() or not swift_temp_globs(), reason="no Xcode"
)


@xcode
@pytest.mark.parametrize("command", [IOS, MAC], ids=["ios", "mac"])
async def test_an_app_builds_for_its_tests(tmp_path: Path, command: str) -> None:
    workspaces, run_id, code, out = await in_sandbox(
        tmp_path, APP, command, PERMISSIONS["xcode"], seconds=540
    )
    assert code == 0 and "** TEST BUILD SUCCEEDED **" in out, out
    folder = workspaces.folder(run_id)
    products = folder.root / "cache" / "app-build" / "Build" / "Products"
    assert len(list(products.glob("*.xctestrun"))) == 1
    # only the lock file of the packages is new in the clone, below the project
    assert {p.name for p in folder.repo.iterdir()} == {"Demo", "DemoTests", "Demo.xcodeproj"}
    await workspaces.remove(run_id)
    assert not folder.root.exists()


@xcode
async def test_an_app_does_not_build_with_only_the_names_of_swift(tmp_path: Path) -> None:
    # when this test is red, Xcode does not need its own names any more: remove them
    _, _, code, out = await in_sandbox(tmp_path, APP, IOS, PERMISSIONS["swift"], seconds=540)
    assert code != 0 and "TEST BUILD FAILED" in out, out
