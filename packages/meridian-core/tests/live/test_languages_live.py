"""A repo of each language builds and tests in the sandbox of a run: real `srt`, real registries.

It calls no model. It skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development.ports import DevRunRow
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Permissions, Workspaces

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
#: What `Workspaces.permissions` gives a repo of the tool.
PERMISSIONS = {
    "gradle": Permissions(local_ports=True),
    "dotnet": Permissions(local_ports=True, certificates=True),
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
    ],
    ids=["go", "rust", "python", "npm", "pnpm", "java", "kotlin-gradle", "kotlin-maven",
         "csharp-xunit", "csharp-nunit", "csharp-mstest", "csharp-xunit-v3"],
)  # fmt: skip
async def test_a_repo_with_a_dependency_builds_and_tests(
    tmp_path: Path, tool: str, files: dict[str, str], command: str
) -> None:
    if not shutil.which(tool):
        pytest.skip(f"no {tool}")
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    for name, text in files.items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_text(text)
    own = tmp_path / "own"
    own.mkdir()
    settings = workspaces.srt_settings(
        run, own, allowed_domains=DEFAULT_DOMAINS, permissions=PERMISSIONS.get(tool, Permissions())
    )

    code, out = await shell(
        command, srt=exe("srt"), settings=settings, folder=folder, hide=(),
        deadline=asyncio.get_running_loop().time() + 120, lines=40,
    )  # fmt: skip

    assert code == 0, out
    await workspaces.remove(run.id)
    assert not folder.root.exists()  # a read-only cache would stay for ever
