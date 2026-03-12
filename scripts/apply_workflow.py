#!/usr/bin/env python3
"""
Apply Darktable Scene-Referred Workflow

Use LangChain with vision-capable LLMs to analyze preview images and automatically
apply Darktable scene-referred workflow adjustments. This feature analyzes each
photo's technical characteristics and suggests/applies optimal adjustments.

Usage:
    python apply_workflow.py --image path/to/image.jpg
    python apply_workflow.py --images image1.jpg image2.jpg image3.jpg
    python apply_workflow.py --from-okay path/to/okay.txt
    python apply_workflow.py --all
    python apply_workflow.py --group group_001_morning_light

Examples:
    # Analyze a single image
    python apply_workflow.py --image preview.jpg

    # Process all selected photos from all groups
    python apply_workflow.py --all

    # Use Ollama locally
    python apply_workflow.py --all --provider ollama --model llava
"""

import argparse
import base64
import io
import json
import logging
import os
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from langchain_core.messages import HumanMessage

from llm import (
    WorkflowAdjustments,
    WorkflowAnalysis,
    get_llm,
)
from config import get_config

LOG_FILE = "/tmp/spectra_apply_workflow.log"

MAX_API_IMAGE_SIZE = 1920
MAX_API_IMAGE_QUALITY = 90
MAX_API_BYTES = 20 * 1024 * 1024
API_IMAGE_FORMAT = "PNG"
API_IMAGE_MIME = "image/png"


def setup_logging():
    logging.basicConfig(
        level=logging.DEBUG,
        format="[%(asctime)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.FileHandler(LOG_FILE, mode="a"),
            logging.StreamHandler(sys.stderr),
        ],
    )
    return logging.getLogger(__name__)


log = setup_logging()

try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILLOW_AVAILABLE = False
    PILImage = None

try:
    import rawpy

    RAWPY_AVAILABLE = True
except ImportError:
    RAWPY_AVAILABLE = False
    rawpy = None

RAW_EXTENSIONS = {
    ".cr2",
    ".cr3",
    ".nef",
    ".arw",
    ".dng",
    ".raw",
    ".orf",
    ".rw2",
    ".pef",
    ".srw",
    ".raf",
    ".3fr",
    ".iiq",
    ".kdc",
    ".mef",
    ".nrw",
    ".ptx",
    ".r3d",
    ".sr2",
    ".srf",
    ".x3f",
}

