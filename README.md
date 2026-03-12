# Spectra

AI-powered Darktable plugin that analyzes and transforms your photos through the spectrum of editing.

Spectra automates the complete photo editing workflow using computer vision and AI APIs, helping photographers cull, rate, and edit their photos more efficiently.

Supports OpenAI, Ollama, vLLM, and other OpenAI-compatible API providers.

## Features

- **Create Previews** - Generate low-resolution JPEG previews from RAW images for faster processing
- **Group Previews** - Automatically group similar photos using embedding-based computer vision
- **AI Find Good Ones** - Use AI to select the best photos from each group
- **AI Culling** - Rate photos using AI based on composition, exposure, and emotional impact
- **Apply AI Workflow** - Automatically apply Darktable's scene-referred workflow adjustments based on AI analysis

## Requirements

- Darktable 4.x or later
- Python 3.8+ (3.11+ recommended for built-in TOML support)
- API key for AI features (OpenAI or compatible provider)

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/KakiGit/Spectra.git
cd Spectra
```

### 2. Install Python Dependencies

```bash
pip install -r scripts/requirements.txt
```

### 3. Copy Lua Files to Darktable

Copy the Lua modules to Darktable's Lua directory:

```bash
mkdir -p ~/.config/darktable/lua/contrib/
cp -r lua/contrib/Spectra ~/.config/darktable/lua/contrib/
```

### 4. Copy Python Scripts

Copy the Python scripts to the Spectra scripts directory:

```bash
mkdir -p ~/Pictures/Spectra/scripts/
cp scripts/*.py ~/Pictures/Spectra/scripts/
```

### 5. Enable the Plugin in Darktable

Edit or create the Darktable Lua startup file:

```bash
mkdir -p ~/.config/darktable/lua/
echo 'require "contrib/Spectra/create_previews"' >> ~/.config/darktable/lua/launcher.lua
echo 'require "contrib/Spectra/group_previews"' >> ~/.config/darktable/lua/launcher.lua
echo 'require "contrib/Spectra/ai_find_good_ones"' >> ~/.config/darktable/lua/launcher.lua
echo 'require "contrib/Spectra/ai_cull_photos"' >> ~/.config/darktable/lua/launcher.lua
echo 'require "contrib/Spectra/apply_workflow"' >> ~/.config/darktable/lua/launcher.lua
```

### 6. Restart Darktable

Restart Darktable to load the new modules. You should see new panels in the right sidebar in lighttable view.

## Configuration

### AI Configuration

The AI features require configuration for the API. Create a configuration file at `~/.config/spectra/config.toml`:

```toml
# Required: Your API key
api_key = "your-api-key-here"

# Optional: Custom base URL for OpenAI-compatible APIs
# Examples:
#   - OpenAI: "https://api.openai.com/v1"
#   - Ollama: "http://localhost:11434/v1"
#   - vLLM: "http://localhost:8000/v1"
# base_url = "https://api.openai.com/v1"

# Optional: Default model to use
# model = "gpt-4o"
```

#### Using Custom AI Providers

Spectra supports any OpenAI-compatible API. To use with local models:

**Ollama:**
```toml
api_key = "ollama"  # Any non-empty value works
base_url = "http://localhost:11434/v1"
model = "llava"  # Or your preferred vision model
```

**vLLM:**
```toml
api_key = "vllm"
base_url = "http://localhost:8000/v1"
model = "your-model-name"
```

#### Legacy Configuration

For backward compatibility, you can also use the legacy method:

```bash
mkdir -p ~/.config/spectra/
echo "your-api-key-here" > ~/.config/spectra/openai_key
```

### Darktable Preferences

Each module has configurable settings accessible via **Darktable Preferences → Lua options**:

| Setting | Module | Description | Default |
|---------|--------|-------------|---------|
| Preview max dimension | Create Previews | Longest edge for preview images (px) | 1920 |
| Preview JPEG quality | Create Previews | JPEG quality for previews (1-100) | 85 |
| Model | AI modules | Model for vision analysis | gpt-4o |
| API Key | AI modules | API key (optional, overrides config file) | - |
| Base URL | AI modules | Custom API endpoint URL | - |
| Min selections | AI Find Good Ones | Minimum photos to select per group | 2 |
| Max selections | AI Find Good Ones | Maximum photos to select per group | 5 |
| Max retries | AI modules | Max retries on API errors | 3 |
| Adjustment intensity | Apply Workflow | Intensity of applied adjustments | 1.0 |

## Usage Workflow

1. **Create Previews** - Select images in Darktable and click "Export Selected Previews" to generate low-resolution JPEGs
2. **Group Previews** - Click to automatically group similar photos using computer vision
3. **AI Find Good Ones** - Let AI select the best photos from each group (creates `okay.txt`)
4. **AI Culling** - Rate selected photos using AI analysis
5. **Apply AI Workflow** - Automatically apply Darktable scene-referred adjustments to selected photos

## Directory Structure

```
~/Pictures/Spectra/
├── previews/
│   └── {film_roll_name}/
│       ├── group_001_{label}/
│       │   ├── IMG_0001.jpg
│       │   ├── IMG_0002.jpg
│       │   ├── okay.txt         # AI-selected best photos
│       │   └── ai_reasoning.txt # AI reasoning (optional)
│       └── group_002_{label}/
└── scripts/
    ├── create_previews.py
    ├── group_previews.py
    ├── ai_find_good_ones.py
    ├── ai_cull_photos.py
    └── apply_workflow.py
```

## Cost Considerations

AI features use vision-capable models:

**OpenAI GPT-4o Vision:**
- ~$2.50 per 1000 images (input)
- Typical batch: 10-15 images per group
- Estimated cost: $0.01-0.05 per group

**Local Models (Ollama, vLLM):**
- Free (runs on your hardware)
- Requires sufficient GPU/CPU resources
- May be slower depending on hardware

## Troubleshooting

### "API key not configured" error
Create the configuration file at `~/.config/spectra/config.toml` with your API key.

### "API key not found" error
Ensure your configuration file contains a valid `api_key` entry:
```toml
api_key = "your-api-key-here"
```

### Connection errors with custom endpoints
- Verify the `base_url` is correct and accessible
- For Ollama, ensure Ollama is running: `ollama serve`
- For vLLM, check that the server is running on the specified port

### "Script not found" error
Verify the Python scripts are installed in `~/Pictures/Spectra/scripts/`.

### Modules not appearing in Darktable
- Check that the Lua files are in `~/.config/darktable/lua/contrib/Spectra/`
- Verify the `launcher.lua` file exists and contains the require statements
- Restart Darktable after making changes

## License

GNU General Public License v3.0 (GPL-3.0)

This project is licensed under GPL v3 to maintain compatibility with Darktable's licensing.
See the [LICENSE](LICENSE) file for details.