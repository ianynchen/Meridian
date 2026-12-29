"""The tools that plant bugs, one for each language (MERIDIAN-240). The one place that names them."""

from meridian.application.development.cargomutants import CargoMutants
from meridian.application.development.cosmicray import CosmicRay
from meridian.application.development.gremlins import Gremlins
from meridian.application.development.javasource import JavaSource
from meridian.application.development.kotlinsource import KotlinSource
from meridian.application.development.pit import Pit
from meridian.application.development.plantedbugs import Adapter
from meridian.application.development.strykerjs import StrykerJs
from meridian.application.development.strykernet import StrykerNet
from meridian.application.development.xcmutate import Xcmutate

ADAPTERS: tuple[Adapter, ...] = (
    CosmicRay(),
    StrykerJs(),
    Gremlins(),
    CargoMutants(),
    Pit(JavaSource()),
    Pit(KotlinSource()),
    StrykerNet(),
    Xcmutate(),
)
