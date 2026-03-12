"""
Pydantic models for structured LLM output parsing.

These models define the expected structure for AI responses,
enabling automatic validation and parsing.
"""

from typing import Optional
from pydantic import BaseModel, Field


class PhotoScore(BaseModel):
    filename: str
    composition: float = Field(
        ge=1, le=10, description="Composition & posing score (1-10)"
    )
    lighting: float = Field(ge=1, le=10, description="Lighting & exposure score (1-10)")
    focus: float = Field(
        ge=1, le=10, description="Focus, sharpness & timing score (1-10)"
    )
    color: float = Field(ge=1, le=10, description="Color & tone score (1-10)")
    story: float = Field(
        ge=1, le=10, description="Storytelling, emotion & expression score (1-10)"
    )
    creativity: float = Field(
        ge=1, le=10, description="Creativity & originality score (1-10)"
    )
    overall: float = Field(ge=1, le=10, description="Weighted overall score (1-10)")
    notes: str = Field(default="", description="Brief explanation of the scores")

    def to_dict(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_dict(cls, data: dict) -> "PhotoScore":
        return cls.model_validate(data)


class HighlightsAdjustment(BaseModel):
    mode: str = Field(default="opposed", description="Highlight reconstruction mode")
    strength: float = Field(default=0.0, ge=0.0, le=1.0)
    clip: float = Field(default=1.0, ge=0.0, le=2.0)
    noise_level: float = Field(default=0.0, ge=0.0, le=0.5)
    iterations: int = Field(default=30, ge=1, le=256)


class ExposureAdjustment(BaseModel):
    exposure: float = Field(default=0.0, ge=-18.0, le=18.0)
    black: float = Field(default=0.0, ge=-1.0, le=1.0)


class FilmicRGBAdjustment(BaseModel):
    black_point_source: float = Field(default=-8.0, ge=-16.0, le=-0.1)
    white_point_source: float = Field(default=4.0, ge=0.1, le=16.0)
    grey_point_source: float = Field(default=18.45, ge=0.0, le=100.0)
    security_factor: float = Field(default=0.0, ge=-50.0, le=200.0)
    contrast: float = Field(default=1.0, ge=0.0, le=5.0)
    latitude: float = Field(default=33.0, ge=0.01, le=99.0)
    saturation: float = Field(default=0.0, ge=-200.0, le=200.0)
    balance: float = Field(default=0.0, ge=-50.0, le=50.0)
    preserve_color: str = Field(default="power norm")
    output_power: float = Field(default=4.0, ge=1.0, le=10.0)


class SigmoidAdjustment(BaseModel):
    middle_grey_contrast: float = Field(default=1.5, ge=0.1, le=10.0)
    contrast_skewness: float = Field(default=0.0, ge=-1.0, le=1.0)
    display_white_target: float = Field(default=100.0, ge=20.0, le=1600.0)
    display_black_target: float = Field(default=0.0152, ge=0.0, le=15.0)
    hue_preservation: float = Field(default=100.0, ge=0.0, le=100.0)
    purity: float = Field(default=0.0, ge=0.0, le=1.0)


class ToneEqualizerAdjustment(BaseModel):
    noise: float = Field(default=0.0, ge=-2.0, le=2.0)
    ultra_deep_blacks: float = Field(default=0.0, ge=-2.0, le=2.0)
    deep_blacks: float = Field(default=0.0, ge=-2.0, le=2.0)
    blacks: float = Field(default=0.0, ge=-2.0, le=2.0)
    shadows: float = Field(default=0.0, ge=-2.0, le=2.0)
    midtones: float = Field(default=0.0, ge=-2.0, le=2.0)
    highlights: float = Field(default=0.0, ge=-2.0, le=2.0)
    whites: float = Field(default=0.0, ge=-2.0, le=2.0)
    speculars: float = Field(default=0.0, ge=-2.0, le=2.0)


class ChannelMixerRGBAdjustment(BaseModel):
    illuminant: str = Field(default="D")
    temperature: int = Field(default=5003, ge=1667, le=25000)
    gamut: float = Field(default=1.0, ge=0.0, le=12.0)


class ColorBalanceRGBAdjustment(BaseModel):
    chroma_shadows: float = Field(default=0.0, ge=-1.0, le=1.0)
    chroma_highlights: float = Field(default=0.0, ge=-1.0, le=1.0)
    chroma_global: float = Field(default=0.0, ge=-1.0, le=1.0)
    chroma_midtones: float = Field(default=0.0, ge=-1.0, le=1.0)
    saturation_global: float = Field(default=0.0, ge=-1.0, le=1.0)
    vibrance: float = Field(default=0.0, ge=-1.0, le=1.0)
    contrast: float = Field(default=0.0, ge=-1.0, le=1.0)


class DiffuseAdjustment(BaseModel):
    iterations: int = Field(default=1, ge=0, le=500)
    sharpness: float = Field(default=0.0, ge=-1.0, le=1.0)
    radius: int = Field(default=8, ge=0, le=2048)
    regularization: float = Field(default=0.0, ge=0.0, le=4.0)


class WorkflowAnalysis(BaseModel):
    highlights_clipped: bool = Field(description="Are there blown-out highlight areas?")
    dynamic_range: str = Field(description="Low, optimal, or high dynamic range")
    exposure: str = Field(description="Underexposed, overexposed, or balanced")
    white_balance: str = Field(description="Warm, cool, or neutral color temperature")
    contrast: str = Field(description="Flat, normal, or harsh contrast")
    color: str = Field(description="Color quality description")


class WorkflowAdjustments(BaseModel):
    analysis: WorkflowAnalysis
    adjustments: dict = Field(
        default_factory=dict, description="Module adjustments (only non-default values)"
    )

    def to_dict(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_dict(cls, data: dict) -> "WorkflowAdjustments":
        return cls.model_validate(data)
