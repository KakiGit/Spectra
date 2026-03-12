# Feature: Group Previews

## Overview

Use embedding-based computer vision to group similar preview images together, making the culling process more efficient. Photos from the same scene are automatically grouped, allowing photographers to review and select images in context.

## Expertise Required

- Professional photo editor: Understand grouping criteria and workflow
- Software developer: Computer vision implementation and clustering algorithms

## Requirements

### Functional Requirements

1. Analyze preview images using computer vision embeddings
2. Group similar images together based on visual similarity
3. Create descriptive folder names for each group
4. Maintain reference to original file location
5. Support configurable similarity threshold
6. Handle large batches efficiently

### Technical Requirements

1. **Python Implementation**
   - Use sentence-transformers with CLIP vision model
   - Efficient embedding generation and comparison
   - Hierarchical clustering for optimal group formation

2. **Darktable Lua Integration**
   - Menu item to trigger grouping
   - Progress display
   - Result notification

3. **Configuration**
   - Similarity threshold (default: 0.85)
   - Minimum/maximum group size
   - Model selection

## Directory Structure

```
~/Pictures/PhotoEditor/
└── previews/
    └── 2024-03-13_Beach_Shoot/
        ├── group_001_morning_light/
        │   ├── IMG_0001.jpg -> ../../IMG_0001.jpg
        │   ├── IMG_0002.jpg -> ../../IMG_0002.jpg
        │   └── ...
        ├── group_002_portrait_setup/
        │   ├── IMG_0010.jpg -> ../../IMG_0010.jpg
        │   └── ...
        └── ungrouped/
            └── IMG_0099.jpg -> ../../IMG_0099.jpg
```

## Tasks

### Task 1: Set Up Python Environment

**Priority: High**

- [ ] Install required packages: sentence-transformers, Pillow, numpy, scikit-learn
- [ ] Load CLIP vision model (clip-ViT-B-32 recommended)
- [ ] Implement model caching for faster subsequent runs
- [ ] Create virtual environment or document dependencies

**Implementation Notes:**
```bash
pip install sentence-transformers Pillow numpy scikit-learn
```

```python
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('clip-ViT-B-32')
```

---

### Task 2: Load and Process Preview Images

**Priority: High**

- [ ] Scan `~/Pictures/PhotoEditor/previews/$(ROLL_NAME)/` directory
- [ ] Load preview images efficiently (batch loading)
- [ ] Generate embeddings for each image using CLIP
- [ ] Cache embeddings to disk for reuse
- [ ] Handle image loading errors gracefully

**Implementation Notes:**
```python
from PIL import Image
from sentence_transformers import SentenceTransformer
import numpy as np

def generate_embeddings(image_paths: list[str], model: SentenceTransformer) -> np.ndarray:
    images = [Image.open(path).convert('RGB') for path in image_paths]
    embeddings = model.encode(images, batch_size=32, show_progress_bar=True)
    return embeddings
```

---

### Task 3: Implement Clustering Algorithm

**Priority: High**

- [ ] Calculate cosine similarity between image embeddings
- [ ] Apply hierarchical clustering or DBSCAN for grouping
- [ ] Implement configurable similarity threshold (default: 0.85)
- [ ] Handle outlier images (create "ungrouped" folder)
- [ ] Validate group sizes (merge small groups, split large groups)

**Implementation Notes:**
```python
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import AgglomerativeClustering

def cluster_images(embeddings: np.ndarray, threshold: float = 0.85) -> np.ndarray:
    similarity_matrix = cosine_similarity(embeddings)
    distance_matrix = 1 - similarity_matrix
    
    clustering = AgglomerativeClustering(
        n_clusters=None,
        distance_threshold=1 - threshold,
        metric='precomputed',
        linkage='average'
    )
    labels = clustering.fit_predict(distance_matrix)
    return labels
```

---

### Task 4: Generate Descriptive Group Names

**Priority: Medium**

- [ ] Analyze images in each group to determine content
- [ ] Generate descriptive names (e.g., "morning_light", "portrait_setup")
- [ ] Fall back to numbered names if description fails
- [ ] Ensure unique folder names within roll
- [ ] Sanitize names for file system compatibility

**Implementation Notes:**
- Option 1: Use timestamps from EXIF to determine time-based names
- Option 2: Use CLIP to generate text descriptions of group content
- Option 3: Use simple numbered names (group_001, group_002)

```python
def generate_group_name(image_paths: list[str], model: SentenceTransformer) -> str:
    # Analyze first image in group for description
    # Or use time-based naming from EXIF
    pass
```

---

