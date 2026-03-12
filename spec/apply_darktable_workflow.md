# Feature: Apply Darktable Scene-Referred Workflow

## Overview

Use AI to analyze preview images and automatically apply Darktable scene-referred workflow adjustments. This feature analyzes each photo's technical characteristics and suggests/applies optimal adjustments based on the scene-referred workflow methodology.

## Expertise Required

- Professional photo editor: Deep understanding of Darktable's scene-referred workflow
- Software developer: OpenAI API integration and Darktable Lua parameter manipulation

## Reference

- [Darktable Scene-Referred Workflow](https://avidandrew.com/darktable-scene-referred-workflow.html)

## Requirements

### Functional Requirements

1. Analyze preview images using OpenAI Vision API
2. Identify issues: exposure, contrast, color balance, highlights, shadows
3. Suggest specific Darktable module adjustments
4. Apply adjustments via Darktable Lua API
5. Create before/after comparison
6. Allow manual refinement after AI application

### Technical Requirements

1. **Python Implementation**
   - OpenAI Vision API for image analysis
   - Structured output for adjustment parameters
   - Integration with Darktable

2. **Darktable Lua Integration**
   - Apply parameters to specific modules
   - Create new edit history entry
   - Support undo/redo

3. **Configuration**
   - Model selection
   - Adjustment intensity
   - Module enable/disable

## Scene-Referred Workflow Modules

| Module | Purpose | Key Parameters |
|--------|---------|----------------|
| Exposure | Base exposure adjustment | exposure |
| Filmic RGB | Tone mapping, contrast | black_exposure, white_exposure, contrast, saturation |
| Tone Equalizer | Shadows/highlights | mask, curve_points |
| Color Calibration | White balance, color | illuminant, coefficients, saturation |
| Color Balance RGB | Color grading | shadows, midtones, highlights |
| Local Contrast | Micro-contrast | amount, scale |

## Tasks

### Task 1: Study Scene-Referred Workflow

**Priority: High**

- [ ] Fetch and analyze workflow documentation from reference URL
- [ ] Document key adjustment steps and their order
- [ ] Map workflow to Darktable modules
- [ ] Identify parameter ranges and typical values
- [ ] Create parameter mapping documentation

**Implementation Notes:**
```python
WORKFLOW_STEPS = [
    {
        'order': 1,
        'module': 'exposure',
        'description': 'Set base exposure',
        'parameters': ['exposure'],
        'range': {'exposure': (-3.0, 3.0)}
    },
    {
        'order': 2,
        'module': 'filmicrgb',
        'description': 'Tone mapping and contrast',
        'parameters': ['black_exposure', 'white_exposure', 'contrast', 'saturation'],
        'range': {
            'black_exposure': (-16.0, 0.0),
            'white_exposure': (0.0, 16.0),
            'contrast': (0.0, 2.0),
            'saturation': (0.0, 200.0)
        }
    },
    {
        'order': 3,
        'module': 'toneequal',
        'description': 'Shadows/highlights balance',
        'parameters': ['mask', 'curve_points'],
        'complex': True
    },
    {
        'order': 4,
        'module': 'channelmixerrgb',
        'description': 'Color calibration',
        'parameters': ['illuminant', 'red_R', 'red_G', 'red_B', 'green_R', 'green_G', 'green_B', 'blue_R', 'blue_G', 'blue_B', 'saturation'],
        'range': {'saturation': (0.0, 200.0)}
    },
    {
        'order': 5,
        'module': 'colorbalancergb',
        'description': 'Color grading',
        'parameters': ['shadows', 'midtones', 'highlights'],
        'complex': True
    }
]
```

---

### Task 2: Design Analysis Prompt

**Priority: High**

- [ ] Create prompt for technical analysis
- [ ] Request structured adjustment recommendations
- [ ] Include module parameter format
- [ ] Handle edge cases (already processed images)
- [ ] Optimize for consistent output

**Implementation Notes:**
```python
ANALYSIS_PROMPT = """
You are a professional photo editor with expertise in Darktable's scene-referred workflow.
Analyze this image and recommend specific adjustments for the following modules:

1. EXPOSURE MODULE
   - Current exposure analysis
   - Recommended exposure adjustment (-3.0 to +3.0 EV)

2. FILMIC RGB MODULE
   - Black exposure (shadows): -16.0 to 0.0
   - White exposure (highlights): 0.0 to 16.0
   - Contrast: 0.0 to 2.0
   - Saturation: 0.0 to 200.0

3. TONE EQUALIZER MODULE
   - Shadows/highlights balance
   - Describe overall intent

4. COLOR CALIBRATION MODULE
   - White balance assessment
   - Color cast detection
   - Saturation adjustment: 0.0 to 200.0

5. COLOR BALANCE RGB MODULE
   - Shadows tint
   - Midtones adjustment
   - Highlights tint

6. LOCAL CONTRAST MODULE
   - Amount: 0.0 to 5.0
   - Scale: 0.0 to 100.0

Analyze:
- Overall exposure: underexposed, overexposed, or balanced?
- Dynamic range: compressed, expanded, or normal?
- Color temperature: warm, cool, or neutral?
- Contrast: flat, punchy, or harsh?
- Highlights: clipped, preserved, or dull?
- Shadows: blocked, lifted, or natural?

Respond in JSON format:
{
    "analysis": {
        "exposure": "brief analysis",
        "dynamic_range": "brief analysis",
        "color": "brief analysis",
        "contrast": "brief analysis"
    },
    "adjustments": {
        "exposure": {"exposure": <value>},
        "filmicrgb": {
            "black_exposure": <value>,
            "white_exposure": <value>,
            "contrast": <value>,
            "saturation": <value>
        },
        "toneequal": {"description": "<intent>"},
        "channelmixerrgb": {"saturation": <value>},
        "colorbalancergb": {"description": "<intent>"},
        "localcontrast": {
            "amount": <value>,
            "scale": <value>
        }
    }
}
"""
```

---

### Task 3: Implement AI Analysis

**Priority: High**

- [ ] Load preview image
- [ ] Encode for API
- [ ] Send to OpenAI Vision API
- [ ] Parse JSON response
- [ ] Validate parameter ranges

**Implementation Notes:**
```python
import json
import re
from openai import OpenAI
from pathlib import Path
import base64

def analyze_image(
    client: OpenAI,
    image_path: Path,
    model: str = "gpt-4o"
) -> dict:
    with open(image_path, 'rb') as f:
        image_base64 = base64.standard_b64encode(f.read()).decode('utf-8')
    
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": ANALYSIS_PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{image_base64}"
                        }
                    }
                ]
            }
        ],
        response_format={"type": "json_object"},
        max_tokens=1500
    )
    
    content = response.choices[0].message.content
    result = json.loads(content)
    
    # Validate and clamp parameters
    validated = validate_adjustments(result.get('adjustments', {}))
    
    return {
        'analysis': result.get('analysis', {}),
        'adjustments': validated
    }

def validate_adjustments(adjustments: dict) -> dict:
    validated = {}
    
    # Validate exposure
    if 'exposure' in adjustments:
        exp = adjustments['exposure'].get('exposure', 0)
        validated['exposure'] = {'exposure': max(-3.0, min(3.0, float(exp)))}
    
    # Validate filmicrgb
    if 'filmicrgb' in adjustments:
        filmic = adjustments['filmicrgb']
        validated['filmicrgb'] = {
            'black_exposure': max(-16.0, min(0.0, float(filmic.get('black_exposure', -8.0)))),
            'white_exposure': max(0.0, min(16.0, float(filmic.get('white_exposure', 4.0)))),
            'contrast': max(0.0, min(2.0, float(filmic.get('contrast', 1.0)))),
            'saturation': max(0.0, min(200.0, float(filmic.get('saturation', 100.0))))
        }
    
    # Validate other modules...
    
    return validated
```

---

### Task 4: Define Parameter Mapping

**Priority: High**

- [ ] Map JSON parameters to Darktable Lua API
- [ ] Create parameter validation functions
- [ ] Handle complex parameters (curves, matrices)
- [ ] Create default fallback values
- [ ] Document parameter relationships

**Implementation Notes:**
```python
PARAMETER_MAPPING = {
    'exposure': {
        'module': 'exposure',
        'params': {
            'exposure': 'exposure'
        }
    },
    'filmicrgb': {
        'module': 'filmicrgb',
        'params': {
            'black_exposure': 'shadows_range',
            'white_exposure': 'highlights_range',
            'contrast': 'contrast',
            'saturation': 'saturation'
        }
    },
    'channelmixerrgb': {
        'module': 'channelmixerrgb',
        'params': {
            'saturation': 'saturation'
        }
    },
    'localcontrast': {
        'module': 'localcontrast',
        'params': {
            'amount': 'amount',
            'scale': 'scale'
        }
    }
}
```

---

### Task 5: Apply Adjustments via Darktable Lua

**Priority: High**

- [ ] Create Lua function to enable module
- [ ] Create Lua function to set module parameters
- [ ] Handle module not available cases
- [ ] Create undo point before applying
- [ ] Apply adjustments in correct order

**Implementation Notes:**
```lua
-- File: ~/.config/darktable/lua/contrib/PhotoEditor/apply_workflow.lua
local dt = require "darktable"

local function apply_adjustments(image, adjustments)
    -- Create undo point
    dt.database.begin_transaction()
    
    -- Apply exposure
    if adjustments.exposure then
        local mod = image:get_module("exposure")
        if mod then
            mod:enable()
            mod:set_param("exposure", adjustments.exposure.exposure)
        end
    end
    
    -- Apply filmicrgb
    if adjustments.filmicrgb then
        local mod = image:get_module("filmicrgb")
        if mod then
            mod:enable()
            mod:set_param("shadows_range", adjustments.filmicrgb.black_exposure)
            mod:set_param("highlights_range", adjustments.filmicrgb.white_exposure)
            mod:set_param("contrast", adjustments.filmicrgb.contrast)
            mod:set_param("saturation", adjustments.filmicrgb.saturation)
        end
    end
    
    -- Apply other modules...
    
    dt.database.commit_transaction()
    return true
end

local function apply_workflow_from_json(image_path, json_path)
    local json = require "dkjson"
    local file = io.open(json_path, "r")
    local content = file:read("*all")
    file:close()
    
    local data = json.decode(content)
    local adjustments = data.adjustments
    
    -- Find image by path
    local images = dt.database.images
    for _, img in ipairs(images) do
        if img.path == image_path then
            apply_adjustments(img, adjustments)
            return true
        end
    end
    
    return false, "Image not found"
end

-- Register function
dt.register_event("apply_workflow", "shortcut",
    function(event, shortcut)
        local json_path = dt.gui.file_chooser_dialog("Select adjustments JSON")
        if json_path then
            apply_workflow_from_json(nil, json_path)
        end
    end
)
```

---

### Task 6: Batch Process Images

**Priority: High**

- [ ] Process multiple images from `okay.txt`
- [ ] Process all images in a group
- [ ] Process entire roll
- [ ] Display progress
- [ ] Generate summary report

**Implementation Notes:**
```python
def batch_process(
    client: OpenAI,
    image_paths: list[Path],
    output_dir: Path
) -> list[dict]:
    results = []
    total = len(image_paths)
    
    for idx, image_path in enumerate(image_paths, 1):
        print(f"Processing {idx}/{total}: {image_path.name}")
        
        try:
            analysis = analyze_image(client, image_path)
            
            # Save analysis for Lua to apply
            analysis_path = output_dir / f"{image_path.stem}_adjustments.json"
            with open(analysis_path, 'w') as f:
                json.dump(analysis, f, indent=2)
            
            results.append({
                'image': str(image_path),
                'analysis_path': str(analysis_path),
                'analysis': analysis['analysis'],
                'success': True
            })
        except Exception as e:
            results.append({
                'image': str(image_path),
                'error': str(e),
                'success': False
            })
    
    return results
```

---

### Task 7: Create Before/After Comparison

**Priority: Medium**

- [ ] Export original preview
- [ ] Export preview with adjustments
- [ ] Create side-by-side comparison image
- [ ] Create report with comparisons

**Implementation Notes:**
```python
from PIL import Image, ImageDraw

def create_comparison(
    original_path: Path,
    adjusted_path: Path,
    output_path: Path
) -> None:
    original = Image.open(original_path)
    adjusted = Image.open(adjusted_path)
    
    # Ensure same size
    height = max(original.height, adjusted.height)
    width = original.width + adjusted.width + 20
    
    comparison = Image.new('RGB', (width, height), (50, 50, 50))
    comparison.paste(original, (0, 0))
    comparison.paste(adjusted, (original.width + 20, 0))
    
    # Add labels
    draw = ImageDraw.Draw(comparison)
    draw.text((10, 10), "Original", fill=(255, 255, 255))
    draw.text((original.width + 30, 10), "Adjusted", fill=(255, 255, 255))
    
    comparison.save(output_path, 'JPEG', quality=90)
```

---

### Task 8: Create Darktable Lua Integration

**Priority: Medium**

- [ ] Add "Apply AI Workflow" menu item
- [ ] Options: single image, selected images, rated 3+ stars
- [ ] Call Python analysis script
- [ ] Apply adjustments after analysis
- [ ] Show before/after preview

**Implementation Notes:**
```lua
dt.register_lib(
    "PhotoEditor_workflow",
    "Apply AI Workflow",
    true,
    true,
    {},
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "Analyze Current Image",
            clicked_callback = function()
                local img = dt.gui.selection[1]
                if img then
                    local cmd = string.format(
                        "python3 scripts/apply_workflow.py --image '%s'",
                        img.path
                    )
                    dt.control.execute(cmd)
                end
            end
        },
        dt.new_widget("button") {
            label = "Analyze Selected Images",
            clicked_callback = function()
                -- Process selected images
            end
        },
        dt.new_widget("button") {
            label = "Analyze Rated Images (3+ stars)",
            clicked_callback = function()
                -- Process images with rating >= 3
            end
        }
    }
)
```

---

### Task 9: Create Python CLI Script

**Priority: Medium**

- [ ] Create `scripts/apply_workflow.py`
- [ ] Parse command-line arguments
- [ ] Support single image or batch
- [ ] Generate analysis reports
- [ ] Integration with Darktable

**Implementation Notes:**
```python
#!/usr/bin/env python3
"""
Apply Darktable scene-referred workflow using AI analysis.

Usage:
    python apply_workflow.py --image path/to/image.jpg
    python apply_workflow.py --images image1.jpg image2.jpg image3.jpg
    python apply_workflow.py --from-okay path/to/okay.txt
    python apply_workflow.py --roll roll_name --min-rating 3
"""

import argparse
import json
from pathlib import Path

def main():
    parser = argparse.ArgumentParser(description='Apply AI workflow')
    parser.add_argument('--image', type=str, help='Single image to process')
    parser.add_argument('--images', type=str, nargs='+', help='Multiple images')
    parser.add_argument('--from-okay', type=str, help='Read images from okay.txt')
    parser.add_argument('--roll', type=str, help='Process roll with min rating')
    parser.add_argument('--min-rating', type=int, default=3, help='Minimum rating')
    parser.add_argument('--output', type=str, help='Output directory')
    parser.add_argument('--model', type=str, default='gpt-4o', help='OpenAI model')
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
| model | string | "gpt-4o" | OpenAI model to use |
| intensity | float | 1.0 | Adjustment intensity (0.5 = conservative, 1.0 = full) |
| modules_enabled | list | all | Which modules to adjust |
| auto_apply | bool | false | Apply automatically or generate report only |
| create_comparison | bool | true | Generate before/after comparison |

## Workflow Adjustment Order

1. **Exposure** - Set base exposure
2. **Filmic RGB** - Tone mapping and contrast
3. **Tone Equalizer** - Shadows/highlights balance
4. **Color Calibration** - White balance and color
5. **Color Balance RGB** - Color grading
6. **Local Contrast** - Micro-contrast enhancement

## Acceptance Criteria

- [ ] Correctly analyzes preview images
- [ ] Generates valid adjustment parameters
- [ ] Parameters are within acceptable ranges
- [ ] Adjustments applied to correct modules
- [ ] Before/after comparison available
- [ ] Supports batch processing
- [ ] Handles errors gracefully

## Cost Considerations

- **GPT-4o Vision**: ~$2.50 per 1000 images (input)
- **Typical session**: 20-50 images to process
- **Estimated cost**: $0.05-0.15 per session

## Estimated Effort

- Workflow analysis: 3-4 hours
- Prompt engineering: 3-4 hours
- Lua integration: 4-5 hours
- CLI script: 2-3 hours
- Testing: 3-4 hours
- **Total: 15-20 hours**

## Related Features

- [AI Culling Photo](./ai_culling_photo.md) - Provides rated images to process
- [Create Previews](./create_previews.md) - Generates previews for analysis