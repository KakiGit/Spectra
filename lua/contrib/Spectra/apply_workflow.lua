--[[
Apply Darktable Scene-Referred Workflow - Darktable Lua Module

Use AI to analyze preview images and automatically apply Darktable scene-referred
workflow adjustments. This feature analyzes each photo's technical characteristics
and suggests/applies optimal adjustments based on the scene-referred workflow.

File: ~/.config/darktable/lua/contrib/Spectra/apply_workflow.lua
]]

local dt = require "darktable"
local du = require "lib/dtutils"

du.check_min_api_version("7.0.0", "apply_workflow")

local MODULE_NAME = "Spectra_apply_workflow"
local DEFAULT_MODEL = "gpt-4o"
local DEFAULT_MAX_RETRIES = 3
local DEFAULT_INTENSITY = 1.0
local DEFAULT_NUM_ROUNDS = 1
local DEFAULT_BASE_URL = ""
local PREVIEWS_BASE_DIR = "~/Pictures/Spectra/previews/"
local SCRIPTS_DIR = "~/Pictures/Spectra/scripts/"
local LOG_FILE = "/tmp/spectra_apply_workflow.log"
local ITERATIVE_EXPORT_DIR = "~/.cache/spectra/iterative/"
local RAW_EXTENSIONS = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".raw", ".orf", ".rw2", ".pef", ".srw", ".raf", ".3fr", ".iiq", ".kdc", ".mef", ".nrw", ".ptx", ".r3d", ".sr2", ".srf", ".x3f"}

local function log(message)
    local timestamp = os.date("%Y-%m-%d %H:%M:%S")
    local log_line = string.format("[%s] %s\n", timestamp, message)
    local f = io.open(LOG_FILE, "a")
    if f then
        f:write(log_line)
        f:close()
    end
    dt.print_log("apply_workflow: " .. message)
end

local gettext = dt.gettext.gettext

local function _(msgid)
  return gettext(msgid)
end

local script_data = {}

script_data.metadata = {
  name = "apply_workflow",
  purpose = "Apply AI workflow adjustments",
  author = "Spectra",
  help = "https://github.com/example/photoeditor"
}

local function destroy()
    dt.gui.libs[MODULE_NAME].visible = false
end

local function restart()
    dt.gui.libs[MODULE_NAME].visible = true
end

script_data.destroy = destroy
script_data.destroy_method = "hide"
script_data.restart = restart
script_data.show = restart

local workflow = {}

local extra_prompt_widget = nil
local rounds_entry = nil

local run_single_image_analysis = nil

local function get_basename(filename)
    return filename:match("^(.+)%..+$") or filename
end

local function parse_json_simple(str)
    local function skip_whitespace(s, i)
        while i <= #s and (s:sub(i, i) == ' ' or s:sub(i, i) == '\t' or s:sub(i, i) == '\n' or s:sub(i, i) == '\r') do
            i = i + 1
        end
        return i
    end

    local function parse_value(s, i)
        i = skip_whitespace(s, i)
        if i > #s then return nil, i end

        local c = s:sub(i, i)

        if c == '"' then
            local val = ""
            i = i + 1
            while i <= #s do
                local ch = s:sub(i, i)
                if ch == '\\' then
                    i = i + 1
                    if i <= #s then
                        local esc = s:sub(i, i)
                        if esc == 'n' then val = val .. '\n'
                        elseif esc == 't' then val = val .. '\t'
                        elseif esc == 'r' then val = val .. '\r'
                        else val = val .. esc end
                    end
                elseif ch == '"' then
                    return val, i + 1
                else
                    val = val .. ch
                end
                i = i + 1
            end
            return nil, i
        elseif c == '{' then
            local obj = {}
            i = i + 1
            i = skip_whitespace(s, i)
            if s:sub(i, i) == '}' then return obj, i + 1 end
            while i <= #s do
                i = skip_whitespace(s, i)
                if s:sub(i, i) == '}' then return obj, i + 1 end
                local key, new_i = parse_value(s, i)
                if not key then return nil, i end
                i = skip_whitespace(s, new_i)
                if s:sub(i, i) ~= ':' then return nil, i end
                i = i + 1
                local val
                val, i = parse_value(s, i)
                obj[key] = val
                i = skip_whitespace(s, i)
                if s:sub(i, i) == ',' then i = i + 1 end
            end
            return obj, i
        elseif c == '[' then
            local arr = {}
            i = i + 1
            i = skip_whitespace(s, i)
            if s:sub(i, i) == ']' then return arr, i + 1 end
            while i <= #s do
                i = skip_whitespace(s, i)
                if s:sub(i, i) == ']' then return arr, i + 1 end
                local val
                val, i = parse_value(s, i)
                table.insert(arr, val)
                i = skip_whitespace(s, i)
                if s:sub(i, i) == ',' then i = i + 1 end
            end
            return arr, i
        elseif c == 't' then
            return true, i + 4
        elseif c == 'f' then
            return false, i + 5
        elseif c == 'n' then
            return nil, i + 4
        elseif c == '-' or (c >= '0' and c <= '9') then
            local num_start = i
            if c == '-' then i = i + 1 end
            while i <= #s and ((s:sub(i, i) >= '0' and s:sub(i, i) <= '9') or s:sub(i, i) == '.' or s:sub(i, i) == 'e' or s:sub(i, i) == 'E' or s:sub(i, i) == '+' or s:sub(i, i) == '-') do
                i = i + 1
            end
            return tonumber(s:sub(num_start, i - 1)), i
        end
        return nil, i
    end

    local result, _ = parse_value(str, 1)
    return result
end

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
    return scripts_dir .. "/apply_workflow.py"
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

local function create_directory(path)
    local expanded = expand_tilde(path)
    if not directory_exists(path) then
        os.execute('mkdir -p "' .. expanded .. '"')
    end
end

local function find_original_dir_for_roll(roll_name)
    local film_path = nil
    local images = dt.gui.selection()
    if #images > 0 then
        local first_image = images[1]
        if first_image.film and first_image.film.path then
            film_path = first_image.film.path
        end
    end
    
    if not film_path then
        local current_view = dt.gui.current_view()
        if current_view and current_view.id == "lighttable" then
            local collected_images = dt.collection
            if #collected_images > 0 then
                local first_image = collected_images[1]
                if first_image.film and first_image.film.path then
                    film_path = first_image.film.path
                end
            end
        end
    end
    
    return film_path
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

