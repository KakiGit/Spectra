--[[
Create Previews - Darktable Lua Module

Generates low-resolution JPEG previews from original RAW images for faster
processing in subsequent features.

File: ~/.config/darktable/lua/contrib/Spectra/create_previews.lua
]]

local dt = require "darktable"
local du = require "lib/dtutils"

du.check_min_api_version("7.0.0", "create_previews")

local MODULE_NAME = "Spectra_create_previews"
local DEFAULT_MAX_DIMENSION = 1920
local DEFAULT_QUALITY = 85
local PREVIEWS_BASE_DIR = "~/Pictures/Spectra/previews/"

local gettext = dt.gettext.gettext

local function _(msgid)
  return gettext(msgid)
end

local script_data = {}

script_data.metadata = {
  name = "create_previews",
  purpose = "Create preview images",
  author = "Spectra",
  help = "https://github.com/example/photoeditor"
}

script_data.destroy = nil
script_data.destroy_method = nil
script_data.restart = nil
script_data.show = nil

local create_previews = {}

local function sanitize_filename(name)
    return name:gsub("[^%w%-%_%.]", "_")
end

local function expand_tilde(path)
    if path:sub(1, 1) == "~" then
        return os.getenv("HOME") .. path:sub(2)
    end
    return path
end

local function get_preview_dir(film_roll)
    local roll_name = film_roll or "unknown_roll"
    roll_name = sanitize_filename(roll_name)
    local base_dir = expand_tilde(PREVIEWS_BASE_DIR)
    return base_dir .. "/" .. roll_name .. "/"
end

local function create_directory(path)
    local expanded = expand_tilde(path)
    local result = os.execute('mkdir -p "' .. expanded .. '"')
    return result
end

local function check_disk_space(path, required_mb)
    return true
end

local function get_image_roll_name(image)
    if image.film and image.film.path then
        return image.film.path:match("([^/]+)$") or "unknown_roll"
    end
    return "unknown_roll"
end

local function export_image(image, output_dir, max_dimension, quality, overwrite)
    local filename = image.filename
    local basename = filename:match("(.+)%..+$") or filename
    local output_path = output_dir .. "/" .. basename .. ".jpg"
    
    local expanded_output = expand_tilde(output_path)
    
    if not overwrite then
        local file = io.open(expanded_output, "r")
        if file then
            file:close()
            return true, "skipped (exists)"
        end
    end
    
    local jpeg_format = dt.new_format("jpeg")
    jpeg_format.quality = quality
    jpeg_format.max_width = max_dimension
    jpeg_format.max_height = max_dimension
    
    local success = jpeg_format:write_image(image, expanded_output, false)
    
    if success then
        return true, "exported"
    else
        return false, "export failed"
    end
end

local function export_selected_images(images, max_dimension, quality, overwrite)
    local total = #images
    local exported = 0
    local skipped = 0
    local failed = 0
    local results = {}
    
    if total == 0 then
        return results, "No images selected"
    end
    
    local film_roll = get_image_roll_name(images[1])
    local output_dir = get_preview_dir(film_roll)
    
    create_directory(output_dir)
    
    dt.print(string.format("Creating previews for %d images...", total))
    
    for i, image in ipairs(images) do
        local current_film = get_image_roll_name(image)
        if current_film ~= film_roll then
            film_roll = current_film
            output_dir = get_preview_dir(film_roll)
            create_directory(output_dir)
        end
        
        local success, message = export_image(image, output_dir, max_dimension, quality, overwrite)
        
        if success then
            if message == "skipped (exists)" then
                skipped = skipped + 1
            else
                exported = exported + 1
            end
        else
            failed = failed + 1
        end
        
        table.insert(results, {
            image = image,
            success = success,
            message = message
        })
        
        if i % 5 == 0 or i == total then
            dt.print(string.format("Processing: %d/%d", i, total))
        end
    end
    
    local summary = string.format(
        "Export complete: %d exported, %d skipped, %d failed",
        exported, skipped, failed
    )
    
    dt.print(summary)
    
    return results, summary
end

