# Feature: AI Finding Good Ones

## Overview

Use OpenAI's Vision API to analyze photos in groups and select the best ones. The AI evaluates composition, exposure, focus, and emotional impact to identify the strongest candidates for further processing. Photos are sent individually with filenames, processed in batches for efficiency.

## Expertise Required

- Professional photo editor: Define criteria for "good" photos
- Software developer: OpenAI API integration and prompt engineering

## Requirements

### Functional Requirements

1. Analyze individual photos in each group (not aggregation images)
2. Use OpenAI Vision API (GPT-4 Vision) for photo evaluation
3. Select 2-5 best photos per group
4. Output selected filenames to `okay.txt` in group folder
5. Handle API rate limits and retries
6. Support configurable selection criteria
7. Process photos in batches with configurable limits

### Technical Requirements

1. **Python Implementation**
   - OpenAI Python SDK
   - Secure API key management
   - Robust error handling
   - Batch processing with iterative refinement

2. **Darktable Lua Integration**
   - Menu item to trigger AI selection
   - Progress display
   - Summary of selections

3. **Configuration**
   - API key storage (env var or config file)
   - Selection criteria customization
   - Model selection (GPT-4 Vision, GPT-4o)
   - Batch size limits

## Workflow

```
Group Folder
    │
    ├── IMG_0001.jpg ───┐
    ├── IMG_0002.jpg ───┤
    ├── IMG_0003.jpg ───┼──► OpenAI Vision API (batched) ──► AI Analysis
    ├── ...            │                                          │
    │                  │                                          ▼
    │                  └────────────────────────────────── Selected Files
    │                                                             │
    └── okay.txt ◄───────────────────────────────────────────────┘
         (list of selected filenames)
```

## Batch Processing Algorithm

For groups with more than `max_photos_per_batch` photos:

1. Process first batch of photos, select best ones
2. For subsequent batches:
   - Include previously selected photos (up to `max_total_batch_size` - new photos)
   - Add new batch of photos
   - AI selects best ones from the combined set
3. Continue until all photos are processed
4. Final selection saved to `okay.txt`

## Tasks

### Task 1: Set Up OpenAI Integration

**Priority: High**

- [ ] Install OpenAI Python SDK
- [ ] Implement API key configuration
- [ ] Support environment variable and config file
- [ ] Validate API key on startup
- [ ] Handle API errors gracefully

**Implementation Notes:**
```bash
pip install openai
```

```python
import os
from openai import OpenAI

def get_client() -> OpenAI:
    api_key = os.environ.get('OPENAI_API_KEY')
    if not api_key:
        config_path = Path.home() / '.config' / 'spectra' / 'config.toml'
        if config_path.exists():
            import tomllib
            with open(config_path, 'rb') as f:
                config = tomllib.load(f)
                api_key = config.get('api_key')
    
    if not api_key:
        raise ValueError("OpenAI API key not found. Set OPENAI_API_KEY env var or create config file.")
    
    return OpenAI(api_key=api_key)
```

---

### Task 2: Design Photo Selection Prompt

**Priority: High**

- [ ] Craft expert photography evaluation criteria
- [ ] Focus on: composition, exposure, focus, emotional impact
- [ ] Request structured output format
- [ ] Handle edge cases (all bad, all good)
- [ ] Optimize prompt for consistency

**Implementation Notes:**
```python
SELECTION_PROMPT_TEMPLATE = """You are a professional photo editor with expertise in evaluating photographs.
Analyze the photos provided and select the {min_select}-{max_select} BEST photos from this group based on these criteria:
1. COMPOSITION: Rule of thirds, leading lines, framing, balance
2. EXPOSURE: Proper brightness, contrast, dynamic range
3. FOCUS: Sharpness, depth of field appropriateness
4. EMOTIONAL IMPACT: Story, mood, connection
5. TECHNICAL QUALITY: Noise, artifacts, color accuracy

For each photo, the filename is shown before the image.

Respond in this EXACT format:
SELECTED:
- filename1
- filename2
- filename3

REASONING:
[Brief explanation of why these were chosen]
"""
```

---

### Task 3: Implement Batch Image Analysis

**Priority: High**

- [ ] Find all image files in group directory
- [ ] Build multi-message prompt with individual photos
- [ ] Process in batches with iterative selection
- [ ] Parse response for filenames
- [ ] Validate filenames against actual files in group