### Task 5: Create Group Folders and Organize Previews

**Priority: High**

- [ ] Create group directories with descriptive names
- [ ] Create symbolic links or copies of previews in group folders
- [ ] Create "ungrouped" folder for outliers
- [ ] Maintain reference file linking groups to originals
- [ ] Generate grouping report (JSON or CSV)

**Implementation Notes:**
```python
import os
import shutil

def organize_groups(
    image_paths: list[str],
    labels: np.ndarray,
    output_dir: str,
    use_symlinks: bool = True
) -> None:
    for label in set(labels):
        group_dir = os.path.join(output_dir, f"group_{label:03d}")
        os.makedirs(group_dir, exist_ok=True)
        
        for path, img_label in zip(image_paths, labels):
            if img_label == label:
                dest = os.path.join(group_dir, os.path.basename(path))
                if use_symlinks:
                    os.symlink(os.path.abspath(path), dest)
                else:
                    shutil.copy2(path, dest)
```

---

### Task 6: Create Darktable Lua Integration

**Priority: High**

- [ ] Add "Group Previews" menu item in Darktable
- [ ] Call Python script from Lua
- [ ] Display progress dialog
- [ ] Show grouping results summary
- [ ] Handle errors and display to user

**Implementation Notes:**
```lua
local dt = require "darktable"

dt.register_lib(
    "PhotoEditor_group",
    "Group Previews",
    true,
    true,
    {},
    dt.new_widget("button") {
        label = "Group Previews",
        clicked_callback = function()
            local roll_name = get_current_roll_name()
            local cmd = string.format(
                "python3 scripts/group_previews.py --roll '%s'",
                roll_name
            )
            local result = dt.control.execute(cmd)
            -- Handle result
        end
    }
)
```

---

### Task 7: Create Python CLI Script

**Priority: Medium**

- [ ] Create `scripts/group_previews.py`
- [ ] Parse command-line arguments
- [ ] Support configuration file
- [ ] Implement progress reporting
- [ ] Generate grouping report

**Implementation Notes:**
```python
#!/usr/bin/env python3
"""
Group preview images using embedding-based clustering.

Usage:
    python group_previews.py --roll 2024-03-13_Beach_Shoot
    python group_previews.py --input ~/Pictures/PhotoEditor/previews/2024-03-13_Beach_Shoot
    python group_previews.py --threshold 0.85 --min-group-size 3
"""

import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description='Group preview images')
    parser.add_argument('--roll', type=str, help='Roll name to process')
    parser.add_argument('--input', type=str, help='Input directory')
    parser.add_argument('--threshold', type=float, default=0.85, help='Similarity threshold')
    parser.add_argument('--min-group-size', type=int, default=2, help='Minimum group size')
    parser.add_argument('--output-report', type=str, help='Output report file (JSON)')
    args = parser.parse_args()
    
    # Implementation here
    pass

if __name__ == '__main__':
    main()
```

---

## Dependencies

### Python Dependencies
```
sentence-transformers>=2.2.0
Pillow>=9.0.0
numpy>=1.21.0
scikit-learn>=1.0.0
```

### Lua Dependencies
- Darktable 4.x or later
- No external Lua libraries required

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| similarity_threshold | float | 0.85 | Minimum similarity for grouping |
| min_group_size | int | 2 | Minimum images per group |
| max_group_size | int | 50 | Maximum images per group |
| model_name | string | "clip-ViT-B-32" | CLIP model to use |
| use_symlinks | boolean | true | Use symlinks instead of copying |
| naming_strategy | string | "numbered" | Group naming: "numbered", "time", or "descriptive" |

## Acceptance Criteria

- [ ] Images are correctly grouped by visual similarity
- [ ] Similarity threshold is configurable
- [ ] Group names are descriptive and file-system safe
- [ ] Symlinks/copies correctly reference originals
- [ ] Progress is displayed during processing
- [ ] Large batches complete in reasonable time
- [ ] Grouping report is generated

## Performance Considerations

- **Embedding Generation**: ~50-100ms per image on CPU, ~5-10ms on GPU
- **Clustering**: O(n²) for n images, ~1-5 seconds for 1000 images
- **Total Time**: ~1-2 minutes for 1000 images on CPU

## Estimated Effort

- Python clustering implementation: 4-6 hours
- Darktable Lua integration: 2-3 hours
- CLI script: 2-3 hours
- Testing and optimization: 3-4 hours
- **Total: 11-16 hours**

## Related Features

- [Create Previews](./create_previews.md) - Generates previews to group
- [AI Finding Good Ones](./ai_finding_good_ones.md) - Uses groups for selection