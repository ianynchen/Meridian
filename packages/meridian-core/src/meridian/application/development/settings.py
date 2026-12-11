"""The `[development]` table of `meridian.toml` (MERIDIAN-153)."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from meridian.application.docmodel.queue import Tier

#: The package registries that the check command of a repo needs: Python, npm, Maven and Gradle.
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
)


@dataclass(frozen=True)
class DevelopmentSettings:
    """`work_dir` (absolute, outside each Git repository) holds the clones; `coder` gives the
    profile name of each tier; `parallel` is the number of runs at the same time;
    `allowed_domains` are the hosts that a command of the agent can reach."""

    work_dir: Path
    coder: Mapping[Tier, str]
    parallel: int = 2
    allowed_domains: tuple[str, ...] = DEFAULT_DOMAINS
