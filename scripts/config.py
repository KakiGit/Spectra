#!/usr/bin/env python3
"""
Spectra AI Configuration Module

Provides centralized configuration management for AI features.
Supports TOML configuration file and CLI overrides.
Supports multiple LLM providers via LangChain.

Config file location: ~/.config/spectra/config.toml

Example config.toml:
    provider = "openai"
    api_key = "your-api-key-here"
    model = "gpt-4o"

    # For Ollama:
    # provider = "ollama"
    # model = "llava"
    # ollama_base_url = "http://localhost:11434"

    # For Anthropic:
    # provider = "anthropic"
    # api_key = "sk-ant-..."
    # model = "claude-3-5-sonnet-latest"
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from llm.providers import ProviderType, LLMConfig

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib
    except ImportError:
        tomllib = None

CONFIG_DIR = Path.home() / ".config" / "spectra"
CONFIG_FILE = CONFIG_DIR / "config.toml"
LEGACY_KEY_FILE = CONFIG_DIR / "openai_key"


@dataclass
class AIConfig:
    provider: str = "openai"
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: str = "gpt-4o"
    ollama_base_url: Optional[str] = None
    temperature: float = 0.0
    max_tokens: int = 2000

    def is_valid(self) -> bool:
        if self.provider == "ollama":
            return True
        return self.api_key is not None and self.api_key != ""

    def to_llm_config(self) -> LLMConfig:
        return LLMConfig(
            provider=ProviderType(self.provider.lower()),
            model=self.model,
            api_key=self.api_key,
            base_url=self.base_url,
            temperature=self.temperature,
            max_tokens=self.max_tokens,
            ollama_base_url=self.ollama_base_url,
        )


def load_toml_config() -> dict:
    if tomllib is None:
        return {}
    if not CONFIG_FILE.exists():
        return {}
    try:
        with open(CONFIG_FILE, "rb") as f:
            return tomllib.load(f)
    except Exception:
        return {}


def load_legacy_key() -> Optional[str]:
    if LEGACY_KEY_FILE.exists():
        return LEGACY_KEY_FILE.read_text().strip()
    return None


def get_config(
    provider_override: Optional[str] = None,
    api_key_override: Optional[str] = None,
    base_url_override: Optional[str] = None,
    model_override: Optional[str] = None,
    ollama_base_url_override: Optional[str] = None,
    temperature_override: Optional[float] = None,
    max_tokens_override: Optional[int] = None,
) -> AIConfig:
    toml_config = load_toml_config()

    provider = provider_override
    if not provider:
        provider = toml_config.get("provider", "openai")

    api_key = api_key_override
    if not api_key:
        api_key = toml_config.get("api_key")
    if not api_key and provider == "openai":
        api_key = load_legacy_key()
    if not api_key:
        api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key and provider == "anthropic":
        api_key = os.environ.get("ANTHROPIC_API_KEY")

    base_url = base_url_override
    if not base_url:
        base_url = toml_config.get("base_url")

    model = model_override
    if not model:
        model = toml_config.get("model", "gpt-4o")

    ollama_base_url = ollama_base_url_override
    if not ollama_base_url:
        ollama_base_url = toml_config.get("ollama_base_url")

    temperature = temperature_override
    if temperature is None:
        temperature = toml_config.get("temperature", 0.0)

    max_tokens = max_tokens_override
    if max_tokens is None:
        max_tokens = toml_config.get("max_tokens", 2000)

    return AIConfig(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        ollama_base_url=ollama_base_url,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def get_llm_from_config(
    config: Optional[AIConfig] = None,
    require_vision: bool = True,
):
    from llm.providers import create_llm

    if config is None:
        config = get_config()

    if not config.is_valid():
        print("Error: API key not configured.", file=sys.stderr)
        print(f"Create {CONFIG_FILE} with:", file=sys.stderr)
        print('    provider = "openai"', file=sys.stderr)
        print('    api_key = "your-api-key-here"', file=sys.stderr)
        print("Or use legacy method:", file=sys.stderr)
        print(f"    mkdir -p {CONFIG_DIR}", file=sys.stderr)
        print(f'    echo "your-api-key" > {LEGACY_KEY_FILE}', file=sys.stderr)
        sys.exit(1)

    return create_llm(config.to_llm_config(), require_vision=require_vision)


def check_api_key_configured() -> bool:
    config = get_config()
    return config.is_valid()


def create_sample_config() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if CONFIG_FILE.exists():
        print(f"Config file already exists: {CONFIG_FILE}")
        return

    sample_content = """# Spectra AI Configuration
# See: https://github.com/yourusername/Spectra

# Provider: "openai", "ollama", or "anthropic"
provider = "openai"

# Required for OpenAI and Anthropic: Your API key
api_key = "your-api-key-here"

# Optional: Model to use (must support vision for photo analysis)
# model = "gpt-4o"

# Optional: Custom base URL for OpenAI-compatible APIs
# base_url = "https://api.openai.com/v1"

# Optional: Ollama base URL (for provider = "ollama")
# ollama_base_url = "http://localhost:11434"

# Optional: LLM parameters
# temperature = 0.0
# max_tokens = 2000

# Provider-specific examples:
#
# OpenAI (default):
#   provider = "openai"
#   api_key = "sk-..."
#   model = "gpt-4o"
#
# Ollama (local, no API key needed):
#   provider = "ollama"
#   model = "llava"
#   ollama_base_url = "http://localhost:11434"
#
# Anthropic:
#   provider = "anthropic"
#   api_key = "sk-ant-..."
#   model = "claude-3-5-sonnet-latest"
"""
    CONFIG_FILE.write_text(sample_content)
    print(f"Created sample config file: {CONFIG_FILE}")
    print("Please edit it and add your API key.")
