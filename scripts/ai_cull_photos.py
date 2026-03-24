#!/usr/bin/env python3
"""
AI Culling Photo (Score-Based)

Rate photos in Darktable based on AI scores from ai_find_good_ones.py.
Reads existing `_score.json` files and converts overall scores to
star ratings (0-4, with 5 reserved for manual sorting).

Percentile-Based Rating Distribution:
    - 4 stars: Top 10% of scores (Excellent)
    - 3 stars: 70th-90th percentile (Good)
    - 2 stars: 40th-70th percentile (Acceptable)
    - 1 star: 20th-40th percentile (Below Average)
    - 0 stars: Bottom 20% (Poor)
    - 5 stars: Reserved for manual final sorting

Usage:
    python ai_cull_photos.py --all
    python ai_cull_photos.py --group group_001_morning_light
    python ai_cull_photos.py --image path/to/image.jpg
    python ai_cull_photos.py --input ~/Pictures/Spectra/previews/
    python ai_cull_photos.py --output ratings.json

Examples:
    # Process all photos with score files from all groups
    python ai_cull_photos.py --all

    # Process a specific group
    python ai_cull_photos.py --group "group_001"

    # Rate a single image (uses fixed thresholds since no batch)
    python ai_cull_photos.py --image preview.jpg

    # Skip photos without score files
    python ai_cull_photos.py --all --skip-unrated

    # Save reports to a directory
    python ai_cull_photos.py --all --report-dir ./reports/
"""

import argparse
import csv
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

LOG_FILE = "/tmp/spectra_ai_cull_photos.log"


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


@dataclass
class PhotoScore:
    filename: str
    composition: float
    lighting: float
    focus: float
    color: float
    story: float
    creativity: float
    overall: float
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "filename": self.filename,
            "composition": self.composition,
            "lighting": self.lighting,
            "focus": self.focus,
            "color": self.color,
            "story": self.story,
            "creativity": self.creativity,
            "overall": self.overall,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PhotoScore":
        composition = float(data["composition"])
        lighting = float(data["lighting"])
        focus = float(data["focus"])
        color = float(data["color"])
        story = float(data["story"])
        creativity = float(data["creativity"])
        overall = (
            (composition * 0.15)
            + (lighting * 0.15)
            + (focus * 0.10)
            + (color * 0.10)
            + (story * 0.30)
            + (creativity * 0.20)
        )
        return cls(
            filename=data["filename"],
            composition=composition,
            lighting=lighting,
            focus=focus,
            color=color,
            story=story,
            creativity=creativity,
            overall=overall,
            notes=data.get("notes", ""),
        )


RATING_CRITERIA = {
    5: "Final Pick: Reserved for manual final sorting",
    4: "Excellent: Top 10% of scores",
    3: "Good: Next 20% of scores (70th-90th percentile)",
    2: "Acceptable: Next 30% of scores (40th-70th percentile)",
    1: "Below Average: Next 20% of scores (20th-40th percentile)",
    0: "Poor: Bottom 20% of scores",
}

RATING_PERCENTILES = [
    (0.90, 4),
    (0.70, 3),
    (0.40, 2),
    (0.20, 1),
    (0.00, 0),
]


def calculate_percentile_thresholds(scores: list[float]) -> dict[int, float]:
    if not scores:
        return {rating: 0.0 for _, rating in RATING_PERCENTILES}
    sorted_scores = sorted(scores)
    n = len(sorted_scores)
    thresholds = {}
    for percentile, rating in RATING_PERCENTILES:
        idx = min(int(n * percentile), n - 1)
        thresholds[rating] = sorted_scores[idx]
    return thresholds


def score_to_rating_percentile(overall: float, thresholds: dict[int, float]) -> int:
    for threshold, rating in RATING_PERCENTILES:
        if overall >= thresholds[rating]:
            return rating
    return 0


def get_score_path(image_path: Path) -> Path:
    return image_path.parent / f"{image_path.stem}_score.json"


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


@dataclass
class Config:
    skip_unrated: bool = False


@dataclass
class ImageResult:
    path: str
    group: str
    filename: str
    rating: int = 0
    reasoning: str = ""
    score: Optional[PhotoScore] = None
    success: bool = False
    message: str = ""


