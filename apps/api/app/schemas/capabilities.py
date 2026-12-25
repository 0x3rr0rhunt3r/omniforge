"""Public capability response model."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.core.capabilities import (
    CapabilityDocument,
    Category,
    Conversion,
    ConversionStats,
    Features,
    Limits,
    Preset,
)


class CapabilitiesResponse(BaseModel):
    """Everything the UI needs to render format and preset selectors."""

    version: str
    name: str
    description: str
    supported_phase: int
    categories: list[Category] = Field(default_factory=list)
    presets: list[Preset] = Field(default_factory=list)
    conversions: list[Conversion] = Field(
        default_factory=list, description="Expanded source→target matrix"
    )
    limits: Limits
    features: Features
    stats: ConversionStats

    @classmethod
    def from_document(cls, document: CapabilityDocument) -> CapabilitiesResponse:
        return cls(
            version=document.version,
            name=document.name,
            description=document.description,
            supported_phase=document.supported_phase,
            categories=document.categories,
            presets=document.presets,
            conversions=document.expand(),
            limits=document.limits,
            features=document.features,
            stats=document.stats(),
        )
