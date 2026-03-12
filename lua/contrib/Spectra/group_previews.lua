--[[
Group Previews - Darktable Lua Module

Groups similar preview images together using embedding-based computer vision,
making the culling process more efficient for photographers.

File: ~/.config/darktable/lua/contrib/Spectra/group_previews.lua
]]

local dt = require "darktable"
local du = require "lib/dtutils"

du.check_min_api_version("7.0.0", "group_previews")

local MODULE_NAME = "Spectra_group_previews"
local DEFAULT_SIMILARITY_THRESHOLD = 0.85
local DEFAULT_MIN_GROUP_SIZE = 2
local DEFAULT_MAX_GROUP_SIZE = 50
local DEFAULT_MODEL = "clip-ViT-B-32"
local PREVIEWS_BASE_DIR = "~/Pictures/Spectra/previews/"
local SCRIPTS_DIR = "~/Pictures/Spectra/scripts/"

local gettext = dt.gettext.gettext

local function _(msgid)
  return gettext(msgid)
end

local script_data = {}

script_data.metadata = {
  name = "group_previews",
  purpose = "Group similar preview images",
  author = "Spectra",
  help = "https://github.com/example/photoeditor"
}

script_data.destroy = nil
script_data.destroy_method = nil
script_data.restart = nil
script_data.show = nil

local group_previews = {}

local function sanitize_filename(name)
    return name:gsub("[^%w%-%_%.]", "_")
end

local function expand_tilde(path)
    if path:sub(1, 1) == "~" then
        return os.getenv("HOME") .. path:sub(2)
    end
    return path
end

local function get_basename(filename)
    local name = filename:match("([^/]+)$")
    if not name then return nil end
    local base = name:match("(.+)%.")
    return base and base:lower()
end

local function debug_log(msg)
    dt.print_log("[Spectra] " .. msg)
end

local function get_preview_dir(roll_name)
    local name = roll_name or "unknown_roll"
    name = sanitize_filename(name)
    local base_dir = expand_tilde(PREVIEWS_BASE_DIR)
    return base_dir .. "/" .. name
end

local function get_script_path()
    local scripts_dir = expand_tilde(SCRIPTS_DIR)
    return scripts_dir .. "/group_previews.py"
end

local function file_exists(path)
    local expanded = expand_tilde(path)
    local file = io.open(expanded, "r")
    if file then
        file:close()
        return true
    end
    return false
end

local function directory_exists(path)
    local expanded = expand_tilde(path)
    local cmd = 'test -d "' .. expanded .. '" && echo "yes" || echo "no"'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return result == "yes"
    end
    return false
end

local function get_current_roll_name()
    local images = dt.gui.selection()
    if #images > 0 then
        local first_image = images[1]
        if first_image.film and first_image.film.path then
            return first_image.film.path:match("([^/]+)$")
        end
    end
    
    local current_view = dt.gui.current_view()
    if current_view and current_view.id == "lighttable" then
        local collected_images = dt.collection
        if #collected_images > 0 then
            local first_image = collected_images[1]
            if first_image.film and first_image.film.path then
                return first_image.film.path:match("([^/]+)$")
            end
        end
    end
    
    return nil
end

local function get_current_film_path()
    local images = dt.gui.selection()
    if #images > 0 then
        debug_log("get_current_film_path: using selection, path=" .. images[1].path)
        return images[1].path
    end
    
    local current_view = dt.gui.current_view()
    if current_view and current_view.id == "lighttable" then
        local collected_images = dt.collection
        if #collected_images > 0 then
            debug_log("get_current_film_path: using collection, path=" .. collected_images[1].path)
            return collected_images[1].path
        end
    end
    
    debug_log("get_current_film_path: no images found")
    return nil
end

local function get_selected_count()
    local images = dt.gui.selection()
    return #images
end

