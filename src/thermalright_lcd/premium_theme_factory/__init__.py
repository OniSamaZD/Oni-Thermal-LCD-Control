"""Offline compiler and QA tools for data-only premium theme manifests."""

from .compiler import FactoryCompiler
from .datasets import QA_DATASETS
from .manifest import (
    ComponentInstance,
    ManifestError,
    PremiumThemeManifest,
    Region,
    SafeZone,
    TargetComposition,
    TypographyToken,
)
from .typography import FitResult, FitStatus, TypographyEngine
from .validator import FactoryValidator, Finding, ValidationReport

__all__ = [
    "ComponentInstance", "FactoryCompiler", "FactoryValidator", "Finding", "FitResult",
    "FitStatus", "ManifestError", "PremiumThemeManifest", "QA_DATASETS", "Region",
    "SafeZone", "TargetComposition", "TypographyEngine", "TypographyToken", "ValidationReport",
]
