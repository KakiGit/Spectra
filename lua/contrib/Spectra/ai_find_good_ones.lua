--[[
AI Photo Scoring - Darktable Lua Module

Use OpenAI's Vision API to score photos in groups.
Each photo is scored on a 1-10 scale across 6 categories.

File: ~/.config/darktable/lua/contrib/Spectra/ai_find_good_ones.lua
]]

local dt = require "darktable"
local du = require "lib/dtutils"

du.check_min_api_version("7.0.0", "ai_find_good_ones")

local MODULE_NAME = "Spectra_ai_find_good_ones"
local DEFAULT_MODEL = "gpt-4o"
local DEFAULT_MAX_RETRIES = 3
local PREVIEWS_BASE_DIR = "~/Pictures/Spectra/previews/"
local SCRIPTS_DIR = "~/Pictures/Spectra/scripts/"
local LOG_FILE = "/tmp/spectra_ai_find_good_ones.log"

local function log(message)
    local timestamp = os.date("%Y-%m-%d %H:%M:%S")
    local log_line = string.format("[%s] %s\n", timestamp, message)
    local f = io.open(LOG_FILE, "a")
    if f then
        f:write(log_line)
        f:close()
    end
    dt.print_log("ai_find_good_ones: " .. message)
end

local gettext = dt.gettext.gettext

local function _(msgid)
  return gettext(msgid)
end

local script_data = {}

script_data.metadata = {
  name = "ai_find_good_ones",
  purpose = "AI photo scoring",
  author = "Spectra",
  help = "https://github.com/example/photoeditor"
}

script_data.destroy = nil
script_data.destroy_method = nil
script_data.restart = nil
script_data.show = nil

local ai_scorer = {}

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
    return scripts_dir .. "/ai_find_good_ones.py"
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

