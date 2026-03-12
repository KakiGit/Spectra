# Feature: AI Culling Photo

## Overview

Rate photos in Darktable using AI analysis. The AI evaluates individual preview images from `okay.txt` selections and assigns star ratings (0-5) based on technical quality and artistic merit.

## Expertise Required

- Professional photo editor: Define rating criteria for professional photography
- Software developer: OpenAI API integration and Darktable Lua API

## Requirements

### Functional Requirements

1. Read selected photos from `okay.txt` files
2. Analyze individual preview images using OpenAI Vision API
3. Assign star ratings (0-5) based on professional criteria
4. Apply ratings in Darktable via Lua API
5. Generate culling report with ratings and reasoning
6. Support configurable rating criteria

### Technical Requirements

1. **Python Implementation**
   - OpenAI Python SDK for image analysis
   - Structured output parsing
   - Batch processing

2. **Darktable Lua Integration**
   - Apply star ratings to images
   - Batch update selected images
   - Integration with Python script

3. **Configuration**
   - Rating criteria customization
   - Model selection

## Rating Scale

| Stars | Meaning | Description |
|-------|---------|-------------|
| 5 | Masterpiece | Exceptional image, portfolio-worthy, competition material |
| 4 | Excellent | Strong image, suitable for client delivery, gallery-worthy |
| 3 | Good | Solid image, usable, meets professional standards |
| 2 | Acceptable | Decent backup option, minor issues |
| 1 | Poor | Significant technical or artistic issues |
| 0 | Reject | Unusable, should be deleted |

## Tasks

### Task 1: Define Rating Criteria

**Priority: High**

- [ ] Document 5-star rating criteria
- [ ] Define technical quality factors (focus, exposure, noise)
- [ ] Define artistic merit factors (composition, emotion, story)
- [ ] Consider context from group/scene
- [ ] Create rating rubric documentation

**Implementation Notes:**
```python
RATING_CRITERIA = {
    5: "Masterpiece: Exceptional composition, perfect exposure, stunning emotion, competition-worthy",
    4: "Excellent: Strong composition, excellent technical quality, suitable for portfolio/client",
    3: "Good: Solid image, minor issues, meets professional standards",
    2: "Acceptable: Usable as backup, noticeable issues, may need significant editing",
    1: "Poor: Significant technical or artistic problems, rarely usable",
    0: "Reject: Unusable, technical failures, should be deleted"
}

RATING_PROMPT = """
You are a professional photo editor evaluating individual photos.
Rate this image on a scale of 0-5 stars based on these criteria:

{criteria}

Evaluate:
1. TECHNICAL QUALITY (40% weight)
   - Focus/Sharpness: Is the subject sharp? Is there motion blur?
   - Exposure: Is it properly exposed? Recoverable highlights/shadows?
   - Noise/Grain: Acceptable noise levels for the intended use?
   - Color: Natural colors, white balance accuracy

2. ARTISTIC MERIT (60% weight)
   - Composition: Rule of thirds, leading lines, framing, balance
   - Emotional Impact: Does it evoke feeling? Tell a story?
   - Moment: Is it the peak moment? Captured decisively?
   - Uniqueness: Is it distinctive or generic?

Respond in EXACTLY this format:
RATING: [0-5]
REASONING: [Brief explanation of the rating]
"""
```

---

### Task 2: Implement Rating Logic

**Priority: High**

- [ ] Load individual preview images
- [ ] Encode for API
- [ ] Send to OpenAI with rating prompt
- [ ] Parse rating from response
- [ ] Validate rating (0-5)

**Implementation Notes:**
```python
from openai import OpenAI
from pathlib import Path
import base64
import re

def rate_single_image(
    client: OpenAI,
    image_path: Path,
    model: str = "gpt-4o"
) -> tuple[int, str]:
    with open(image_path, 'rb') as f:
        image_base64 = base64.standard_b64encode(f.read()).decode('utf-8')
    
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": RATING_PROMPT.format(criteria=RATING_CRITERIA)
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_base64}"
                        }
                    }
                ]
            }
        ],
        max_tokens=500
    )
    
    content = response.choices[0].message.content
    rating, reasoning = parse_rating_response(content)
    
    return rating, reasoning

def parse_rating_response(response: str) -> tuple[int, str]:
    rating_match = re.search(r'RATING:\s*(\d)', response)
    reasoning_match = re.search(r'REASONING:\s*(.+)', response, re.DOTALL)
    
    rating = int(rating_match.group(1)) if rating_match else 3
    rating = max(0, min(5, rating))  # Clamp to 0-5
    
    reasoning = reasoning_match.group(1).strip() if reasoning_match else "No reasoning provided"
    
    return rating, reasoning
```

