#!/usr/bin/env python3
"""
AI Photo Scoring

Use LangChain with vision-capable LLMs to score photos in groups.
Each photo is scored on a 1-10 scale across 6 categories.

Usage:
    python ai_find_good_ones.py --all
    python ai_find_good_ones.py --group group_001_morning_light
    python ai_find_good_ones.py --input ~/Pictures/Spectra/previews/
    python ai_find_good_ones.py --all --re-evaluate

Examples:
    # Score all photos in all groups
    python ai_find_good_ones.py --all

    # Score photos in a specific group
    python ai_find_good_ones.py --group "group_001_morning_light"

    # Re-evaluate photos that already have scores
    python ai_find_good_ones.py --all --re-evaluate

    # Use a specific model
    python ai_find_good_ones.py --all --model gpt-4o-mini

    # Use Ollama locally
    python ai_find_good_ones.py --all --provider ollama --model llava
"""

import argparse
import base64
import json
import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from langchain_core.messages import HumanMessage
from langchain_core.output_parsers import PydanticOutputParser

from llm import PhotoScore, get_llm, LLMConfig, ProviderType
from config import get_config

LOG_FILE = "/tmp/spectra_ai_find_good_ones.log"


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


SCORING_PROMPT_TEMPLATE = """You are a professional photo critic. Score this photo on a scale of 1-10 for each category.

SCORING SCALE (1 = Catastrophic Failure, 10 = World-Class Masterpiece):

1. COMPOSITION & POSING (15% weight)
   - 1-3: Cluttered background, tilted horizons, no focal point, awkward pose, amputated limbs
   - 4-6: Subject visible but rigid, standard/safe pose, hands not posed
   - 7-8: Strong leading lines/framing, effective negative space, dynamic pose, gestures guide eye
   - 9-10: Masterful arrangement, pose and gesture ARE the composition

2. LIGHTING & EXPOSURE (15% weight)
   - 1-3: Blown highlights, crushed blacks, harsh shadows, raccoon eyes
   - 4-6: Properly exposed but flat, no mood, no separation
   - 7-8: Light creates mood, catchlights visible, light sculpts face
   - 9-10: Painterly light, perfect dynamic range, lighting defines character

3. FOCUS, SHARPNESS & TIMING (10% weight)
   - 1-3: Motion blur, missed focus, subject blinked, excessive noise
   - 4-6: In focus, acceptable sharpness, minor timing issues
   - 7-8: Tack-sharp focus, intentional DOF, perfect timing
   - 9-10: Flawless execution, captured micro-expression perfectly

4. COLOR & TONE (10% weight)
   - 1-3: Wrong white balance, clashing colors, unnatural skin tones
   - 4-6: Natural colors, correct white balance, no artistic style
   - 7-8: Intentional color grading, harmonious palette, luminous skin
   - 9-10: Color is art, perfect skin tones in difficult lighting

5. STORYTELLING, EMOTION & EXPRESSION (30% weight)
   - 1-3: No purpose, dead eyes, fake smile, expression mismatch
   - 4-6: Clear subject, generic moment, no connection
   - 7-8: Genuine moment, visible emotion, viewer connection
   - 9-10: Stops viewer, visceral reaction, soul visible, movie still quality

6. CREATIVITY & ORIGINALITY (20% weight)
   - 1-3: Cliche, standard eye-level snapshot, stock photo look
   - 4-6: Technically correct but conventional
   - 7-8: Unique angle/style, fresh take, personality shows
   - 9-10: Never-before-seen perspective, defines character

OVERALL SCORE = (Composition × 0.15) + (Lighting × 0.15) + (Focus × 0.10) + (Color × 0.10) + (Story × 0.30) + (Creativity × 0.20)

Filename: {filename}

{format_instructions}"""


@dataclass
class Config:
    model: str = "gpt-4o"
    provider: str = "openai"
    max_retries: int = 3
    base_delay: float = 1.0
    re_evaluate: bool = False
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    ollama_base_url: Optional[str] = None
    skip_vision_check: bool = False


@dataclass
class GroupScoringResult:
    group_name: str
    group_path: Path
    total_photos: int = 0
    scores: list[PhotoScore] = field(default_factory=list)
    scored_count: int = 0
    skipped_count: int = 0
    error_count: int = 0
    success: bool = False
    message: str = ""

    def to_dict(self) -> dict:
        return {
            "group_name": self.group_name,
            "group_path": str(self.group_path),
            "total_photos": self.total_photos,
            "scores": [s.to_dict() for s in self.scores],
            "scored_count": self.scored_count,
            "skipped_count": self.skipped_count,
            "error_count": self.error_count,
            "success": self.success,
            "message": self.message,
        }