local function count_groups(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local cmd = 'find "' .. expanded .. '" -maxdepth 2 -type d -name "group_*" 2>/dev/null | wc -l'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return tonumber(result) or 0
    end
    return 0
end

local function read_config_value(key)
    local config_file = expand_tilde("~/.config/spectra/config.toml")
    if not file_exists(config_file) then
        return nil
    end
    local f = io.open(config_file, "r")
    if not f then
        return nil
    end
    local content = f:read("*all")
    f:close()
    
    local value = content:match(key .. '%s*=%s*"([^"]+)"')
    return value
end

local function check_api_key()
    local config_file = expand_tilde("~/.config/spectra/config.toml")
    log("check_api_key: Checking config file at " .. config_file)
    
    if file_exists(config_file) then
        local f = io.open(config_file, "r")
        if f then
            local content = f:read("*all")
            f:close()
            if content:match('api_key%s*=%s*"[^"]+"') then
                log("check_api_key: Found API key in config.toml")
                return true
            else
                log("check_api_key: config.toml exists but no api_key found")
            end
        end
    else
        log("check_api_key: config.toml not found")
    end
    
    local legacy_key_file = expand_tilde("~/.config/spectra/openai_key")
    if file_exists(legacy_key_file) then
        log("check_api_key: Found legacy key file")
        return true
    end
    
    local pref_key = dt.preferences.read(MODULE_NAME, "api_key", "string")
    if pref_key and pref_key ~= "" then
        log("check_api_key: Found API key in preferences")
        return true
    end
    
    log("check_api_key: No API key found in any location")
    return false
end

local function run_ai_scorer(input_dir, model, max_retries, re_evaluate, report_path, api_key, base_url)
    log("run_ai_scorer: Starting")
    log("run_ai_scorer: input_dir=" .. tostring(input_dir))
    log("run_ai_scorer: model override=" .. tostring(model))
    log("run_ai_scorer: re_evaluate=" .. tostring(re_evaluate))
    
    local script_path = get_script_path()
    log("run_ai_scorer: script_path=" .. tostring(script_path))
    
    if not file_exists(script_path) then
        log("run_ai_scorer: ERROR - Script not found at " .. script_path)
        dt.print("Error: ai_find_good_ones.py script not found")
        return false, "Script not found"
    end
    log("run_ai_scorer: Script file exists")
    
    if not check_api_key() then
        log("run_ai_scorer: ERROR - API key not configured")
        dt.print("Error: API key not configured")
        return false, "API key not found"
    end
    log("run_ai_scorer: API key check passed")
    
    local cmd_parts = {
        "python3",
        '"' .. expand_tilde(script_path) .. '"',
        "--input", '"' .. expand_tilde(input_dir) .. '"',
        "--max-retries", tostring(max_retries)
    }
    
    if model and model ~= "" then
        table.insert(cmd_parts, "--model")
        table.insert(cmd_parts, model)
        log("run_ai_scorer: Passing model override: " .. model)
    else
        log("run_ai_scorer: Not passing model, will use config.toml or default")
    end
    
    if api_key and api_key ~= "" then
        table.insert(cmd_parts, "--api-key")
        table.insert(cmd_parts, '"' .. api_key .. '"')
        log("run_ai_scorer: Passing API key override from preferences")
    else
        log("run_ai_scorer: Not passing API key, will use config.toml")
    end
    
    if base_url and base_url ~= "" then
        table.insert(cmd_parts, "--base-url")
        table.insert(cmd_parts, '"' .. base_url .. '"')
        log("run_ai_scorer: Passing base_url override: " .. base_url)
    else
        log("run_ai_scorer: Not passing base_url, will use config.toml or default")
    end
    
    if re_evaluate then
        table.insert(cmd_parts, "--re-evaluate")
    end
    log("run_ai_scorer: re_evaluate=" .. tostring(re_evaluate))
    
    if report_path then
        table.insert(cmd_parts, "--report")
        table.insert(cmd_parts, '"' .. expand_tilde(report_path) .. '"')
    end

    local cmd = table.concat(cmd_parts, " ")
    log("run_ai_scorer: Executing command: " .. cmd)
    
    dt.print("Scoring photos with AI... This may take a while.")
    
    local handle = io.popen(cmd .. " 2>&1")
    if not handle then
        log("run_ai_scorer: ERROR - Failed to popen command")
        dt.print("Error: Failed to execute script")
        return false, "Execution failed"
    end
    
    local output = handle:read("*a")
    local success, exit_reason = handle:close()
    
    log("run_ai_scorer: Command completed")
    log("run_ai_scorer: success=" .. tostring(success) .. ", exit_reason=" .. tostring(exit_reason))
    log("run_ai_scorer: Output length=" .. string.len(output))
    
    if string.len(output) > 0 then
        log("run_ai_scorer: Output preview: " .. string.sub(output, 1, 500))
    end
    
    if success then
        log("run_ai_scorer: SUCCESS - AI photo scoring complete")
        dt.print("AI photo scoring complete!")
        return true, output
    else
        log("run_ai_scorer: ERROR - AI scoring failed. Output: " .. output)
        dt.print("Error during AI scoring. Check console for details.")
        return false, output
    end
end

local function run_ai_for_group(input_dir, group_name, model, re_evaluate, api_key, base_url)
    local script_path = get_script_path()
    
    if not file_exists(script_path) then
        dt.print("Error: ai_find_good_ones.py script not found")
        return false, "Script not found"
    end
    
    if not check_api_key() then
        dt.print("Error: API key not configured")
        return false, "API key not found"
    end
    
    local cmd_parts = {
        "python3",
        '"' .. expand_tilde(script_path) .. '"',
        "--group", group_name,
        "--input", '"' .. expand_tilde(input_dir) .. '"',
        "--model", model
    }
    
    if api_key and api_key ~= "" then
        table.insert(cmd_parts, "--api-key")
        table.insert(cmd_parts, '"' .. api_key .. '"')
    end
    
    if base_url and base_url ~= "" then
        table.insert(cmd_parts, "--base-url")
        table.insert(cmd_parts, '"' .. base_url .. '"')
    end
    
    if re_evaluate then
        table.insert(cmd_parts, "--re-evaluate")
    end

    local cmd = table.concat(cmd_parts, " ")
    
    dt.print("Scoring photos in group " .. group_name .. " with AI...")
    
    local handle = io.popen(cmd .. " 2>&1")
    if not handle then
        dt.print("Error: Failed to execute script")
        return false, "Execution failed"
    end
    
    local output = handle:read("*a")
    local success, exit_reason = handle:close()
    
    if success then
        dt.print("AI scoring complete for " .. group_name)
        return true, output
    else
        dt.print("Error scoring group. Check console for details.")
        return false, output
    end
end

local function run_scorer_with_settings(roll_name, group_count)
    log("run_scorer_with_settings: Starting for roll=" .. tostring(roll_name) .. ", groups=" .. tostring(group_count))
    
    local config_model = read_config_value("model")
    local config_base_url = read_config_value("base_url")
    log("run_scorer_with_settings: config.toml model=" .. tostring(config_model) .. ", base_url=" .. tostring(config_base_url))
    
    local pref_model = dt.preferences.read(MODULE_NAME, "model", "string")
    local model = nil
    if pref_model and pref_model ~= "" and pref_model ~= DEFAULT_MODEL and pref_model ~= config_model then
        model = pref_model
        log("run_scorer_with_settings: Using model from preferences: " .. model)
    end
    
    local max_retries = dt.preferences.read(MODULE_NAME, "max_retries", "integer")
    if max_retries == 0 then
        max_retries = DEFAULT_MAX_RETRIES
    end
    
    local pref_api_key = dt.preferences.read(MODULE_NAME, "api_key", "string")
    local api_key = nil
    if pref_api_key and pref_api_key ~= "" then
        api_key = pref_api_key
        log("run_scorer_with_settings: Using API key from preferences")
    end
    
    local pref_base_url = dt.preferences.read(MODULE_NAME, "base_url", "string")
    local base_url = nil
    if pref_base_url and pref_base_url ~= "" and pref_base_url ~= config_base_url then
        base_url = pref_base_url
        log("run_scorer_with_settings: Using base_url from preferences: " .. base_url)
    end
    
    local re_evaluate = dt.preferences.read(MODULE_NAME, "re_evaluate", "bool")
    
    log("run_scorer_with_settings: model override=" .. tostring(model) .. ", max_retries=" .. tostring(max_retries))
    log("run_scorer_with_settings: base_url override=" .. tostring(base_url))
    log("run_scorer_with_settings: re_evaluate=" .. tostring(re_evaluate))
    
    if not check_api_key() then
        log("run_scorer_with_settings: ERROR - API key not configured")
        dt.print("Error: API key not configured")
        return
    end
    
    dt.print(string.format("Scoring photos in %d groups", group_count))
    
    local preview_dir = expand_tilde(PREVIEWS_BASE_DIR) .. "/" .. (roll_name or "unknown")
    log("run_scorer_with_settings: preview_dir=" .. preview_dir)
    
    run_ai_scorer(
        preview_dir,
        model,
        max_retries,
        re_evaluate,
        nil,
        api_key,
        base_url
    )
end

local function score_all_groups()
    log("score_all_groups: Starting")
    
    local roll_name = get_current_roll_name()
    log("score_all_groups: roll_name=" .. tostring(roll_name))
    
    if not roll_name then
        log("score_all_groups: ERROR - No film roll selected")
        dt.print("No film roll selected. Please select an image.")
        return
    end
    
    local preview_dir = expand_tilde(PREVIEWS_BASE_DIR) .. "/" .. sanitize_filename(roll_name)
    log("score_all_groups: preview_dir=" .. preview_dir)
    
    if not directory_exists(preview_dir) then
        log("score_all_groups: ERROR - Preview directory not found")
        dt.print("Preview directory not found. Please create previews first.")
        return
    end
    log("score_all_groups: Preview directory exists")
    
    local group_count = count_groups(preview_dir)
    log("score_all_groups: group_count=" .. tostring(group_count))
    
    if group_count == 0 then
        log("score_all_groups: ERROR - No groups found")
        dt.print("No groups found. Please create groups first.")
        return
    end

    run_scorer_with_settings(roll_name, group_count)
end

local function score_first_group()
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
    
    if not check_api_key() then
        dt.print("Error: API key not configured. Create ~/.config/spectra/config.toml")
        return
    end
    
    local cmd = 'find "' .. preview_dir .. '" -type d -name "group_*" 2>/dev/null | head -1'
    local handle = io.popen(cmd)
    local group_name = nil
    
    if handle then
        local first_group = handle:read("*l")
        handle:close()
        if first_group then
            group_name = first_group:match("group_[^/]+$")
        end
    end
    
    if not group_name then
        dt.print("No groups found. Please create groups first.")
        return
    end
    
    local model = dt.preferences.read(MODULE_NAME, "model", "string")
    if model == "" or model == nil then model = DEFAULT_MODEL end
    
    local api_key = dt.preferences.read(MODULE_NAME, "api_key", "string")
    if api_key == nil then api_key = "" end
    
    local base_url = dt.preferences.read(MODULE_NAME, "base_url", "string")
    if base_url == nil then base_url = "" end
    
    local re_evaluate = dt.preferences.read(MODULE_NAME, "re_evaluate", "bool")

    run_ai_for_group(preview_dir, group_name, model, re_evaluate, api_key, base_url)
end

dt.register_lib(
    MODULE_NAME,
    "Spectra - AI Photo Scoring",
    true,
    true,
    {
        [dt.gui.views.lighttable] = {"DT_UI_CONTAINER_PANEL_RIGHT_CENTER", 103}
    },
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "Score All Photos",
            tooltip = "Score all photos in all groups using AI",
            clicked_callback = score_all_groups
        },
        dt.new_widget("button") {
            label = "Score First Group",
            tooltip = "Score photos in the first group using AI",
            clicked_callback = score_first_group
        },
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Requires OpenAI API key"
        }
    }
)