WORKFLOW_STEPS = [
    {
        "order": 1,
        "module": "highlights",
        "description": "Reconstruct clipped highlights before exposure adjustment",
        "parameters": ["mode", "strength", "clip", "noise_level", "iterations"],
        "range": {
            "strength": (0.0, 1.0),
            "clip": (0.0, 2.0),
            "noise_level": (0.0, 0.5),
            "iterations": (1, 256),
        },
        "enums": {
            "mode": ["opposed", "reconstruct", "clip", "segmentation"],
        },
        "defaults": {
            "mode": "opposed",
            "strength": 0.0,
            "clip": 1.0,
            "noise_level": 0.0,
            "iterations": 30,
        },
    },
    {
        "order": 2,
        "module": "exposure",
        "description": "Set midtones exposure to properly expose the subject",
        "parameters": ["exposure", "black", "compensate_exposure_bias"],
        "range": {
            "exposure": (-18.0, 18.0),
            "black": (-1.0, 1.0),
        },
        "defaults": {"exposure": 0.0, "black": 0.0, "compensate_exposure_bias": False},
    },
    {
        "order": 3,
        "module": "filmicrgb",
        "description": "Dynamic range mapping - compress scene dynamic range to display",
        "parameters": [
            "black_point_source",
            "white_point_source",
            "grey_point_source",
            "security_factor",
            "contrast",
            "latitude",
            "saturation",
            "balance",
            "preserve_color",
            "output_power",
        ],
        "range": {
            "black_point_source": (-16.0, -0.1),
            "white_point_source": (0.1, 16.0),
            "grey_point_source": (0.0, 100.0),
            "security_factor": (-50.0, 200.0),
            "contrast": (0.0, 5.0),
            "latitude": (0.01, 99.0),
            "saturation": (-200.0, 200.0),
            "balance": (-50.0, 50.0),
            "output_power": (1.0, 10.0),
        },
        "enums": {
            "preserve_color": ["no", "max RGB", "luminance", "power norm", "Euclidean"],
        },
        "defaults": {
            "black_point_source": -8.0,
            "white_point_source": 4.0,
            "grey_point_source": 18.45,
            "security_factor": 0.0,
            "contrast": 1.0,
            "latitude": 33.0,
            "saturation": 0.0,
            "balance": 0.0,
            "preserve_color": "power norm",
            "output_power": 4.0,
        },
    },
    {
        "order": 4,
        "module": "sigmoid",
        "description": "Alternative to filmicrgb for scene-to-display mapping (use only one)",
        "parameters": [
            "middle_grey_contrast",
            "contrast_skewness",
            "display_white_target",
            "display_black_target",
            "hue_preservation",
            "purity",
        ],
        "range": {
            "middle_grey_contrast": (0.1, 10.0),
            "contrast_skewness": (-1.0, 1.0),
            "display_white_target": (20.0, 1600.0),
            "display_black_target": (0.0, 15.0),
            "hue_preservation": (0.0, 100.0),
            "purity": (0.0, 1.0),
        },
        "defaults": {
            "middle_grey_contrast": 1.5,
            "contrast_skewness": 0.0,
            "display_white_target": 100.0,
            "display_black_target": 0.0152,
            "hue_preservation": 100.0,
            "purity": 0.0,
        },
    },
    {
        "order": 5,
        "module": "toneequal",
        "description": "Dodging and burning - adjust exposure in specific luminance bands",
        "parameters": [
            "noise",
            "ultra_deep_blacks",
            "deep_blacks",
            "blacks",
            "shadows",
            "midtones",
            "highlights",
            "whites",
            "speculars",
        ],
        "range": {
            "noise": (-2.0, 2.0),
            "ultra_deep_blacks": (-2.0, 2.0),
            "deep_blacks": (-2.0, 2.0),
            "blacks": (-2.0, 2.0),
            "shadows": (-2.0, 2.0),
            "midtones": (-2.0, 2.0),
            "highlights": (-2.0, 2.0),
            "whites": (-2.0, 2.0),
            "speculars": (-2.0, 2.0),
        },
        "defaults": {
            "noise": 0.0,
            "ultra_deep_blacks": 0.0,
            "deep_blacks": 0.0,
            "blacks": 0.0,
            "shadows": 0.0,
            "midtones": 0.0,
            "highlights": 0.0,
            "whites": 0.0,
            "speculars": 0.0,
        },
    },
    {
        "order": 6,
        "module": "channelmixerrgb",
        "description": "White balance and color calibration (CAT)",
        "parameters": ["illuminant", "temperature", "gamut"],
        "range": {
            "temperature": (1667, 25000),
            "gamut": (0.0, 12.0),
        },
        "enums": {
            "illuminant": ["D", "A", "F", "LED", "camera", "spot", "custom"],
        },
        "defaults": {
            "illuminant": "D",
            "temperature": 5003,
            "gamut": 1.0,
        },
    },
    {
        "order": 7,
        "module": "colorbalancergb",
        "description": "Color grading - adjust chroma, saturation, brilliance across luminance ranges",
        "parameters": [
            "chroma_shadows",
            "chroma_highlights",
            "chroma_global",
            "chroma_midtones",
            "saturation_global",
            "vibrance",
            "contrast",
        ],
        "range": {
            "chroma_shadows": (-1.0, 1.0),
            "chroma_highlights": (-1.0, 1.0),
            "chroma_global": (-1.0, 1.0),
            "chroma_midtones": (-1.0, 1.0),
            "saturation_global": (-1.0, 1.0),
            "vibrance": (-1.0, 1.0),
            "contrast": (-1.0, 1.0),
        },
        "defaults": {
            "chroma_shadows": 0.0,
            "chroma_highlights": 0.0,
            "chroma_global": 0.0,
            "chroma_midtones": 0.0,
            "saturation_global": 0.0,
            "vibrance": 0.0,
            "contrast": 0.0,
        },
    },
    {
        "order": 8,
        "module": "diffuse",
        "description": "Local contrast enhancement and sharpening via diffusion",
        "parameters": ["iterations", "sharpness", "radius", "regularization"],
        "range": {
            "iterations": (0, 500),
            "sharpness": (-1.0, 1.0),
            "radius": (0, 2048),
            "regularization": (0.0, 4.0),
        },
        "defaults": {
            "iterations": 1,
            "sharpness": 0.0,
            "radius": 8,
            "regularization": 0.0,
        },
    },
]