@dataclass
class BatchScoringResult:
    total_photos: int = 0
    scored: int = 0
    skipped: int = 0
    errors: int = 0
    groups: list[GroupScoringResult] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_photos": self.total_photos,
            "scored": self.scored,
            "skipped": self.skipped,
            "errors": self.errors,
            "groups": [g.to_dict() for g in self.groups],
        }


def encode_image(image_path: Path) -> str:
    with open(image_path, "rb") as f:
        return base64.standard_b64encode(f.read()).decode("utf-8")


def find_image_files(group_dir: Path) -> list[Path]:
    exclude_patterns = {"all.jpg", "okay.txt", "ai_reasoning.txt"}
    image_extensions = {".jpg", ".jpeg", ".png", ".webp"}

    images = []
    for f in group_dir.iterdir():
        if (
            f.is_file()
            and f.suffix.lower() in image_extensions
            and f.name not in exclude_patterns
            and not f.name.endswith("_score.json")
        ):
            images.append(f)

    return sorted(images, key=lambda x: x.name)


def get_score_path(image_path: Path) -> Path:
    return image_path.parent / f"{image_path.stem}_score.json"


def has_existing_score(image_path: Path) -> bool:
    return get_score_path(image_path).exists()


def load_existing_score(image_path: Path) -> Optional[PhotoScore]:
    score_path = get_score_path(image_path)
    if not score_path.exists():
        return None
    try:
        with open(score_path, "r") as f:
            data = json.load(f)
        return PhotoScore.from_dict(data)
    except (json.JSONDecodeError, KeyError) as e:
        log.warning(f"Failed to load score from {score_path}: {e}")
        return None


def save_score(score: PhotoScore, image_path: Path) -> None:
    score_path = get_score_path(image_path)
    with open(score_path, "w") as f:
        json.dump(score.to_dict(), f, indent=2)
    log.debug(f"save_score: Saved score to {score_path}")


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