@dataclass
class BatchResult:
    total_images: int = 0
    processed: int = 0
    skipped: int = 0
    unrated: int = 0
    errors: int = 0
    images: list[ImageResult] = field(default_factory=list)
    rating_distribution: dict[int, int] = field(
        default_factory=lambda: {i: 0 for i in range(6)}
    )

    def to_dict(self) -> dict:
        return {
            "total_images": self.total_images,
            "processed": self.processed,
            "skipped": self.skipped,
            "unrated": self.unrated,
            "errors": self.errors,
            "rating_distribution": self.rating_distribution,
            "images": [
                {
                    "path": img.path,
                    "group": img.group,
                    "filename": img.filename,
                    "rating": img.rating,
                    "reasoning": img.reasoning,
                    "success": img.success,
                    "message": img.message,
                    "score": img.score.to_dict() if img.score else None,
                }
                for img in self.images
            ],
        }


def format_score_breakdown(score: PhotoScore) -> str:
    parts = [
        f"Composition: {score.composition:.1f}",
        f"Lighting: {score.lighting:.1f}",
        f"Focus: {score.focus:.1f}",
        f"Color: {score.color:.1f}",
        f"Story: {score.story:.1f}",
        f"Creativity: {score.creativity:.1f}",
        f"Overall: {score.overall:.2f}",
    ]
    if score.notes:
        parts.append(f"Notes: {score.notes}")
    return " | ".join(parts)


def generate_reports(results: list[ImageResult], output_dir: Path) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    json_path = output_dir / f"culling_report_{timestamp}.json"
    sorted_results = sorted(results, key=lambda x: x.rating, reverse=True)

    distribution = {i: 0 for i in range(6)}
    for r in results:
        distribution[r.rating] += 1

    report = {
        "timestamp": timestamp,
        "total_images": len(results),
        "rating_distribution": distribution,
        "images": [
            {
                "path": img.path,
                "group": img.group,
                "filename": img.filename,
                "rating": img.rating,
                "reasoning": img.reasoning,
                "score": img.score.to_dict() if img.score else None,
            }
            for img in sorted_results
        ],
    }
    with open(json_path, "w") as f:
        json.dump(report, f, indent=2)

    csv_path = output_dir / f"culling_report_{timestamp}.csv"
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "path",
                "group",
                "filename",
                "rating",
                "overall_score",
                "reasoning",
            ],
        )
        writer.writeheader()
        for img in sorted_results:
            writer.writerow(
                {
                    "path": img.path,
                    "group": img.group,
                    "filename": img.filename,
                    "rating": img.rating,
                    "overall_score": img.score.overall if img.score else 0,
                    "reasoning": img.reasoning,
                }
            )

    return json_path, csv_path


def auto_reject(results: list[ImageResult], threshold: int = 0) -> list[ImageResult]:
    return [r for r in results if r.rating <= threshold]