local function get_existing_groups(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local groups = {}
    
    debug_log("get_existing_groups: searching in " .. expanded)
    
    local cmd = 'find "' .. expanded .. '" -maxdepth 1 -type d -name "group_*" 2>/dev/null'
    local handle = io.popen(cmd)
    if not handle then 
        debug_log("get_existing_groups: failed to run find command")
        return groups
    end
    
    for line in handle:lines() do
        local group_name = line:match("([^/]+)$")
        if group_name then
            table.insert(groups, {path = line, name = group_name})
        end
    end
    handle:close()
    
    debug_log("get_existing_groups: found " .. #groups .. " group directories")
    
    return groups
end

local function get_group_images(group_path)
    local images = {}
    local cmd = 'ls "' .. group_path .. '" 2>/dev/null'
    local handle = io.popen(cmd)
    if not handle then return images end
    
    local count = 0
    for line in handle:lines() do
        if line:match("%.jpg$") or line:match("%.JPG$") or line:match("%.jpeg$") or line:match("%.JPEG$") then
            local basename = get_basename(line)
            if basename then
                table.insert(images, basename)
                count = count + 1
            end
        end
    end
    handle:close()
    
    debug_log("get_group_images: found " .. count .. " jpg images in " .. group_path)
    
    return images
end

local function build_image_map(film_path)
    local image_map = {}
    local count = 0
    
    debug_log("Building image map for film path: " .. film_path)
    
    for _, img in ipairs(dt.database) do
        if img.path == film_path then
            local base = img.filename:match("(.+)%.")
            if base then
                image_map[base:lower()] = img
                count = count + 1
            end
        end
    end
    
    debug_log("Found " .. count .. " images in film roll")
    
    return image_map
end

local function apply_darktable_groups(groups, image_map)
    local total_grouped = 0
    local total_groups = 0
    
    debug_log("Processing " .. #groups .. " group directories")
    
    for _, group in ipairs(groups) do
        local images = get_group_images(group.path)
        debug_log("Group " .. group.name .. " has " .. #images .. " images")
        
        if #images >= 2 then
            local leader = nil
            local group_count = 0
            local matched = 0
            
            for _, basename in ipairs(images) do
                local img = image_map[basename]
                if img then
                    matched = matched + 1
                    if not leader then
                        leader = img
                        debug_log("Leader for group: " .. img.filename)
                    else
                        img:group_with(leader)
                        group_count = group_count + 1
                    end
                else
                    debug_log("No match for: " .. basename)
                end
            end
            
            debug_log("Matched " .. matched .. "/" .. #images .. " images in group")
            
            if leader and group_count > 0 then
                leader:make_group_leader()
                total_grouped = total_grouped + group_count + 1
                total_groups = total_groups + 1
            end
        end
    end
    
    return total_grouped, total_groups
end

local function apply_existing_groups(roll_name)
    debug_log("apply_existing_groups called with roll_name: " .. tostring(roll_name))
    
    local preview_dir = get_preview_dir(roll_name)
    debug_log("Preview directory: " .. preview_dir)
    
    local groups = get_existing_groups(preview_dir)
    debug_log("Found " .. #groups .. " existing group directories")
    
    if #groups == 0 then
        return false, "No existing groups found"
    end
    
    local film_path = get_current_film_path()
    debug_log("Film path: " .. tostring(film_path))
    
    if not film_path then
        return false, "Could not determine film path"
    end
    
    local image_map = build_image_map(film_path)
    
    if next(image_map) == nil then
        debug_log("Image map is empty!")
        return false, "No images found in film roll"
    end
    
    dt.print(string.format("Found %d existing groups. Applying to Darktable...", #groups))
    
    local total_grouped, total_groups = apply_darktable_groups(groups, image_map)
    
    debug_log(string.format("Result: %d images in %d groups", total_grouped, total_groups))
    dt.print(string.format("Grouped %d images into %d groups in Darktable", total_grouped, total_groups))
    
    return true, string.format("Grouped %d images", total_grouped)
end

local function run_grouping(roll_name, threshold, min_size, max_size, model, naming, use_symlinks, output_report)
    local preview_dir = get_preview_dir(roll_name)
    
    local existing_groups = get_existing_groups(preview_dir)
    
    if #existing_groups > 0 then
        dt.print(string.format("Found %d existing groups. Applying to Darktable...", #existing_groups))
        local success, msg = apply_existing_groups(roll_name)
        return success, msg
    end
    
    local script_path = get_script_path()
    
    if not file_exists(script_path) then
        dt.print("Error: group_previews.py script not found")
        return false, "Script not found"
    end
    
    if not directory_exists(preview_dir) then
        dt.print("Error: Preview directory not found: " .. roll_name)
        return false, "Preview directory not found"
    end
    
    local cmd_parts = {
        "python3",
        '"' .. expand_tilde(script_path) .. '"',
        "--input", '"' .. expand_tilde(preview_dir) .. '"',
        "--threshold", tostring(threshold),
        "--min-group-size", tostring(min_size),
        "--max-group-size", tostring(max_size),
        "--model", model,
        "--naming", naming
    }
    
    if not use_symlinks then
        table.insert(cmd_parts, "--copy")
    end
    
    if output_report then
        table.insert(cmd_parts, "--output-report")
        table.insert(cmd_parts, '"' .. expand_tilde(output_report) .. '"')
    end
    
    local cmd = table.concat(cmd_parts, " ")
    
    dt.print("Grouping previews... This may take a few minutes.")
    
    local handle = io.popen(cmd .. " 2>&1")
    if not handle then
        dt.print("Error: Failed to execute grouping script")
        return false, "Execution failed"
    end
    
    local output = handle:read("*a")
    local success, exit_reason = handle:close()
    
    if success then
        local groups = get_existing_groups(preview_dir)
        if #groups > 0 then
            dt.print(string.format("Python grouping complete. Applying %d groups to Darktable...", #groups))
            apply_existing_groups(roll_name)
            return true, output
        else
            dt.print("Grouping completed but no groups were created.")
            return true, output
        end
    else
        dt.print("Error during grouping. Check console for details.")
        return false, output
    end
end

local function run_grouping_with_settings(roll_name)
    local threshold = dt.preferences.read(MODULE_NAME, "similarity_threshold", "float")
    if threshold == 0 then
        threshold = DEFAULT_SIMILARITY_THRESHOLD
        dt.preferences.write(MODULE_NAME, "similarity_threshold", "float", threshold)
    end
    
    local min_size = dt.preferences.read(MODULE_NAME, "min_group_size", "integer")
    if min_size == 0 then
        min_size = DEFAULT_MIN_GROUP_SIZE
        dt.preferences.write(MODULE_NAME, "min_group_size", "integer", min_size)
    end
    
    local max_size = dt.preferences.read(MODULE_NAME, "max_group_size", "integer")
    if max_size == 0 then
        max_size = DEFAULT_MAX_GROUP_SIZE
        dt.preferences.write(MODULE_NAME, "max_group_size", "integer", max_size)
    end
    
    local naming = dt.preferences.read(MODULE_NAME, "naming_strategy", "string")
    if naming == "" then
        naming = "numbered"
        dt.preferences.write(MODULE_NAME, "naming_strategy", "string", naming)
    end
    
    local use_symlinks = dt.preferences.read(MODULE_NAME, "use_symlinks", "bool")
    
    dt.print(string.format("Grouping previews (threshold: %.2f, groups: %d-%d)", threshold, min_size, max_size))
    run_grouping(
        roll_name,
        threshold,
        min_size,
        max_size,
        DEFAULT_MODEL,
        naming,
        use_symlinks
    )
end

local function group_current_roll()
    local roll_name = get_current_roll_name()
    
    if not roll_name then
        dt.print("No film roll selected. Please select an image.")
        return
    end
    
    run_grouping_with_settings(roll_name)
end

local function group_selected_roll()
    local roll_name = get_current_roll_name()
    
    if not roll_name then
        dt.print("No film roll selected. Please select an image from the roll to group.")
        return
    end
    
    local preview_dir = get_preview_dir(roll_name)
    if not directory_exists(preview_dir) then
        dt.print("Preview directory not found. Please create previews first.")
        return
    end
    
    run_grouping_with_settings(roll_name)
end

local function apply_groups_only()
    local roll_name = get_current_roll_name()
    
    if not roll_name then
        dt.print("No film roll selected. Please select an image.")
        return
    end
    
    local preview_dir = get_preview_dir(roll_name)
    local groups = get_existing_groups(preview_dir)
    
    if #groups == 0 then
        dt.print("No existing groups found. Run grouping first.")
        return
    end
    
    apply_existing_groups(roll_name)
end

dt.register_lib(
    MODULE_NAME,
    "Spectra - Group Previews",
    true,
    true,
    {
        [dt.gui.views.lighttable] = {"DT_UI_CONTAINER_PANEL_RIGHT_CENTER", 101}
    },
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "Group Current Roll",
            tooltip = "Group preview images in the current film roll by visual similarity",
            clicked_callback = group_current_roll
        },
        dt.new_widget("button") {
            label = "Apply Existing Groups",
            tooltip = "Apply existing preview groups to Darktable without re-running Python",
            clicked_callback = apply_groups_only
        },
        dt.new_widget("button") {
            label = "Group Selected Roll",
            tooltip = "Group preview images for the selected film roll",
            clicked_callback = group_selected_roll
        },
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Settings:"
        },
        dt.new_widget("label") {
            label = string.format("Threshold: %.2f", DEFAULT_SIMILARITY_THRESHOLD)
        },
        dt.new_widget("label") {
            label = string.format("Min group: %d", DEFAULT_MIN_GROUP_SIZE)
        },
        dt.new_widget("label") {
            label = string.format("Model: %s", DEFAULT_MODEL)
        }
    }
)

dt.preferences.register(
    MODULE_NAME,
    "similarity_threshold",
    "float",
    "Spectra: Grouping similarity threshold",
    "Minimum similarity for grouping images (0.0-1.0)",
    DEFAULT_SIMILARITY_THRESHOLD,
    0.0,
    1.0,
    0.01
)

dt.preferences.register(
    MODULE_NAME,
    "min_group_size",
    "integer",
    "Spectra: Minimum group size",
    "Minimum number of images per group",
    DEFAULT_MIN_GROUP_SIZE,
    1,
    100
)

dt.preferences.register(
    MODULE_NAME,
    "max_group_size",
    "integer",
    "Spectra: Maximum group size",
    "Maximum number of images per group",
    DEFAULT_MAX_GROUP_SIZE,
    1,
    500
)

dt.preferences.register(
    MODULE_NAME,
    "naming_strategy",
    "string",
    "Spectra: Group naming strategy",
    "How to name groups (numbered or time-based)",
    "numbered"
)

dt.preferences.register(
    MODULE_NAME,
    "use_symlinks",
    "bool",
    "Spectra: Use symlinks for grouping",
    "Create symlinks instead of copying files",
    true
)

dt.preferences.register(
    MODULE_NAME,
    "model_name",
    "string",
    "Spectra: CLIP model name",
    "CLIP model for image embeddings",
    DEFAULT_MODEL
)

group_previews.group_roll = run_grouping
group_previews.get_current_roll_name = get_current_roll_name
group_previews.get_current_film_path = get_current_film_path
group_previews.apply_existing_groups = apply_existing_groups
group_previews.DEFAULT_SIMILARITY_THRESHOLD = DEFAULT_SIMILARITY_THRESHOLD
group_previews.DEFAULT_MIN_GROUP_SIZE = DEFAULT_MIN_GROUP_SIZE
group_previews.DEFAULT_MODEL = DEFAULT_MODEL

script_data.data = group_previews

return script_data