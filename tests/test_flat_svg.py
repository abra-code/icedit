#!/usr/bin/env python3
"""compose_linux: the flat SVG of an icon. The expected placement and colors were measured with
Icon Composer's own renderer."""

import glob
import os
import stat
import struct
import subprocess
import sys
import time
import unittest
import unittest.mock
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flat_icon_case import RED, SQUARE, SVG, FlatIconCase, flat_svg, svg, svg_geometry
from icon_editor import flat_color, svg_artwork

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXAMPLES = os.path.join(ROOT, "tests", "IconExamples")


def place(scale, x, y):
    return {"scale": scale, "translation-in-points": [x, y]}


class TestColors(unittest.TestCase):
    def test_display_p3_becomes_srgb(self):
        for p3, expected in (((1, 1, 1), "#ffffff"), ((0, 0, 0), "#000000"), ((0.4, 0.4, 0.4), "#666666"),
                             ((1, 0, 0), "#ff0000"), ((0.5, 0.3, 0.7), "#8849b8")):
            with self.subTest(p3=p3):
                self.assertEqual(flat_color.hex_text(flat_color.display_p3_to_srgb(*p3)), expected)

    def test_icon_colors(self):
        parse = flat_color.parse_icon_color
        self.assertEqual(parse("extended-gray:0.5,0.25"), (0.5, 0.5, 0.5, 0.25))
        self.assertEqual(parse("extended-srgb:1.5,-0.5,0.5,1"), (1.0, 0.0, 0.5, 1.0))
        for bad in ("red", "srgb:1,2", "srgb:a,b,c", "srgb:nan,0,0,1", "lab:1,2,3", None, 5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse(bad)

    def test_svg_colors(self):
        for text, expected in (
            ("#F00", (1, 0, 0, 1)), ("#ff000080", (1, 0, 0, 128 / 255)), ("red", (1, 0, 0, 1)),
            ("rgb(255, 0, 0)", (1, 0, 0, 1)), ("rgb(100% 0% 0% / 50%)", (1, 0, 0, 0.5)),
            ("rgba(0,0,255,.5)", (0, 0, 1, 0.5)), ("hsl(120, 100%, 50%)", (0, 1, 0, 1)),
            ("color(srgb 0 1 0)", (0, 1, 0, 1)), ("transparent", (0, 0, 0, 0)),
        ):
            with self.subTest(text=text):
                for got, want in zip(flat_color.parse_svg_color(text), expected):
                    self.assertAlmostEqual(got, want, places=6)
        for bad in ("#ff", "#12345", "none", "url(#a)", "rgb(1,2)", "rgb(x,y,z)", "nocolor"):
            with self.subTest(bad=bad):
                self.assertIsNone(flat_color.parse_svg_color(bad))


class TestGeometry(unittest.TestCase):
    def test_packed_arc_flags_are_separated(self):
        text, outline, complete = svg_geometry.parse_path("M0 0a1 1 0 01.5.5")
        self.assertEqual((text, complete), ("M 0 0 a 1 1 0 0 1 .5 .5", True))
        self.assertAlmostEqual(outline[0][1][-1][-1][0], 0.5)

    def test_path_with_an_error_is_read_up_to_it(self):
        text, _, complete = svg_geometry.parse_path("M0 0 L10 10 L oops")
        self.assertEqual((text, complete), ("M 0 0 L 10 10", False))
        self.assertEqual(svg_geometry.parse_path("L 5 5")[2], False)

    def test_bounds_follow_curves(self):
        _, outline, _ = svg_geometry.parse_path("M200 200 C200 700 600 700 600 200 Z")
        self.assertEqual(svg_geometry.outline_bounds(outline), (200, 200, 600, 575))
        _, outline, _ = svg_geometry.parse_path("M 0 50 A 50 50 0 0 1 100 50 A 50 50 0 0 1 0 50")
        for got, want in zip(svg_geometry.outline_bounds(outline), (0, 0, 100, 100)):
            self.assertAlmostEqual(got, want, places=1)

    def test_arc_with_vanishing_radii_is_a_line(self):
        # Squaring the ends' distance over such radii overflows
        _, outline, complete = svg_geometry.parse_path("M0 0 A 1e-300 1e-300 0 1 1 5 5 Z")
        self.assertTrue(complete)
        self.assertEqual(outline[0][1], [((5.0, 5.0),)])

    def test_flatten_with_no_tolerance(self):
        _, outline, _ = svg_geometry.parse_path("M0 0 C 0 10 10 10 10 0")
        self.assertEqual(len(svg_geometry.flatten(outline[0], svg_geometry.IDENTITY, 0.0)), 201)

    def test_transforms(self):
        m = svg_geometry.parse_transform("translate(10,20) scale(2) rotate(90 5 5)")
        x, y = svg_geometry.apply(m, (5, 0))
        self.assertAlmostEqual(x, 30)
        self.assertAlmostEqual(y, 30)
        for bad in ("scale(1", "spin(3)", "scale(1,2,3)", "translate(1e99)"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                svg_geometry.parse_transform(bad)

    def test_numbers_are_never_written_with_an_exponent(self):
        for value in (1e-7, 1e12, -3e-8, 0.1 + 0.2, 123456.789):
            with self.subTest(value=value):
                self.assertNotIn("e", svg_geometry.number_text(value))
        self.assertEqual(svg_geometry.number_text(-0.0), "0")

    def test_convex(self):
        self.assertIsNotNone(svg_geometry.convex_polygon([(0, 0), (10, 0), (10, 10), (0, 10)]))
        self.assertIsNone(svg_geometry.convex_polygon([(0, 0), (10, 0), (2, 2), (0, 10)]))
        star = [(50, 0), (79, 90), (2, 35), (98, 35), (21, 90)]
        self.assertIsNone(svg_geometry.convex_polygon(star))


class TestPlacement(FlatIconCase):
    def test_svg_layer_has_its_own_size(self):
        """Not that of a 768 box: a 200 x 200 layer covers the artboard's middle 200 x 200."""
        self.assertEqual(self.box(self.compose_svg(SQUARE)[0]), (412, 412, 612, 612))

    def test_sizes(self):
        wide = '<rect width="200" height="100"/>'
        for attributes, box in (
            ('width="400" height="200" viewBox="0 0 200 100"', (312, 412, 712, 612)),
            ('width="400" height="400" viewBox="0 0 200 100"', (312, 412, 712, 612)),
            ('width="400" height="400" viewBox="0 0 200 100" preserveAspectRatio="none"', (312, 312, 712, 712)),
            ('width="400" height="400" viewBox="0 0 200 100" preserveAspectRatio="xMinYMin"', (312, 312, 712, 512)),
            ('width="400" viewBox="0 0 200 100"', (412, 462, 612, 562)),
            ('width="100%" height="100%" viewBox="0 0 200 100"', (412, 462, 612, 562)),
            ('viewBox="0 0 200 100"', (412, 462, 612, 562)),
            ('width="300pt" height="150pt" viewBox="0 0 200 100"', (362, 437, 662, 587)),
            ('width="100mm" height="50mm" viewBox="0 0 200 100"', (370.3, 441.1, 653.7, 582.9)),
            ('width="400" height="400"', (312, 312, 512, 412)),
        ):
            with self.subTest(attributes=attributes):
                self.assertEqual(self.box(self.compose_svg(wide, attributes)[0]), box)

    def test_artwork_without_a_size_is_centered(self):
        drawn = self.compose_svg('<rect x="100" y="100" width="200" height="100"/>', "")
        self.assertEqual(self.box(drawn[0]), (412, 462, 612, 562))

    def test_group_scale_moves_layers_but_not_the_group(self):
        self.write_icon(assets={"a.svg": svg(SQUARE)}, groups=[
            {"position": place(0.5, 100, 0), "layers": [{"image-name": "a.svg", "position": place(2, 200, 200)}]}])
        self.compose()
        self.assertEqual(self.box(self.drawn()[0]), (612, 512, 812, 712))

    def test_front_is_drawn_last(self):
        assets = {f"{n}.svg": svg(f'<rect width="{n}" height="10"/>') for n in (1, 2, 3, 4)}
        self.write_icon(assets=assets, groups=[
            {"layers": [{"image-name": "1.svg"}, {"image-name": "2.svg"}]},
            {"layers": [{"image-name": "3.svg"}, {"image-name": "4.svg"}]}])
        self.compose()
        self.assertEqual([e.get("width") for e, _ in self.drawn()], ["4", "3", "2", "1"])

    def test_specializations(self):
        here, there, away = place(1, -300, 0), place(1, 300, 0), place(1, 0, 300)
        both = {"squares": ["iOS", "macOS"]}
        for name, layer, platforms, x in (
            ("no idiom", [{"value": here}], None, -300),
            ("square first", [{"idiom": "square", "value": there}, {"value": here}], None, 300),
            ("last of equals", [{"value": there}, {"value": here}], None, -300),
            ("appearance", [{"value": here}, {"appearance": "dark", "value": there}], None, -300),
            ("macOS not listed", [{"value": here}, {"idiom": "macOS", "value": there}], None, -300),
            ("macOS listed", [{"idiom": "macOS", "value": there}, {"idiom": "square", "value": here}], both, 300),
            ("other idiom", [{"idiom": "iOS", "value": there}], both, 0),
            ("other shape", [{"idiom": "watchOS", "value": there}], None, 0),
        ):
            with self.subTest(name=name):
                top = {"supported-platforms": platforms} if platforms else {}
                self.write_icon([{"image-name": "a.svg", "position-specializations": layer}], {"a.svg": svg(SQUARE)}, **top)
                self.compose()
                self.assertEqual(self.box(self.drawn()[0])[0], 412 + x)
        drawn = self.compose_svg(SQUARE, **{"position": away, "position-specializations": [{"idiom": "square", "value": here}]})
        self.assertEqual(self.box(drawn[0])[:2], (412, 712), "the plain value wins")

    def test_hidden(self):
        square = [{"idiom": "square", "value": True}]
        self.assertEqual(self.compose_svg(SQUARE, hidden=True), [])
        self.assertEqual(self.compose_svg(SQUARE, **{"hidden-specializations": square}), [])
        self.assertEqual(len(self.compose_svg(SQUARE, **{"hidden-specializations": [{"appearance": "dark", "value": True}]})), 1)
        self.write_icon(assets={"a.svg": svg(SQUARE)},
                        groups=[{"hidden-specializations": square, "layers": [{"image-name": "a.svg"}]}])
        self.compose()
        self.assertEqual(self.drawn(), [])


class TestPaint(FlatIconCase):
    MIX = ('<rect width="100" height="100" fill="none" stroke="#00ff00" stroke-width="4"/>'
           '<g opacity="0.5"><rect width="50" height="50" fill="#0000ff" fill-opacity="0.5"/>'
           '<circle cx="50" cy="50" r="9" fill="currentColor"/></g>')

    def test_no_fill_keeps_own_colors(self):
        for fill in ({}, {"fill": "none"}, {"fill": "automatic"}):
            with self.subTest(fill=fill):
                outline, blue, dot = (e for e, _ in self.compose_svg(self.MIX, glass=False, **fill))
                self.assertEqual((outline.get("fill"), outline.get("stroke")), ("none", "#00ff00"))
                self.assertEqual((blue.get("fill"), blue.get("fill-opacity")), ("#0000ff", "0.5"))
                self.assertEqual(dot.get("fill"), "#000000")
                self.assertEqual([g.get("opacity") for g in self.root.iter(SVG + "g") if g.get("opacity")], ["0.5"])

    def test_solid_fill_recolors_all_and_drops_their_opacity(self):
        outline, blue, dot = (e for e, _ in self.compose_svg(self.MIX, fill=RED, glass=False))
        self.assertEqual((outline.get("fill"), outline.get("stroke")), ("none", "#ff0000"))
        self.assertEqual((blue.get("fill"), dot.get("fill")), ("#ff0000", "#ff0000"))
        self.assertNotIn("opacity", self.text)

    def test_automatic_gradient_lightens_the_top_or_darkens_the_bottom(self):
        cases = {
            "srgb:1,0,0,1": ("#ff3d3d", "#ff0000", 1),
            "srgb:0,0,0,1": ("#3d3d3d", "#000000", 1),
            "srgb:0.7,0.7,0.7,1": ("#c5c5c5", "#b2b2b2", 1),
            "srgb:0.8,0.8,0.8,1": ("#cccccc", "#b8b8b8", 1),
            "srgb:0,1,0,1": ("#00ff00", "#00e600", 1),
            "srgb:1,0,1,1": ("#ff3dff", "#ff00ff", 1),
            "srgb:1,1,1,0.5": ("#ffffff", "#e6e6e6", 1),
        }
        for color, (top, bottom, opacity) in cases.items():
            with self.subTest(color=color):
                element = self.compose_svg(SQUARE, fill={"automatic-gradient": color})[0][0]
                self.assertEqual(self.stops(element), [(0, top, opacity), (1, bottom, opacity)])

    def test_see_through_solid_fades_the_layer_as_a_whole(self):
        for fill in ({"solid": "srgb:1,0,0,0.25"}, {"automatic-gradient": "srgb:1,0,0,0.25"}):
            with self.subTest(fill=fill):
                self.compose_svg(self.MIX, fill=fill, glass=False)
                self.assertEqual([g.get("opacity") for g in self.root.iter(SVG + "g") if g.get("opacity")], ["0.25"])
                self.assertNotIn("fill-opacity", self.text)
                self.assertNotIn("stop-opacity", self.text)

    def test_gradient_runs_across_all_the_artwork(self):
        """From the top of what is painted to its bottom, whatever each shape's own transform."""
        body = ('<rect x="50" y="20" width="10" height="10"/>'
                '<g transform="translate(50 100) scale(2 -2) rotate(30)"><rect width="10" height="10"/></g>'
                '<rect width="200" height="200" fill="none"/>'
                '<path d="M 10 160 h 50" stroke="#000" stroke-width="20"/>')
        fill = {"linear-gradient": ["srgb:1,0,0,1", "srgb:0,0,1,0.5"]}
        drawn = self.compose_svg(body, fill=fill)
        self.assertEqual(len(drawn), 3)
        for element, matrix in drawn:
            name = "stroke" if element.get("stroke") else "fill"
            self.assertEqual(self.stops(element, name), [(0, "#ff0000", 1), (1, "#0000ff", 0.5)])
            gradient = self.ids[element.get(name)[5:-1]]
            self.assertEqual(gradient.get("gradientUnits"), "userSpaceOnUse")
            full = svg_geometry.multiply(matrix, svg_geometry.parse_transform(gradient.get("gradientTransform")))
            ends = [svg_geometry.apply(full, (float(gradient.get(f"x{i}")), float(gradient.get(f"y{i}")))) for i in (1, 2)]
            self.assertAlmostEqual(ends[0][1], 412 + 20, places=4)
            self.assertAlmostEqual(ends[1][1], 412 + 170, places=4)
            self.assertAlmostEqual(ends[0][0], ends[1][0], places=4)

    def test_gradient_with_no_length_is_its_last_color(self):
        point = {"x": 0.5, "y": 1}
        fill = {"linear-gradient": ["srgb:1,0,0,1", "srgb:0,0,1,1"], "orientation": {"start": point, "stop": point}}
        self.assertEqual(self.compose_svg(SQUARE, fill=fill)[0][0].get("fill"), "#0000ff")

    def test_own_gradients(self):
        body = ('<defs><linearGradient id="base"><stop offset="0" stop-color="#f00"/>'
                '<stop offset="1" stop-color="#00f" stop-opacity="0.5"/></linearGradient>'
                '<radialGradient id="g" xlink:href="#base" gradientUnits="userSpaceOnUse" cx="9" cy="9" r="9"/></defs>'
                '<circle cx="9" cy="9" r="9" fill="url(#g)"/>')
        element = self.compose_svg(body)[0][0]
        self.assertEqual(self.stops(element), [(0, "#ff0000", 1), (1, "#0000ff", 0.5)])
        self.assertEqual(self.warnings, [])

    def test_ids_of_two_layers_do_not_collide(self):
        def art(color):
            return svg(f'<linearGradient id="g"><stop stop-color="{color}"/><stop offset="1" stop-color="#fff"/>'
                       '</linearGradient><rect width="9" height="9" fill="url(#g)"/>')
        self.write_icon([{"image-name": "a.svg"}, {"image-name": "b.svg"}], {"a.svg": art("#f00"), "b.svg": art("#00f")})
        self.compose()
        back, front = (self.stops(e)[0][1] for e, _ in self.drawn())
        self.assertEqual((back, front), ("#0000ff", "#ff0000"))
        ids = [e.get("id") for e in self.root.iter() if e.get("id")]
        self.assertEqual(len(ids), len(set(ids)))

    def test_opacity_of_layer_and_group(self):
        self.write_icon(assets={"a.svg": svg(SQUARE)},
                        groups=[{"opacity": 0.5, "layers": [{"image-name": "a.svg", "opacity": 0.25}]}])
        self.compose()
        self.assertEqual((self.ids["group-1"].get("opacity"), self.ids["layer-1"].get("opacity")), ("0.5", "0.25"))


class TestTranslucency(FlatIconCase):
    """The expected opacities are those of ictool's own renderings."""

    TOP = '<rect x="312" y="150" width="400" height="250"/>'
    BOTTOM = '<rect x="312" y="600" width="400" height="250"/>'
    CANVAS = 'width="1024" height="1024"'

    def compose_group(self, *layers, **group):
        """Composes a group of (body, layer keys), frontmost first."""
        self.write_icon(None, {f"{i}.svg": svg(body, self.CANVAS) for i, (body, _) in enumerate(layers)}, groups=[
            {**group, "layers": [{"image-name": f"{i}.svg", **keys} for i, (_, keys) in enumerate(layers)]}])
        self.compose()

    def opacity(self, y):
        """The group's opacity at a height on the artboard, from its mask."""
        group = self.ids["group-1"]
        if group.get("mask") is None:
            return 1.0
        self.assertEqual(group.get("mask"), "url(#fade-1)")
        rect, = self.ids["fade-1"]
        gradient = self.ids[rect.get("fill")[5:-1]]
        matrix = svg_geometry.parse_transform(group.get("transform"))
        top, bottom = (matrix[3] * float(gradient.get(key)) + matrix[5] for key in ("y1", "y2"))
        part = min(max((y - top) / (bottom - top), 0), 1)
        stops = [(float(s.get("offset")), float(s.get("stop-opacity"))) for s in gradient]
        for (a, low), (b, high) in zip(stops, stops[1:]):
            if part <= b:
                return low + (high - low) * (part - a) / (b - a)

    def assert_opacities(self, expected):
        for y, opacity in expected.items():
            self.assertAlmostEqual(self.opacity(y), opacity, delta=0.015, msg=f"at {y}")

    def test_amount(self):
        body = '<rect x="312" y="212" width="400" height="600"/>'
        for value, expected in (
            (None, {216: 1, 504: 0.94, 600: 0.90, 792: 0.80}),
            ({"enabled": True, "value": 0.2}, {504: 0.97, 792: 0.90}),
            ({"enabled": True, "value": 0.5}, {344: 0.96, 504: 0.85, 632: 0.72, 792: 0.53}),
            ({"enabled": True, "value": 0.8}, {504: 0.67, 632: 0.42, 792: 0.13}),
            ({"enabled": True, "value": 1}, {512: 0.5, 812: 0}),
            ({"enabled": True, "value": 0}, {812: 1}), ({"enabled": False, "value": 0.5}, {812: 1}),
        ):
            with self.subTest(value=value):
                self.compose_group((body, {}), **({} if value is None else {"translucency": value}))
                self.assert_opacities(expected)
                self.assertEqual(self.warnings, [])

    def test_height_is_that_of_the_glass_layers(self):
        half = {"enabled": True, "value": 0.5}
        alone = {152: 1, 280: 0.83, 376: 0.57}
        both = {152: 1, 376: 0.93, 600: 0.76, 728: 0.64, 824: 0.53}
        flat = {"glass": False}
        for name, layers, group, expected in (
            ("one", [(self.TOP, {})], {}, alone),
            ("two shapes", [(self.TOP + self.BOTTOM, {})], {}, both),
            ("two layers", [(self.TOP, {}), (self.BOTTOM, {})], {}, both),
            ("a hidden layer", [(self.TOP, {}), (self.BOTTOM, {"hidden": True})], {}, alone),
            ("nothing painted", [(self.TOP + self.BOTTOM.replace("/>", ' fill="none"/>'), {})], {}, alone),
            ("flat below glass", [(self.TOP, {}), (self.BOTTOM, flat)], {}, {**alone, 600: 0.5, 824: 0.5}),
            ("flat above glass", [(self.TOP, flat), (self.BOTTOM, {})], {}, {376: 1, 696: 0.90, 824: 0.58}),
            ("only flat", [(self.TOP, flat)], {}, {400: 1}),
            ("a moved group", [(self.TOP, {})], {"position": place(1.2, 0, 200)}, {280: 1, 440: 0.82, 568: 0.52}),
            ("past the artboard", [(self.BOTTOM, {"position": place(1, 0, 300)})], {}, {920: 0.97, 1024: 0.5}),
        ):
            with self.subTest(name=name):
                self.compose_group(*layers, translucency=half, **group)
                self.assert_opacities(expected)

    def test_bitmap_counts_whole(self):
        """With its clear border, unlike a drawing."""
        rows = b"".join(b"\0" + (b"\0\xff" if 10 <= y < 20 else b"\0\0") * 100 for y in range(100))
        png = b"\x89PNG\r\n\x1a\n" + b"".join(
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
            for kind, data in ((b"IHDR", struct.pack(">IIBBBBB", 100, 100, 8, 4, 0, 0, 0)),
                               (b"IDAT", zlib.compress(rows)), (b"IEND", b"")))
        for fill in ("none", RED):
            with self.subTest(fill=fill):
                self.write_icon(None, {"a.png": png}, groups=[
                    {"translucency": {"enabled": True, "value": 1}, "layers": [{"image-name": "a.png", "fill": fill}]}])
                self.compose()
                self.assertEqual(self.warnings, [])
                self.assert_opacities({462: 1, 512: 0.5, 562: 0})

    def test_mask_covers_the_artboard(self):
        self.compose_group((self.TOP, {}), position=place(0.5, 100, -50))
        matrix = svg_geometry.parse_transform(self.ids["group-1"].get("transform"))
        for element in (self.ids["fade-1"], self.ids["fade-1"][0]):
            x, y, width, height = (float(element.get(k)) for k in ("x", "y", "width", "height"))
            corners = [svg_geometry.apply(matrix, p) for p in ((x, y), (x + width, y + height))]
            self.assertEqual([tuple(round(v, 3) for v in p) for p in corners], [(-64, -64), (1088, 1088)])

    def test_group_is_faded_as_a_whole(self):
        """macOS fades overlapping shapes one by one in a group that is not see-through."""
        self.compose_group((self.TOP, {}))
        self.assertEqual(self.ids["group-1"].get("opacity"), "0.999")
        self.compose_group((self.TOP, {}), opacity=0.5)
        self.assertEqual(self.ids["group-1"].get("opacity"), "0.5")

    def test_value_that_is_not_understood(self):
        for value in (5, [], {}, {"enabled": True}, {"enabled": "yes", "value": 1}, {"enabled": True, "value": "1"}):
            with self.subTest(value=value):
                self.compose_group((self.TOP, {}), translucency=value)
                self.assertEqual(self.warnings, [
                    "group 1: its translucency is not understood; it is drawn as if the group had none set"])
                self.assert_opacities({400: 0.784})

    def test_masks_count_toward_the_size_of_the_layers(self):
        layer = [{"image-name": "a.svg"}]
        self.write_icon(None, {"a.svg": svg(SQUARE)}, groups=[{"layers": layer}] * 20)
        self.compose()
        self.assertEqual(len(self.drawn()), 20)
        with unittest.mock.patch.object(svg_artwork, "MAX_LAYERS_BYTES", 5000):
            self.compose()
        self.assertLess(len(self.drawn()), 5)


class TestTile(FlatIconCase):
    def gradient(self, name):
        return [s.get("stop-color") for s in self.ids[name]]

    def background(self, fill):
        self.write_icon(fill=fill)
        self.compose()
        return self.gradient("face-fill"), self.gradient("side-fill")

    def test_backgrounds(self):
        white, white_side = ["#ffffff"] * 2, ["#8c8c8c"] * 2
        self.assertEqual(self.background("none"), (white, white_side))
        self.assertEqual(self.background("automatic"), (white, white_side))
        self.assertEqual(self.background(None), (white, white_side))
        self.assertEqual(self.background(RED), (["#ff0000"] * 2, ["#8c0000"] * 2))
        self.assertEqual(self.background({"automatic-gradient": "srgb:1,0,0,1"}), (["#ff3d3d", "#ff0000"], ["#8c0000"] * 2))
        self.assertEqual(self.background({"automatic-gradient": "srgb:1,1,1,1"}), (["#ffffff", "#e6e6e6"], ["#7e7e7e"] * 2))

    def test_side_follows_the_bottom_of_the_face(self):
        up = {"start": {"x": 0.5, "y": 1}, "stop": {"x": 0.5, "y": 0}}
        two = ["srgb:1,0,0,1", "srgb:0,0,1,1"]
        self.assertEqual(self.background({"linear-gradient": two})[1], ["#00008c"] * 2)
        self.assertEqual(self.background({"linear-gradient": two, "orientation": up})[1], ["#8c0000"] * 2)
        self.assertEqual((self.ids["face-fill"].get("y1"), self.ids["face-fill"].get("y2")), ("1", "0"))

    def test_see_through_background_is_opaque_and_reported(self):
        self.assertEqual(self.background({"solid": "srgb:1,0,0,0.5"})[0], ["#ff0000"] * 2)
        self.assertEqual(len(self.warnings), 1)

    def test_layer_is_cut_to_the_tile(self):
        """A layer that fills the artboard would show at the tile's rounded corners."""
        element, matrix = self.compose_svg('<rect width="2000" height="2000" fill="#123456"/>', 'width="2000" height="2000"')[0]
        self.assertEqual(self.box((element, matrix)), (0, 0, 1024, 1024))
        _, outline, _ = svg_geometry.parse_path(element.get("d"))
        corner = min(x + y for x, y in (svg_geometry.apply(matrix, p[-1]) for p in outline[0][1]))
        self.assertAlmostEqual(corner, 2 * 189 / 0.921875 * (1 - 2 ** -0.5), delta=1)
        self.assertEqual(self.warnings, [])

    def test_line_past_the_tile_is_reported(self):
        self.compose_svg('<path d="M0 600H1200" stroke="#000"/>', 'width="1200" height="1200"')
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("layer 'a'", self.warnings[0])
        self.assertIn("tile", self.warnings[0])

    def test_artwork_is_cut_to_its_own_size(self):
        drawn = self.compose_svg('<rect x="-50" y="50" width="400" height="20"/><rect x="300" width="9" height="9"/>')
        self.assertEqual([self.box(d) for d in drawn], [(412, 462, 612, 482)])


class TestOutput(FlatIconCase):
    def test_svg_tag_is_near_the_start_and_nothing_risky_inside(self):
        for path in sorted(glob.glob(os.path.join(EXAMPLES, "*.icon"))):
            with self.subTest(icon=os.path.basename(path)):
                text = flat_svg.compose(path, lambda _: None)
                self.assertIn(b"<svg", text.encode()[:256])
                self.assertEqual(text.count("<svg"), 1)
                text.encode("ascii")
                for word in ("clipPath", "style", "<!", "script"):
                    self.assertNotIn(word, text)

    def test_blend_modes_are_reported(self):
        self.write_icon(assets={"a.svg": svg(SQUARE)}, groups=[
            {"name": "Front", "blend-mode": "lighten", "layers": [{"image-name": "a.svg", "name": "sun", "blend-mode": "multiply"}]}])
        self.compose()
        self.assertEqual(self.warnings, ["layer 'sun': blend mode multiply is drawn as normal",
                                         "group 'Front': blend mode lighten is drawn as normal"])

    def test_untrusted_files(self):
        entity = '<!DOCTYPE svg [<!ENTITY a "aaaa">]>' + svg('<text>&a;</text>')
        for name, content, reason in (
            ("entity.svg", entity, "entities"), ("broken.svg", "<svg", "readable"), ("html.svg", "<html/>", "not an SVG"),
            ("deep.svg", svg("<g>" * 200 + "</g>" * 200), "deep"), ("zero.svg", svg("", 'width="0" height="9"'), "zero"),
        ):
            with self.subTest(name=name):
                self.write_icon([{"image-name": name, "name": "x"}, {"image-name": "ok.svg"}], {name: content, "ok.svg": svg(SQUARE)})
                self.compose()
                self.assertEqual(len(self.drawn()), 1, "the other layer is still drawn")
                self.assertEqual(len(self.warnings), 1)
                self.assertIn("layer 'x': not drawn", self.warnings[0])
                self.assertIn(reason, self.warnings[0])

    def test_doctype_without_entities_is_fine(self):
        doctype = '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'
        self.write_icon([{"image-name": "a.svg"}], {"a.svg": doctype + svg(SQUARE)})
        self.compose()
        self.assertEqual((len(self.drawn()), self.warnings), (1, []))

    def test_nothing_is_copied_through(self):
        self.compose_svg('<script>evil()</script><rect width="9" height="9" onclick="evil()" fill="url(http://evil/#x) red"/>'
                         '<image href="http://evil/x.png" width="9" height="9"/><a href="http://evil"><circle r="5" id="evil"/></a>')
        self.assertNotIn("evil", self.text)

    def test_assets_stay_inside_the_bundle(self):
        with open(os.path.join(self.folder, "secret.svg"), "w") as f:
            f.write(svg(SQUARE))
        self.write_icon([{"image-name": "../../secret.svg"}, {"image-name": "link.svg"}, {"image-name": "missing.svg"}, {"image-name": 5}])
        os.symlink(os.path.join(self.folder, "secret.svg"), os.path.join(self.icon, "Assets", "link.svg"))
        self.compose()
        self.assertEqual(self.drawn(), [])
        self.assertEqual(len(self.warnings), 4)

    def test_malformed_icon_json(self):
        for data in ({"groups": [5, {"layers": 7}, {"layers": [None, {}]}]}, {"groups": [{"position": "x", "layers": []}]},
                     {"groups": [{"layers": [{"image-name": "a.svg", "position": {"scale": -1}}]}]},
                     {"groups": [{"layers": [{"image-name": "a.svg", "position": {"scale": 1e-300}}]}]},
                     {"groups": [{"layers": [{"image-name": "a.svg", "position": {"scale": 1e200}}]}]}):
            with self.subTest(data=data):
                self.write_icon(assets={"a.svg": svg(SQUARE)}, **data)
                self.compose()
                self.assertEqual(self.drawn(), [])
                self.assertGreater(len(self.warnings), 0)

    def test_warnings_stay_on_one_line(self):
        self.write_icon([{"image-name": "none.svg", "name": "two\nlines"}])
        self.compose()
        self.assertNotIn("\n", self.warnings[0])
        # A line break of the file's own, which would print a line that looks like a failure
        self.compose_svg('<g mix-blend-mode="multiply&#10;Error: forged"><rect width="9" height="9"/></g>'
                         '<style>rect { vector-effect: x\nError: forged }</style>')
        self.assertEqual(len(self.warnings), 2)
        for warning in self.warnings:
            self.assertNotIn("\n", warning)

    def test_artwork_of_almost_no_size(self):
        # Its tolerance for cutting is too small for a float: 0
        drawn = self.compose_svg('<svg width="5" height="5"><path d="M0 0 C 1 1 2 2 3 0 Z"/></svg>', 'width="1e-320" height="1e-320"')
        self.assertEqual(drawn, [], "all of it lies outside the artwork's own size")

    def test_curves_are_limited(self):
        path = "M0 0" + "C1 1 2 2 3 0" * (100000 + 1)
        self.assertEqual(self.compose_svg(f'<path d="{path}"/>'), [])
        self.assertIn("more than 100000 curves", self.warnings[-1])

    def test_many_warnings_take_little_time(self):
        rules = "".join("a:b%d{}" % i for i in range(100000))
        started = time.monotonic()
        self.compose_svg(f"<style>{rules}</style>" + SQUARE)
        self.assertEqual(len(self.warnings), 101)
        self.assertIn("only the first 100 are listed", self.warnings[-1])
        self.assertLess(time.monotonic() - started, 5, "comparing each warning with all before it takes about 20 seconds")


class TestCommand(FlatIconCase):
    def run_icedit(self, *arguments):
        return subprocess.run([sys.executable, os.path.join(ROOT, "icedit"), *arguments], capture_output=True, text=True)

    def snapshot(self):
        found = {}
        for folder, _, names in os.walk(self.icon):
            for name in names:
                path = os.path.join(folder, name)
                with open(path, "rb") as f:
                    found[path] = (f.read(), os.stat(path).st_mtime_ns)
        return found

    def test_writes_the_file_and_leaves_the_icon(self):
        self.write_icon([{"image-name": "a.svg", "name": "sun", "blend-mode": "multiply"}], {"a.svg": svg(SQUARE)})
        before = self.snapshot()
        output = os.path.join(self.folder, "out.svg")
        result = self.run_icedit("compose_linux", self.icon, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "Warning: layer 'sun': blend mode multiply is drawn as normal\n")
        with open(output) as f:
            self.assertEqual(f.read(), flat_svg.compose(self.icon, lambda _: None))
        self.assertEqual(self.snapshot(), before)
        umask = os.umask(0)
        os.umask(umask)
        self.assertEqual(stat.S_IMODE(os.stat(output).st_mode), 0o666 & ~umask)

    def test_failures(self):
        self.write_icon()
        broken = os.path.join(self.folder, "Broken.icon")
        os.makedirs(broken)
        with open(os.path.join(broken, "icon.json"), "w") as f:
            f.write("{")
        out = os.path.join(self.folder, "out.svg")
        for name, arguments in (
            ("no icon", (os.path.join(self.folder, "No.icon"), "--output", out)),
            ("broken icon", (broken, "--output", out)),
            ("no folder", (self.icon, "--output", os.path.join(self.folder, "no", "out.svg"))),
            ("output is a folder", (self.icon, "--output", self.folder)),
            ("output in the icon", (self.icon, "--output", os.path.join(self.icon, "Assets", "out.svg"))),
        ):
            with self.subTest(name=name):
                result = self.run_icedit("compose_linux", *arguments)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("Error: "), result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertFalse(os.path.exists(out))

    def test_failed_write_keeps_the_old_file(self):
        self.write_icon()
        output = os.path.join(self.folder, "out.svg")
        with open(output, "w") as f:
            f.write("old")
        os.chmod(output, 0o444)
        result = self.run_icedit("compose_linux", self.icon, "--output", output)
        self.assertEqual(result.returncode, 1)
        with open(output) as f:
            self.assertEqual(f.read(), "old")
        self.assertEqual([n for n in os.listdir(self.folder) if n.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()
