#!/usr/bin/env python3
"""
Group Preview Images Using Embedding-Based Clustering

Analyzes preview images using CLIP vision embeddings and groups similar images
together based on visual similarity, making the culling process more efficient.

Usage:
    python group_previews.py --roll 2024-03-13_Beach_Shoot
    python group_previews.py --input ~/Pictures/PhotoEditor/previews/2024-03-13_Beach_Shoot
    python group_previews.py --threshold 0.85 --min-group-size 3

Examples:
    # Group previews for a specific roll
    python group_previews.py --roll "vacation_2024"

    # Group with custom threshold
    python group_previews.py --input ./previews/vacation_2024 --threshold 0.90

    # Generate report only (no file organization)
    python group_previews.py --roll "vacation_2024" --report-only
"""

import argparse
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from PIL import Image

try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILLOW_AVAILABLE = False
    PILImage = None

try:
    import numpy as np

    NUMPY_AVAILABLE = True
except ImportError:
    NUMPY_AVAILABLE = False
    np = None

try:
    from sentence_transformers import SentenceTransformer

    SENTENCE_TRANSFORMERS_AVAILABLE = True
except ImportError:
    SENTENCE_TRANSFORMERS_AVAILABLE = False
    SentenceTransformer = None

try:
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.metrics.pairwise import cosine_similarity

    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    AgglomerativeClustering = None
    cosine_similarity = None


@dataclass
class GroupingConfig:
    similarity_threshold: float = 0.85
    min_group_size: int = 2
    max_group_size: int = 50
    model_name: str = "clip-ViT-B-32"
    use_symlinks: bool = True
    naming_strategy: str = "numbered"
    cache_embeddings: bool = True
    max_dimension: int = 1280


@dataclass
class ImageInfo:
    path: Path
    embedding: Optional[np.ndarray] = None
    cluster_label: int = -1


@dataclass
class GroupInfo:
    group_id: int
    name: str
    images: list[Path] = field(default_factory=list)
    avg_similarity: float = 0.0


@dataclass
class GroupingResult:
    total_images: int = 0
    num_groups: int = 0
    num_ungrouped: int = 0
    groups: list[GroupInfo] = field(default_factory=list)
    ungrouped: list[Path] = field(default_factory=list)
    processing_time: float = 0.0

    def to_dict(self) -> dict:
        return {
            "total_images": self.total_images,
            "num_groups": self.num_groups,
            "num_ungrouped": self.num_ungrouped,
            "processing_time_seconds": round(self.processing_time, 2),
            "groups": [
                {
                    "id": g.group_id,
                    "name": g.name,
                    "count": len(g.images),
                    "images": [str(p) for p in g.images],
                    "avg_similarity": round(g.avg_similarity, 3),
                }
                for g in self.groups
            ],
            "ungrouped": [str(p) for p in self.ungrouped],
        }