---

### Task 3: Process Selected Photos from okay.txt

**Priority: High**

- [ ] Read `okay.txt` from each group folder
- [ ] Load each selected image
- [ ] Rate each image
- [ ] Store ratings with image paths
- [ ] Handle missing files

**Implementation Notes:**
```python
def process_okay_files(previews_dir: Path) -> list[dict]:
    client = get_client()
    results = []
    
    for okay_file in previews_dir.rglob('okay.txt'):
        group_dir = okay_file.parent
        with open(okay_file, 'r') as f:
            filenames = [line.strip() for line in f if line.strip()]
        
        for filename in filenames:
            image_path = group_dir / filename
            if not image_path.exists():
                print(f"Warning: {image_path} not found")
                continue
            
            try:
                rating, reasoning = rate_single_image(client, image_path)
                results.append({
                    'path': str(image_path),
                    'group': group_dir.name,
                    'filename': filename,
                    'rating': rating,
                    'reasoning': reasoning
                })
                print(f"Rated {filename}: {rating}/5")
            except Exception as e:
                print(f"Error rating {filename}: {e}")
    
    return results
```

---

### Task 4: Apply Ratings in Darktable

**Priority: High**

- [ ] Create Lua function to set rating
- [ ] Map file path to Darktable image object
- [ ] Apply rating via Lua API
- [ ] Handle images not in Darktable database
- [ ] Create undo capability

**Implementation Notes:**
```lua
-- File: ~/.config/darktable/lua/contrib/PhotoEditor/apply_ratings.lua
local dt = require "darktable"

local function set_rating_by_path(file_path, rating)
    -- Find image in database by path
    local images = dt.database.images
    for _, img in ipairs(images) do
        if img.path == file_path then
            img.rating = rating
            return true
        end
    end
    return false, "Image not found in database"
end

local function apply_ratings_from_json(json_path)
    local json = require "dkjson"
    local file = io.open(json_path, "r")
    local content = file:read("*all")
    file:close()
    
    local ratings = json.decode(content)
    local applied = 0
    local failed = 0
    
    for _, item in ipairs(ratings) do
        local success = set_rating_by_path(item.path, item.rating)
        if success then
            applied = applied + 1
        else
            failed = failed + 1
        end
    end
    
    dt.print(string.format("Applied %d ratings, %d failed", applied, failed))
end

-- Register as callable script
dt.register_event("apply_ratings", "shortcut",
    function(event, shortcut)
        local json_path = dt.gui.file_chooser_dialog("Select ratings JSON")
        if json_path then
            apply_ratings_from_json(json_path)
        end
    end
)
```

---

### Task 5: Generate Culling Report

**Priority: Medium**

- [ ] Create JSON report with ratings and reasoning
- [ ] Create CSV report for spreadsheet import
- [ ] Include summary statistics
- [ ] Sort by rating (highest first)

**Implementation Notes:**
```python
from datetime import datetime
import json
import csv
from pathlib import Path

def generate_reports(results: list[dict], output_dir: Path) -> None:
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    # JSON report
    json_path = output_dir / f'culling_report_{timestamp}.json'
    report = {
        'timestamp': timestamp,
        'total_images': len(results),
        'rating_distribution': calculate_distribution(results),
        'images': sorted(results, key=lambda x: x['rating'], reverse=True)
    }
    with open(json_path, 'w') as f:
        json.dump(report, f, indent=2)
    
    # CSV report
    csv_path = output_dir / f'culling_report_{timestamp}.csv'
    with open(csv_path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['path', 'group', 'filename', 'rating', 'reasoning'])
        writer.writeheader()
        writer.writerows(sorted(results, key=lambda x: x['rating'], reverse=True))
    
    print(f"Reports saved to {output_dir}")

def calculate_distribution(results: list[dict]) -> dict:
    dist = {i: 0 for i in range(6)}
    for r in results:
        dist[r['rating']] += 1
    return dist
```

---

### Task 6: Implement Auto-Reject for Low Ratings