def build_workflow_prompt(previous_adjustments: Optional[dict] = None) -> str:
    prompt_parts = [
        "You are a professional photo editor with expertise in Darktable's scene-referred workflow.",
        "",
        "Analyze this image and recommend specific adjustments following the scene-referred workflow order.",
        "",
        "## AVAILABLE MODULES AND PARAMETERS",
        "",
    ]

    for step in WORKFLOW_STEPS:
        order = step["order"]
        module = step["module"]
        description = step["description"]
        parameters = step.get("parameters", [])
        ranges = step.get("range", {})
        enums = step.get("enums", {})
        defaults = step.get("defaults", {})

        prompt_parts.append(f"### {order}. {module.upper()}")
        prompt_parts.append(f"Description: {description}")
        prompt_parts.append("")

        if parameters:
            prompt_parts.append("Parameters:")
            for param in parameters:
                param_info = f"  - {param}"

                if param in enums:
                    param_info += f": {enums[param]}"
                elif param in ranges:
                    min_val, max_val = ranges[param]
                    param_info += f": {min_val} to {max_val}"

                if param in defaults:
                    param_info += f" (default: {defaults[param]})"

                prompt_parts.append(param_info)

        prompt_parts.append("")

    prompt_parts.extend(
        [
            "## ANALYSIS CHECKLIST",
            "Before recommending adjustments, assess:",
            "- Clipped highlights: Are there blown-out areas?",
            "- Dynamic range: Low, optimal, or high?",
            "- Exposure: Underexposed, overexposed, or balanced?",
            "- White balance: Warm, cool, or neutral?",
            "- Contrast: Flat, punchy, or harsh?",
            "- Color: Natural, muted, or oversaturated?",
            "",
            "## RESPONSE FORMAT",
            "Respond with a JSON object containing 'analysis' and 'adjustments' keys.",
            "Only include parameters that need adjustment from defaults.",
            "Use filmicrgb OR sigmoid, not both.",
            "",
            "Example:",
            "{",
            '  "analysis": {',
            '    "highlights_clipped": false,',
            '    "dynamic_range": "optimal",',
            '    "exposure": "balanced",',
            '    "white_balance": "neutral",',
            '    "contrast": "normal",',
            '    "color": "natural colors"',
            "  },",
            '  "adjustments": {',
            '    "exposure": {"exposure": 0.0},',
            '    "filmicrgb": {"contrast": 1.2}',
            "  }",
            "}",
        ]
    )

    if previous_adjustments:
        prompt_parts.extend(
            [
                "",
                "## PREVIOUS ROUND ADJUSTMENTS",
                "The following adjustments were applied in the previous round:",
                json.dumps(previous_adjustments, indent=2),
                "",
                "Review and refine these adjustments.",
            ]
        )

    return "\n".join(prompt_parts)


WORKFLOW_PROMPT = build_workflow_prompt(None)


@dataclass
class Config:
    provider: str = "openai"
    model: str = "gpt-4o"
    max_retries: int = 3
    base_delay: float = 1.0
    intensity: float = 1.0
    output_dir: Optional[Path] = None
    original_dir: Optional[Path] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    ollama_base_url: Optional[str] = None
    extra_prompt: Optional[str] = None
    skip_vision_check: bool = False


def find_original_path(
    preview_path: Path, original_dir: Optional[Path]
) -> Optional[Path]:
    if original_dir is None:
        return None

    stem = preview_path.stem
    for ext in RAW_EXTENSIONS:
        candidate = original_dir / f"{stem}{ext}"
        if candidate.exists():
            return candidate

    for ext in RAW_EXTENSIONS:
        for ext_lower in [ext, ext.lower(), ext.upper()]:
            candidate = original_dir / f"{stem}{ext_lower}"
            if candidate.exists():
                return candidate

    return None


def get_image_path_for_analysis(
    preview_path: Path, original_dir: Optional[Path]
) -> tuple[Path, bool]:
    if original_dir:
        original = find_original_path(preview_path, original_dir)
        if original:
            return original, True
    return preview_path, False


@dataclass
class ImageResult:
    path: str
    group: str
    filename: str
    analysis: dict = field(default_factory=dict)
    adjustments: dict = field(default_factory=dict)
    success: bool = False
    message: str = ""
    api_tokens_used: int = 0
    used_original: bool = False
    original_path: Optional[str] = None


@dataclass
class BatchResult:
    total_images: int = 0
    processed: int = 0
    skipped: int = 0
    errors: int = 0
    total_tokens: int = 0
    images: list[ImageResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_images": self.total_images,
            "processed": self.processed,
            "skipped": self.skipped,
            "errors": self.errors,
            "total_tokens": self.total_tokens,
            "images": [
                {
                    "path": img.path,
                    "group": img.group,
                    "filename": img.filename,
                    "analysis": img.analysis,
                    "adjustments": img.adjustments,
                    "success": img.success,
                    "message": img.message,
                    "tokens": img.api_tokens_used,
                    "used_original": img.used_original,
                    "original_path": img.original_path,
                }
                for img in self.images
            ],
        }


def load_raw_image(raw_path: Path):
    if not RAWPY_AVAILABLE or rawpy is None:
        return None
    try:
        with rawpy.imread(str(raw_path)) as raw:
            rgb = raw.postprocess(
                use_camera_wb=True,
                half_size=False,
                no_auto_bright=False,
            )
        if PILImage is None:
            return None
        return PILImage.fromarray(rgb)
    except Exception as e:
        log.error(f"Failed to load RAW {raw_path}: {e}")
        return None


def load_image(path: Path):
    if not PILLOW_AVAILABLE or PILImage is None:
        return None

    ext = path.suffix.lower()

    if ext in RAW_EXTENSIONS:
        return load_raw_image(path)

    try:
        img = PILImage.open(path)
        img.load()
        return img
    except Exception as e:
        log.error(f"Failed to load {path}: {e}")
        return None