local function count_okay_files(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local cmd = 'find "' .. expanded .. '" -maxdepth 2 -name "okay.txt" 2>/dev/null | wc -l'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return tonumber(result) or 0
    end
    return 0
end

local function count_images_in_okay_files(preview_dir)
    local expanded = expand_tilde(preview_dir)
    local cmd = 'find "' .. expanded .. '" -name "okay.txt" -exec cat {} \\; 2>/dev/null | grep -v "^$" | wc -l'
    local handle = io.popen(cmd)
    if handle then
        local result = handle:read("*l")
        handle:close()
        return tonumber(result) or 0
    end
    return 0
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

local function run_workflow_analyzer(input_dir, model, max_retries, intensity, output_dir, group_name, api_key, base_url, original_dir, extra_prompt)
    log("run_workflow_analyzer: Starting")
    log("run_workflow_analyzer: input_dir=" .. tostring(input_dir))
    log("run_workflow_analyzer: model override=" .. tostring(model))
    log("run_workflow_analyzer: original_dir=" .. tostring(original_dir))
    log("run_workflow_analyzer: extra_prompt=" .. tostring(extra_prompt and "provided" or "none"))

    local script_path = get_script_path()
    log("run_workflow_analyzer: script_path=" .. tostring(script_path))

    if not file_exists(script_path) then
        log("run_workflow_analyzer: ERROR - Script not found")
        dt.print("Error: apply_workflow.py script not found")
        return false, "Script not found"
    end

    if not check_api_key() then
        log("run_workflow_analyzer: ERROR - API key not configured")
        dt.print("Error: API key not configured")
        return false, "API key not found"
    end

    local auto_apply = dt.preferences.read(MODULE_NAME, "auto_apply", "bool")
    log("run_analysis_with_settings: auto_apply preference = " .. tostring(auto_apply))

    local cmd_parts = {
        "python3",
        '"' .. expand_tilde(script_path) .. '"'
    }

    if group_name then
        table.insert(cmd_parts, "--group")
        table.insert(cmd_parts, group_name)
    else
        table.insert(cmd_parts, "--all")
    end

    table.insert(cmd_parts, "--input")
    table.insert(cmd_parts, '"' .. expand_tilde(input_dir) .. '"')

    if original_dir and original_dir ~= "" then
        table.insert(cmd_parts, "--original-dir")
        table.insert(cmd_parts, '"' .. expand_tilde(original_dir) .. '"')
        log("run_workflow_analyzer: Passing original_dir: " .. original_dir)
    end

    if model and model ~= "" then
        table.insert(cmd_parts, "--model")
        table.insert(cmd_parts, model)
        log("run_workflow_analyzer: Passing model override: " .. model)
    else
        log("run_workflow_analyzer: Not passing model, will use config.toml or default")
    end

    if api_key and api_key ~= "" then
        table.insert(cmd_parts, "--api-key")
        table.insert(cmd_parts, '"' .. api_key .. '"')
        log("run_workflow_analyzer: Passing API key override")
    else
        log("run_workflow_analyzer: Not passing API key, will use config.toml")
    end

    if base_url and base_url ~= "" then
        table.insert(cmd_parts, "--base-url")
        table.insert(cmd_parts, '"' .. base_url .. '"')
        log("run_workflow_analyzer: Passing base_url override: " .. base_url)
    else
        log("run_workflow_analyzer: Not passing base_url, will use config.toml or default")
    end

    table.insert(cmd_parts, "--max-retries")
    table.insert(cmd_parts, tostring(max_retries))
    table.insert(cmd_parts, "--intensity")
    table.insert(cmd_parts, tostring(intensity))

    if output_dir then
        table.insert(cmd_parts, "--output-dir")
        table.insert(cmd_parts, '"' .. expand_tilde(output_dir) .. '"')
    end

    if extra_prompt and extra_prompt ~= "" then
        local escaped_prompt = extra_prompt:gsub('"', '\\"')
        table.insert(cmd_parts, "--extra-prompt")
        table.insert(cmd_parts, '"' .. escaped_prompt .. '"')
        log("run_workflow_analyzer: Passing extra_prompt")
    end

    local cmd = table.concat(cmd_parts, " ")
    log("run_workflow_analyzer: Executing: " .. cmd)

    dt.print("Running AI workflow analysis... This may take a while.")

    local handle = io.popen(cmd .. " 2>&1")
    if not handle then
        log("run_workflow_analyzer: ERROR - Failed to execute")
        dt.print("Error: Failed to execute script")
        return false, "Execution failed"
    end

    local output = handle:read("*a")
    local success, exit_reason = handle:close()

    log("run_workflow_analyzer: Command completed, success=" .. tostring(success))

    if success then
        log("run_workflow_analyzer: SUCCESS")
        dt.print("AI workflow analysis complete!")
        return true, output
    else
        log("run_workflow_analyzer: ERROR - " .. tostring(output))
        dt.print("Error during analysis. Check console for details.")
        return false, output
    end
end

local function wait_for_darkroom(max_wait_ms)
    max_wait_ms = max_wait_ms or 3000
    local start = os.clock()
    while dt.gui.current_view().id ~= "darkroom" do
        if (os.clock() - start) * 1000 > max_wait_ms then
            return false
        end
        dt.control.sleep(50)
    end
    return true
end

local function clear_image_history(image)
    log("clear_image_history: Clearing history for " .. tostring(image and image.filename or "nil"))
    
    if not image then
        log("clear_image_history: ERROR - No image provided")
        return false
    end
    
    local imgid = image.id
    log("clear_image_history: Image ID = " .. tostring(imgid))
    
    local previous_view = dt.gui.current_view()
    local was_in_darkroom = previous_view and previous_view.id == "darkroom"
    
    if was_in_darkroom then
        log("clear_image_history: Switching to lighttable")
        dt.gui.current_view(dt.gui.views.lighttable)
        dt.control.sleep(300)
    end
    
    log("clear_image_history: Calling image:reset()")
    image:reset()
    dt.control.sleep(200)
    
    if was_in_darkroom then
        log("clear_image_history: Switching back to darkroom")
        dt.gui.current_view(dt.gui.views.darkroom)
        dt.control.sleep(500)
        
        if not wait_for_darkroom(5000) then
            log("clear_image_history: WARNING - Failed to switch to darkroom")
            return false
        end
        
        dt.control.sleep(300)
        dt.gui.views.darkroom.display_image(image)
        dt.control.sleep(500)
    end
    
    log("clear_image_history: DONE")
    return true
end

local function apply_adjustments_to_image(image, adjustments, clear_history_flag)
    log("apply_adjustments_to_image: START for image=" .. tostring(image and image.filename or "nil"))

    if not adjustments then
        log("apply_adjustments_to_image: ERROR - No adjustments provided")
        return false, "No adjustments provided"
    end

    local adj_keys = {}
    for k in pairs(adjustments) do table.insert(adj_keys, k) end
    log("apply_adjustments_to_image: adjustments keys: " .. table.concat(adj_keys, ", "))

    local current_view = dt.gui.current_view()
    log("apply_adjustments_to_image: current view id = " .. tostring(current_view and current_view.id or "nil"))
    
    if current_view.id ~= "darkroom" then
        log("apply_adjustments_to_image: ERROR - Not in darkroom view")
        return false, "Not in darkroom view"
    end

    log("apply_adjustments_to_image: Displaying image in darkroom")
    dt.gui.views.darkroom.display_image(image)
    dt.control.sleep(300)
    
    if clear_history_flag then
        log("apply_adjustments_to_image: Clearing history before applying adjustments")
        clear_image_history(image)
    end

    local applied_count = 0

    if adjustments.highlights then
        log("apply_adjustments_to_image: Processing highlights module")
        local mode = adjustments.highlights.mode or "opposed"
        local strength = adjustments.highlights.strength or 0.0
        log("apply_adjustments_to_image: highlights mode=" .. tostring(mode) .. " strength=" .. tostring(strength))
        if strength > 0 then
            local r1 = dt.gui.action("iop/highlights/method", 0, mode, "activate")
            log("apply_adjustments_to_image: highlights method result = " .. tostring(r1))
            dt.control.sleep(50)
            if strength > 0 then
                local r2 = dt.gui.action("iop/highlights/strength", 0, "", "set", strength)
                log("apply_adjustments_to_image: highlights strength result = " .. tostring(r2))
            end
            applied_count = applied_count + 1
        end
    end

    if adjustments.exposure then
        log("apply_adjustments_to_image: Processing exposure module")
        local exp_val = adjustments.exposure.exposure or 0
        local black_val = adjustments.exposure.black or 0
        log("apply_adjustments_to_image: Setting exposure = " .. tostring(exp_val) .. " black = " .. tostring(black_val))
        if exp_val ~= 0 then
            local result = dt.gui.action("iop/exposure/exposure", 0, "", "set", exp_val)
            log("apply_adjustments_to_image: exposure result = " .. tostring(result))
            dt.control.sleep(50)
        end
        if black_val ~= 0 then
            local result2 = dt.gui.action("iop/exposure/black level correction", 0, "", "set", black_val)
            log("apply_adjustments_to_image: black level correction result = " .. tostring(result2))
        end
        dt.control.sleep(100)
        applied_count = applied_count + 1
    end

    if adjustments.filmicrgb then
        log("apply_adjustments_to_image: Processing filmicrgb module")
        local black_pt = adjustments.filmicrgb.black_point_source or -8.0
        local white_pt = adjustments.filmicrgb.white_point_source or 4.0
        local contrast = adjustments.filmicrgb.contrast or 1.0
        local saturation = adjustments.filmicrgb.saturation or 0
        local balance = adjustments.filmicrgb.balance or 0
        log("apply_adjustments_to_image: filmicrgb black=" .. tostring(black_pt) .. " white=" .. tostring(white_pt) .. " contrast=" .. tostring(contrast))
        local r1 = dt.gui.action("iop/filmicrgb/black relative exposure", 0, "", "set", black_pt)
        log("apply_adjustments_to_image: black result = " .. tostring(r1))
        dt.control.sleep(50)
        local r2 = dt.gui.action("iop/filmicrgb/white relative exposure", 0, "", "set", white_pt)
        log("apply_adjustments_to_image: white result = " .. tostring(r2))
        dt.control.sleep(50)
        if contrast ~= 1.0 then
            local r3 = dt.gui.action("iop/filmicrgb/contrast", 0, "", "set", contrast)
            log("apply_adjustments_to_image: contrast result = " .. tostring(r3))
            dt.control.sleep(50)
        end
        if saturation ~= 0 then
            local r4 = dt.gui.action("iop/filmicrgb/extreme luminance saturation", 0, "", "set", saturation)
            log("apply_adjustments_to_image: extreme luminance saturation result = " .. tostring(r4))
            dt.control.sleep(50)
        end
        if balance ~= 0 then
            local r5 = dt.gui.action("iop/filmicrgb/shadows ↔ highlights balance", 0, "", "set", balance)
            log("apply_adjustments_to_image: shadows ↔ highlights balance result = " .. tostring(r5))
        end
        dt.control.sleep(100)
        applied_count = applied_count + 1
    end

    if adjustments.sigmoid then
        log("apply_adjustments_to_image: Processing sigmoid module")
        local contrast = adjustments.sigmoid.middle_grey_contrast or 1.5
        local skew = adjustments.sigmoid.contrast_skewness or 0
        log("apply_adjustments_to_image: sigmoid contrast=" .. tostring(contrast) .. " skew=" .. tostring(skew))
        if contrast ~= 1.5 then
            local r1 = dt.gui.action("iop/sigmoid/contrast", 0, "", "set", contrast)
            log("apply_adjustments_to_image: sigmoid contrast result = " .. tostring(r1))
        end
        if skew ~= 0 then
            local r2 = dt.gui.action("iop/sigmoid/skew", 0, "", "set", skew)
            log("apply_adjustments_to_image: sigmoid skew result = " .. tostring(r2))
        end
        dt.control.sleep(100)
        applied_count = applied_count + 1
    end

    if adjustments.toneequal then
        log("apply_adjustments_to_image: Processing toneequal module")
        local te = adjustments.toneequal
        local bands = {
            {name = "shadows", label = "mid-tones"},
            {name = "midtones", label = "dark highlights"},
            {name = "highlights", label = "highlights"}
        }
        for _, band in ipairs(bands) do
            if te[band.name] and te[band.name] ~= 0 then
                log("apply_adjustments_to_image: toneequal " .. band.name .. " = " .. tostring(te[band.name]))
                local r = dt.gui.action("iop/toneequal/" .. band.label, 0, "", "set", te[band.name])
                log("apply_adjustments_to_image: toneequal " .. band.name .. " result = " .. tostring(r))
                dt.control.sleep(50)
            end
        end
        applied_count = applied_count + 1
    end

    if adjustments.channelmixerrgb then
        log("apply_adjustments_to_image: Processing channelmixerrgb module")
        local cm = adjustments.channelmixerrgb
        local temp = cm.temperature or 5003
        local gamut = cm.gamut or 1.0
        log("apply_adjustments_to_image: channelmixerrgb temp=" .. tostring(temp) .. " gamut=" .. tostring(gamut))
        if temp ~= 5003 then
            local r1 = dt.gui.action("iop/channelmixerrgb/temperature", 0, "", "set", temp)
            log("apply_adjustments_to_image: temperature result = " .. tostring(r1))
            dt.control.sleep(50)
        end
        if gamut ~= 1.0 then
            local r2 = dt.gui.action("iop/channelmixerrgb/gamut compression", 0, "", "set", gamut)
            log("apply_adjustments_to_image: gamut compression result = " .. tostring(r2))
            dt.control.sleep(50)
        end
        applied_count = applied_count + 1
    end

    if adjustments.colorbalancergb then
        log("apply_adjustments_to_image: Processing colorbalancergb module")
        local cb = adjustments.colorbalancergb
        local vibrance = cb.vibrance or 0
        local contrast = cb.contrast or 0
        local sat_global = cb.saturation_global or 0
        local chroma_global = cb.chroma_global or 0
        log("apply_adjustments_to_image: colorbalancergb vibrance=" .. tostring(vibrance) .. " contrast=" .. tostring(contrast))
        if vibrance ~= 0 then
            local r1 = dt.gui.action("iop/colorbalancergb/global vibrance", 0, "", "set", vibrance)
            log("apply_adjustments_to_image: global vibrance result = " .. tostring(r1))
            dt.control.sleep(50)
        end
        if contrast ~= 0 then
            local r2 = dt.gui.action("iop/colorbalancergb/contrast", 0, "", "set", contrast)
            log("apply_adjustments_to_image: contrast result = " .. tostring(r2))
            dt.control.sleep(50)
        end
        if sat_global ~= 0 then
            local r3 = dt.gui.action("iop/colorbalancergb/global saturation", 0, "", "set", sat_global)
            log("apply_adjustments_to_image: global saturation result = " .. tostring(r3))
            dt.control.sleep(50)
        end
        if chroma_global ~= 0 then
            local r4 = dt.gui.action("iop/colorbalancergb/global chroma", 0, "", "set", chroma_global)
            log("apply_adjustments_to_image: global chroma result = " .. tostring(r4))
        end
        applied_count = applied_count + 1
    end

    if adjustments.diffuse then
        log("apply_adjustments_to_image: Processing diffuse module")
        local df = adjustments.diffuse
        local iterations = df.iterations or 1
        local sharpness = df.sharpness or 0
        log("apply_adjustments_to_image: diffuse iterations=" .. tostring(iterations) .. " sharpness=" .. tostring(sharpness))
        if iterations > 1 then
            local r1 = dt.gui.action("iop/diffuse/iterations", 0, "", "set", iterations)
            log("apply_adjustments_to_image: diffuse iterations result = " .. tostring(r1))
            dt.control.sleep(50)
        end
        if sharpness ~= 0 then
            local r2 = dt.gui.action("iop/diffuse/sharpness", 0, "", "set", sharpness)
            log("apply_adjustments_to_image: diffuse sharpness result = " .. tostring(r2))
        end
        applied_count = applied_count + 1
    end

    log("apply_adjustments_to_image: DONE - applied " .. applied_count .. " modules")
    return true, "Applied " .. applied_count .. " modules"
end

local function apply_adjustments_from_json(json_path)
    log("apply_adjustments_from_json: START - " .. tostring(json_path))
    local json_file = io.open(json_path, "r")
    if not json_file then
        log("apply_adjustments_from_json: ERROR - Could not open file")
        dt.print("Error: Could not open adjustments JSON file")
        return 0, 0
    end

    local content = json_file:read("*all")
    json_file:close()
    log("apply_adjustments_from_json: Read " .. #content .. " bytes")
    log("apply_adjustments_from_json: Content preview (first 500 chars): " .. string.sub(content, 1, 500))

    local data = nil
    if cjson then
        log("apply_adjustments_from_json: Using cjson")
        data = cjson.decode(content)
    else
        log("apply_adjustments_from_json: Using parse_json_simple")
        data = parse_json_simple(content)
    end

    if not data then
        log("apply_adjustments_from_json: ERROR - Failed to parse JSON")
        dt.print("Error: Invalid adjustments JSON format")
        return 0, 0
    end

    log("apply_adjustments_from_json: Parsed JSON successfully")

    local applied = 0
    local failed = 0

    local adjustments = data.adjustments
    local image_filename = data.filename or (data.image and data.image:match("([^/]+)$"))

    log("apply_adjustments_from_json: data.adjustments = " .. tostring(adjustments))
    log("apply_adjustments_from_json: data.filename = " .. tostring(data.filename))
    log("apply_adjustments_from_json: data.image = " .. tostring(data.image))
    log("apply_adjustments_from_json: resolved image_filename = " .. tostring(image_filename))

    if not adjustments then
        log("apply_adjustments_from_json: ERROR - No 'adjustments' key in JSON, available keys: " ..
            (function() local t = {} for k in pairs(data) do table.insert(t, k) end return table.concat(t, ", ") end)())
        return 0, 1
    end

    if not image_filename then
        log("apply_adjustments_from_json: ERROR - No filename in JSON")
        return 0, 1
    end

    local image_basename = get_basename(image_filename)
    log("apply_adjustments_from_json: Looking for " .. tostring(image_filename) .. " (basename: " .. image_basename .. ")")

    local collection = dt.collection
    log("apply_adjustments_from_json: dt.collection size = " .. tostring(collection and #collection or "nil"))

    if not collection or #collection == 0 then
        log("apply_adjustments_from_json: ERROR - No images in current collection")
        return 0, 1
    end

    local found = false
    for _, img in ipairs(collection) do
        local img_basename = get_basename(img.filename)
        if img_basename == image_basename then
            found = true
            log("apply_adjustments_from_json: Found matching image: " .. img.filename)
            local success, msg = apply_adjustments_to_image(img, adjustments, true)
            if success then
                applied = applied + 1
                log("apply_adjustments_from_json: Applied adjustments to " .. img.filename)
            else
                failed = failed + 1
                log("apply_adjustments_from_json: Failed to apply: " .. tostring(msg))
            end
            break
        end
    end

    if not found then
        log("apply_adjustments_from_json: WARNING - Image not found in collection. Searched for basename: " .. image_basename)
        log("apply_adjustments_from_json: Collection contains " .. #collection .. " images. First few:")
        for i = 1, math.min(5, #collection) do
            log("apply_adjustments_from_json:   collection[" .. i .. "] = " .. collection[i].filename .. " (basename: " .. get_basename(collection[i].filename) .. ")")
        end
    end

    log("apply_adjustments_from_json: DONE - applied=" .. applied .. " failed=" .. failed)
    return applied, failed
end

local function apply_all_adjustments_from_dir(output_dir)
    log("apply_all_adjustments_from_dir: START, output_dir=" .. tostring(output_dir))
    local expanded = expand_tilde(output_dir)
    log("apply_all_adjustments_from_dir: expanded path=" .. expanded)

    local cmd = 'find "' .. expanded .. '" -name "*_adjustments.json" 2>/dev/null'
    log("apply_all_adjustments_from_dir: running: " .. cmd)
    local handle = io.popen(cmd)

    if not handle then
        log("apply_all_adjustments_from_dir: ERROR - Could not run find command")
        dt.print("Error: Could not find adjustment files")
        return 0, 0
    end

    local json_files = {}
    for line in handle:lines() do
        table.insert(json_files, line)
    end
    handle:close()

    log("apply_all_adjustments_from_dir: Found " .. #json_files .. " JSON files")
    for i, f in ipairs(json_files) do
        log("apply_all_adjustments_from_dir: JSON[" .. i .. "] = " .. f)
    end

    if #json_files == 0 then
        log("apply_all_adjustments_from_dir: WARNING - No JSON files found, check if Python script created them")
        return 0, 0
    end

    local previous_view = dt.gui.current_view()
    local need_view_switch = (previous_view.id ~= "darkroom")
    
    if need_view_switch then
        log("apply_all_adjustments_from_dir: Switching to darkroom view")
        dt.gui.current_view(dt.gui.views.darkroom)
        if not wait_for_darkroom(3000) then
            log("apply_all_adjustments_from_dir: ERROR - Failed to switch to darkroom view")
            dt.print("Error: Could not switch to darkroom view")
            return 0, 0
        end
        log("apply_all_adjustments_from_dir: Now in darkroom view")
    end

    local total_applied = 0
    local total_failed = 0

    for _, json_path in ipairs(json_files) do
        local applied, failed = apply_adjustments_from_json(json_path)
        total_applied = total_applied + applied
        total_failed = total_failed + failed
    end

    if need_view_switch then
        log("apply_all_adjustments_from_dir: Switching back to " .. previous_view.id .. " view")
        dt.gui.current_view(previous_view)
    end

    log("apply_all_adjustments_from_dir: DONE - total_applied=" .. total_applied .. " total_failed=" .. total_failed)
    return total_applied, total_failed
end

local function export_round_image(image, round_num, base_name)
    log("export_round_image: START for " .. tostring(base_name) .. " round " .. tostring(round_num))
    
    local export_dir = expand_tilde(ITERATIVE_EXPORT_DIR)
    create_directory(ITERATIVE_EXPORT_DIR)
    
    local jpeg_format = dt.new_format("jpeg")
    jpeg_format.quality = 90
    jpeg_format.max_width = 1920
    jpeg_format.max_height = 1920
    
    local output_name = string.format("%s_round%d.jpg", base_name, round_num)
    local output_path = export_dir .. "/" .. output_name
    
    local success = jpeg_format:write_image(image, output_path, false)
    
    if success then
        log("export_round_image: SUCCESS - exported to " .. output_path)
        return output_path
    else
        log("export_round_image: ERROR - failed to export")
        return nil
    end
end

local function save_round_adjustments(image, adjustments, round_num, base_name)
    log("save_round_adjustments: Saving adjustments for round " .. tostring(round_num))
    
    local export_dir = expand_tilde(ITERATIVE_EXPORT_DIR)
    create_directory(ITERATIVE_EXPORT_DIR)
    
    local output_name = string.format("%s_round%d.json", base_name, round_num)
    local output_path = export_dir .. "/" .. output_name
    
    local f = io.open(output_path, "w")
    if f then
        f:write('{\n')
        f:write('  "image": "' .. image.filename .. '",\n')
        f:write('  "round": ' .. round_num .. ',\n')
        f:write('  "adjustments": ')
        local adj_json = "{"
        local first = true
        for module_name, params in pairs(adjustments) do
            if not first then adj_json = adj_json .. ", " end
            first = false
            adj_json = adj_json .. '"' .. module_name .. '": {'
            local pfirst = true
            for pname, pval in pairs(params) do
                if not pfirst then adj_json = adj_json .. ", " end
                pfirst = false
                if type(pval) == "string" then
                    adj_json = adj_json .. '"' .. pname .. '": "' .. pval .. '"'
                elseif type(pval) == "number" then
                    adj_json = adj_json .. '"' .. pname .. '": ' .. pval
                elseif type(pval) == "boolean" then
                    adj_json = adj_json .. '"' .. pname .. '": ' .. tostring(pval)
                end
            end
            adj_json = adj_json .. "}"
        end
        adj_json = adj_json .. "}"
        f:write(adj_json .. '\n')
        f:write('}\n')
        f:close()
        log("save_round_adjustments: SUCCESS - saved to " .. output_path)
        return output_path
    else
        log("save_round_adjustments: ERROR - could not open file for writing")
        return nil
    end
end

local function run_analysis_with_settings(roll_name, group_count, image_count, extra_prompt)
    log("run_analysis_with_settings: Starting for roll=" .. tostring(roll_name))

    local config_model = read_config_value("model")
    local config_base_url = read_config_value("base_url")
    log("run_analysis_with_settings: config.toml model=" .. tostring(config_model) .. ", base_url=" .. tostring(config_base_url))

    local pref_model = dt.preferences.read(MODULE_NAME, "model", "string")
    local model = nil
    if pref_model and pref_model ~= "" and pref_model ~= DEFAULT_MODEL and pref_model ~= config_model then
        model = pref_model
        log("run_analysis_with_settings: Using model from preferences: " .. model)
    end

    local max_retries = dt.preferences.read(MODULE_NAME, "max_retries", "integer")
    if max_retries == 0 then
        max_retries = DEFAULT_MAX_RETRIES
    end

    local intensity = dt.preferences.read(MODULE_NAME, "intensity", "float")
    if intensity == 0 then
        intensity = DEFAULT_INTENSITY
    end

    local pref_api_key = dt.preferences.read(MODULE_NAME, "api_key", "string")
    local api_key = nil
    if pref_api_key and pref_api_key ~= "" then
        api_key = pref_api_key
        log("run_analysis_with_settings: Using API key from preferences")
    end

    local pref_base_url = dt.preferences.read(MODULE_NAME, "base_url", "string")
    local base_url = nil
    if pref_base_url and pref_base_url ~= "" and pref_base_url ~= config_base_url then
        base_url = pref_base_url
        log("run_analysis_with_settings: Using base_url from preferences: " .. base_url)
    end

    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = find_original_dir_for_roll(roll_name)
        log("run_analysis_with_settings: use_original=true, found original_dir=" .. tostring(original_dir))
    end

    local auto_apply = true
    log("run_analysis_with_settings: auto_apply preference = " .. tostring(auto_apply))

    if not check_api_key() then
        dt.print("Error: API key not configured")
        return
    end

    dt.print(string.format("Analyzing %d images in %d groups", image_count, group_count))

    local preview_dir = expand_tilde(PREVIEWS_BASE_DIR) .. "/" .. (roll_name or "unknown")
    local output_dir = expand_tilde("~/.cache/spectra/adjustments")
    log("run_analysis_with_settings: preview_dir=" .. preview_dir)
    log("run_analysis_with_settings: output_dir=" .. output_dir)

    local success, output = run_workflow_analyzer(
        preview_dir,
        model,
        max_retries,
        intensity,
        output_dir,
        nil,
        api_key,
        base_url,
        original_dir,
        extra_prompt
    )

    log("run_analysis_with_settings: analyzer success=" .. tostring(success) .. " auto_apply=" .. tostring(auto_apply))

    if success and auto_apply then
        log("run_analysis_with_settings: Calling apply_all_adjustments_from_dir")
        local applied, failed = apply_all_adjustments_from_dir(output_dir)
        log("run_analysis_with_settings: apply result - applied=" .. applied .. " failed=" .. failed)
        dt.print(string.format("Applied adjustments to %d images, %d failed", applied, failed))
    elseif success and not auto_apply then
        log("run_analysis_with_settings: SUCCESS but auto_apply is false, not applying adjustments")
        dt.print("Analysis complete. Enable 'auto_apply' in preferences to auto-apply.")
    end
end

local function get_images_from_groups(preview_dir)
    local images_info = {}
    local cmd = 'find "' .. preview_dir .. '" -type d -name "group_*" 2>/dev/null'
    local handle = io.popen(cmd)
    
    if not handle then return images_info end
    
    local group_dirs = {}
    for line in handle:lines() do
        table.insert(group_dirs, line)
    end
    handle:close()
    
    for _, group_dir in ipairs(group_dirs) do
        local okay_path = group_dir .. "/okay.txt"
        local okay_file = io.open(okay_path, "r")
        if okay_file then
            for line in okay_file:lines() do
                if line and line ~= "" then
                    table.insert(images_info, {
                        filename = line,
                        group_dir = group_dir,
                        preview_path = group_dir .. "/" .. line
                    })
                end
            end
            okay_file:close()
        end
    end
    
    return images_info
end

local function find_image_in_collection(filename)
    local basename = get_basename(filename)
    local collection = dt.collection
    
    if collection then
        for _, img in ipairs(collection) do
            local img_basename = get_basename(img.filename)
            if img_basename == basename then
                return img
            end
        end
    end
    return nil
end

local function analyze_all_iterative()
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
    
    local images_info = get_images_from_groups(preview_dir)
    local num_rounds = math.floor(tonumber(rounds_entry.text) or 1)
    if num_rounds < 1 then num_rounds = 1 end
    if num_rounds > 5 then num_rounds = 5 end
    
    if #images_info == 0 then
        dt.print("No images found in groups. Please run 'AI Find Good Ones' first.")
        return
    end
    
    dt.print(string.format("Iterative analysis: %d images, %d rounds each", #images_info, num_rounds))
    log("analyze_all_iterative: Processing " .. #images_info .. " images with " .. num_rounds .. " rounds")
    
    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = find_original_dir_for_roll(roll_name)
    end
    
    local previous_view = dt.gui.current_view()
    local need_view_switch = (previous_view.id ~= "darkroom")
    
    if need_view_switch then
        dt.gui.current_view(dt.gui.views.darkroom)
        if not wait_for_darkroom(3000) then
            dt.print("Error: Could not switch to darkroom view")
            return
        end
    end
    
    local processed = 0
    local errors = 0
    
    for img_idx, img_info in ipairs(images_info) do
        local image = find_image_in_collection(img_info.filename)
        
        if image then
            local base_name = get_basename(image.filename)
            local previous_adjustments = nil
            
            log("analyze_all_iterative: Processing image " .. img_idx .. "/" .. #images_info .. ": " .. image.filename)
            
            for round = 1, num_rounds do
                dt.print(string.format("Image %d/%d, Round %d/%d: %s", 
                    img_idx, #images_info, round, num_rounds, image.filename))
                
                local adjustments, err = run_single_image_analysis(image, previous_adjustments, original_dir)
                
                if adjustments then
                    dt.gui.views.darkroom.display_image(image)
                    dt.control.sleep(300)
                    
                    local success, msg = apply_adjustments_to_image(image, adjustments, round == 1)
                    
                    if success then
                        save_round_adjustments(image, adjustments, round, base_name)
                        previous_adjustments = adjustments
                        
                        if round < num_rounds then
                            export_round_image(image, round, base_name)
                        end
                        
                        if round == num_rounds then
                            processed = processed + 1
                        end
                    else
                        log("analyze_all_iterative: ERROR applying adjustments: " .. tostring(msg))
                        errors = errors + 1
                        break
                    end
                else
                    log("analyze_all_iterative: ERROR in analysis: " .. tostring(err))
                    errors = errors + 1
                    break
                end
            end
        else
            log("analyze_all_iterative: Image not found in collection: " .. img_info.filename)
        end
    end
    
    if need_view_switch then
        dt.gui.current_view(previous_view)
    end
    
    dt.print(string.format("Iterative workflow complete: %d processed, %d errors", processed, errors))
    log("analyze_all_iterative: DONE - processed=" .. processed .. " errors=" .. errors)
end

local function analyze_current_group_iterative()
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
    
    local cmd = 'find "' .. preview_dir .. '" -type d -name "group_*" -exec sh -c \'test -f "$1/okay.txt" && echo "$1"\' _ {} \\; 2>/dev/null | head -1'
    local handle = io.popen(cmd)
    local first_group_dir = nil
    
    if handle then
        first_group_dir = handle:read("*l")
        handle:close()
    end
    
    if not first_group_dir then
        dt.print("No groups with okay.txt found. Please run 'AI Find Good Ones' first.")
        return
    end
    
    local okay_path = first_group_dir .. "/okay.txt"
    local okay_file = io.open(okay_path, "r")
    if not okay_file then
        dt.print("Could not read okay.txt for first group")
        return
    end
    
    local filenames = {}
    for line in okay_file:lines() do
        if line and line ~= "" then
            table.insert(filenames, line)
        end
    end
    okay_file:close()
    
    local num_rounds = math.floor(tonumber(rounds_entry.text) or 1)
    if num_rounds < 1 then num_rounds = 1 end
    if num_rounds > 5 then num_rounds = 5 end
    
    dt.print(string.format("Iterative analysis: %d images in first group, %d rounds", #filenames, num_rounds))
    log("analyze_current_group_iterative: Processing " .. #filenames .. " images with " .. num_rounds .. " rounds")
    
    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = find_original_dir_for_roll(roll_name)
    end
    
    local previous_view = dt.gui.current_view()
    local need_view_switch = (previous_view.id ~= "darkroom")
    
    if need_view_switch then
        dt.gui.current_view(dt.gui.views.darkroom)
        if not wait_for_darkroom(3000) then
            dt.print("Error: Could not switch to darkroom view")
            return
        end
    end
    
    local processed = 0
    local errors = 0
    
    for img_idx, filename in ipairs(filenames) do
        local image = find_image_in_collection(filename)
        
        if image then
            local base_name = get_basename(image.filename)
            local previous_adjustments = nil
            
            log("analyze_current_group_iterative: Processing image " .. img_idx .. "/" .. #filenames .. ": " .. image.filename)
            
            for round = 1, num_rounds do
                dt.print(string.format("Image %d/%d, Round %d/%d: %s", 
                    img_idx, #filenames, round, num_rounds, image.filename))
                
                local adjustments, err = run_single_image_analysis(image, previous_adjustments, original_dir)
                
                if adjustments then
                    dt.gui.views.darkroom.display_image(image)
                    dt.control.sleep(300)
                    
                    local success, msg = apply_adjustments_to_image(image, adjustments, round == 1)
                    
                    if success then
                        save_round_adjustments(image, adjustments, round, base_name)
                        previous_adjustments = adjustments
                        
                        if round < num_rounds then
                            export_round_image(image, round, base_name)
                        end
                        
                        if round == num_rounds then
                            processed = processed + 1
                        end
                    else
                        log("analyze_current_group_iterative: ERROR applying adjustments: " .. tostring(msg))
                        errors = errors + 1
                        break
                    end
                else
                    log("analyze_current_group_iterative: ERROR in analysis: " .. tostring(err))
                    errors = errors + 1
                    break
                end
            end
        else
            log("analyze_current_group_iterative: Image not found in collection: " .. filename)
        end
    end
    
    if need_view_switch then
        dt.gui.current_view(previous_view)
    end
    
    dt.print(string.format("Iterative workflow complete: %d processed, %d errors", processed, errors))
    log("analyze_current_group_iterative: DONE - processed=" .. processed .. " errors=" .. errors)
end

local function analyze_all()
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

    local group_count = count_okay_files(preview_dir)
    local image_count = count_images_in_okay_files(preview_dir)

    if group_count == 0 then
        dt.print("No groups with okay.txt found. Please run 'AI Find Good Ones' first.")
        return
    end

    local extra_prompt = nil
    if extra_prompt_widget then
        extra_prompt = extra_prompt_widget.text
    end

    run_analysis_with_settings(roll_name, group_count, image_count, extra_prompt)
end

local function analyze_current_group()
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

    local cmd = 'find "' .. preview_dir .. '" -type d -name "group_*" -exec sh -c \'test -f "$1/okay.txt" && echo "$1"\' _ {} \\; 2>/dev/null | head -1'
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
        dt.print("No groups with okay.txt found. Please run 'AI Find Good Ones' first.")
        return
    end

    local config_model = read_config_value("model")
    local config_base_url = read_config_value("base_url")
    local pref_model = dt.preferences.read(MODULE_NAME, "model", "string")
    
    local model = nil
    if pref_model and pref_model ~= "" and pref_model ~= DEFAULT_MODEL and pref_model ~= config_model then
        model = pref_model
        log("analyze_current_group: Using model from preferences: " .. model)
    end

    local api_key = dt.preferences.read(MODULE_NAME, "api_key", "string")
    if api_key == nil then api_key = "" end

    local pref_base_url = dt.preferences.read(MODULE_NAME, "base_url", "string")
    local base_url = nil
    if pref_base_url and pref_base_url ~= "" and pref_base_url ~= config_base_url then
        base_url = pref_base_url
        log("analyze_current_group: Using base_url from preferences: " .. base_url)
    end

    local max_retries = dt.preferences.read(MODULE_NAME, "max_retries", "integer")
    if max_retries == 0 then max_retries = DEFAULT_MAX_RETRIES end

    local intensity = dt.preferences.read(MODULE_NAME, "intensity", "float")
    if intensity == 0 then intensity = DEFAULT_INTENSITY end

    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = find_original_dir_for_roll(roll_name)
    end

    local output_dir = expand_tilde("~/.cache/spectra/adjustments")

    local extra_prompt = nil
    if extra_prompt_widget then
        extra_prompt = extra_prompt_widget.text
    end

    run_workflow_analyzer(preview_dir, model, max_retries, intensity, output_dir, group_name, api_key, base_url, original_dir, extra_prompt)
end

run_single_image_analysis = function(image, previous_adjustments, original_dir)
    log("run_single_image_analysis: START for " .. tostring(image.filename))
    
    local image_path = image.path .. "/" .. image.filename
    local script_path = get_script_path()
    
    local config_model = read_config_value("model")
    local config_base_url = read_config_value("base_url")
    local pref_model = dt.preferences.read(MODULE_NAME, "model", "string")
    
    local model = nil
    if config_model and config_model ~= "" then
        model = config_model
        log("run_single_image_analysis: Using model from config.toml: " .. model)
    elseif pref_model and pref_model ~= "" and pref_model ~= DEFAULT_MODEL then
        model = pref_model
        log("run_single_image_analysis: Using model from preferences: " .. model)
    else
        model = DEFAULT_MODEL
        log("run_single_image_analysis: Using default model: " .. model)
    end
    
    local max_retries = dt.preferences.read(MODULE_NAME, "max_retries", "integer")
    if max_retries == 0 then max_retries = DEFAULT_MAX_RETRIES end
    
    local intensity = dt.preferences.read(MODULE_NAME, "intensity", "float")
    if intensity == 0 then intensity = DEFAULT_INTENSITY end
    
    local pref_base_url = dt.preferences.read(MODULE_NAME, "base_url", "string")
    local base_url = nil
    if config_base_url and config_base_url ~= "" then
        base_url = config_base_url
        log("run_single_image_analysis: Using base_url from config.toml: " .. base_url)
    elseif pref_base_url and pref_base_url ~= "" then
        base_url = pref_base_url
        log("run_single_image_analysis: Using base_url from preferences: " .. base_url)
    end
    
    local cmd_parts = {
        'python3 "' .. expand_tilde(script_path) .. '"',
        '--image "' .. image_path .. '"',
        '--model ' .. model,
        '--max-retries ' .. tostring(max_retries),
        '--intensity ' .. tostring(intensity),
        '--output-dir ~/.cache/spectra/adjustments'
    }
    
    if base_url then
        table.insert(cmd_parts, '--base-url "' .. base_url .. '"')
    end
    
    if original_dir then
        table.insert(cmd_parts, '--original-dir "' .. original_dir .. '"')
    end
    
    if extra_prompt_widget and extra_prompt_widget.text and extra_prompt_widget.text ~= "" then
        local escaped_prompt = extra_prompt_widget.text:gsub('"', '\\"')
        table.insert(cmd_parts, '--extra-prompt "' .. escaped_prompt .. '"')
    end
    
    if previous_adjustments then
        local adj_json = "{"
        local first = true
        for module_name, params in pairs(previous_adjustments) do
            if not first then adj_json = adj_json .. ", " end
            first = false
            adj_json = adj_json .. '"' .. module_name .. '": {'
            local pfirst = true
            for pname, pval in pairs(params) do
                if not pfirst then adj_json = adj_json .. ", " end
                pfirst = false
                if type(pval) == "string" then
                    adj_json = adj_json .. '"' .. pname .. '": "' .. pval .. '"'
                elseif type(pval) == "number" then
                    adj_json = adj_json .. '"' .. pname .. '": ' .. pval
                elseif type(pval) == "boolean" then
                    adj_json = adj_json .. '"' .. pname .. '": ' .. tostring(pval)
                end
            end
            adj_json = adj_json .. "}"
        end
        adj_json = adj_json .. "}"
        adj_json = adj_json:gsub('"', '\\"')
        table.insert(cmd_parts, '--previous-adjustments "' .. adj_json .. '"')
        log("run_single_image_analysis: Passing previous adjustments")
    end
    
    local cmd = table.concat(cmd_parts, " ") .. " 2>&1"
    log("run_single_image_analysis: Executing command")
    
    local handle = io.popen(cmd)
    if not handle then
        log("run_single_image_analysis: ERROR - Failed to execute script")
        return nil, "Failed to execute script"
    end
    
    local output = handle:read("*a")
    local success = handle:close()
    
    if success then
        local json_path = string.format("~/.cache/spectra/adjustments/%s_adjustments.json",
            image.filename:gsub("%.[^.]+$", ""))
        json_path = expand_tilde(json_path)
        
        log("run_single_image_analysis: SUCCESS - reading JSON from " .. json_path)
        
        local json_file = io.open(json_path, "r")
        if json_file then
            local content = json_file:read("*all")
            json_file:close()
            local data = parse_json_simple(content)
            if data and data.adjustments then
                log("run_single_image_analysis: Returning adjustments")
                return data.adjustments, nil
            end
        end
        
        return nil, "Could not parse adjustments JSON"
    else
        log("run_single_image_analysis: ERROR - " .. tostring(output))
        return nil, output
    end
end

local function analyze_selected_image_iterative()
    local images = dt.gui.selection()
    
    if #images == 0 then
        dt.print("No image selected. Please select an image.")
        return
    end
    
    if not check_api_key() then
        dt.print("Error: API key not configured. Create ~/.config/spectra/config.toml")
        return
    end
    
    local image = images[1]
    local base_name = get_basename(image.filename)
    local num_rounds = math.floor(tonumber(rounds_entry.text) or 1)
    if num_rounds < 1 then num_rounds = 1 end
    if num_rounds > 5 then num_rounds = 5 end
    
    log("analyze_selected_image_iterative: START - " .. num_rounds .. " rounds for " .. image.filename)
    
    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = image.path
    end
    
    local previous_view = dt.gui.current_view()
    local need_view_switch = (previous_view.id ~= "darkroom")
    
    if need_view_switch then
        log("analyze_selected_image_iterative: Switching to darkroom view")
        dt.gui.current_view(dt.gui.views.darkroom)
        if not wait_for_darkroom(3000) then
            dt.print("Error: Could not switch to darkroom view")
            return
        end
    end
    
    local previous_adjustments = nil
    
    for round = 1, num_rounds do
        dt.print(string.format("Round %d/%d: Analyzing...", round, num_rounds))
        log("analyze_selected_image_iterative: Round " .. round)
        
local adjustments, err = run_single_image_analysis(image, previous_adjustments, original_dir)
                
                if adjustments then
                    dt.gui.views.darkroom.display_image(image)
                    dt.control.sleep(300)
                    
                    local success, msg = apply_adjustments_to_image(image, adjustments, round == 1)
            
            if success then
                log("analyze_selected_image_iterative: Applied adjustments for round " .. round)
                save_round_adjustments(image, adjustments, round, base_name)
                previous_adjustments = adjustments
                
                if round < num_rounds then
                    dt.print(string.format("Round %d: Exporting...", round))
                    local exported_path = export_round_image(image, round, base_name)
                    if exported_path then
                        log("analyze_selected_image_iterative: Exported to " .. exported_path)
                    end
                end
            else
                log("analyze_selected_image_iterative: ERROR applying adjustments: " .. tostring(msg))
                dt.print("Error applying adjustments: " .. tostring(msg))
                break
            end
        else
            log("analyze_selected_image_iterative: ERROR in analysis: " .. tostring(err))
            dt.print("Error in analysis: " .. tostring(err))
            break
        end
    end
    
    if need_view_switch then
        dt.gui.current_view(previous_view)
    end
    
    dt.print(string.format("Iterative workflow complete: %d rounds processed", num_rounds))
    log("analyze_selected_image_iterative: DONE")
end

local function analyze_selected_image()
    local images = dt.gui.selection()

    if #images == 0 then
        dt.print("No image selected. Please select an image.")
        return
    end

    if not check_api_key() then
        dt.print("Error: API key not configured. Create ~/.config/spectra/config.toml")
        return
    end

    local image = images[1]
    local image_path = image.path .. "/" .. image.filename

    local script_path = get_script_path()
    local model = dt.preferences.read(MODULE_NAME, "model", "string")
    if model == "" or model == nil then model = DEFAULT_MODEL end

    local use_original = dt.preferences.read(MODULE_NAME, "use_original", "bool")
    local original_dir = nil
    if use_original then
        original_dir = image.path
    end

    local cmd_parts = {
        'python3 "' .. expand_tilde(script_path) .. '"',
        '--image "' .. image_path .. '"',
        '--model ' .. model,
        '--output-dir ~/.cache/spectra/adjustments'
    }
    
    if original_dir then
        table.insert(cmd_parts, '--original-dir "' .. original_dir .. '"')
    end

    if extra_prompt_widget and extra_prompt_widget.text and extra_prompt_widget.text ~= "" then
        local escaped_prompt = extra_prompt_widget.text:gsub('"', '\\"')
        table.insert(cmd_parts, '--extra-prompt "' .. escaped_prompt .. '"')
    end

    local cmd = table.concat(cmd_parts, " ") .. " 2>&1"

    dt.print("Analyzing image...")

    local handle = io.popen(cmd)
    if not handle then
        dt.print("Error: Failed to execute script")
        return
    end

    local output = handle:read("*a")
    local success = handle:close()

    if success then
        local json_path = string.format("~/.cache/spectra/adjustments/%s_adjustments.json",
            image.filename:gsub("%.[^.]+$", ""))
        json_path = expand_tilde(json_path)

        local applied, failed = apply_adjustments_from_json(json_path)
        if applied > 0 then
            dt.print("Adjustments applied to " .. image.filename)
        else
            dt.print("Analysis complete. Check " .. json_path)
        end
    else
        dt.print("Error during analysis. Check console for details.")
    end
end

local function escape_shell_arg(arg)
    return arg:gsub("'", "'\\''")
end

rounds_entry = dt.new_widget("entry") {
    text = "1",
    placeholder = "1-5",
    tooltip = "Number of AI refinement rounds (1-5)"
}

extra_prompt_widget = dt.new_widget("text_view") {
    text = "",
    editable = true,
    tooltip = "Additional instructions for the AI (appended to system prompt)"
}

dt.register_lib(
    MODULE_NAME,
    "Spectra - Apply AI Workflow",
    true,
    true,
    {
        [dt.gui.views.lighttable] = {"DT_UI_CONTAINER_PANEL_RIGHT_CENTER", 105}
    },
    dt.new_widget("box") {
        orientation = "vertical",
        dt.new_widget("button") {
            label = "AI Workflow (All)",
            tooltip = "Analyze all selected photos iteratively with refinement rounds",
            clicked_callback = analyze_all_iterative
        },
        dt.new_widget("button") {
            label = "AI Workflow (First)",
            tooltip = "Analyze photos from the first group iteratively",
            clicked_callback = analyze_current_group_iterative
        },
        dt.new_widget("button") {
            label = "AI Workflow (Selected)",
            tooltip = "Analyze the currently selected image iteratively",
            clicked_callback = analyze_selected_image_iterative
        },
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Refinement rounds (1-5):"
        },
        rounds_entry,
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Extra prompt (optional):"
        },
        extra_prompt_widget,
        dt.new_widget("separator") {},
        dt.new_widget("label") {
            label = "Requires okay.txt files"
        },
        dt.new_widget("label") {
            label = "from AI Find Good Ones"
        }
    }
)

dt.preferences.register(
    MODULE_NAME,
    "model",
    "string",
    "Spectra Workflow: Model",
    "Model to use for image analysis",
    DEFAULT_MODEL
)

dt.preferences.register(
    MODULE_NAME,
    "api_key",
    "string",
    "Spectra Workflow: API Key",
    "API key (optional, overrides config file)",
    ""
)

dt.preferences.register(
    MODULE_NAME,
    "base_url",
    "string",
    "Spectra Workflow: Base URL",
    "Custom API endpoint URL (optional, for Ollama, vLLM, etc.)",
    ""
)

dt.preferences.register(
    MODULE_NAME,
    "max_retries",
    "integer",
    "Spectra Workflow: Max retries",
    "Maximum retries on API errors",
    DEFAULT_MAX_RETRIES,
    0,
    10
)

dt.preferences.register(
    MODULE_NAME,
    "intensity",
    "float",
    "Spectra Workflow: Intensity",
    "Adjustment intensity (0.0-2.0)",
    DEFAULT_INTENSITY,
    0.0,
    2.0,
    0.1
)

dt.preferences.register(
    MODULE_NAME,
    "auto_apply",
    "bool",
    "Spectra Workflow: Auto-apply",
    "Automatically apply adjustments after analysis",
    true
)

dt.preferences.register(
    MODULE_NAME,
    "use_original",
    "bool",
    "Spectra Workflow: Use original RAW",
    "Analyze original RAW files instead of previews (requires matching filenames)",
    true
)

dt.preferences.register(
    MODULE_NAME,
    "num_rounds",
    "integer",
    "Spectra Workflow: Iteration Rounds",
    "Number of AI refinement rounds (1-5)",
    DEFAULT_NUM_ROUNDS,
    1,
    5
)

workflow.analyze_all = run_workflow_analyzer
workflow.analyze_for_group = run_workflow_analyzer
workflow.apply_adjustments = apply_adjustments_from_json
workflow.apply_all_adjustments = apply_all_adjustments_from_dir
workflow.DEFAULT_MODEL = DEFAULT_MODEL
workflow.DEFAULT_MAX_RETRIES = DEFAULT_MAX_RETRIES
workflow.DEFAULT_INTENSITY = DEFAULT_INTENSITY
workflow.DEFAULT_NUM_ROUNDS = DEFAULT_NUM_ROUNDS

script_data.data = workflow

return script_data
