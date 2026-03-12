#!/usr/bin/env python3
"""
Create Preview Images from RAW Files

Generates low-resolution JPEG previews from original RAW images for faster
processing in subsequent features.

Usage:
    python create_previews.py --input /path/to/raws --output ~/Pictures/PhotoEditor/previews/roll_name
    python create_previews.py --input /path/to/raws --roll-name "2024-03-13_Beach_Shoot"
    python create_previews.py --config preview_config.yaml

Examples:
    # Export with default settings
    python create_previews.py --input ./raw_photos --roll-name "vacation_2024"

    # Export with custom resolution and quality
    python create_previews.py --input ./raw_photos --max-dimension 2560 --quality 90

    # Export from Darktable database
    python create_previews.py --darktable-db ~/.config/darktable/library.db --roll-id 42
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional, Union

if TYPE_CHECKING:
    from PIL import Image

try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILLOW_AVAILABLE = False
    PILImage = None  # type: ignore

try:
    import rawpy

    RAWPY_AVAILABLE = True
except ImportError:
    RAWPY_AVAILABLE = False
    rawpy = None  # type: ignore


class OverwriteMode(Enum):
    SKIP = "skip"
    OVERWRITE = "overwrite"
    RENAME = "rename"


@dataclass
class PreviewConfig:
    max_dimension: int = 1920
    quality: int = 85
    format: str = "jpeg"
    overwrite: OverwriteMode = OverwriteMode.SKIP
    preserve_metadata: bool = True
    preserve_icc: bool = True
    output_srgb: bool = True


@dataclass
class ExportResult:
    input_path: Path
    output_path: Path
    success: bool
    message: str = ""
    width: int = 0
    height: int = 0
    file_size: int = 0


@dataclass
class ExportSummary:
    total: int = 0
    exported: int = 0
    skipped: int = 0
    failed: int = 0
    results: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "exported": self.exported,
            "skipped": self.skipped,
            "failed": self.failed,
            "success_rate": (
                f"{(self.exported / self.total * 100):.1f}%" if self.total > 0 else "0%"
            ),
        }


class PreviewCreator:
    DEFAULT_OUTPUT_DIR = Path.home() / "Pictures" / "Spectra" / "previews"

    def __init__(self, config: Optional[PreviewConfig] = None):
        self.config = config or PreviewConfig()
        self._check_dependencies()

    def _check_dependencies(self):
        if not PILLOW_AVAILABLE:
            print(
                "Warning: Pillow not installed. Install with: pip install Pillow",
                file=sys.stderr,
            )

        if not RAWPY_AVAILABLE:
            print(
                "Warning: rawpy not installed. RAW conversion will be limited. "
                "Install with: pip install rawpy",
                file=sys.stderr,
            )

    def sanitize_name(self, name: str) -> str:
        import re

        sanitized = re.sub(r'[<>:"/\\|?*]', "_", name)
        sanitized = re.sub(r"\s+", "_", sanitized)
        return sanitized.strip("._")

    def get_output_path(
        self, input_path: Path, roll_name: Optional[str] = None
    ) -> Path:
        if roll_name:
            output_dir = self.DEFAULT_OUTPUT_DIR / self.sanitize_name(roll_name)
        else:
            output_dir = self.DEFAULT_OUTPUT_DIR / "unknown_roll"

        stem = input_path.stem
        return output_dir / f"{stem}.jpg"

    def ensure_output_dir(self, output_path: Path) -> bool:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            return True
        except OSError as e:
            print(
                f"Error creating directory {output_path.parent}: {e}", file=sys.stderr
            )
            return False

    def should_skip(self, output_path: Path) -> bool:
        if self.config.overwrite == OverwriteMode.OVERWRITE:
            return False

        if output_path.exists():
            if self.config.overwrite == OverwriteMode.SKIP:
                return True
            elif self.config.overwrite == OverwriteMode.RENAME:
                return False

        return False

    def get_unique_path(self, output_path: Path) -> Path:
        if not output_path.exists():
            return output_path

        if self.config.overwrite == OverwriteMode.OVERWRITE:
            return output_path

        counter = 1
        parent = output_path.parent
        stem = output_path.stem
        suffix = output_path.suffix

        while True:
            new_path = parent / f"{stem}_{counter}{suffix}"
            if not new_path.exists():
                return new_path
            counter += 1

    def convert_raw_to_image(self, input_path: Path) -> Optional["Image.Image"]:
        if not RAWPY_AVAILABLE or rawpy is None:
            return None

        try:
            with rawpy.imread(str(input_path)) as raw:
                rgb = raw.postprocess(
                    use_camera_wb=True,
                    half_size=False,
                    no_auto_bright=False,
                )
                if PILImage is None:
                    return None
                return PILImage.fromarray(rgb)
        except Exception as e:
            print(f"Error converting RAW {input_path}: {e}", file=sys.stderr)
            return None

    def load_image(self, input_path: Path) -> Optional["Image.Image"]:
        if not PILLOW_AVAILABLE or PILImage is None:
            return None

        try:
            img = PILImage.open(input_path)
            img.load()
            return img
        except Exception as e:
            if input_path.suffix.lower() in [
                ".cr2",
                ".cr3",
                ".nef",
                ".arw",
                ".dng",
                ".raw",
            ]:
                return self.convert_raw_to_image(input_path)
            print(f"Error loading {input_path}: {e}", file=sys.stderr)
            return None

    def resize_image(self, img: "Image.Image") -> "Image.Image":
        max_dim = self.config.max_dimension
        width, height = img.size

        if max(width, height) <= max_dim:
            return img

        if width >= height:
            new_width = max_dim
            new_height = int(height * (max_dim / width))
        else:
            new_height = max_dim
            new_width = int(width * (max_dim / height))

        return img.resize((new_width, new_height), Image.Resampling.LANCZOS)

    def convert_to_srgb(self, img: "Image.Image") -> "Image.Image":
        if not self.config.output_srgb:
            return img

        try:
            if img.mode == "RGB":
                return img
            return img.convert("RGB")
        except Exception:
            return img

    def export_preview(
        self, input_path: Path, roll_name: Optional[str] = None
    ) -> ExportResult:
        output_path = self.get_output_path(input_path, roll_name)

        if not self.ensure_output_dir(output_path):
            return ExportResult(
                input_path=input_path,
                output_path=output_path,
                success=False,
                message="Failed to create output directory",
            )

        if self.should_skip(output_path):
            return ExportResult(
                input_path=input_path,
                output_path=output_path,
                success=True,
                message="skipped (exists)",
            )

        output_path = self.get_unique_path(output_path)

        img = self.load_image(input_path)
        if img is None:
            return ExportResult(
                input_path=input_path,
                output_path=output_path,
                success=False,
                message="Failed to load image",
            )

        try:
            img = self.convert_to_srgb(img)
            img = self.resize_image(img)

            save_kwargs = {
                "format": "JPEG",
                "quality": self.config.quality,
                "optimize": True,
            }

            if self.config.preserve_icc and "icc_profile" in img.info:
                save_kwargs["icc_profile"] = img.info["icc_profile"]

            img.save(output_path, **save_kwargs)

            file_size = output_path.stat().st_size

            return ExportResult(
                input_path=input_path,
                output_path=output_path,
                success=True,
                message="exported",
                width=img.width,
                height=img.height,
                file_size=file_size,
            )
        except Exception as e:
            return ExportResult(
                input_path=input_path,
                output_path=output_path,
                success=False,
                message=f"Export failed: {str(e)}",
            )

    def export_batch(
        self,
        input_paths: list[Path],
        roll_name: Optional[str] = None,
        progress_callback: Optional[Callable[[int, int, ExportResult], None]] = None,
    ) -> ExportSummary:
        summary = ExportSummary(total=len(input_paths))

        for i, input_path in enumerate(input_paths):
            result = self.export_preview(input_path, roll_name)
            summary.results.append(result)

            if result.success:
                if "skipped" in result.message:
                    summary.skipped += 1
                else:
                    summary.exported += 1
            else:
                summary.failed += 1

            if progress_callback:
                progress_callback(i + 1, len(input_paths), result)

        return summary


def print_progress(current: int, total: int, result: ExportResult):
    percent = (current / total) * 100
    status = "✓" if result.success else "✗"
    print(
        f"[{current}/{total}] ({percent:.0f}%) {status} {result.input_path.name}: {result.message}"
    )


def find_raw_files(directory: Path, recursive: bool = True) -> list[Path]:
    raw_extensions = {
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
        ".jpg",
        ".jpeg",
        ".png",
        ".tiff",
        ".tif",
    }

    files = []
    pattern = "**/*" if recursive else "*"

    for file_path in directory.glob(pattern):
        if file_path.is_file() and file_path.suffix.lower() in raw_extensions:
            files.append(file_path)

    return sorted(files)


def main():
    parser = argparse.ArgumentParser(
        description="Create preview images from RAW files",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --input ./photos --roll-name "vacation_2024"
  %(prog)s --input ./photos --max-dimension 2560 --quality 90
  %(prog)s --input ./photos --overwrite
        """,
    )

    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        help="Input directory or file path",
    )

    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Output directory (default: ~/Pictures/Spectra/previews/<roll_name>)",
    )

    parser.add_argument(
        "--roll-name",
        "-r",
        type=str,
        help="Film roll name for organizing previews",
    )

    parser.add_argument(
        "--max-dimension",
        "-d",
        type=int,
        default=1920,
        help="Maximum dimension (longest edge) in pixels (default: 1920)",
    )

    parser.add_argument(
        "--quality",
        "-q",
        type=int,
        default=85,
        choices=range(1, 101),
        metavar="1-100",
        help="JPEG quality (default: 85)",
    )

    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing preview files",
    )

    parser.add_argument(
        "--skip",
        action="store_true",
        default=True,
        help="Skip existing preview files (default)",
    )

    parser.add_argument(
        "--rename",
        action="store_true",
        help="Rename if file exists (add _1, _2, etc.)",
    )

    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="Do not preserve EXIF metadata",
    )

    parser.add_argument(
        "--no-icc",
        action="store_true",
        help="Do not preserve ICC profile",
    )

    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        help="Path to configuration file (YAML or JSON)",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON",
    )

    parser.add_argument(
        "--quiet",
        "-s",
        action="store_true",
        help="Suppress progress output",
    )

    parser.add_argument(
        "--recursive",
        "-R",
        action="store_true",
        default=True,
        help="Search input directory recursively (default: True)",
    )

    args = parser.parse_args()

    if args.config:
        config_path = args.config
        if config_path.suffix in [".yaml", ".yml"]:
            try:
                import yaml

                with open(config_path) as f:
                    config_data = yaml.safe_load(f)
            except ImportError:
                print(
                    "Error: PyYAML required for YAML config. Install with: pip install pyyaml",
                    file=sys.stderr,
                )
                sys.exit(1)
        else:
            with open(config_path) as f:
                config_data = json.load(f)

        args.max_dimension = config_data.get("max_dimension", args.max_dimension)
        args.quality = config_data.get("quality", args.quality)
        if not args.roll_name:
            args.roll_name = config_data.get("roll_name")
        if not args.input:
            args.input = Path(config_data.get("input", "."))

    if args.overwrite:
        overwrite_mode = OverwriteMode.OVERWRITE
    elif args.rename:
        overwrite_mode = OverwriteMode.RENAME
    else:
        overwrite_mode = OverwriteMode.SKIP

    config = PreviewConfig(
        max_dimension=args.max_dimension,
        quality=args.quality,
        overwrite=overwrite_mode,
        preserve_metadata=not args.no_metadata,
        preserve_icc=not args.no_icc,
    )

    creator = PreviewCreator(config)

    input_path = args.input
    if input_path is None:
        parser.error("--input is required")

    if not input_path.exists():
        print(f"Error: Input path does not exist: {input_path}", file=sys.stderr)
        sys.exit(1)

    if input_path.is_file():
        input_paths = [input_path]
    else:
        input_paths = find_raw_files(input_path, args.recursive)

    if not input_paths:
        print(f"No image files found in {input_path}", file=sys.stderr)
        sys.exit(1)

    roll_name = args.roll_name or input_path.name

    if not args.quiet:
        print(f"Creating previews for {len(input_paths)} images...")
        print(
            f"Output directory: {creator.DEFAULT_OUTPUT_DIR / creator.sanitize_name(roll_name)}"
        )
        print(f"Max dimension: {config.max_dimension}px, Quality: {config.quality}%")
        print()

    progress_callback = None if args.quiet else print_progress

    summary = creator.export_batch(input_paths, roll_name, progress_callback)

    if not args.quiet:
        print()
        print(
            f"Export complete: {summary.exported} exported, {summary.skipped} skipped, {summary.failed} failed"
        )

    if args.json:
        print(json.dumps(summary.to_dict(), indent=2))

    if summary.failed > 0:
        sys.exit(2)
    elif summary.exported == 0 and summary.skipped > 0:
        sys.exit(0)
    else:
        sys.exit(0)


if __name__ == "__main__":
    main()