class EmbeddingCache:
    def __init__(self, cache_dir: Optional[Path] = None):
        self.cache_dir = cache_dir or (
            Path.home() / ".cache" / "spectra" / "embeddings"
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _get_cache_path(self, image_path: Path, model_name: str) -> Path:
        import hashlib

        path_str = str(image_path.resolve())
        path_hash = hashlib.md5(path_str.encode()).hexdigest()
        model_safe = model_name.replace("/", "_")
        return self.cache_dir / f"{model_safe}_{path_hash}.npy"

    def get(self, image_path: Path, model_name: str) -> Optional[np.ndarray]:
        if not NUMPY_AVAILABLE or np is None:
            return None
        cache_path = self._get_cache_path(image_path, model_name)
        if cache_path.exists():
            try:
                return np.load(cache_path)
            except Exception:
                return None
        return None

    def set(self, image_path: Path, model_name: str, embedding: np.ndarray) -> None:
        if not NUMPY_AVAILABLE or np is None:
            return
        cache_path = self._get_cache_path(image_path, model_name)
        try:
            np.save(cache_path, embedding)
        except Exception:
            pass


class PreviewGrouper:
    DEFAULT_PREVIEW_DIR = Path.home() / "Pictures" / "Spectra" / "previews"

    def __init__(self, config: Optional[GroupingConfig] = None):
        self.config = config or GroupingConfig()
        self._check_dependencies()
        self._model: Optional[SentenceTransformer] = None
        self._cache = EmbeddingCache() if self.config.cache_embeddings else None

    def _check_dependencies(self):
        missing = []
        if not PILLOW_AVAILABLE:
            missing.append("Pillow")
        if not NUMPY_AVAILABLE:
            missing.append("numpy")
        if not SENTENCE_TRANSFORMERS_AVAILABLE:
            missing.append("sentence-transformers")
        if not SKLEARN_AVAILABLE:
            missing.append("scikit-learn")

        if missing:
            print(
                f"Error: Missing required packages: {', '.join(missing)}",
                file=sys.stderr,
            )
            print(
                "Install with: pip install sentence-transformers Pillow numpy scikit-learn",
                file=sys.stderr,
            )

    @property
    def model(self) -> SentenceTransformer:
        if self._model is None:
            if SentenceTransformer is None:
                raise RuntimeError("sentence-transformers not installed")
            self._model = SentenceTransformer(self.config.model_name)
        return self._model

    def sanitize_name(self, name: str) -> str:
        sanitized = re.sub(r'[<>:"/\\|?*]', "_", name)
        sanitized = re.sub(r"\s+", "_", sanitized)
        return sanitized.strip("._")

    def find_preview_images(self, directory: Path) -> list[Path]:
        image_extensions = {".jpg", ".jpeg", ".png", ".webp"}
        images = []

        for file_path in directory.iterdir():
            if file_path.is_file() and file_path.suffix.lower() in image_extensions:
                images.append(file_path)

        return sorted(images)

    def load_image(self, path: Path) -> Optional["Image.Image"]:
        if not PILLOW_AVAILABLE or PILImage is None:
            return None

        try:
            img = PILImage.open(path)
            if img.mode != "RGB":
                img = img.convert("RGB")

            max_dim = self.config.max_dimension
            width, height = img.size
            if max(width, height) > max_dim:
                if width >= height:
                    new_width = max_dim
                    new_height = int(height * (max_dim / width))
                else:
                    new_height = max_dim
                    new_width = int(width * (max_dim / height))
                img = img.resize((new_width, new_height), PILImage.Resampling.LANCZOS)

            return img
        except Exception as e:
            print(f"Error loading {path}: {e}", file=sys.stderr)
            return None

    def generate_embeddings(
        self,
        image_paths: list[Path],
        progress_callback: Optional[Callable[[int, int, Path], None]] = None,
    ) -> np.ndarray:
        if np is None:
            raise RuntimeError("numpy not installed")

        embeddings_list = []
        uncached_paths = []
        uncached_indices = []

        for i, path in enumerate(image_paths):
            if self._cache:
                cached = self._cache.get(path, self.config.model_name)
                if cached is not None:
                    embeddings_list.append((i, cached))
                    if progress_callback:
                        progress_callback(i + 1, len(image_paths), path)
                    continue

            uncached_paths.append(path)
            uncached_indices.append(i)

        if uncached_paths:
            images = []
            valid_indices = []
            for idx, path in zip(uncached_indices, uncached_paths):
                img = self.load_image(path)
                if img is not None:
                    images.append(img)
                    valid_indices.append(idx)
                elif progress_callback:
                    progress_callback(idx + 1, len(image_paths), path)

            if images:
                new_embeddings = self.model.encode(
                    images, batch_size=32, show_progress_bar=False
                )

                for i, (idx, path) in enumerate(zip(valid_indices, uncached_paths)):
                    embedding = new_embeddings[i]
                    embeddings_list.append((idx, embedding))
                    if self._cache:
                        self._cache.set(path, self.config.model_name, embedding)
                    if progress_callback:
                        progress_callback(idx + 1, len(image_paths), path)

        embeddings_list.sort(key=lambda x: x[0])
        return np.array([e for _, e in embeddings_list])

    def cluster_images(self, embeddings: np.ndarray) -> np.ndarray:
        if not SKLEARN_AVAILABLE or cosine_similarity is None:
            raise RuntimeError("scikit-learn not installed")

        if len(embeddings) < 2:
            return np.array([0])

        similarity_matrix = cosine_similarity(embeddings)
        distance_matrix = 1 - similarity_matrix

        clustering = AgglomerativeClustering(
            n_clusters=None,
            distance_threshold=1 - self.config.similarity_threshold,
            metric="precomputed",
            linkage="average",
        )

        return clustering.fit_predict(distance_matrix)

    def generate_group_name(
        self, group_id: int, images: list[Path], strategy: Optional[str] = None
    ) -> str:
        strategy = strategy or self.config.naming_strategy

        if strategy == "numbered":
            return f"group_{group_id:03d}"
        elif strategy == "time":
            timestamps = []
            for img_path in images[:5]:
                try:
                    from PIL import Image as PILImg

                    with PILImg.open(img_path) as img:
                        exif = img._getexif()
                        if exif:
                            timestamp = exif.get(36867)
                            if timestamp:
                                timestamps.append(timestamp)
                except Exception:
                    pass

            if timestamps:
                hour = int(timestamps[0][11:13])
                if 5 <= hour < 12:
                    return f"group_{group_id:03d}_morning"
                elif 12 <= hour < 17:
                    return f"group_{group_id:03d}_afternoon"
                elif 17 <= hour < 21:
                    return f"group_{group_id:03d}_evening"
                else:
                    return f"group_{group_id:03d}_night"

        return f"group_{group_id:03d}"

    def organize_groups(
        self,
        image_paths: list[Path],
        labels: np.ndarray,
        output_dir: Path,
        embeddings: np.ndarray,
    ) -> tuple[list[GroupInfo], list[Path]]:
        groups: list[GroupInfo] = []
        ungrouped: list[Path] = []

        unique_labels = set(labels)
        group_id = 1

        for label in sorted(unique_labels):
            indices = np.where(labels == label)[0]
            group_images = [image_paths[i] for i in indices]

            if len(group_images) < self.config.min_group_size:
                ungrouped.extend(group_images)
                continue

            if len(group_images) > self.config.max_group_size:
                half = len(group_images) // 2
                for i, split_images in enumerate(
                    [group_images[:half], group_images[half:]]
                ):
                    if len(split_images) >= self.config.min_group_size:
                        name = f"group_{group_id:03d}_part{i + 1}"
                        groups.append(
                            GroupInfo(
                                group_id=group_id,
                                name=name,
                                images=split_images,
                            )
                        )
                        group_id += 1
                    else:
                        ungrouped.extend(split_images)
            else:
                name = self.generate_group_name(group_id, group_images)
                group_embeddings = np.array([embeddings[i] for i in indices])
                avg_sim = float(np.mean(cosine_similarity(group_embeddings)))
                groups.append(
                    GroupInfo(
                        group_id=group_id,
                        name=name,
                        images=group_images,
                        avg_similarity=avg_sim,
                    )
                )
                group_id += 1

        for group in groups:
            group_dir = output_dir / group.name
            group_dir.mkdir(parents=True, exist_ok=True)

            for img_path in group.images:
                dest = group_dir / img_path.name
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                if self.config.use_symlinks:
                    os.symlink(str(img_path.resolve()), str(dest))
                else:
                    shutil.copy2(str(img_path), str(dest))

        if ungrouped:
            ungrouped_dir = output_dir / "ungrouped"
            ungrouped_dir.mkdir(parents=True, exist_ok=True)

            for img_path in ungrouped:
                dest = ungrouped_dir / img_path.name
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                if self.config.use_symlinks:
                    os.symlink(str(img_path.resolve()), str(dest))
                else:
                    shutil.copy2(str(img_path), str(dest))

        return groups, ungrouped

    def group_previews(
        self,
        input_dir: Path,
        progress_callback: Optional[
            Callable[[str, int, int, Optional[str]], None]
        ] = None,
    ) -> GroupingResult:
        import time

        start_time = time.time()

        if progress_callback:
            progress_callback("scanning", 0, 0, None)

        image_paths = self.find_preview_images(input_dir)

        if not image_paths:
            return GroupingResult()

        if progress_callback:
            progress_callback("embeddings", 0, len(image_paths), None)

        def embedding_progress(current: int, total: int, path: Path):
            if progress_callback:
                progress_callback("embeddings", current, total, str(path.name))

        embeddings = self.generate_embeddings(image_paths, embedding_progress)

        if progress_callback:
            progress_callback("clustering", 0, len(image_paths), None)

        labels = self.cluster_images(embeddings)

        if progress_callback:
            progress_callback("organizing", 0, len(image_paths), None)

        output_dir = input_dir
        groups, ungrouped = self.organize_groups(
            image_paths, labels, output_dir, embeddings
        )

        processing_time = time.time() - start_time

        return GroupingResult(
            total_images=len(image_paths),
            num_groups=len(groups),
            num_ungrouped=len(ungrouped),
            groups=groups,
            ungrouped=ungrouped,
            processing_time=processing_time,
        )


def print_progress(stage: str, current: int, total: int, detail: Optional[str]):
    stage_names = {
        "scanning": "Scanning images",
        "embeddings": "Generating embeddings",
        "clustering": "Clustering images",
        "organizing": "Organizing groups",
    }

    if stage == "embeddings":
        if detail:
            print(f"\r[{stage_names[stage]}] {current}/{total} - {detail}", end="")
        else:
            print(f"\r[{stage_names[stage]}] {current}/{total}", end="")
    else:
        print(f"[{stage_names[stage]}]...")


def main():
    parser = argparse.ArgumentParser(
        description="Group preview images using embedding-based clustering",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --roll "vacation_2024"
  %(prog)s --input ./previews/vacation_2024 --threshold 0.90
  %(prog)s --roll "vacation_2024" --report-only
        """,
    )

    parser.add_argument(
        "--roll",
        "-r",
        type=str,
        help="Roll name to process (looks in ~/Pictures/Spectra/previews/<roll>)",
    )

    parser.add_argument(
        "--input",
        "-i",
        type=Path,
        help="Input directory containing preview images",
    )

    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Output directory for organized groups (default: same as input)",
    )

    parser.add_argument(
        "--threshold",
        "-t",
        type=float,
        default=0.85,
        help="Similarity threshold for grouping (default: 0.85)",
    )

    parser.add_argument(
        "--min-group-size",
        type=int,
        default=2,
        help="Minimum images per group (default: 2)",
    )

    parser.add_argument(
        "--max-group-size",
        type=int,
        default=50,
        help="Maximum images per group (default: 50)",
    )

    parser.add_argument(
        "--model",
        "-m",
        type=str,
        default="clip-ViT-B-32",
        help="CLIP model to use (default: clip-ViT-B-32)",
    )

    parser.add_argument(
        "--naming",
        choices=["numbered", "time"],
        default="numbered",
        help="Group naming strategy (default: numbered)",
    )

    parser.add_argument(
        "--copy",
        action="store_true",
        help="Copy files instead of creating symlinks",
    )

    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Disable embedding cache",
    )

    parser.add_argument(
        "--max-dimension",
        type=int,
        default=1280,
        help="Maximum image dimension for processing (default: 1280 for 720p)",
    )

    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Generate grouping report without creating directories",
    )

    parser.add_argument(
        "--output-report",
        type=Path,
        help="Output report file path (JSON)",
    )

    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON",
    )

    parser.add_argument(
        "--quiet",
        "-q",
        action="store_true",
        help="Suppress progress output",
    )

    args = parser.parse_args()

    if args.roll and args.input:
        parser.error("Specify either --roll or --input, not both")

    if args.roll:
        input_dir = PreviewGrouper.DEFAULT_PREVIEW_DIR / args.roll
    elif args.input:
        input_dir = args.input
    else:
        parser.error("Either --roll or --input is required")

    if not input_dir.exists():
        print(f"Error: Input directory does not exist: {input_dir}", file=sys.stderr)
        sys.exit(1)

    if not input_dir.is_dir():
        print(f"Error: Input path is not a directory: {input_dir}", file=sys.stderr)
        sys.exit(1)

    config = GroupingConfig(
        similarity_threshold=args.threshold,
        min_group_size=args.min_group_size,
        max_group_size=args.max_group_size,
        model_name=args.model,
        use_symlinks=not args.copy,
        naming_strategy=args.naming,
        cache_embeddings=not args.no_cache,
        max_dimension=args.max_dimension,
    )

    grouper = PreviewGrouper(config)

    if not args.quiet:
        print(f"Grouping previews in: {input_dir}")
        print(f"Similarity threshold: {args.threshold}")
        print(f"Minimum group size: {args.min_group_size}")
        print(f"Model: {args.model}")
        print()

    progress_callback = None if args.quiet else print_progress

    try:
        result = grouper.group_previews(input_dir, progress_callback)
    except RuntimeError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if not args.quiet:
        print()
        print()
        print(f"Grouping complete:")
        print(f"  Total images: {result.total_images}")
        print(f"  Groups created: {result.num_groups}")
        print(f"  Ungrouped images: {result.num_ungrouped}")
        print(f"  Processing time: {result.processing_time:.2f}s")

        if result.groups:
            print()
            print("Groups:")
            for group in result.groups:
                print(
                    f"  {group.name}: {len(group.images)} images (similarity: {group.avg_similarity:.3f})"
                )

    report = result.to_dict()

    if args.output_report:
        with open(args.output_report, "w") as f:
            json.dump(report, f, indent=2)
        if not args.quiet:
            print(f"\nReport saved to: {args.output_report}")

    if args.json:
        print(json.dumps(report, indent=2))

    if result.total_images == 0:
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    main()
