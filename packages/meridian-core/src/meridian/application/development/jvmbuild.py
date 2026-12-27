"""The modules of a Maven or a Gradle build with their classes and class paths (MERIDIAN-268), for a
tool that works on compiled classes. The build tool gives them: the build files do not change."""

import json
import os
import re
import shlex
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from meridian.application.development.plantedbugs import Bench, NotDone

_DEPENDENCY = "org.apache.maven.plugins:maven-dependency-plugin:3.11.0"
_CLASSES = "${project.build.outputDirectory}"
_CLASS_PATH = "class-path"  # the name of a file
#: Its debug output has the settings of the tests, with the values of the properties: the build
#: files do not have them. With `-T4`, which `.mvn/maven.config` can have, those of two modules are mixed.
_SETTINGS = "/Configuring mojo.*maven-surefire-plugin/,/-- end configuration --/p"
_SETTING = r"^\[DEBUG\]\s+\([sf]\) {} = (.*?)\n\[DEBUG\]"
_LATER = re.compile(r"[@$]\{[^}]*\}")  # a property that still has no value
_MODULE = re.compile(r"<module>\s*(.*?)\s*</module>")
_GRADLE = "--no-daemon -q --console=plain --no-configuration-cache"
#: An init script. The jar is there because the class path of another module has it, and not the
#: folder of the classes.
_LIST = """\
allprojects { p ->
  p.afterEvaluate {
    def sets = p.extensions.findByName('sourceSets')
    def main = sets?.findByName('main'), test = sets?.findByName('test')
    if (main && test) {
      def classPath = test.runtimeClasspath, name = URLEncoder.encode(p.path, 'UTF-8')
      def mains = main.output.classesDirs, tests = test.output.classesDirs
      def jar = p.tasks.findByName('jar')?.archiveFile
      def module = [folder: p.projectDir.path], testTask = p.tasks.findByName('test')
      p.tasks.register('plantedBugsModule') {
        inputs.files(classPath, mains)
        doLast {
          module += [main: mains*.path, tests: tests*.path, classPath: classPath*.path]
          module.jar = jar?.get()?.asFile?.path
          module.jvmArgs = testTask ? testTask.allJvmArgs*.toString() : []
          // of JUnit 5, of JUnit 4 and of TestNG
          def groups = { names -> names.collectMany {
            testTask?.options?.hasProperty(it) ? testTask.options."$it" as List : [] } }
          module.groups = groups(['includeTags', 'includeCategories', 'includeGroups'])
          module.excludedGroups = groups(['excludeTags', 'excludeCategories', 'excludeGroups'])
          new File(System.getenv('MODULES'), name + '.json').text =
            groovy.json.JsonOutput.toJson(module)
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class Build:
    folder: PurePosixPath  # of its root, from the root of the clone
    tool: Literal["Maven", "Gradle"]


@dataclass(frozen=True)
class Module:
    """`main`: the places of its classes, as the class path of another module can name them;
    `tests`: the folders of its test classes; `class_path` and `jvm_args`: those of its tests;
    `groups` and `excluded_groups`: the tags of JUnit 5, the categories of JUnit 4 or the groups of
    TestNG that its tests need, or that do not run."""

    folder: PurePosixPath
    main: tuple[str, ...]
    tests: tuple[str, ...]
    class_path: tuple[str, ...]
    jvm_args: tuple[str, ...]
    groups: tuple[str, ...] = ()
    excluded_groups: tuple[str, ...] = ()


def build_of(bench: Bench, path: str) -> Build | None:
    """The build of a file. In a folder with both, the commands of the proof tests say which one."""
    gradle_first = any("gradle" in c for c in bench.proof_commands)
    for folder in PurePosixPath(path).parents:
        maven = (bench.repo / folder / "pom.xml").is_file()
        if _has(bench.repo / folder, "build", "settings") and (gradle_first or not maven):
            above = (f for f in (folder, *folder.parents) if _has(bench.repo / f, "settings"))
            return Build(next(above, folder), "Gradle")
        if maven:
            return Build(_maven_root(bench.repo, folder), "Maven")
    return None


def _has(folder: Path, *names: str) -> bool:
    return any((folder / f"{n}.gradle{end}").is_file() for n in names for end in ("", ".kts"))


def _maven_root(repo: Path, folder: PurePosixPath) -> PurePosixPath:
    """The highest folder whose `pom.xml` names the one below as a module."""
    for above in folder.parents:
        pom = repo / above / "pom.xml"
        names = _MODULE.findall(pom.read_text("utf-8", "replace")) if pom.is_file() else ()
        modules = {PurePosixPath(os.path.normpath(above / name)) for name in names}
        if modules & {folder, folder / "pom.xml"}:
            folder = above
    return folder


def _program(bench: Bench, build: Build) -> str:
    """The wrapper of the repo, or the program of the system."""
    wrapper, program = ("mvnw", "mvn") if build.tool == "Maven" else ("gradlew", "gradle")
    for folder in (build.folder, *build.folder.parents):
        if (file := bench.repo / folder / wrapper).is_file():
            return f"sh {shlex.quote(str(file))}"
    return program


async def modules_of(bench: Bench, n: int, build: Build) -> list[Module]:
    """Compiles the code and the tests of the `n`th build, and gives its modules."""
    root, out = bench.repo / build.folder, bench.out / f"modules-{n}"
    program = _program(bench, build)
    if build.tool == "Maven":
        command = shlex.join(
            ["-X", "-B", "-T1", "-f", str(root / "pom.xml"), "-DskipTests", "test",
             f"{_DEPENDENCY}:build-classpath", f"-Dmdep.outputFile={out}{_CLASSES}/{_CLASS_PATH}"]
        )  # fmt: skip
        log, settings = (shlex.quote(f"{out}{end}") for end in (".log", ".txt"))
        command = (
            f"{program} {command} > {log} 2>&1; code=$?;"
            f" sed -n {shlex.quote(_SETTINGS)} {log} > {settings}; exit $code"
        )
    else:
        out.mkdir()
        bench.write(f"{out.name}.gradle", _LIST)
        command = (
            f"MODULES={shlex.quote(str(out))} {program} {_GRADLE} -p {shlex.quote(str(root))}"
            f" --init-script {shlex.quote(f'{out}.gradle')} plantedBugsModule"
        )
    code, _ = await bench.shell(command, bench.deadline)
    if code:
        raise NotDone("baseline", f"{build.tool} cannot download or build the code")
    found = (_maven_modules if build.tool == "Maven" else _gradle_modules)(bench, out)
    if not found:
        raise NotDone("runner", f"{build.tool} names no Java module")
    return found


def _maven_modules(bench: Bench, out: Path) -> list[Module]:
    """The place of each file with a class path has the folder of the classes in it."""
    settings: dict[str, list[tuple[str, ...]]] = {}
    for block in bench.read(f"{out.name}.txt").split("-- end configuration --"):
        settings.setdefault(
            _setting(block, "basedir"),
            [_surefire_args(block), _names(block, "groups"), _names(block, "excludedGroups")],
        )
    found = []
    for file in sorted(out.rglob(_CLASS_PATH)):
        classes = Path("/", file.parent.relative_to(out))
        folder = next((f for f in classes.parents if (f / "pom.xml").is_file()), classes)
        text = bench.read(str(file.relative_to(bench.out))).strip()
        if (place := _in_clone(bench, folder)) is not None:
            main, tests = str(classes), str(classes.with_name("test-classes"))
            others = text.split(os.pathsep) if text else []
            found.append(
                Module(
                    place,
                    (main,),
                    (tests,),
                    (tests, main, *others),
                    *settings.get(str(folder), [()]),
                )
            )
    return found


def _setting(block: str, name: str) -> str:
    m = re.search(_SETTING.format(name), block, re.MULTILINE | re.DOTALL)
    return m[1] if m else ""


def _names(block: str, setting: str) -> tuple[str, ...]:
    return tuple(x for name in _setting(block, setting).split(",") if (x := name.strip()))


def _surefire_args(block: str) -> tuple[str, ...]:
    """The arguments of the Java that runs the tests, also its system properties."""
    try:
        args = shlex.split(_LATER.sub("", _setting(block, "argLine")))
    except ValueError:  # an open quote: Maven cannot run the tests too
        args = []
    # "{a=b, c=d}": a value can have a comma
    pairs = re.split(r", (?=[\w.-]+=)", _setting(block, "systemPropertyVariables")[1:-1])
    return (*args, *(f"-D{pair}" for pair in pairs if pair))


def _gradle_modules(bench: Bench, out: Path) -> list[Module]:
    found = []
    for file in sorted(out.glob("*.json")):
        try:
            data = json.loads(bench.read(str(file.relative_to(bench.out))))
            main, tests, class_path, *settings = (
                tuple(str(x) for x in list(data[key]))
                for key in ["main", "tests", "classPath", "jvmArgs", "groups", "excludedGroups"]
            )
            jar = [str(data["jar"])] if data.get("jar") else []
            place = _in_clone(bench, Path(data["folder"]))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise NotDone("report", "the list of the modules cannot be read") from None
        if place is not None:
            found.append(Module(place, (*main, *jar), tests, class_path, *settings))
    return found


def _in_clone(bench: Bench, folder: Path) -> PurePosixPath | None:
    folder, root = folder.resolve(), bench.repo.resolve()
    return PurePosixPath(folder.relative_to(root)) if folder.is_relative_to(root) else None


async def fetch(bench: Bench, build: Build, name: str, artifacts: Sequence[str]) -> Path:
    """The folder with the jars of a tool and of what they need. The build tool downloads them, for
    a project of our own in the new folder `name`. An artifact is "group:name:version"."""
    folder = bench.out / name
    folder.mkdir()
    program, place = _program(bench, build), shlex.quote(str(folder))
    if build.tool == "Maven":
        parts = ("groupId", "artifactId", "version")
        needs = "".join(
            f"<dependency>{''.join(f'<{p}>{x}</{p}>' for p, x in zip(parts, a.split(':'), strict=True))}"
            "</dependency>"
            for a in artifacts
        )
        bench.write(
            f"{name}/pom.xml",
            "<project><modelVersion>4.0.0</modelVersion><groupId>meridian</groupId>"
            "<artifactId>tool</artifactId><version>1</version><packaging>pom</packaging>"
            f"<dependencies>{needs}</dependencies></project>",
        )
        command = (
            f"{program} -q -B -f {place}/pom.xml {_DEPENDENCY}:copy-dependencies"
            f" -DoutputDirectory={place}/jars"
        )
    else:
        bench.write(f"{name}/settings.gradle", "")
        bench.write(
            f"{name}/build.gradle",
            "repositories { mavenCentral() }\nconfigurations { tool }\n"
            f"dependencies {{ tool {', '.join(f"'{a}'" for a in artifacts)} }}\n"
            "tasks.register('jars', Copy) { from configurations.tool; into 'jars' }\n",
        )
        command = f"{program} {_GRADLE} -p {place} jars"
    code, _ = await bench.shell(command, bench.deadline)
    if code:
        raise NotDone("tool", f"{build.tool} cannot download the tool")
    return folder / "jars"