**Implementation Notes:**
```python
import base64
from pathlib import Path
from openai import OpenAI
from typing import Optional

def encode_image(image_path: Path) -> str:
    with open(image_path, 'rb') as f:
        return base64.standard_b64encode(f.read()).decode('utf-8')

def find_image_files(group_dir: Path) -> list[Path]:
    exclude_files = {'all.jpg', 'okay.txt', 'ai_reasoning.txt'}
    image_extensions = {'.jpg', '.jpeg', '.png', '.webp'}
    
    images = []
    for f in group_dir.iterdir():
        if f.is_file() and f.suffix.lower() in image_extensions and f.name not in exclude_files:
            images.append(f)
    
    return sorted(images, key=lambda x: x.name)

def build_messages(image_files: list[Path], prompt: str) -> list[dict]:
    messages = [
        {"role": "user", "content": [{"type": "text", "text": prompt}]}
    ]
    
    for img_file in image_files:
        image_base64 = encode_image(img_file)
        messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": f"Filename: {img_file.name}"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}
                }
            ]
        })
    
    return messages

def analyze_group_with_batches(
    client: OpenAI,
    group_dir: Path,
    min_selections: int = 2,
    max_selections: int = 5,
    max_photos_per_batch: int = 10,
    max_total_batch_size: int = 15,
    model: str = "gpt-4o"
) -> tuple[list[str], str, int]:
    image_files = find_image_files(group_dir)
    
    if len(image_files) <= min_selections:
        return [f.name for f in image_files], "Auto-selected (small group)", 0
    
    selected_from_previous: list[str] = []
    total_tokens = 0
    all_reasoning: list[str] = []
    batch_num = 0
    
    prompt = SELECTION_PROMPT_TEMPLATE.format(
        min_select=min_selections,
        max_select=max_selections
    )
    
    for i in range(0, len(image_files), max_photos_per_batch):
        new_batch = image_files[i:i + max_photos_per_batch]
        
        if batch_num == 0:
            current_batch = new_batch
        else:
            previous_files = [
                f for f in image_files if f.name in selected_from_previous
            ]
            max_previous = max_total_batch_size - len(new_batch)
            if max_previous > 0:
                current_batch = previous_files[:max_previous] + new_batch
            else:
                current_batch = new_batch
        
        messages = build_messages(current_batch, prompt)
        
        response = client.chat.completions.create(
            model=model,
            messages=messages,
            max_tokens=1000
        )
        
        content = response.choices[0].message.content or ""
        tokens_used = response.usage.total_tokens if response.usage else 0
        total_tokens += tokens_used
        
        selected_files, reasoning = parse_selected_files(content)
        valid_files = validate_filenames(selected_files, group_dir)
        
        selected_from_previous = valid_files
        all_reasoning.append(f"Batch {batch_num + 1}:\n{reasoning}")
        batch_num += 1
    
    final_reasoning = "\n\n---\n\n".join(all_reasoning)
    return selected_from_previous, final_reasoning, total_tokens
```

---

### Task 4: Generate okay.txt

**Priority: High**

- [ ] Write selected filenames to `okay.txt`
- [ ] One filename per line
- [ ] Store in group folder
- [ ] Handle file write errors
- [ ] Preserve reasoning in separate file (optional)

**Implementation Notes:**
```python
def write_okay_file(
    selected_files: list[str],
    group_dir: Path,
    reasoning: str = None
) -> None:
    okay_path = group_dir / 'okay.txt'
    
    with open(okay_path, 'w') as f:
        for filename in selected_files:
            f.write(f"{filename}\n")
    
    if reasoning:
        reasoning_path = group_dir / 'ai_reasoning.txt'
        with open(reasoning_path, 'w') as f:
            f.write(reasoning)
```

---

### Task 5: Handle API Rate Limits and Retries

**Priority: High**

- [ ] Implement exponential backoff for rate limits
- [ ] Set maximum retry count
- [ ] Track API usage/costs
- [ ] Handle timeout errors
- [ ] Provide user feedback on delays

**Implementation Notes:**
```python
import time
from openai import RateLimitError, APIError

def analyze_with_retry(
    client: OpenAI,
    group_dir: Path,
    config: Config
) -> tuple[list[str], str, int]:
    last_error = None
    
    for attempt in range(config.max_retries):
        try:
            return analyze_group_with_batches(client, group_dir, config)
        except RateLimitError as e:
            last_error = e
            if attempt < config.max_retries - 1:
                delay = config.base_delay * (2 ** attempt)
                print(f"Rate limited. Retrying in {delay}s...")
                time.sleep(delay)
            else:
                raise
        except APIError as e:
            last_error = e
            if attempt < config.max_retries - 1:
                print(f"API error: {e}. Retrying...")
                time.sleep(config.base_delay)
            else:
                raise
    
    raise last_error or Exception("Unknown error after retries")
```

---

### Task 6: Batch Process All Groups

**Priority: High**

- [ ] Find all group folders
- [ ] Process each group sequentially
- [ ] Display progress
- [ ] Generate summary report
- [ ] Track total API usage

