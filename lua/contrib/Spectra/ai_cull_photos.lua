--[[
AI Cull Photos - Darktable Lua Module

Rate photos in Darktable using AI analysis. The AI evaluates preview
images and assigns star ratings (0-4, with 5 reserved for manual sorting)
based on technical quality and artistic merit.

File: ~/.config/darktable/lua/contrib/Spectra/ai_cull_photos.lua
]]

local dt = require "darktable"
local du = require "lib/dtutils"

du.check_min_api_version("7.0.0", "ai_cull_photos")

local MODULE_NAME = "Spectra_ai_cull_photos"
local DEFAULT_REJECT_THRESHOLD = 0
local PREVIEWS_BASE_DIR = "~/Pictures/Spectra/previews/"
local SCRIPTS_DIR = "~/Pictures/Spectra/scripts/"
local LOG_FILE = "/tmp/spectra_ai_cull_photos.log"

local function log(message)
    local timestamp = os.date("%Y-%m-%d %H:%M:%S")
    local log_line = string.format("[%s] %s\n", timestamp, message)
    local f = io.open(LOG_FILE, "a")
    if f then
        f:write(log_line)
        f:close()
    end
    dt.print_log("ai_cull_photos: " .. message)
end

local gettext = dt.gettext.gettext

local function _(msgid)
  return gettext(msgid)
end

local script_data = {}

script_data.metadata = {
  name = "ai_cull_photos",
  purpose = "AI photo culling",
  author = "Spectra",
  help = "https://github.com/example/photoeditor"
}

script_data.destroy = nil
script_data.destroy_method = nil
script_data.restart = nil
script_data.show = nil

local ai_culler = {}

local function sanitize_filename(name)
    return name:gsub("[^%w%-%_%.]", "_")
end

local function expand_tilde(path)
    if path:sub(1, 1) == "~" then
        return os.getenv("HOME") .. path:sub(2)
    end
    return path
end

local function get_script_path()
    local scripts_dir = expand_tilde(SCRIPTS_DIR)
    return scripts_dir .. "/ai_cull_photos.py"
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