class ScoreBasedCuller:
    DEFAULT_PREVIEW_DIR = Path.home() / "Pictures" / "Spectra" / "previews"

    def __init__(self, config: Optional[Config] = None):
        self.config = config or Config()

    def find_all_group_folders(self, base_dir: Path) -> list[Path]:
        groups = []
        for group_dir in base_dir.rglob("group_*"):
            if group_dir.is_dir():
                groups.append(group_dir)
        for ungrouped_dir in base_dir.rglob("ungrouped"):
            if ungrouped_dir.is_dir():
                groups.append(ungrouped_dir)
        return sorted(groups, key=lambda p: p.name)

    def rate_image(
        self,
        image_path: Path,
        group_name: str = "",
        thresholds: Optional[dict[int, float]] = None,
    ) -> ImageResult:
        result = ImageResult(
            path=str(image_path),
            group=group_name,
            filename=image_path.name,
        )

        if not image_path.exists():
            result.message = "file not found"
            return result

        score = load_existing_score(image_path)

        if score is None:
            if self.config.skip_unrated:
                result.message = "skipped (no score file)"
                result.success = False
                return result
            else:
                result.rating = 0
                result.reasoning = "No score file found"
                result.message = "rated 0/5 (no score file)"
                result.success = True
                return result

        result.score = score
        if thresholds:
            result.rating = score_to_rating_percentile(score.overall, thresholds)
        else:
            result.rating = 0
        result.reasoning = format_score_breakdown(score)
        result.success = True
        result.message = f"rated {result.rating}/5 (overall: {score.overall:.2f})"

        return result

    def process_group(
        self, group_dir: Path, thresholds: Optional[dict[int, float]] = None
    ) -> list[ImageResult]:
        results = []
        for score_file in sorted(group_dir.glob("*_score.json")):
            image_filename = score_file.stem.replace("_score", "") + ".jpg"
            image_path = group_dir / image_filename
            if image_path.exists():
                result = self.rate_image(image_path, group_dir.name, thresholds)
                results.append(result)
        return results

    def process_all_groups(self, base_dir: Path) -> BatchResult:
        result = BatchResult()

        group_dirs = self.find_all_group_folders(base_dir)

        all_scores: list[float] = []
        for group_dir in group_dirs:
            for score_file in group_dir.glob("*_score.json"):
                image_filename = score_file.stem.replace("_score", "") + ".jpg"
                image_path = group_dir / image_filename
                if image_path.exists():
                    score = load_existing_score(image_path)
                    if score:
                        all_scores.append(score.overall)
                result.total_images += 1

        if result.total_images == 0:
            return result

        thresholds = calculate_percentile_thresholds(all_scores)

        all_images: list[ImageResult] = []
        for group_dir in group_dirs:
            group_results = self.process_group(group_dir, thresholds)
            all_images.extend(group_results)

            for img in group_results:
                if img.message == "skipped (no score file)":
                    result.skipped += 1
                elif img.success:
                    result.processed += 1
                    result.rating_distribution[img.rating] += 1
                else:
                    result.errors += 1

        result.images = all_images
        return result


def print_progress(stage: str, current: int, total: int, detail: str):
    if stage == "rating":
        print(f"\r[Rating] {current}/{total} - {detail}", end="")