**Implementation Notes:**
```python
def process_all_groups(previews_dir: Path, config: Config) -> dict:
    client = get_client()
    report = {
        'processed': 0,
        'selected_total': 0,
        'errors': [],
        'groups': []
    }
    
    groups = list(previews_dir.rglob('group_*'))
    total = len(groups)
    
    for idx, group_dir in enumerate(groups, 1):
        print(f"Processing {idx}/{total}: {group_dir.name}")
        
        try:
            selected, reasoning, tokens = analyze_with_retry(client, group_dir, config)
            write_okay_file(selected, group_dir, reasoning)
            
            report['processed'] += 1
            report['selected_total'] += len(selected)
            report['groups'].append({
                'group': group_dir.name,
                'selected': len(selected),
                'files': selected,
                'tokens': tokens
            })
        except Exception as e:
            report['errors'].append({
                'group': group_dir.name,
                'error': str(e)
            })
    
    return report
```

---

### Task 7: Create Darktable Lua Integration

**Priority: Medium**

- [ ] Add "AI Find Good Ones" menu item
- [ ] Call Python script from Lua
- [ ] Display progress dialog
- [ ] Show selection summary
- [ ] Highlight selected images in Darktable

**Implementation Notes:**
```lua
local dt = require "darktable"

dt.register_lib(
    "PhotoEditor_ai_select",
    "AI Find Good Ones",
    true,
    true,
    {},
    dt.new_widget("button") {
        label = "Find Good Ones with AI",
        clicked_callback = function()
            local cmd = "python3 scripts/ai_find_good_ones.py --all"
            local result = dt.control.execute(cmd)
        end
    }
)
```

---

### Task 8: Create Python CLI Script

**Priority: Medium**

- [ ] Create `scripts/ai_find_good_ones.py`
- [ ] Parse command-line arguments
- [ ] Support single group or batch processing
- [ ] Implement progress bar
- [ ] Generate JSON report

**Implementation Notes:**
```python
#!/usr/bin/env python3
"""
Find good photos using AI analysis.

Usage:
    python ai_find_good_ones.py --all
    python ai_find_good_ones.py --group group_001_morning_light
    python ai_find_good_ones.py --input ~/Pictures/Spectra/previews/
    python ai_find_good_ones.py --min-select 2 --max-select 5
"""

import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description='Find good photos using AI')
    parser.add_argument('--all', action='store_true', help='Process all groups')
    parser.add_argument('--group', type=str, help='Process specific group')
    parser.add_argument('--input', type=str, help='Input directory')
    parser.add_argument('--min-select', type=int, default=2, help='Minimum selections')
    parser.add_argument('--max-select', type=int, default=5, help='Maximum selections')
    parser.add_argument('--max-photos', type=int, default=10, help='Max photos per batch')
    parser.add_argument('--max-total-batch', type=int, default=15, help='Max total photos per API call')
    parser.add_argument('--model', type=str, default='gpt-4o', help='OpenAI model')
    parser.add_argument('--report', type=str, help='Output report file (JSON)')
    args = parser.parse_args()
    
    pass

if __name__ == '__main__':
    main()
```

---

## Dependencies

### Python Dependencies
```
openai>=1.0.0
Pillow>=9.0.0
```

### Lua Dependencies
- Darktable 4.x or later

### External Dependencies
- OpenAI API key
- OpenAI API credits

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| openai_api_key | string | - | API key (env var or config) |
| model | string | "gpt-4o" | OpenAI model to use |
| min_selections | int | 2 | Minimum photos to select |
| max_selections | int | 5 | Maximum photos to select |
| max_photos_per_batch | int | 10 | Maximum new photos per batch |
| max_total_batch_size | int | 15 | Maximum total photos per API call |
| max_retries | int | 3 | Max retries on API errors |
| base_delay | float | 1.0 | Base delay for backoff (seconds) |
| save_reasoning | bool | true | Save AI reasoning to file |

## Acceptance Criteria

- [ ] Correctly identifies best photos from each group
- [ ] `okay.txt` created with valid filenames
- [ ] Handles API rate limits gracefully
- [ ] Progress displayed during processing
- [ ] Errors reported clearly
- [ ] API usage tracked
- [ ] Batch processing works for large groups

## Cost Considerations

- **GPT-4o Vision**: ~$2.50 per 1000 images (input)
- **Typical batch**: 10-15 images per group
- **Estimated cost**: $0.01-0.05 per group

## Estimated Effort

- OpenAI integration: 3-4 hours
- Prompt engineering: 2-3 hours
- CLI script: 2-3 hours
- Darktable Lua integration: 2-3 hours
- Testing: 2-3 hours
- **Total: 11-16 hours**

## Related Features

- [Group Previews](./group_previews.md) - Creates groups to analyze
- [AI Culling Photo](./ai_culling_photo.md) - Uses `okay.txt` for rating