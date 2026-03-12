"""
LangChain LLM provider factory.

Supports multiple LLM providers:
- OpenAI (GPT-4o, GPT-4o-mini, etc.)
- Ollama (local models like llama3.2-vision)
- Anthropic (Claude 3.5 Sonnet, etc.)
"""

import sys
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Union

from langchain_core.language_models import BaseChatModel


class ProviderType(str, Enum):
    OPENAI = "openai"
    OLLAMA = "ollama"
    ANTHROPIC = "anthropic"


@dataclass
class LLMConfig:
    provider: ProviderType = ProviderType.OPENAI
    model: str = "gpt-4o"
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    temperature: float = 0.0
    max_tokens: int = 2000

    ollama_base_url: Optional[str] = None
    skip_vision_check: bool = False


VISION_CAPABLE_MODELS = {
    ProviderType.OPENAI: {
        "gpt-4o",
        "gpt-4o-mini",
        "gpt-4-turbo",
        "gpt-4-vision-preview",
        "gpt-4-turbo-preview",
    },
    ProviderType.OLLAMA: {
        "llava",
        "llava:13b",
        "llava:34b",
        "llava-v1.6",
        "llava-v1.6-34b",
        "bakllava",
        "moondream",
        "moondream-v2",
        "cogvlm",
        "minicpm-v",
        "llama3.2-vision",
        "llama3.2-vision:11b",
        "llama3.2-vision:90b",
    },
    ProviderType.ANTHROPIC: {
        "claude-3-opus-latest",
        "claude-3-5-sonnet-latest",
        "claude-3-5-haiku-latest",
        "claude-3-sonnet-20240229",
        "claude-3-opus-20240229",
        "claude-3-haiku-20240307",
    },
}


def is_vision_capable(provider: ProviderType, model: str) -> bool:
    model_lower = model.lower()
    for vision_model in VISION_CAPABLE_MODELS.get(provider, set()):
        if vision_model.lower() in model_lower or model_lower in vision_model.lower():
            return True
    return False


def check_vision_support(config: LLMConfig) -> None:
    if config.skip_vision_check:
        return

    if config.provider == ProviderType.OPENAI and config.base_url:
        official_openai_urls = {"https://api.openai.com/v1", "https://api.openai.com"}
        if config.base_url.rstrip("/") not in official_openai_urls:
            return

    if not is_vision_capable(config.provider, config.model):
        print(
            f"Error: Model '{config.model}' does not support vision for provider '{config.provider.value}'.",
            file=sys.stderr,
        )
        print(
            f"Vision-capable {config.provider.value} models: {sorted(VISION_CAPABLE_MODELS.get(config.provider, set()))}",
            file=sys.stderr,
        )
        print(
            "If using a custom OpenAI-compatible API, the vision check is automatically bypassed.",
            file=sys.stderr,
        )
        print(
            "Or use --skip-vision-check to bypass this check.",
            file=sys.stderr,
        )
        sys.exit(1)


def _create_openai_llm(config: LLMConfig) -> BaseChatModel:
    try:
        from langchain_openai import ChatOpenAI
    except ImportError:
        print(
            "Error: langchain-openai not installed. Install with: pip install langchain-openai",
            file=sys.stderr,
        )
        sys.exit(1)

    kwargs = {
        "model": config.model,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
    }

    if config.api_key:
        kwargs["api_key"] = config.api_key
    if config.base_url:
        kwargs["base_url"] = config.base_url

    return ChatOpenAI(**kwargs)


def _create_ollama_llm(config: LLMConfig) -> BaseChatModel:
    try:
        from langchain_ollama import ChatOllama
    except ImportError:
        print(
            "Error: langchain-ollama not installed. Install with: pip install langchain-ollama",
            file=sys.stderr,
        )
        sys.exit(1)

    kwargs = {
        "model": config.model,
        "temperature": config.temperature,
    }

    base_url = config.ollama_base_url or config.base_url or "http://localhost:11434"
    kwargs["base_url"] = base_url

    return ChatOllama(**kwargs)


def _create_anthropic_llm(config: LLMConfig) -> BaseChatModel:
    try:
        from langchain_anthropic import ChatAnthropic
    except ImportError:
        print(
            "Error: langchain-anthropic not installed. Install with: pip install langchain-anthropic",
            file=sys.stderr,
        )
        sys.exit(1)

    if not config.api_key:
        print(
            "Error: Anthropic API key required. Set ANTHROPIC_API_KEY or add api_key to config.",
            file=sys.stderr,
        )
        sys.exit(1)

    kwargs = {
        "model": config.model,
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "api_key": config.api_key,
    }

    return ChatAnthropic(**kwargs)


def create_llm(config: LLMConfig, require_vision: bool = True) -> BaseChatModel:
    if require_vision:
        check_vision_support(config)

    if config.provider == ProviderType.OPENAI:
        return _create_openai_llm(config)
    elif config.provider == ProviderType.OLLAMA:
        return _create_ollama_llm(config)
    elif config.provider == ProviderType.ANTHROPIC:
        return _create_anthropic_llm(config)
    else:
        print(
            f"Error: Unknown provider '{config.provider}'. Supported: openai, ollama, anthropic",
            file=sys.stderr,
        )
        sys.exit(1)


def get_llm(
    provider: str = "openai",
    model: str = "gpt-4o",
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    temperature: float = 0.0,
    max_tokens: int = 2000,
    ollama_base_url: Optional[str] = None,
    skip_vision_check: bool = False,
    require_vision: bool = True,
) -> BaseChatModel:
    provider_type = ProviderType(provider.lower())

    config = LLMConfig(
        provider=provider_type,
        model=model,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        max_tokens=max_tokens,
        ollama_base_url=ollama_base_url,
        skip_vision_check=skip_vision_check,
    )

    return create_llm(config, require_vision=require_vision)
