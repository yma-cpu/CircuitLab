"""Small, screen-safe settings for the output panels."""

import re


def initial_main_size(screen_width, screen_height):
    """Leave space for the window frame and desktop panels on small screens."""
    width = min(1100, max(1, screen_width * 49 // 50))
    height = min(720, max(1, screen_height * 5 // 6))
    return width, height


def default_panel_layout():
    return {
        "layout_version": 2,
        "sidebar_width": 240,
        "collapsed": False,
        "maximized": False,
        "height": 180,
        "console": {"floating": False, "geometry": "640x360+80+80", "topmost": False, "font_size": 10},
        "serial": {"floating": False, "geometry": "720x420+100+100", "topmost": False, "font_size": 10},
    }


def normalize_panel_layout(value):
    result = default_panel_layout()
    if not isinstance(value, dict):
        return result
    result["collapsed"] = value.get("collapsed") is True
    result["maximized"] = value.get("maximized") is True
    sidebar_width = value.get("sidebar_width")
    if type(sidebar_width) is int and 180 <= sidebar_width <= 450:
        result["sidebar_width"] = sidebar_width
    height = value.get("height")
    # Pre-0.4.4 heights were measured under the full-width console layout.
    # Reset that one value when moving the panel beside the full-height sidebar.
    if value.get("layout_version") == 2 and type(height) is int and 100 <= height <= 2000:
        result["height"] = height
    for name in ("console", "serial"):
        panel = value.get(name)
        if not isinstance(panel, dict):
            continue
        result[name]["floating"] = panel.get("floating") is True
        result[name]["topmost"] = panel.get("topmost") is True
        size = panel.get("font_size")
        if type(size) is int and 8 <= size <= 24:
            result[name]["font_size"] = size
        geometry = panel.get("geometry")
        if isinstance(geometry, str) and re.fullmatch(r"\d{1,5}x\d{1,5}[+-]\d{1,5}[+-]\d{1,5}", geometry):
            result[name]["geometry"] = geometry
    return result


def clamp_geometry(geometry, screen_width, screen_height):
    """Keep a saved floating window visible after a resolution change."""
    pattern = r"(\d{1,5})x(\d{1,5})([+-]\d{1,5})([+-]\d{1,5})"
    match = re.fullmatch(pattern, geometry)
    if match is None:
        geometry = "640x360+0+0"
        match = re.fullmatch(pattern, geometry)
    width, height, x, y = map(int, match.groups())
    screen_width = max(1, screen_width)
    screen_height = max(1, screen_height)
    width = min(max(320, width), screen_width)
    height = min(max(200, height), screen_height)
    x = min(max(0, x), screen_width - width)
    y = min(max(0, y), screen_height - height)
    return f"{width}x{height}+{x}+{y}"
