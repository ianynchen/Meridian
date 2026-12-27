"""The tools that plant bugs, one for each language (MERIDIAN-240). The one place that names them."""

from meridian.application.development.cosmicray import CosmicRay
from meridian.application.development.plantedbugs import Adapter

ADAPTERS: tuple[Adapter, ...] = (CosmicRay(),)
