# icedit

A command-line tool for creating and editing Apple Icon Composer `.icon` bundles.
Print the version with `icedit --version`.

## Overview

icedit provides a Python API and CLI for programmatic icon creation and modification, supporting:
- Creating new icons with customizable backgrounds
- Adding and removing SVG layers with glass effects and blend modes
- Scale and shift transformations
- Fill types: none, automatic, solid, auto-gradient, gradient
- Translucency and shadow controls
- Icon validation and variant generation for macOS, iOS, watchOS
- Flat SVG icons for Linux desktops, composed without Icon Composer

## Command-Line Usage

```bash
icedit create <icon_path> <background_color>
icedit add_svg <icon_path> <svg_path> [<layer_name>] [--color <color>] [--glass] [--blend-mode <mode>]
icedit add_image <icon_path> <image_path> [<layer_name>] [--glass] [--blend-mode <mode>]
icedit remove <icon_path> <layer_name>
icedit scale_shift <icon_path> <layer_name> <scale> <shift_x> <shift_y>
icedit change_fill <icon_path> <layer_name> <fill_type> [<color1>] [--color2 <color2>]
icedit change_translucency <icon_path> <group_name> <0.0-1.0|off>
icedit set_shadow <icon_path> <group_name> <kind> <opacity> [--color <color>]
icedit validate <icon_path> [--output <dir>]
icedit variants <icon_path> [--output <dir>]
icedit compose_linux <icon_path> --output <svg_path>
icedit linux_templates
icedit linux_info <icon_path>
icedit set_linux_template <icon_path> <template_name>
icedit set_linux_fill <icon_path> <icon|solid|auto-gradient|gradient> [<color1>] [--color2 <color2>] [--start <x,y>] [--stop <x,y>]
icedit set_linux_side <icon_path> <automatic|solid> [<color>]
icedit colors
```

### Fill Types

| Fill type | Colors required | JSON representation |
|---|---|---|
| `none` | 0 | `"none"` |
| `automatic` | 0 | `"automatic"` |
| `solid` | 1 | `{"solid": "color"}` |
| `auto-gradient` | 1 | `{"automatic-gradient": "color"}` |
| `gradient` | 2 | `{"linear-gradient": ["color1", "color2"], "orientation": {...}}` |

```bash
icedit change_fill icon.icon layer1 none
icedit change_fill icon.icon layer1 automatic
icedit change_fill icon.icon layer1 solid red
icedit change_fill icon.icon layer1 auto-gradient blue
icedit change_fill icon.icon layer1 gradient red --color2 blue
```

### Translucency

The translucency of a group is how far it fades toward its bottom: at 0 it stays solid, at 0.5 its bottom is half see-through, at 1 nothing is left there. Only a group with a glass layer fades. A group without a `translucency` key fades as with 0.3, in Icon Composer and here; `off` keeps it solid.

```bash
icedit change_translucency icon.icon 1 0.5
icedit change_translucency icon.icon 1 off
```

### Flat Icons for Linux

`compose_linux` writes an icon as one flat SVG: the layers of `icon.json` on a tile from `templates/`. It needs neither Icon Composer nor macOS, and never changes the icon.

```bash
icedit compose_linux MyApp.icon --output MyApp.svg
```

The tile is chosen with these settings. They are kept in `linux.json` at the top of the bundle, so `icon.json` stays exactly as Apple defines it:

```bash
icedit linux_templates                                        # the tiles there are: name, tab, title
icedit set_linux_template MyApp.icon circle-tile
icedit set_linux_fill MyApp.icon gradient "#4080ff" --color2 navy --start 0,0 --stop 1,1
icedit set_linux_fill MyApp.icon icon                         # back to the icon's own background
icedit set_linux_side MyApp.icon solid "#202020"
icedit linux_info MyApp.icon                                  # the settings, as JSON
```

```json
{
  "version": 1,
  "template": "circle-tile",
  "face-fill": { "linear-gradient": ["srgb:...", "srgb:..."], "orientation": { "start": {"x": 0, "y": 0}, "stop": {"x": 1, "y": 1} } },
  "side-fill": { "solid": "srgb:..." }
}
```

