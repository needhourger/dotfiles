-- See https://wiki.hypr.land/Configuring/Basics/Monitors/
hl.monitor({
    output = "eDP-1",
    mode = "3072x1920@120",
    position = "auto",
    scale = 2,
    bitdepth = 10,
    cm = "dp3",
    -- icc = "/home/yuuki/Public/icc/TPLCD_8AD7_DisplayP3.icm",
    sdr_max_luminance = 250,
    vrr = 1,
})

-- Technical Concepts Ltd 27C2A Pro 6L12659000190
hl.monitor({
    output = "desc:Technical Concepts Ltd 27C2A Pro 6L12659000190",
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

hl.monitor({
    output = "",
    mode = "preferred",
    position = "auto-left",
    scale = "auto",
})