def main():
    parser = argparse.ArgumentParser(
        description="Rate photos based on AI scores from ai_find_good_ones.py",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --all
  %(prog)s --group "group_001_morning_light"
  %(prog)s --image preview.jpg
  %(prog)s --input ~/Pictures/Spectra/previews/
  %(prog)s --all --skip-unrated
  %(prog)s --all --report-dir ./reports/

Percentile-Based Rating Distribution:
  Top 10%:       4 stars (Excellent)
  70th-90th:     3 stars (Good)
  40th-70th:     2 stars (Acceptable)
  20th-40th:     1 star (Below Average)
  Bottom 20%:    0 stars (Poor)
  5 stars:       Reserved for manual final sorting
        """,
    )

    parser.add_argument(
        "--all",
        "-a",
        action="store_true",
        help="Process all photos with score files from all groups",
    )

    parser.add_argument(
        "--group", "-g", type=str, help="Process photos from a specific group"
    )

    parser.add_argument("--image", type=Path, help="Rate a single image")

    parser.add_argument(
        "--input", "-i", type=Path, help="Input directory containing group folders"
    )

    parser.add_argument(
        "--output", "-o", type=Path, help="Output JSON file for ratings"
    )

    parser.add_argument(
        "--report-dir",
        type=Path,
        help="Directory to save culling reports (JSON and CSV)",
    )

    parser.add_argument(
        "--skip-unrated",
        action="store_true",
        help="Skip photos without score files",
    )

    parser.add_argument(
        "--reject-threshold",
        type=int,
        default=0,
        help="Auto-reject images with rating <= threshold (default: 0)",
    )

    parser.add_argument("--json", action="store_true", help="Output results as JSON")

    parser.add_argument(
        "--quiet", "-q", action="store_true", help="Suppress progress output"
    )

    args = parser.parse_args()

    if sum([args.all, args.group is not None, args.image is not None]) > 1:
        parser.error("Specify only one of --all, --group, or --image")

    if not args.all and not args.group and not args.image:
        parser.error("Specify --all, --group, or --image")

    config = Config(skip_unrated=args.skip_unrated)

    culler = ScoreBasedCuller(config)

    if args.image:
        if not args.image.exists():
            print(f"Error: Image not found: {args.image}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Rating image: {args.image}")

        result = culler.rate_image(args.image)

        batch_result = BatchResult(
            total_images=1,
            processed=1 if result.success else 0,
            skipped=1 if "skipped" in result.message else 0,
            unrated=0,
            errors=0 if result.success or "skipped" in result.message else 1,
            images=[result],
        )
        if result.success:
            batch_result.rating_distribution[result.rating] = 1

    elif args.group:
        base_dir = args.input or culler.DEFAULT_PREVIEW_DIR
        group_dir = None

        for gd in culler.find_all_group_folders(base_dir):
            if gd.name == args.group:
                group_dir = gd
                break

        if not group_dir:
            print(f"Error: Group not found: {args.group}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Processing group: {args.group}")

        group_scores: list[float] = []
        for score_file in group_dir.glob("*_score.json"):
            image_filename = score_file.stem.replace("_score", "") + ".jpg"
            image_path = group_dir / image_filename
            if image_path.exists():
                score = load_existing_score(image_path)
                if score:
                    group_scores.append(score.overall)

        thresholds = calculate_percentile_thresholds(group_scores)

        group_results = culler.process_group(group_dir, thresholds)

        batch_result = BatchResult(
            total_images=len(group_results),
            processed=sum(1 for r in group_results if r.success),
            skipped=sum(1 for r in group_results if "skipped" in r.message),
            unrated=sum(1 for r in group_results if r.rating == 0 and r.success),
            errors=sum(
                1 for r in group_results if not r.success and "skipped" not in r.message
            ),
            images=group_results,
        )
        for r in group_results:
            if r.success:
                batch_result.rating_distribution[r.rating] += 1

    else:
        input_dir = args.input or culler.DEFAULT_PREVIEW_DIR

        if not input_dir.exists():
            print(f"Error: Directory not found: {input_dir}", file=sys.stderr)
            sys.exit(1)

        if not args.quiet:
            print(f"Processing groups in: {input_dir}")
            print()

        batch_result = culler.process_all_groups(input_dir)

    if not args.quiet:
        print()
        print()
        print("Score-based photo culling complete:")
        print(f"  Total images: {batch_result.total_images}")
        print(f"  Processed: {batch_result.processed}")
        print(f"  Skipped (no score): {batch_result.skipped}")
        print(f"  Errors: {batch_result.errors}")
        print()
        print("Rating distribution:")
        for stars in range(5, -1, -1):
            count = batch_result.rating_distribution[stars]
            label = RATING_CRITERIA[stars].split(":")[0]
            print(f"  {stars} stars ({label}): {count}")

        if batch_result.images:
            print()
            print("Top rated images:")
            sorted_images = sorted(
                [img for img in batch_result.images if img.success],
                key=lambda x: x.rating,
                reverse=True,
            )
            for img in sorted_images[:10]:
                print(f"  {img.rating}/5: {img.filename} ({img.group})")
                if img.score:
                    print(f"      Overall: {img.score.overall:.2f}")

    report = batch_result.to_dict()

    if args.output:
        with open(args.output, "w") as f:
            json.dump(report, f, indent=2)
        if not args.quiet:
            print(f"\nRatings saved to: {args.output}")

        lua_output_path = str(args.output).replace(".json", "_lua.txt")
        with open(lua_output_path, "w") as f:
            for img in batch_result.images:
                if img.success:
                    f.write(f"{img.filename}|{img.rating}\n")

    if args.report_dir:
        json_path, csv_path = generate_reports(batch_result.images, args.report_dir)
        if not args.quiet:
            print(f"\nReports saved to:")
            print(f"  JSON: {json_path}")
            print(f"  CSV: {csv_path}")

    if args.json:
        print(json.dumps(report, indent=2))

    if args.reject_threshold >= 0:
        rejected = auto_reject(batch_result.images, args.reject_threshold)
        if rejected and not args.quiet:
            print(f"\nImages to reject (rating <= {args.reject_threshold}):")
            for img in rejected:
                print(f"  {img.path}")

    if batch_result.errors > 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