local function export_film_roll(film_roll, max_dimension, quality, overwrite)
    local images = {}
    
    for _, image in ipairs(dt.database) do
        if image.film and image.film.id == film_roll.id then
            table.insert(images, image)
        end
    end
    
    if #images == 0 then
        dt.print("No images found in film roll")
        return {}, "No images found"
    end
    
    return export_selected_images(images, max_dimension, quality, overwrite)
end

local function show_preferences_dialog()
    dt.print("Preferences: Configure preview settings in Darktable preferences -> Lua options")
end

local function export_with_settings(images)
    local max_dimension = dt.preferences.read(MODULE_NAME, "preview_max_dimension", "integer")
    if max_dimension == 0 then
        max_dimension = DEFAULT_MAX_DIMENSION
        dt.preferences.write(MODULE_NAME, "preview_max_dimension", "integer", max_dimension)
    end
    
    local quality = dt.preferences.read(MODULE_NAME, "preview_quality", "integer")
    if quality == 0 then
        quality = DEFAULT_QUALITY
        dt.preferences.write(MODULE_NAME, "preview_quality", "integer", quality)
    end
    
    local overwrite = dt.preferences.read(MODULE_NAME, "overwrite_existing", "bool")
    
    dt.print(string.format("Exporting %d previews (%dpx, Q%d)", #images, max_dimension, quality))
    export_selected_images(images, max_dimension, quality, overwrite)
end

dt.register_lib(
    MODULE_NAME,
    "Spectra - Create Previews",
    true,
    true,
    {
        [dt.gui.views.lighttable] = {"DT_UI_CONTAINER_PANEL_RIGHT_CENTER", 100}
    },
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "Export Selected Previews",
            tooltip = "Export preview JPEGs for selected images",
            clicked_callback = function()
                local images = dt.gui.selection()
                if #images == 0 then
                    dt.print("No images selected")
                    return
                end
                export_with_settings(images)
            end
        },
        dt.new_widget("button") {
            label = "Export Current Film Roll",
            tooltip = "Export preview JPEGs for entire film roll",
            clicked_callback = function()
                local images = dt.gui.selection()
                if #images == 0 then
                    dt.print("Select an image from the film roll to export")
                    return
                end
                
                local film_roll = images[1].film
                if not film_roll then
                    dt.print("Cannot determine film roll")
                    return
                end
                
                export_film_roll(film_roll)
            end
        },
        dt.new_widget("button") {
            label = "Settings",
            tooltip = "Open preview settings",
            clicked_callback = show_preferences_dialog
        }
    }
)

dt.register_event(
    MODULE_NAME,
    "intermediate-export-image",
    function(event, image, filename, format, storage)
        local max_dimension = dt.preferences.read(MODULE_NAME, "preview_max_dimension", "integer")
        if max_dimension == 0 then
            max_dimension = DEFAULT_MAX_DIMENSION
        end
        
        format.max_width = max_dimension
        format.max_height = max_dimension
        
        local quality = dt.preferences.read(MODULE_NAME, "preview_quality", "integer")
        if quality > 0 then
            format.quality = quality
        end
    end
)

dt.preferences.register(
    MODULE_NAME,
    "preview_max_dimension",
    "integer",
    "Spectra: Preview max dimension (px)",
    "Longest edge for preview images",
    DEFAULT_MAX_DIMENSION,
    100,
    10000
)

dt.preferences.register(
    MODULE_NAME,
    "preview_quality",
    "integer",
    "Spectra: Preview JPEG quality",
    "JPEG quality for previews (1-100)",
    DEFAULT_QUALITY,
    1,
    100
)

dt.preferences.register(
    MODULE_NAME,
    "overwrite_existing",
    "bool",
    "Spectra: Overwrite existing previews",
    "Overwrite existing preview files",
    false
)

dt.preferences.register(
    MODULE_NAME,
    "preserve_metadata",
    "bool",
    "Spectra: Preserve EXIF metadata",
    "Copy EXIF metadata to preview files",
    true
)

create_previews.export_selected = export_selected_images
create_previews.export_film_roll = export_film_roll
create_previews.get_preview_dir = get_preview_dir
create_previews.DEFAULT_MAX_DIMENSION = DEFAULT_MAX_DIMENSION
create_previews.DEFAULT_QUALITY = DEFAULT_QUALITY

script_data.data = create_previews

return script_data