- Without `linux.json` the icon gets the rounded tile in its own background, with a side 45% darker than the bottom of the face. The same holds for each setting left out.
- Icon Composer removes `linux.json` when it saves an icon.
- A `linux.json` of a newer version, or one that cannot be read, is never written over.
- Layers have the place, order and visibility they have in Icon Composer, for the square icon in its default appearance. A layer with no fill keeps the artwork's own colors; a solid or gradient fill recolors every shape in it.
- An automatic gradient has its color at the bottom and is 24% lighter at the top, across the tile or everything the layer paints. A light color is at the top instead and 10% darker at the bottom, as in Icon Composer.
- Artwork outside the tile is cut off.
- A group with a glass layer fades toward its bottom by its translucency, as in Icon Composer. A viewer that does not know SVG masks shows the group solid.
- Glass, shadow and blur are not drawn: they are the look of Apple's systems.
- Whatever else cannot be drawn is named on stderr, one line each, starting with `Warning: `, for example a blend mode or an SVG feature. A failure prints a line starting with `Error: ` and exits with a nonzero status.
- Artwork from other tools is converted where it has a plain equivalent: styles and style sheets, `<use>`, symbols, nested `<svg>`, and clipping of filled shapes by a convex shape. Text stays text, in the fonts of the system that shows it. Filters, patterns, markers and other masks are reported.
- PNG and JPEG layers are embedded without their metadata, turned as their Exif data says. A bitmap that adds much to the icon's size is noted; one over 7 MB is left out, since the desktops' SVG readers refuse such a file. One wider or higher than 8192 pixels is left out too, as a desktop needs much memory to show it.
- All layers together take at most 16 MB in the output. A layer that would take them past that is left out, with a warning; a smaller one after it may still fit.
- Except for the mask of a group that fades, the output keeps to SVG 1.2 Tiny and plain groups, so that GNOME, KDE Plasma and other desktops draw it alike. Nothing is copied through from a layer's SVG unread: links, scripts and unknown elements never reach the icon.

## Color Specification

Colors can be specified in multiple formats:
- Named colors (Apple, Crayons, or Web palette)
- HEX colors: `#RGB`, `#RRGGBB`, `#RRGGBBAA`
- RGB/RGBA: `rgb(r, g, b)` or `rgba(r, g, b, a)`
- HSL/HSLA: `hsl(H, S%, L%)` or `hsla(H, S%, L%, A)`
- Native Icon Composer formats: `extended-srgb:R,G,B,A`, `srgb:R,G,B,A`, `display-p3:R,G,B,A`, `extended-gray:V,A`

Named colors may include palette prefixes: `apple.`, `crayons.`, `web.`

```bash
icedit colors  # List all supported color formats and names
```

## Python API

```python
from icon_editor import IconEditor, resolve_color, validate_icon, generate_variants

# Create a new icon
icon = IconEditor.create_new("/path/to/icon.icon", "blue")
icon.add_svg_layer("/path/to/shape.svg", "layer1", "red")
icon.scale_shift_layer("layer1", 0.8, 50, 50)
icon.change_fill("layer1", "auto-gradient", "purple")
icon.change_background_fill("gradient", "red", "blue")
icon.change_translucency("", 0.1)
icon.set_shadow("", "neutral", 0.5)
icon.save()

# Validate and generate variants
results = validate_icon("/path/to/icon.icon")
variants = generate_variants("/path/to/icon.icon")
```

## Requirements

- Python 3.10+
- [Icon Composer.app](https://developer.apple.com/icon-composer/) (optional, for PNG export)

## Testing

```bash
python3 -m unittest discover -s tests
./tests/test_icedit.sh
```

## License

Apache 2.0

### Third-party artwork

The example icons under `tests/IconExamples/` use glyphs from
[Pictogrammers Material Design Icons](https://pictogrammers.com/library/mdi/),
distributed under the Pictogrammers Free License, which carries Apache 2.0 terms
for the icons and the font. `dot.icon` is the exception: its artwork is an
original hand-written path.