dt.preferences.register(
    MODULE_NAME,
    "model",
    "string",
    "Spectra AI: Model",
    "Model to use for vision analysis",
    DEFAULT_MODEL
)

dt.preferences.register(
    MODULE_NAME,
    "api_key",
    "string",
    "Spectra AI: API Key",
    "API key (optional, overrides config file)",
    ""
)

dt.preferences.register(
    MODULE_NAME,
    "base_url",
    "string",
    "Spectra AI: Base URL",
    "Custom API endpoint URL (optional, for Ollama, vLLM, etc.)",
    ""
)

dt.preferences.register(
    MODULE_NAME,
    "max_retries",
    "integer",
    "Spectra AI: Max retries",
    "Maximum retries on API errors",
    DEFAULT_MAX_RETRIES,
    0,
    10
)

dt.preferences.register(
    MODULE_NAME,
    "re_evaluate",
    "bool",
    "Spectra AI: Re-evaluate",
    "Re-score photos that already have scores",
    false
)

ai_scorer.score_all = run_ai_scorer
ai_scorer.score_for_group = run_ai_for_group
ai_scorer.DEFAULT_MODEL = DEFAULT_MODEL
ai_scorer.DEFAULT_MAX_RETRIES = DEFAULT_MAX_RETRIES

script_data.data = ai_scorer

return script_data