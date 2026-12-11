-- See https://wiki.hypr.land/Configuring/Basics/Monitors/
hl.monitor({
    output = "eDP-1",
    mode = "3072x1920@120",
    position = "auto",
    scale = 2,
    bitdepth = 10,
    cm = "dp3",
    -- icc = os.getenv("HOME") .. "/Public/icc/TPLCD_8AD7_DisplayP3.icm",
    sdr_max_luminance = 250,
    vrr = 1,
})

-- Keep the exact display selector in an untracked module next to this file.
-- Without an override, the preferred-mode rule below handles external displays.
local ok, external = pcall(require, "monitors_local")
if ok and type(external) == "string" and external ~= "" then
    hl.monitor({
        output = external,
        mode = "3840x2160@120",
        position = "auto-left",
        scale = "auto",
        vrr = 0,
        bitdepth = 10,
        cm = "dp3",
        supports_hdr = 1,
        supports_wide_color = 1,
        -- sdr_min_luminance = 0.005,
        sdr_max_luminance = 2000,
        sdrbrightness = 0.7,
        -- sdrsaturation = 1.0,
        disabled = false,
    })
end

hl.monitor({
    output = "",
    mode = "preferred",
    position = "auto-left",
    scale = "auto",
})