def resize_image_for_api(img, max_size: int = MAX_API_IMAGE_SIZE):
    width, height = img.size
    if max(width, height) <= max_size:
        return img

    if width >= height:
        new_width = max_size
        new_height = int(height * (max_size / width))
    else:
        new_height = max_size
        new_width = int(width * (max_size / height))

    return img.resize((new_width, new_height), PILImage.Resampling.LANCZOS)


def encode_image_for_api(
    image_path: Path,
    max_size: int = MAX_API_IMAGE_SIZE,
) -> str:
    file_size = image_path.stat().st_size
    log.info(
        f"encode_image_for_api: {image_path.name} ({file_size / 1024 / 1024:.1f} MB)"
    )

    if not PILLOW_AVAILABLE:
        log.warning(
            "Pillow not available, sending original file (may fail for large files)"
        )
        with open(image_path, "rb") as f:
            return base64.standard_b64encode(f.read()).decode("utf-8")

    ext = image_path.suffix.lower()

    if ext not in RAW_EXTENSIONS and file_size < MAX_API_BYTES:
        with open(image_path, "rb") as f:
            data = f.read()
        if len(data) < MAX_API_BYTES:
            return base64.standard_b64encode(data).decode("utf-8")

    img = load_image(image_path)
    if img is None:
        log.warning(f"Could not load image {image_path}, sending original")
        with open(image_path, "rb") as f:
            return base64.standard_b64encode(f.read()).decode("utf-8")

    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")

    img = resize_image_for_api(img, max_size)

    buffer = io.BytesIO()
    img.save(buffer, format=API_IMAGE_FORMAT, optimize=True)
    data = buffer.getvalue()

    log.info(
        f"encode_image_for_api: resized to {img.width}x{img.height}, {len(data) / 1024:.1f} KB ({API_IMAGE_FORMAT})"
    )

    return base64.standard_b64encode(data).decode("utf-8")


def encode_image(image_path: Path) -> str:
    return encode_image_for_api(image_path)


def validate_adjustments(adjustments: dict, intensity: float = 1.0) -> dict:
    validated = {}

    if "highlights" in adjustments:
        h = adjustments["highlights"]
        validated["highlights"] = {
            "mode": h.get("mode", "opposed"),
            "strength": max(0.0, min(1.0, float(h.get("strength", 0.0)))),
            "clip": max(0.0, min(2.0, float(h.get("clip", 1.0)))),
            "noise_level": max(0.0, min(0.5, float(h.get("noise_level", 0.0)))),
            "iterations": max(1, min(256, int(h.get("iterations", 30)))),
        }

    if "exposure" in adjustments:
        exp = adjustments["exposure"]
        validated["exposure"] = {
            "exposure": max(
                -18.0, min(18.0, float(exp.get("exposure", 0)) * intensity)
            ),
            "black": max(-1.0, min(1.0, float(exp.get("black", 0)))),
        }

    if "filmicrgb" in adjustments:
        filmic = adjustments["filmicrgb"]
        validated["filmicrgb"] = {
            "black_point_source": max(
                -16.0, min(-0.1, float(filmic.get("black_point_source", -8.0)))
            ),
            "white_point_source": max(
                0.1, min(16.0, float(filmic.get("white_point_source", 4.0)))
            ),
            "grey_point_source": max(
                0.0, min(100.0, float(filmic.get("grey_point_source", 18.45)))
            ),
            "security_factor": max(
                -50.0, min(200.0, float(filmic.get("security_factor", 0.0)))
            ),
            "contrast": max(0.0, min(5.0, float(filmic.get("contrast", 1.0)))),
            "latitude": max(0.01, min(99.0, float(filmic.get("latitude", 33.0)))),
            "saturation": max(-200.0, min(200.0, float(filmic.get("saturation", 0.0)))),
            "balance": max(-50.0, min(50.0, float(filmic.get("balance", 0.0)))),
            "preserve_color": filmic.get("preserve_color", "power norm"),
            "output_power": max(1.0, min(10.0, float(filmic.get("output_power", 4.0)))),
        }

    if "sigmoid" in adjustments:
        sig = adjustments["sigmoid"]
        validated["sigmoid"] = {
            "middle_grey_contrast": max(
                0.1, min(10.0, float(sig.get("middle_grey_contrast", 1.5)))
            ),
            "contrast_skewness": max(
                -1.0, min(1.0, float(sig.get("contrast_skewness", 0.0)))
            ),
            "display_white_target": max(
                20.0, min(1600.0, float(sig.get("display_white_target", 100.0)))
            ),
            "display_black_target": max(
                0.0, min(15.0, float(sig.get("display_black_target", 0.0152)))
            ),
            "hue_preservation": max(
                0.0, min(100.0, float(sig.get("hue_preservation", 100.0)))
            ),
            "purity": max(0.0, min(1.0, float(sig.get("purity", 0.0)))),
        }

    if "toneequal" in adjustments:
        te = adjustments["toneequal"]
        bands = [
            "noise",
            "ultra_deep_blacks",
            "deep_blacks",
            "blacks",
            "shadows",
            "midtones",
            "highlights",
            "whites",
            "speculars",
        ]
        validated["toneequal"] = {}
        for band in bands:
            if band in te:
                validated["toneequal"][band] = max(-2.0, min(2.0, float(te[band])))

    if "channelmixerrgb" in adjustments:
        cm = adjustments["channelmixerrgb"]
        validated["channelmixerrgb"] = {
            "illuminant": cm.get("illuminant", "D"),
            "temperature": max(1667, min(25000, int(cm.get("temperature", 5003)))),
            "gamut": max(0.0, min(12.0, float(cm.get("gamut", 1.0)))),
        }

    if "colorbalancergb" in adjustments:
        cb = adjustments["colorbalancergb"]
        validated["colorbalancergb"] = {}
        for param in [
            "chroma_shadows",
            "chroma_highlights",
            "chroma_global",
            "chroma_midtones",
            "saturation_global",
            "vibrance",
            "contrast",
        ]:
            if param in cb:
                validated["colorbalancergb"][param] = max(
                    -1.0, min(1.0, float(cb[param]))
                )

    if "diffuse" in adjustments:
        df = adjustments["diffuse"]
        validated["diffuse"] = {
            "iterations": max(0, min(500, int(df.get("iterations", 1)))),
            "sharpness": max(-1.0, min(1.0, float(df.get("sharpness", 0.0)))),
            "radius": max(0, min(2048, int(df.get("radius", 8)))),
            "regularization": max(0.0, min(4.0, float(df.get("regularization", 0.0)))),
        }

    return validated


