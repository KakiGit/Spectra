#!/usr/bin/env python3
"""
Create Before/After Comparison Images

Generate side-by-side comparison images for workflow adjustments.

Usage:
    python create_comparison.py --original image.jpg --adjusted adjusted.jpg --output comparison.jpg
    python create_comparison.py --dir ./adjustments/ --output-dir ./comparisons/
"""

import argparse
from pathlib import Path
from typing import Optional

try:
    from PIL import Image, ImageDraw, ImageFont

    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    Image = None
    ImageDraw = None
    ImageFont = None


def create_comparison(
    original_path: Path,
    adjusted_path: Path,
    output_path: Path,
    label_original: str = "Original",
    label_adjusted: str = "Adjusted",
) -> bool:
    if not PIL_AVAILABLE:
        print("Error: Pillow package not installed. Install with: pip install Pillow")
        return False

    if not original_path.exists():
        print(f"Error: Original image not found: {original_path}")
        return False

    if not adjusted_path.exists():
        print(f"Error: Adjusted image not found: {adjusted_path}")
        return False

    try:
        original = Image.open(original_path)
        adjusted = Image.open(adjusted_path)

        max_height = max(original.height, adjusted.height)

        if original.height != max_height:
            ratio = max_height / original.height
            new_width = int(original.width * ratio)
            original = original.resize(
                (new_width, max_height), Image.Resampling.LANCZOS
            )

        if adjusted.height != max_height:
            ratio = max_height / adjusted.height
            new_width = int(adjusted.width * ratio)
            adjusted = adjusted.resize(
                (new_width, max_height), Image.Resampling.LANCZOS
            )

        padding = 20
        label_height = 30
        total_width = original.width + adjusted.width + padding * 3
        total_height = max_height + label_height + padding * 2

        comparison = Image.new("RGB", (total_width, total_height), (40, 40, 40))

        comparison.paste(original, (padding, label_height + padding))
        comparison.paste(
            adjusted, (original.width + padding * 2, label_height + padding)
        )

        draw = ImageDraw.Draw(comparison)

        try:
            font = ImageFont.truetype(
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 16
            )
        except Exception:
            font = ImageFont.load_default()

        draw.text((padding + 5, 5), label_original, fill=(255, 255, 255), font=font)
        draw.text(
            (original.width + padding * 2 + 5, 5),
            label_adjusted,
            fill=(255, 255, 255),
            font=font,
        )

        comparison.save(output_path, "JPEG", quality=90)
        return True

    except Exception as e:
        print(f"Error creating comparison: {e}")
        return False


def find_adjustment_pairs(adjustments_dir: Path) -> list[tuple[Path, Path]]:
    pairs = []

    if not adjustments_dir.exists():
        return pairs

    for json_file in adjustments_dir.glob("*_adjustments.json"):
        with open(json_file, "r") as f:
            import json

            data = json.load(f)
            if "image" in data:
                original_path = Path(data["image"])
                adjusted_path = adjustments_dir / f"{original_path.stem}_adjusted.jpg"

                if original_path.exists() and adjusted_path.exists():
                    pairs.append((original_path, adjusted_path))

    return pairs


def main():
    parser = argparse.ArgumentParser(
        description="Create before/after comparison images"
    )

    parser.add_argument("--original", type=Path, help="Path to original image")
    parser.add_argument("--adjusted", type=Path, help="Path to adjusted image")
    parser.add_argument("--output", type=Path, help="Output path for comparison image")
    parser.add_argument("--dir", type=Path, help="Directory containing adjustments")
    parser.add_argument(
        "--output-dir", type=Path, help="Output directory for comparisons"
    )
    parser.add_argument(
        "--label-original",
        type=str,
        default="Original",
        help="Label for original image",
    )
    parser.add_argument(
        "--label-adjusted",
        type=str,
        default="Adjusted",
        help="Label for adjusted image",
    )

    args = parser.parse_args()

    if args.original and args.adjusted and args.output:
        success = create_comparison(
            args.original,
            args.adjusted,
            args.output,
            args.label_original,
            args.label_adjusted,
        )
        if success:
            print(f"Comparison saved to: {args.output}")
        else:
            print("Failed to create comparison")
            return 1

    elif args.dir and args.output_dir:
        args.output_dir.mkdir(parents=True, exist_ok=True)

        pairs = find_adjustment_pairs(args.dir)
        if not pairs:
            print(f"No adjustment pairs found in: {args.dir}")
            return 1

        success_count = 0
        for original, adjusted in pairs:
            output = args.output_dir / f"{original.stem}_comparison.jpg"
            if create_comparison(
                original,
                adjusted,
                output,
                args.label_original,
                args.label_adjusted,
            ):
                success_count += 1
                print(f"Created: {output}")

        print(f"\nCreated {success_count}/{len(pairs)} comparisons")

    else:
        parser.error(
            "Specify either --original, --adjusted, --output or --dir, --output-dir"
        )

    return 0


if __name__ == "__main__":
    exit(main())
