"""
LangChain-based LLM module for Spectra AI features.

Provides:
- Multi-provider support (OpenAI, Ollama, Anthropic)
- Pydantic-based structured output parsing
- Vision model validation
"""

from llm.parsers import (
    PhotoScore,
    WorkflowAnalysis,
    WorkflowAdjustments,
    HighlightsAdjustment,
    ExposureAdjustment,
    FilmicRGBAdjustment,
    SigmoidAdjustment,
    ToneEqualizerAdjustment,
    ChannelMixerRGBAdjustment,
    ColorBalanceRGBAdjustment,
    DiffuseAdjustment,
)
from llm.providers import (
    ProviderType,
    LLMConfig,
    create_llm,
    get_llm,
    is_vision_capable,
    check_vision_support,
    VISION_CAPABLE_MODELS,
)

__all__ = [
    "PhotoScore",
    "WorkflowAnalysis",
    "WorkflowAdjustments",
    "HighlightsAdjustment",
    "ExposureAdjustment",
    "FilmicRGBAdjustment",
    "SigmoidAdjustment",
    "ToneEqualizerAdjustment",
    "ChannelMixerRGBAdjustment",
    "ColorBalanceRGBAdjustment",
    "DiffuseAdjustment",
    "ProviderType",
    "LLMConfig",
    "create_llm",
    "get_llm",
    "is_vision_capable",
    "check_vision_support",
    "VISION_CAPABLE_MODELS",
]
