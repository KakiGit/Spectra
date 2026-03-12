# Feature: Create Previews

## Overview

Generate low-resolution JPEG previews from original RAW images for faster processing in subsequent features. This is the first step in the photo editing workflow.

## Expertise Required

- Professional photo editor: Understand optimal preview resolution and quality settings
- Software developer: Efficient batch processing and error handling

## Requirements

### Functional Requirements

1. Generate JPEG previews from RAW images
2. Preview resolution: configurable (default: 1920px longest edge)
3. Output format: JPEG with configurable quality (default: 85%)
4. Preserve original filename in preview
5. Organize previews in structured directory: `~/Pictures/PhotoEditor/previews/$(ROLL_NAME)/`
6. Support both single image and batch export

### Technical Requirements

1. **Darktable Lua Integration**
   - Menu item in Darktable UI
   - Progress indicator during export
   - Error reporting

2. **Python CLI Wrapper** (optional)
   - Standalone script for command-line usage
   - Configuration via arguments or config file

## Directory Structure

```
~/Pictures/PhotoEditor/
└── previews/
    ├── 2024-03-13_Beach_Shoot/
    │   ├── IMG_0001.jpg
    │   ├── IMG_0002.jpg
    │   └── ...
    └── 2024-03-14_Portrait_Session/
        ├── IMG_0100.jpg
        └── ...
```

## Tasks

### Task 1: Define Preview Parameters

**Priority: High**

- [ ] Determine optimal preview resolution (1920px longest edge recommended)
- [ ] Set JPEG quality to 85% (balance between size and quality)
- [ ] Preserve ICC profile if present in original
- [ ] Preserve EXIF metadata (optional, configurable)
- [ ] Define naming convention for preview files

**Implementation Notes:**
- Longest edge 1920px works well for both 4K displays and AI analysis
- 85% JPEG quality is visually lossless for previews
- Consider sRGB color space for previews to ensure compatibility

---

### Task 2: Create Darktable Lua Export Script

**Priority: High**

- [ ] Add menu item under "PhotoEditor" in Darktable
- [ ] Implement export selected images function
- [ ] Implement export entire film roll function
- [ ] Handle existing previews (configurable: overwrite/skip/rename)
- [ ] Display progress dialog during export
- [ ] Implement error handling and user notification

**Implementation Notes:**
```lua
-- File: ~/.config/darktable/lua/contrib/PhotoEditor/create_previews.lua
local dt = require "darktable"
dt.register_lib(
    "PhotoEditor_previews",
    "Create Previews",
    true,
    true,
    {},
    dt.new_widget("button") {
        label = "Export Previews",
        clicked_callback = function()
            -- Export logic here
        end
    }
)
```

---

### Task 3: Create Directory Structure

**Priority: High**

- [ ] Create `~/Pictures/PhotoEditor/previews/` if not exists
- [ ] Create subdirectory based on film roll name
- [ ] Handle special characters in roll names
- [ ] Implement permission checking

**Implementation Notes:**
- Use `os.execute('mkdir -p "' .. path .. '"')` for cross-platform compatibility
- Sanitize roll names to remove invalid file system characters
- Check disk space before starting export

---

### Task 4: Implement Export Logic

**Priority: High**

- [ ] Use Darktable's export functionality via Lua API
- [ ] Configure export format (JPEG) and quality
- [ ] Configure max dimension for resizing
- [ ] Track export progress
- [ ] Log errors and failed exports
- [ ] Generate export summary report

**Implementation Notes:**
```lua
-- Use dt.export module
local format = dt.preferences.read("PhotoEditor", "preview_format", "string")
local max_dimension = dt.preferences.read("PhotoEditor", "preview_max_dimension", "integer")
local quality = dt.preferences.read("PhotoEditor", "preview_quality", "integer")
```

---

### Task 5: Create Python CLI Wrapper (Optional)

**Priority: Medium**

- [ ] Create `scripts/create_previews.py`
- [ ] Parse command-line arguments
- [ ] Support configuration file
- [ ] Implement progress bar
- [ ] Return appropriate exit codes

**Implementation Notes:**
```python
#!/usr/bin/env python3
"""
Create preview images from RAW files.

Usage:
    python create_previews.py --input /path/to/raws --output ~/Pictures/PhotoEditor/previews/roll_name
    python create_previews.py --config preview_config.yaml
"""
```

---

## Dependencies

### Lua Dependencies
- Darktable 4.x or later
- No external Lua libraries required

### Python Dependencies (if using CLI wrapper)
- Python 3.8+
- Pillow (PIL) for image processing
- rawpy for RAW conversion (if not using Darktable)

## Configuration Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| preview_max_dimension | integer | 1920 | Longest edge in pixels |
| preview_quality | integer | 85 | JPEG quality (1-100) |
| preview_format | string | "jpeg" | Output format |
| overwrite_existing | boolean | false | Overwrite existing previews |
| preserve_metadata | boolean | true | Copy EXIF to preview |

## Acceptance Criteria

- [ ] Previews are generated at correct resolution
- [ ] Output quality matches configuration
- [ ] Directory structure is correct
- [ ] Progress is displayed during export
- [ ] Errors are handled gracefully
- [ ] Works with both single and batch export
- [ ] Preview filenames match originals

## Estimated Effort

- Lua module: 4-6 hours
- Python CLI wrapper: 2-3 hours
- Testing: 2-3 hours
- **Total: 8-12 hours**

## Related Features

- [Group Previews](./group_previews.md) - Uses previews for grouping