def score_single_photo(llm, image_path: Path, config: Config) -> Optional[PhotoScore]:
    log.debug(f"score_single_photo: Scoring {image_path.name}")

    image_base64 = encode_image(image_path)
    image_url = f"data:image/jpeg;base64,{image_base64}"

    parser = PydanticOutputParser(pydantic_object=PhotoScore)

    prompt = SCORING_PROMPT_TEMPLATE.format(
        filename=image_path.name, format_instructions=parser.get_format_instructions()
    )

    structured_llm = llm.with_structured_output(PhotoScore)

    for attempt in range(config.max_retries):
        try:
            message = HumanMessage(
                content=[
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ]
            )

            result = structured_llm.invoke([message])

            if isinstance(result, PhotoScore):
                result.filename = image_path.name
                save_score(result, image_path)
                log.info(
                    f"score_single_photo: Scored {image_path.name} - Overall: {result.overall:.2f}"
                )
                return result

            if hasattr(result, "content") and result.content:
                data = parse_json_from_response(result.content)
                if data:
                    score = PhotoScore.model_validate(data)
                    score.filename = image_path.name
                    save_score(score, image_path)
                    log.info(
                        f"score_single_photo: Scored {image_path.name} - Overall: {score.overall:.2f}"
                    )
                    return score

            log.warning(
                f"score_single_photo: Empty or invalid response for {image_path.name}, retrying with text mode"
            )

            text_prompt = (
                prompt
                + "\n\nIMPORTANT: Respond with ONLY the JSON object, no markdown formatting, no explanation."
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
                    score = PhotoScore.model_validate(data)
                    score.filename = image_path.name
                    save_score(score, image_path)
                    log.info(
                        f"score_single_photo: Scored {image_path.name} (text fallback) - Overall: {score.overall:.2f}"
                    )
                    return score

            if attempt < config.max_retries - 1:
                log.warning(
                    f"score_single_photo: Retrying {image_path.name} (attempt {attempt + 2}/{config.max_retries})"
                )
                time.sleep(config.base_delay)
                continue
            else:
                log.error(
                    f"score_single_photo: Failed to parse response for {image_path.name}"
                )
                return None

        except Exception as e:
            error_str = str(e).lower()
            if "rate" in error_str or "limit" in error_str:
                if attempt < config.max_retries - 1:
                    delay = config.base_delay * (2**attempt)
                    log.warning(f"Rate limited, retrying in {delay}s...")
                    time.sleep(delay)
                else:
                    log.error(f"score_single_photo: Rate limit exceeded: {e}")
                    return None
            elif attempt < config.max_retries - 1:
                log.warning(f"API error, retrying: {e}")
                time.sleep(config.base_delay)
            else:
                log.error(f"score_single_photo: Error scoring {image_path.name}: {e}")
                return None

    return None


class AIScorer:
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
        ungrouped_dir = base_dir / "ungrouped"
        if ungrouped_dir.is_dir():
            groups.append(ungrouped_dir)
        return sorted(groups, key=lambda p: p.name)

    def score_photo(self, image_path: Path) -> Optional[PhotoScore]:
        log.info(f"score_photo: Scoring {image_path.name}")

        if not self.config.re_evaluate and has_existing_score(image_path):
            log.debug(f"score_photo: Skipping {image_path.name} - score already exists")
            return load_existing_score(image_path)

        try:
            llm = self._get_llm()
            return score_single_photo(llm, image_path, self.config)
        except Exception as e:
            log.error(f"score_photo: Error scoring {image_path.name}: {e}")
            return None

    def score_photos_in_group(
        self,
        group_dir: Path,
        progress_callback: Optional[Callable[[str, int, int, str], None]] = None,
    ) -> GroupScoringResult:
        log.info(f"score_photos_in_group: Scoring photos in {group_dir.name}")
        result = GroupScoringResult(group_name=group_dir.name, group_path=group_dir)

        image_files = find_image_files(group_dir)
        if not image_files:
            log.warning(f"score_photos_in_group: No images found in {group_dir.name}")
            result.message = "no images found"
            return result

        result.total_photos = len(image_files)

        for i, image_path in enumerate(image_files):
            if progress_callback:
                progress_callback("scoring", i + 1, len(image_files), image_path.name)

            if not self.config.re_evaluate and has_existing_score(image_path):
                existing = load_existing_score(image_path)
                if existing:
                    result.scores.append(existing)
                    result.skipped_count += 1
                    log.debug(
                        f"score_photos_in_group: Skipped {image_path.name} (existing score)"
                    )
                    continue

            score = self.score_photo(image_path)
            if score:
                result.scores.append(score)
                result.scored_count += 1
            else:
                result.error_count += 1
                log.warning(f"score_photos_in_group: Failed to score {image_path.name}")

        result.success = result.scored_count > 0 or result.skipped_count > 0
        result.message = f"scored {result.scored_count}, skipped {result.skipped_count}, errors {result.error_count}"
        log.info(f"score_photos_in_group: Complete - {result.message}")
        return result

    def score_all_groups(
        self,
        base_dir: Path,
        progress_callback: Optional[Callable[[str, int, int, str], None]] = None,
    ) -> BatchScoringResult:
        log.info(f"score_all_groups: Starting for {base_dir}")
        result = BatchScoringResult()

        group_dirs = self.find_all_group_folders(base_dir)
        log.info(f"score_all_groups: Found {len(group_dirs)} groups")

        if not group_dirs:
            log.warning("score_all_groups: No groups found")
            return result

        for i, group_dir in enumerate(group_dirs):
            if progress_callback:
                progress_callback("group", i + 1, len(group_dirs), group_dir.name)

            group_result = self.score_photos_in_group(group_dir, progress_callback)
            result.groups.append(group_result)
            result.scored += group_result.scored_count
            result.skipped += group_result.skipped_count
            result.errors += group_result.error_count
            result.total_photos += (
                group_result.scored_count
                + group_result.skipped_count
                + group_result.error_count
            )

        return result


def print_progress(stage: str, current: int, total: int, detail: str):
    if stage == "group":
        print(f"\r[Processing group] {current}/{total} - {detail}", end="")
    else:
        print(f"\r[Scoring] {current}/{total} - {detail}", end="")


def main():
    parser = argparse.ArgumentParser(
        description="Score photos using AI analysis",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --all
  %(prog)s --group "group_001_morning_light"
  %(prog)s --input ~/Pictures/Spectra/previews/
  %(prog)s --all --re-evaluate
  %(prog)s --all --model gpt-4o-mini
  %(prog)s --all --provider ollama --model llava
        """,
    )

    parser.add_argument(
        "--all",
        "-a",
        action="store_true",
        help="Score all photos in all groups",
    )

    parser.add_argument(
        "--group", "-g", type=str, help="Score photos in a specific group"
    )

    parser.add_argument(
        "--input", "-i", type=Path, help="Input directory containing group folders"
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
        "--max-retries",
        type=int,
        default=3,
        help="Max retries on API errors (default: 3)",
    )

    parser.add_argument(
        "--re-evaluate",
        action="store_true",
        help="Re-evaluate photos that already have scores",
    )

    parser.add_argument(
        "--report", "-r", type=Path, help="Output report file path (JSON)"
    )

    parser.add_argument("--json", action="store_true", help="Output results as JSON")

    parser.add_argument(
        "--quiet", "-q", action="store_true", help="Suppress progress output"
    )

    parser.add_argument(
        "--skip-vision-check",
        action="store_true",
        help="Skip vision capability check for custom models",
    )

    args = parser.parse_args()

    log.info("=" * 60)
    log.info("main: Starting ai_find_good_ones.py")
    log.info(f"main: Arguments: {vars(args)}")

    if args.all and args.group:
        log.error("main: Invalid arguments - both --all and --group specified")
        parser.error("Specify either --all or --group, not both")

    if not args.all and not args.group and not args.input:
        log.error("main: Invalid arguments - must specify --all, --group, or --input")
        parser.error("Specify --all, --group, or --input")

    ai_config = get_config(
        provider_override=args.provider,
        api_key_override=args.api_key,
        base_url_override=args.base_url,
        model_override=args.model,
        ollama_base_url_override=args.ollama_base_url,
    )
    log.info(f"main: AI config: provider={ai_config.provider}, model={ai_config.model}")

    config = Config(
        provider=ai_config.provider,
        model=ai_config.model,
        max_retries=args.max_retries,
        re_evaluate=args.re_evaluate,
        api_key=ai_config.api_key,
        base_url=ai_config.base_url,
        ollama_base_url=ai_config.ollama_base_url,
        skip_vision_check=args.skip_vision_check,
    )

    scorer = AIScorer(config)
    progress_callback = None if args.quiet else print_progress

    if args.group:
        log.info(f"main: Scoring single group: {args.group}")
        base_dir = args.input or scorer.DEFAULT_PREVIEW_DIR
        group_dir = None

        for gd in scorer.find_all_group_folders(base_dir):
            if gd.name == args.group:
                group_dir = gd
                break

        if not group_dir:
            log.error(f"main: Group not found: {args.group}")
            print(f"Error: Group not found: {args.group}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Scoring photos in group: {args.group}")

        group_result = scorer.score_photos_in_group(group_dir, progress_callback)

        if not args.quiet:
            print()
            print(f"Scoring complete: {group_result.message}")
            if group_result.scores:
                print("\nTop scores:")
                sorted_scores = sorted(
                    group_result.scores, key=lambda s: s.overall, reverse=True
                )[:5]
                for s in sorted_scores:
                    print(f"  {Path(s.filename).name}: {s.overall:.2f}")

        result_data = group_result.to_dict()
    else:
        log.info("main: Scoring all groups")
        input_dir = args.input or scorer.DEFAULT_PREVIEW_DIR

        if not input_dir.exists():
            log.error(f"main: Directory not found: {input_dir}")
            print(f"Error: Directory not found: {input_dir}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Scoring photos in: {input_dir}")
            print()

        batch_result = scorer.score_all_groups(input_dir, progress_callback)

        if not args.quiet:
            print()
            print(
                f"Scoring complete: {batch_result.scored} scored, {batch_result.skipped} skipped, {batch_result.errors} errors"
            )

            all_scores = []
            for g in batch_result.groups:
                all_scores.extend(g.scores)

            if all_scores:
                print("\nTop scores:")
                sorted_scores = sorted(
                    all_scores, key=lambda s: s.overall, reverse=True
                )[:10]
                for s in sorted_scores:
                    print(f"  {Path(s.filename).name}: {s.overall:.2f}")

        result_data = batch_result.to_dict()

    if args.report:
        log.info(f"main: Writing report to {args.report}")
        with open(args.report, "w") as f:
            json.dump(result_data, f, indent=2)
        if not args.quiet:
            print(f"\nReport saved to: {args.report}")

    if args.json:
        print(json.dumps(result_data, indent=2))

    log.info("main: Completed successfully")
    sys.exit(0)


if __name__ == "__main__":
    main()
