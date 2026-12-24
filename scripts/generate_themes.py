#!/usr/bin/env python3
"""Generate firmware palette data from the shared theme registry."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "themes.json"
HEADER = ROOT / "include" / "theme_data.h"


def rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.removeprefix("#")
    if len(value) != 6:
        raise ValueError(f"invalid RGB color {hex_color!r}")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def channels(stops: list[str]) -> str:
    return "{" + ",".join("{" + ",".join(f"0x{v:02x}" for v in rgb(color)) + "}" for color in stops) + "}"


def generate() -> str:
    config = json.loads(SOURCE.read_text("utf-8"))
    themes = config["themes"]
    per_theme = config["palettesPerTheme"]
    if not themes or any(len(theme["palettes"]) != per_theme for theme in themes):
        raise ValueError("each theme must have the configured number of palettes")
    ids = [theme["id"] for theme in themes]
    if len(ids) != len(set(ids)):
        raise ValueError("theme IDs must be unique")
    names = [palette["name"] for theme in themes for palette in theme["palettes"]]
    if len(names) != len(set(names)):
        raise ValueError("palette names must be unique across the registry")
    palette_rows = [palette for theme in themes for palette in theme["palettes"]]
    if len(config["masks"]) > 16:
        raise ValueError("firmware mask capacity is 16 animated pattern planes")
    rows = []
    for palette in palette_rows:
        body = channels(palette["body"])
        fins = channels(palette["fins"])
        if len(palette["body"]) != 4 or len(palette["fins"]) != 4:
            raise ValueError(f"{palette['name']}: exactly four body and fin stops are required")
        rows.append("  {" + body + "," + fins + "}")
    theme_names = ",".join(json.dumps(theme["name"], ensure_ascii=False) for theme in themes)
    palette_names = ",".join(json.dumps(name, ensure_ascii=False) for name in names)
    patterns = ",".join(json.dumps(palette.get("pattern", "")) for palette in palette_rows)
    return "\n".join([
        "#pragma once",
        "// Generated from themes.json by scripts/generate_themes.py. Do not edit by hand.",
        "namespace stage {",
        f"static constexpr int ThemeCount = {len(themes)};",
        f"static constexpr int PaletteCount = {per_theme};",
        "static constexpr int TotalPaletteCount = ThemeCount * PaletteCount;",
        f"static constexpr int PatternMaskCount = {len(config['masks'])};",
        "struct PaletteStops { uint8_t body[4][3]; uint8_t fins[4][3]; };",
        f"static constexpr const char *ThemeNames[ThemeCount] = {{{theme_names}}};",
        f"static constexpr const char *ThemePaletteNames[TotalPaletteCount] = {{{palette_names}}};",
        f"static constexpr const char *PalettePatterns[TotalPaletteCount] = {{{patterns}}};",
        "static constexpr PaletteStops PaletteMaps[TotalPaletteCount] = {",
        ",\n".join(rows),
        "};",
        "}",
        "",
    ])


def main() -> None:
    output = generate()
    HEADER.write_text(output, encoding="utf-8", newline="\n")
    print(f"generated {HEADER.relative_to(ROOT)} for {len(json.loads(SOURCE.read_text('utf-8'))['themes'])} themes")


if __name__ == "__main__":
    main()
