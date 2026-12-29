"""The `[development]` table of `meridian.toml` (MERIDIAN-153)."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from meridian.application.docmodel.queue import TIERS, Tier

#: The package registries that the check command of a repo needs: Python, npm, Maven, Gradle, Go,
#: Rust and NuGet.
#: The Gradle download moves to GitHub, and Gradle plugins come from plugins-artifacts (live check).
DEFAULT_DOMAINS = (
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "repo.maven.apache.org",
    "services.gradle.org",
    "plugins.gradle.org",
    "plugins-artifacts.gradle.org",
    "github.com",
    "release-assets.githubusercontent.com",
    "proxy.golang.org",
    "sum.golang.org",
    "index.crates.io",
    "static.crates.io",
    "api.nuget.org",
)


@dataclass(frozen=True)
class PlantedBugsSettings:
    """`[development.planted_bugs]`: the bugs that the gate plants in the changed code. With
    `severity` "nit" a finding is shown only; with "off" there is no step. `max_minutes` is for
    one gate; `max_bugs` bounds the Python bugs."""

    severity: Literal["important", "nit", "off"] = "important"
    max_minutes: int = 10
    max_bugs: int = 100
    max_findings_per_file: int = 7


@dataclass(frozen=True)
class DevelopmentSettings:
    """`work_dir` (absolute, outside each Git repository) holds the clones; `coder` gives the
    profile name of each tier; `parallel` is the number of runs at the same time;
    `allowed_domains` are the hosts that a command of the agent can reach; with `swift_temp_folder`
    a Swift repo's commands can write the few names that Swift uses in the account's temp folder
    (macOS); with `app_tests_outside_sandbox` the finished tests of an iPhone or a Mac app run
    outside the sandbox (`AppTests`), and a save changes that also for a run that goes; with
    `local_services` the commands of a run can use Docker and each local port of this machine
    (`LocalServices`, macOS), and a save changes that also for a run that goes."""

    work_dir: Path
    coder: Mapping[Tier, str]
    parallel: int = 2
    allowed_domains: tuple[str, ...] = DEFAULT_DOMAINS
    planted_bugs: PlantedBugsSettings = PlantedBugsSettings()
    swift_temp_folder: bool = True
    app_tests_outside_sandbox: bool = False
    local_services: bool = False


def next_tier(tier: Tier) -> Tier:
    """One tier up; `complex` stays `complex`."""
    return TIERS[min(TIERS.index(tier) + 1, len(TIERS) - 1)]


def reviewer_tier(tier: Tier) -> Tier:
    """The reviewer is one tier above the coder, never below `standard` (Sonnet)."""
    return max(next_tier(tier), "standard", key=TIERS.index)