**Priority: Medium**

- [ ] Define reject threshold (default: 0)
- [ ] Option to auto-reject images rated 0
- [ ] Option to mark rejected images with color label
- [ ] Generate reject list for review before deletion

**Implementation Notes:**
```python
def auto_reject(results: list[dict], threshold: int = 0) -> list[dict]:
    rejected = [r for r in results if r['rating'] <= threshold]
    
    # Generate reject list
    reject_list = Path('rejected_images.txt')
    with open(reject_list, 'w') as f:
        for r in rejected:
            f.write(f"{r['path']}\n")
    
    return rejected
```

---

### Task 7: Create Darktable Lua Integration

**Priority: Medium**

- [ ] Add "AI Cull Photos" menu item
- [ ] Call Python script from Lua
- [ ] Display progress dialog
- [ ] Apply ratings after Python completes
- [ ] Show summary dialog

**Implementation Notes:**
```lua
local dt = require "darktable"

dt.register_lib(
    "PhotoEditor_culling",
    "AI Cull Photos",
    true,
    true,
    {},
    dt.new_widget("button") {
        label = "AI Cull Photos",
        clicked_callback = function()
            -- Run Python script
            local json_output = "/tmp/photoeditor_ratings.json"
            local cmd = string.format(
                "python3 scripts/ai_cull_photos.py --all --output %s",
                json_output
            )
            
            dt.print("Running AI culling...")
            local result = dt.control.execute(cmd)
            
            if result == 0 then
                -- Apply ratings
                apply_ratings_from_json(json_output)
                dt.print("AI culling complete!")
            else
                dt.print("AI culling failed. Check console for details.")
            end
        end
    }
)
```

---

### Task 8: Create Python CLI Script

**Priority: Medium**

- [ ] Create `scripts/ai_cull_photos.py`
- [ ] Parse command-line arguments
- [ ] Support single image, group, or batch
- [ ] Implement progress bar
- [ ] Generate reports

**Implementation Notes:**
```python
#!/usr/bin/env python3
"""
Rate photos using AI analysis.

Usage:
    python ai_cull_photos.py --all
    python ai_cull_photos.py --group group_001_morning_light
    python ai_cull_photos.py --image path/to/image.jpg
    python ai_cull_photos.py --input ~/Pictures/PhotoEditor/previews/
    python ai_cull_photos.py --output ratings.json
"""

import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description='Rate photos using AI')
    parser.add_argument('--all', action='store_true', help='Process all groups')
    parser.add_argument('--group', type=str, help='Process specific group')
    parser.add_argument('--image', type=str, help='Rate single image')
    parser.add_argument('--input', type=str, help='Input directory')
    parser.add_argument('--output', type=str, help='Output JSON file')
    parser.add_argument('--model', type=str, default='gpt-4o', help='OpenAI model')
    parser.add_argument('--report-dir', type=str, help='Report output directory')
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
openai>=1.0.0
Pillow>=9.0.0
```

### Lua Dependencies
- Darktable 4.x or later
- dkjson (for JSON parsing)

### External Dependencies
- OpenAI API key
- OpenAI API credits

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| reject_threshold | int | 0 | Auto-reject images with rating ≤ threshold |
| model | string | "gpt-4o" | OpenAI model to use |
| max_retries | int | 3 | Max retries on API errors |
| save_reasoning | bool | true | Save AI reasoning in report |
| report_format | string | "json" | Report format: json, csv, or both |

## Acceptance Criteria

- [ ] Reads `okay.txt` files correctly
- [ ] Rates each image on 0-5 scale
- [ ] Ratings are applied in Darktable
- [ ] Culling report generated
- [ ] Handles API rate limits
- [ ] Progress displayed during processing

## Cost Considerations

- **GPT-4o Vision**: ~$2.50 per 1000 images (input)
- **Typical session**: 50-100 selected images
- **Estimated cost**: $0.10-0.25 per session

## Estimated Effort

- Rating logic: 3-4 hours
- Darktable Lua integration: 3-4 hours
- CLI script: 2-3 hours
- Report generation: 2-3 hours
- Testing: 2-3 hours
- **Total: 12-17 hours**

## Related Features

- [AI Finding Good Ones](./ai_finding_good_ones.md) - Creates `okay.txt` selections
- [Apply Darktable Workflow](./apply_darktable_workflow.md) - Further processing of rated photos