def parse_json_from_response(content: str) -> Optional[dict]:
    """Extract JSON from model response, handling various formats."""
    if not content:
        return None

    content = content.strip()

    if content.startswith("```"):
        lines = content.split("\n")
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()

    if content.startswith("{") and content.endswith("}"):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            pass

    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            pass

    return None


def analyze_image(
    llm,
    image_path: Path,
    config: Config,
    previous_adjustments: Optional[dict] = None,
) -> tuple[dict, dict, int]:
    image_base64 = encode_image(image_path)
    image_url = f"data:{API_IMAGE_MIME};base64,{image_base64}"

    prompt = build_workflow_prompt(previous_adjustments)
    if config.extra_prompt and config.extra_prompt.strip():
        prompt = prompt + "\n\n## USER INSTRUCTIONS\n\n" + config.extra_prompt.strip()

    structured_llm = llm.with_structured_output(WorkflowAdjustments)

    message = HumanMessage(
        content=[
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
    )

    response = structured_llm.invoke([message])

    if isinstance(response, WorkflowAdjustments):
        analysis = response.analysis.model_dump()
        adjustments = validate_adjustments(response.adjustments, config.intensity)
        return analysis, adjustments, 0

    if hasattr(response, "content") and response.content:
        data = parse_json_from_response(response.content)
        if data:
            try:
                result = WorkflowAdjustments.model_validate(data)
                analysis = result.analysis.model_dump()
                adjustments = validate_adjustments(result.adjustments, config.intensity)
                log.info(f"Parsed workflow from text response for {image_path.name}")
                return analysis, adjustments, 0
            except Exception as e:
                log.warning(f"Failed to parse text response: {e}")

    log.warning(f"Empty response, retrying with text mode for {image_path.name}")

    text_prompt = (
        prompt
        + "\n\nIMPORTANT: Respond with ONLY the JSON object, no markdown formatting."
    )
    text_message = HumanMessage(
        content=[
            {"type": "text", "text": text_prompt},
            {"type": "image_url", "image_url": {"url": image_url}},
        ]
    )
    text_result = llm.invoke([text_message])

    if text_result.content:
        data = parse_json_from_response(text_result.content)
        if data:
            try:
                result = WorkflowAdjustments.model_validate(data)
                analysis = result.analysis.model_dump()
                adjustments = validate_adjustments(result.adjustments, config.intensity)
                log.info(f"Parsed workflow from text fallback for {image_path.name}")
                return analysis, adjustments, 0
            except Exception as e:
                log.warning(f"Failed to parse text fallback: {e}")

    log.warning(f"Unexpected response type: {type(response)}")
    return {}, {}, 0


def analyze_with_retry(
    llm,
    image_path: Path,
    config: Config,
    previous_adjustments: Optional[dict] = None,
) -> tuple[dict, dict, int]:
    last_error = None

    for attempt in range(config.max_retries):
        try:
            return analyze_image(
                llm,
                image_path,
                config,
                previous_adjustments,
            )
        except Exception as e:
            error_str = str(e).lower()
            if "rate" in error_str or "limit" in error_str:
                last_error = e
                if attempt < config.max_retries - 1:
                    delay = config.base_delay * (2**attempt)
                    print(f"  Rate limited. Retrying in {delay}s...")
                    time.sleep(delay)
            elif attempt < config.max_retries - 1:
                last_error = e
                print(f"  API error: {e}. Retrying...")
                time.sleep(config.base_delay)
            else:
                raise e

    raise last_error or Exception("Unknown error after retries")


class WorkflowAnalyzer:
    DEFAULT_PREVIEW_DIR = Path.home() / "Pictures" / "Spectra" / "previews"

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()
        self._llm = None

    def _get_llm(self):
        if self._llm is None:
            self._llm = get_llm(
                provider=self.config.provider,
                model=self.config.model,
                api_key=self.config.api_key,
                base_url=self.config.base_url,
                ollama_base_url=self.config.ollama_base_url,
                skip_vision_check=self.config.skip_vision_check,
            )
        return self._llm

    def find_all_group_folders(self, base_dir: Path) -> list[Path]:
        groups = []
        for group_dir in base_dir.rglob("group_*"):
            if group_dir.is_dir():
                groups.append(group_dir)
        return sorted(groups, key=lambda p: p.name)

    def analyze_single_image(
        self,
        image_path: Path,
        group_name: str = "",
        progress_callback: Optional[Callable[[str, int, int, str], None]] = None,
        previous_adjustments: Optional[dict] = None,
    ) -> ImageResult:
        result = ImageResult(
            path=str(image_path),
            group=group_name,
            filename=image_path.name,
        )

        if not image_path.exists():
            result.message = "file not found"
            return result

        analysis_path, used_original = get_image_path_for_analysis(
            image_path, self.config.original_dir
        )
        result.used_original = used_original
        if used_original:
            result.original_path = str(analysis_path)
            log.info(f"Using original RAW: {analysis_path}")
        else:
            log.warning(f"Original not found, using preview: {image_path}")

        try:
            llm = self._get_llm()
            analysis, adjustments, tokens = analyze_with_retry(
                llm, analysis_path, self.config, previous_adjustments
            )

            result.analysis = analysis
            result.adjustments = adjustments
            result.api_tokens_used = tokens
            result.success = True
            result.message = (
                "analyzed (original)" if used_original else "analyzed (preview)"
            )

        except Exception as e:
            result.message = f"error: {e}"

        return result

    def process_group(
        self,
        group_dir: Path,
        progress_callback: Optional[Callable[[str, int, int, str], None]] = None,
    ) -> list[ImageResult]:
        results = []
        okay_path = group_dir / "okay.txt"

        if not okay_path.exists():
            return results

        with open(okay_path, "r") as f:
            filenames = [line.strip() for line in f if line.strip()]

        for i, filename in enumerate(filenames):
            image_path = group_dir / filename

            if progress_callback:
                progress_callback(
                    "analyzing",
                    i + 1,
                    len(filenames),
                    f"{group_dir.name}/{filename}",
                )

            result = self.analyze_single_image(
                image_path, group_dir.name, progress_callback
            )
            results.append(result)

            if self.config.output_dir and result.success:
                output_path = (
                    self.config.output_dir / f"{image_path.stem}_adjustments.json"
                )
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with open(output_path, "w") as f:
                    json.dump(
                        {
                            "image": str(image_path),
                            "filename": image_path.name,
                            "analysis": result.analysis,
                            "adjustments": result.adjustments,
                        },
                        f,
                        indent=2,
                    )

        return results

    def process_all_groups(
        self,
        base_dir: Path,
        progress_callback: Optional[Callable[[str, int, int, str], None]] = None,
    ) -> BatchResult:
        result = BatchResult()

        group_dirs = self.find_all_group_folders(base_dir)

        all_images: list[ImageResult] = []
        for group_dir in group_dirs:
            okay_path = group_dir / "okay.txt"
            if not okay_path.exists():
                continue

            with open(okay_path, "r") as f:
                filenames = [line.strip() for line in f if line.strip()]
            result.total_images += len(filenames)

        if result.total_images == 0:
            return result

        for group_dir in group_dirs:
            group_results = self.process_group(group_dir, progress_callback)
            all_images.extend(group_results)

            for img in group_results:
                if img.success:
                    result.processed += 1
                    result.total_tokens += img.api_tokens_used
                else:
                    result.errors += 1

        result.images = all_images
        return result


def print_progress(stage: str, current: int, total: int, detail: str):
    if stage == "analyzing":
        print(f"\r[Analyzing] {current}/{total} - {detail}", end="")


def generate_report(results: list[ImageResult], output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    json_path = output_dir / f"workflow_analysis_{timestamp}.json"

    report = {
        "timestamp": timestamp,
        "total_images": len(results),
        "images": [
            {
                "path": img.path,
                "group": img.group,
                "filename": img.filename,
                "analysis": img.analysis,
                "adjustments": img.adjustments,
            }
            for img in results
        ],
    }

    with open(json_path, "w") as f:
        json.dump(report, f, indent=2)

    return json_path


def main():
    parser = argparse.ArgumentParser(
        description="Apply Darktable scene-referred workflow using AI analysis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --image preview.jpg
  %(prog)s --images img1.jpg img2.jpg img3.jpg
  %(prog)s --all
  %(prog)s --group "group_001_morning_light"
  %(prog)s --all --output-dir ./adjustments/
  %(prog)s --all --provider ollama --model llava
        """,
    )

    parser.add_argument("--image", type=Path, help="Single image to analyze")
    parser.add_argument(
        "--images", type=Path, nargs="+", help="Multiple images to analyze"
    )
    parser.add_argument("--from-okay", type=Path, help="Read images from okay.txt file")
    parser.add_argument(
        "--all",
        "-a",
        action="store_true",
        help="Process all selected photos from all groups",
    )
    parser.add_argument(
        "--group", "-g", type=str, help="Process photos from a specific group"
    )
    parser.add_argument(
        "--input", "-i", type=Path, help="Input directory containing group folders"
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        type=Path,
        help="Output directory for adjustment JSON files",
    )
    parser.add_argument(
        "--original-dir",
        "-O",
        type=Path,
        help="Directory containing original RAW files",
    )
    parser.add_argument(
        "--provider",
        "-p",
        type=str,
        default=None,
        choices=["openai", "ollama", "anthropic"],
        help="LLM provider to use (default: openai)",
    )
    parser.add_argument(
        "--model",
        "-m",
        type=str,
        default=None,
        help="Model to use (overrides config file)",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="API key (overrides config file)",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="API base URL for custom endpoints",
    )
    parser.add_argument(
        "--ollama-base-url",
        type=str,
        default=None,
        help="Ollama base URL (default: http://localhost:11434)",
    )
    parser.add_argument(
        "--intensity",
        type=float,
        default=1.0,
        help="Adjustment intensity (0.0-2.0, default: 1.0)",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=3,
        help="Max retries on API errors (default: 3)",
    )
    parser.add_argument(
        "--report",
        type=Path,
        help="Generate summary report to specified directory",
    )
    parser.add_argument(
        "--quiet", "-q", action="store_true", help="Suppress progress output"
    )
    parser.add_argument("--json", action="store_true", help="Output results as JSON")
    parser.add_argument(
        "--extra-prompt",
        type=str,
        default=None,
        help="Additional instructions to append to the AI prompt",
    )
    parser.add_argument(
        "--previous-adjustments",
        type=str,
        default=None,
        help="JSON string of previous round adjustments for iterative refinement",
    )
    parser.add_argument(
        "--skip-vision-check",
        action="store_true",
        help="Skip vision capability check for custom models",
    )

    args = parser.parse_args()

    if (
        sum(
            [
                args.all,
                args.group is not None,
                args.image is not None,
                args.images is not None,
                args.from_okay is not None,
            ]
        )
        > 1
    ):
        parser.error(
            "Specify only one of --all, --group, --image, --images, or --from-okay"
        )

    if (
        not args.all
        and not args.group
        and not args.image
        and not args.images
        and not args.from_okay
    ):
        parser.error("Specify one of --all, --group, --image, --images, or --from-okay")

    ai_config = get_config(
        provider_override=args.provider,
        api_key_override=args.api_key,
        base_url_override=args.base_url,
        model_override=args.model,
        ollama_base_url_override=args.ollama_base_url,
    )
    log.info(f"main: AI config: provider={ai_config.provider}, model={ai_config.model}")

    previous_adjustments = None
    if args.previous_adjustments:
        try:
            previous_adjustments = json.loads(args.previous_adjustments)
            log.info("Loaded previous adjustments for iterative refinement")
        except json.JSONDecodeError as e:
            print(
                f"Error: Invalid JSON in --previous-adjustments: {e}", file=sys.stderr
            )
            sys.exit(1)

    config = Config(
        provider=ai_config.provider,
        model=ai_config.model,
        max_retries=args.max_retries,
        intensity=max(0.0, min(2.0, args.intensity)),
        output_dir=args.output_dir,
        original_dir=args.original_dir,
        api_key=ai_config.api_key,
        base_url=ai_config.base_url,
        ollama_base_url=ai_config.ollama_base_url,
        extra_prompt=args.extra_prompt,
        skip_vision_check=args.skip_vision_check,
    )

    analyzer = WorkflowAnalyzer(config)
    progress_callback = None if args.quiet else print_progress

    if args.image:
        if not args.image.exists():
            print(f"Error: Image not found: {args.image}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Analyzing image: {args.image}")

        result = analyzer.analyze_single_image(
            args.image,
            progress_callback=progress_callback,
            previous_adjustments=previous_adjustments,
        )

        batch_result = BatchResult(
            total_images=1,
            processed=1 if result.success else 0,
            skipped=0,
            errors=0 if result.success else 1,
            total_tokens=result.api_tokens_used,
            images=[result],
        )

    elif args.images:
        if not args.quiet:
            print(f"Analyzing {len(args.images)} images...")

        results = []
        for i, img_path in enumerate(args.images):
            if progress_callback:
                progress_callback("analyzing", i + 1, len(args.images), img_path.name)
            result = analyzer.analyze_single_image(
                img_path,
                progress_callback=None,
                previous_adjustments=previous_adjustments,
            )
            results.append(result)

        batch_result = BatchResult(
            total_images=len(results),
            processed=sum(1 for r in results if r.success),
            skipped=0,
            errors=sum(1 for r in results if not r.success),
            total_tokens=sum(r.api_tokens_used for r in results),
            images=results,
        )

    elif args.from_okay:
        if not args.from_okay.exists():
            print(f"Error: okay.txt not found: {args.from_okay}", file=sys.stderr)
            sys.exit(1)

        group_dir = args.from_okay.parent
        with open(args.from_okay, "r") as f:
            filenames = [line.strip() for line in f if line.strip()]

        if not args.quiet:
            print(f"Processing {len(filenames)} images from {args.from_okay}")

        results = []
        for i, filename in enumerate(filenames):
            image_path = group_dir / filename
            if progress_callback:
                progress_callback("analyzing", i + 1, len(filenames), filename)
            result = analyzer.analyze_single_image(
                image_path,
                group_dir.name,
                progress_callback=None,
                previous_adjustments=previous_adjustments,
            )
            results.append(result)

        batch_result = BatchResult(
            total_images=len(results),
            processed=sum(1 for r in results if r.success),
            skipped=0,
            errors=sum(1 for r in results if not r.success),
            total_tokens=sum(r.api_tokens_used for r in results),
            images=results,
        )

    elif args.group:
        base_dir = args.input or analyzer.DEFAULT_PREVIEW_DIR
        group_dir = None

        for gd in analyzer.find_all_group_folders(base_dir):
            if gd.name == args.group:
                group_dir = gd
                break

        if not group_dir:
            print(f"Error: Group not found: {args.group}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Processing group: {args.group}")

        group_results = analyzer.process_group(group_dir, progress_callback)

        batch_result = BatchResult(
            total_images=len(group_results),
            processed=sum(1 for r in group_results if r.success),
            skipped=0,
            errors=sum(1 for r in group_results if not r.success),
            total_tokens=sum(r.api_tokens_used for r in group_results),
            images=group_results,
        )

    else:
        input_dir = args.input or analyzer.DEFAULT_PREVIEW_DIR

        if not input_dir.exists():
            print(f"Error: Directory not found: {input_dir}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Processing groups in: {input_dir}")
            print()

        batch_result = analyzer.process_all_groups(input_dir, progress_callback)

    if not args.quiet:
        print()
        print()
        print("AI workflow analysis complete:")
        print(f"  Total images: {batch_result.total_images}")
        print(f"  Processed: {batch_result.processed}")
        print(f"  Errors: {batch_result.errors}")

        if batch_result.images and batch_result.processed > 0:
            print()
            print("Sample adjustments (first 3):")
            for img in batch_result.images[:3]:
                if img.success:
                    src = "RAW" if img.used_original else "preview"
                    print(f"  {img.filename} (from {src}):")
                    if "exposure" in img.adjustments:
                        print(
                            f"    exposure: {img.adjustments['exposure'].get('exposure', 0):.2f} EV"
                        )
                    if "filmicrgb" in img.adjustments:
                        filmic = img.adjustments["filmicrgb"]
                        print(f"    filmic: contrast={filmic.get('contrast', 1):.2f}")
                    if "channelmixerrgb" in img.adjustments:
                        cm = img.adjustments["channelmixerrgb"]
                        print(f"    white balance: {cm.get('temperature', 5003)}K")

    if args.output_dir and batch_result.images:
        for img in batch_result.images:
            if img.success:
                img_path = Path(img.path)
                output_path = args.output_dir / f"{img_path.stem}_adjustments.json"
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with open(output_path, "w") as f:
                    json.dump(
                        {
                            "image": img.path,
                            "filename": img.filename,
                            "used_original": img.used_original,
                            "original_path": img.original_path,
                            "analysis": img.analysis,
                            "adjustments": img.adjustments,
                        },
                        f,
                        indent=2,
                    )
        if not args.quiet:
            print(f"\nAdjustments saved to: {args.output_dir}")

    if args.report:
        report_path = generate_report(batch_result.images, args.report)
        if not args.quiet:
            print(f"Report saved to: {report_path}")

    if args.json:
        print(json.dumps(batch_result.to_dict(), indent=2))

    if batch_result.errors > 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