local function count_score_files(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local cmd = 'find "' .. expanded .. '" -maxdepth 2 -name "*_score.json" 2>/dev/null | wc -l'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return tonumber(result) or 0
    end
    return 0
end

local function count_group_folders(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local cmd = 'find "' .. expanded .. '" -maxdepth 1 -type d -name "group_*" 2>/dev/null | wc -l'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return tonumber(result) or 0
    end
    return 0
end

local function run_ai_culler(input_dir, reject_threshold, output_path, report_dir)
    log("run_ai_culler: Starting")
    log("run_ai_culler: input_dir=" .. tostring(input_dir))
    
    local script_path = get_script_path()
    log("run_ai_culler: script_path=" .. tostring(script_path))
    
    if not file_exists(script_path) then
        log("run_ai_culler: ERROR - Script not found")
        dt.print("Error: ai_cull_photos.py script not found")
        return false, "Script not found"
    end
    
    local cmd_parts = {
        "python3",
        '"' .. expand_tilde(script_path) .. '"',
        "--all",
        "--input", '"' .. expand_tilde(input_dir) .. '"',
        "--reject-threshold", tostring(reject_threshold)
    }
    
    if output_path then
        table.insert(cmd_parts, "--output")
        table.insert(cmd_parts, '"' .. expand_tilde(output_path) .. '"')
    end
    
    if report_dir then
        table.insert(cmd_parts, "--report-dir")
        table.insert(cmd_parts, '"' .. expand_tilde(report_dir) .. '"')
    end

    local cmd = table.concat(cmd_parts, " ")
    log("run_ai_culler: Executing: " .. cmd)
    
    dt.print("Running AI photo culling... This may take a while.")
    
    local handle = io.popen(cmd .. " 2>&1")
    if not handle then
        dt.print("Error: Failed to execute script")
        return false, "Execution failed"
    end
    
    local output = handle:read("*a")
    local success, exit_reason = handle:close()
    
    if success then
        dt.print("AI photo culling complete!")
        return true, output
    else
        dt.print("Error during AI culling. Check console for details.")
        return false, output
    end
end

local function get_basename(filename)
    return filename:match("^(.+)%..+$") or filename
end

local function apply_ratings_from_lua_txt(txt_path)
    log("apply_ratings_from_lua_txt: Opening " .. tostring(txt_path))
    local txt_file = io.open(txt_path, "r")
    if not txt_file then
        log("apply_ratings_from_lua_txt: ERROR - Could not open file")
        dt.print("Error: Could not open ratings file")
        return 0, 0
    end
    
    local ratings = {}
    for line in txt_file:lines() do
        local filename, rating = line:match("^([^|]+)|(%d+)$")
        if filename and rating then
            local basename = get_basename(filename)
            table.insert(ratings, {filename = filename, basename = basename, rating = tonumber(rating)})
            log("apply_ratings_from_lua_txt: Parsed " .. filename .. " (basename: " .. basename .. ") -> " .. rating)
        end
    end
    txt_file:close()
    
    local total_ratings = #ratings
    log("apply_ratings_from_lua_txt: Parsed " .. total_ratings .. " ratings")
    
    local applied = 0
    local failed = 0
    
    local images = {}
    local collection = dt.collection
    if not collection or #collection == 0 then
        log("apply_ratings_from_lua_txt: No images in current collection")
        return 0, total_ratings
    end
    
    for _, img in ipairs(collection) do
        if img and img.filename then
            table.insert(images, {filename = img.filename, basename = get_basename(img.filename), img = img})
        end
    end
    
    log("apply_ratings_from_lua_txt: Built images table with " .. #images .. " entries")
    
    if #images < total_ratings then
        log("apply_ratings_from_lua_txt: Note: Collection has " .. #images .. " images, ratings file has " .. total_ratings .. " entries")
    end
    
    for i, item in ipairs(ratings) do
        local found = false
        
        dt.print(string.format("Rating %d/%d: %s", i, total_ratings, item.basename))
        
        for _, entry in ipairs(images) do
            if entry.basename == item.basename then
                entry.img.rating = item.rating
                applied = applied + 1
                found = true
                log("apply_ratings_from_lua_txt: Applied rating " .. item.rating .. " to " .. entry.filename)
                break
            end
        end
        if not found then
            log("apply_ratings_from_lua_txt: Failed to find " .. item.basename)
            failed = failed + 1
        end
    end
    
    log("apply_ratings_from_lua_txt: Applied " .. applied .. ", failed " .. failed)
    return applied, failed
end

local function run_cull_with_settings(roll_name, group_count, image_count)
    log("run_cull_with_settings: Starting for roll=" .. tostring(roll_name))
    
    local reject_threshold = dt.preferences.read(MODULE_NAME, "reject_threshold", "integer")
    if reject_threshold == 0 then
        reject_threshold = DEFAULT_REJECT_THRESHOLD
    end
    
    dt.print(string.format("Culling %d images in %d groups", image_count, group_count))
    
    local preview_dir = expand_tilde(PREVIEWS_BASE_DIR) .. "/" .. (roll_name or "unknown")
    local output_path = "/tmp/spectra_ratings.json"
    
    local success, output = run_ai_culler(
        preview_dir,
        reject_threshold,
        output_path,
        nil
    )
    
    if success then
        local lua_txt_path = "/tmp/spectra_ratings_lua.txt"
        local applied, failed = apply_ratings_from_lua_txt(lua_txt_path)
        log("run_cull_with_settings: Applied " .. applied .. " ratings, " .. failed .. " failed")
        dt.print(string.format("Applied %d ratings, %d failed", applied, failed))
    end
end

local function cull_all()
    local roll_name = get_current_roll_name()
    
    if not roll_name then
        dt.print("No film roll selected. Please select an image.")
        return
    end
    
    local preview_dir = expand_tilde(PREVIEWS_BASE_DIR) .. "/" .. sanitize_filename(roll_name)
    
    if not directory_exists(preview_dir) then
        dt.print("Preview directory not found. Please create previews first.")
        return
    end
    
    local group_count = count_group_folders(preview_dir)
    local image_count = count_score_files(preview_dir)
    
    if image_count == 0 then
        dt.print("No score files found. Please run 'AI Find Good Ones' first.")
        return
    end

    run_cull_with_settings(roll_name, group_count, image_count)
end

dt.register_lib(
    MODULE_NAME,
    "Spectra - AI Cull Photos",
    true,
    true,
    {
        [dt.gui.views.lighttable] = {"DT_UI_CONTAINER_PANEL_RIGHT_CENTER", 104}
    },
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "AI Cull Photos",
            tooltip = "Rate all photos with score files using AI",
            clicked_callback = cull_all
        },
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Processes *_score.json files"
        },
        dt.new_widget("label") {
            label = "from AI Find Good Ones"
        }
    }
)

dt.preferences.register(
    MODULE_NAME,
    "reject_threshold",
    "integer",
    "Spectra AI Cull: Reject threshold",
    "Auto-reject images with rating <= threshold (0-5)",
    DEFAULT_REJECT_THRESHOLD,
    0,
    5
)

ai_culler.cull_all = run_ai_culler
ai_culler.apply_ratings = apply_ratings_from_lua_txt
ai_culler.DEFAULT_REJECT_THRESHOLD = DEFAULT_REJECT_THRESHOLD

script_data.data = ai_culler

return script_data