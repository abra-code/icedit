#!/usr/bin/env python3
"""Artwork from other tools: what has a plain equivalent is converted, the rest is reported."""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flat_icon_case import SVG, FlatIconCase, svg_geometry
from icon_editor import svg_style

RECT = '<rect width="200" height="200" fill="#ff0000"/>'


class TestStyles(FlatIconCase):
    def fills(self, body, **more):
        return [e.get("fill") for e, _ in self.compose_svg(body, **more)]

    def test_declarations(self):
        parse = svg_style.parse_declarations
        self.assertEqual(parse("fill: red; /* a;b */ STROKE:url(data:a;b) !important;;bad"),
                         {"fill": ("red", False), "stroke": ("url(data:a;b)", True)})
        self.assertEqual(sorted(parse("marker: none")), ["marker-end", "marker-mid", "marker-start"])

    def test_order_of_strength(self):
        body = ('<style><![CDATA[ rect { fill: #000001 } .a { fill: #000002; } #i { fill: #000003 } '
                '.a.b { fill: #000004 } .late { fill: #000005 } .late { fill: #000006 } .loud { fill: #000007 !important } ]]></style>'
                '<rect width="9" height="9" fill="#fff"/>'
                '<rect width="9" height="9" class="a" fill="#fff"/>'
                '<rect width="9" height="9" class="a b"/>'
                '<rect width="9" height="9" class="a" id="i"/>'
                '<rect width="9" height="9" class="late"/>'
                '<rect width="9" height="9" class="a" style="fill:#000008"/>'
                '<rect width="9" height="9" class="loud" style="fill:#000008"/>')
        self.assertEqual(self.fills(body), ["#000001", "#000002", "#000004", "#000003", "#000006", "#000008", "#000007"])
        self.assertEqual(self.warnings, [])

    def test_selectors(self):
        body = ('<style>g .x, circle { fill: #000001 } g > .y { fill: #000002 } * { stroke: #00000a }</style>'
                '<g><a><rect class="x" width="9" height="9"/><rect class="y" width="9" height="9"/></a>'
                '<rect class="y" width="9" height="9"/></g><circle r="9"/><rect class="x" width="9" height="9"/>')
        self.assertEqual(self.fills(body), ["#000001", "#000000", "#000002", "#000001", "#000000"])
        self.assertEqual({e.get("stroke") for e, _ in self.drawn()}, {"#00000a"})

    def test_unsupported_rules_are_reported(self):
        self.assertEqual(self.fills('<style>@import "http://evil/x.css"; @media print { rect { fill: #000001 } } '
                                    'rect:hover { fill: #000002 } rect { fill: #000003 }</style>' + RECT), ["#000003"])
        self.assertEqual(len(self.warnings), 2)
        self.assertIn("@media", self.warnings[0])
        self.assertIn("rect:hover", self.warnings[1])
        self.assertNotIn("evil", self.text)

    def test_many_rules_cost_only_where_they_could_match(self):
        rules = "".join(".c%d { fill: #000001 }" % i for i in range(5000))
        started = time.monotonic()
        self.assertEqual(len(self.fills(f"<style>{rules}</style>" + "<g/>" * 20000 + RECT)), 1)
        self.assertLess(time.monotonic() - started, 5, "trying each rule on each element takes about 30 seconds")
        self.assertEqual(self.warnings, [])

    def test_rules_that_match_everything_are_limited(self):
        rules = "g { fill: #000001 } " * 5000
        self.assertEqual(self.fills(f"<style>{rules}</style>" + "<g/>" * 1000 + RECT), [])
        self.assertIn("costly", self.warnings[0])

    def test_inheritance(self):
        body = ('<g style="fill:#000001;color:#000002;opacity:.5"><rect width="9" height="9"/>'
                '<rect width="9" height="9" style="fill:currentColor"/><rect width="9" height="9" fill="inherit"/>'
                '<rect width="9" height="9" style="fill:bogus"/></g>')
        self.assertEqual(self.fills(body, glass=False), ["#000001", "#000002", "#000001", "#000001"])
        self.assertEqual([g.get("opacity") for g in self.root.iter(SVG + "g") if g.get("opacity")], ["0.5"])
        self.assertIn("bogus", self.warnings[0])

    def test_not_displayed(self):
        body = ('<style>.gone{display:none}</style><g class="gone">' + RECT + '</g><g visibility="hidden">' + RECT
                + '<circle r="5" visibility="visible"/></g>')
        self.assertEqual(len(self.fills(body)), 1)

    def test_gradient_stops_with_styles(self):
        body = ('<style>.s{stop-color:#00ff00}</style><linearGradient id="g"><stop class="s"/>'
                '<stop offset="1" style="stop-color:#0000ff;stop-opacity:.5"/></linearGradient>'
                '<rect width="9" height="9" style="fill:url(#g)"/>')
        element = self.compose_svg(body)[0][0]
        self.assertEqual(self.stops(element), [(0, "#00ff00", 1), (1, "#0000ff", 0.5)])

    def test_features_without_an_equivalent_are_named(self):
        for body, word in (
            ('<filter id="f"/><g filter="url(#f)">' + RECT + '</g>', "filter"),
            ('<g style="mix-blend-mode:multiply">' + RECT + '</g>', "mix-blend-mode"),
            ('<pattern id="p"/><rect width="9" height="9" fill="url(#p)" stroke="#000"/>', "pattern"),
            ('<marker id="m"/><path d="M0 0h9" stroke="#000" marker-end="url(#m)"/>', "marker"),
            ('<foreignObject/>' + RECT, "foreignObject"),
            ('<rect width="9" height="9"><animate attributeName="x"/></rect>', "animation"),
            ('<rect width="9" height="9" style="vector-effect:non-scaling-stroke"/>', "vector-effect"),
            ('<text y="50">Hi</text>', "fonts"),
        ):
            with self.subTest(word=word):
                self.assertEqual(len(self.compose_svg(body)), 1)
                self.assertEqual(len(self.warnings), 1, self.warnings)
                self.assertIn("layer 'a': ", self.warnings[0])
                self.assertIn(word, self.warnings[0])


class TestStructure(FlatIconCase):
    def test_use(self):
        body = ('<defs><rect id="r" width="20" height="10"/><g id="two"><use xlink:href="#r"/><use href="#r" y="50"/></g></defs>'
                '<use href="#two" x="150" transform="scale(2)" fill="#00ff00"/>')
        drawn = self.compose_svg(body, 'width="1024" height="1024"')
        self.assertEqual([self.box(d) for d in drawn], [(300, 0, 340, 20), (300, 100, 340, 120)])
        self.assertEqual([e.get("fill") for e, _ in drawn], ["#00ff00", "#00ff00"])
        self.assertEqual([m[4:] for _, m in drawn], [(300, 0), (300, 100)])

    def test_use_that_leads_to_itself(self):
        self.compose_svg('<g id="a"><use href="#a"/>' + RECT + '</g>')
        self.assertEqual(len(self.drawn()), 2)
        self.assertIn("itself", self.warnings[0])

    def test_use_cannot_grow_without_limit(self):
        levels = '<rect id="l0" width="1" height="1"/>'
        for i in range(1, 12):
            levels += f'<g id="l{i}">' + f'<use href="#l{i - 1}"/>' * 10 + '</g>'
        self.assertEqual(self.compose_svg(f'<defs>{levels}</defs><use href="#l11"/>'), [])
        self.assertIn("more than", self.warnings[0])

    def test_references_cannot_nest_without_limit(self):
        # Each of these is within the limits of the file's own nesting and of references, but
        # together they nest thousands deep, past Python's own limit
        parts = []
        for i in range(24):
            inner = f'<use href="#s{i + 1}"/>' if i < 23 else RECT
            parts.append(f'<g id="s{i}">' + "<g>" * 95 + inner + "</g>" * 95 + "</g>")
        self.assertEqual(self.compose_svg("<defs>" + "".join(parts[1:]) + "</defs>" + parts[0]), [])
        self.assertIn("not drawn", self.warnings[0])
        self.assertIn("deep", self.warnings[0])

    def test_deepest_drawing_within_the_limit(self):
        symbols = ""
        for i in range(24):
            inner = f'<use href="#y{i + 1}" width="10" height="10"/>' if i < 23 else RECT
            g = '<g opacity=".9" clip-path="url(#c)"><rect width="1" height="1"/>'
            symbols += f'<symbol id="y{i}" opacity=".9" viewBox="0 0 10 10">{g * 3}{inner}{"</g>" * 3}</symbol>'
        body = '<g opacity=".8"><rect width="1" height="1"/>' * 3 + '<use href="#y0" width="200" height="200"/>' + "</g>" * 3
        drawn = self.compose_svg(f'<clipPath id="c"><rect width="400" height="400"/></clipPath><defs>{symbols}</defs>{body}')
        self.assertEqual((len(drawn), self.warnings), (24 * 3 + 3 + 1, []))

    def test_use_of_another_file(self):
        self.assertEqual(self.compose_svg('<use href="http://evil/a.svg#b"/>'), [])
        self.assertEqual(len(self.warnings), 1)
        self.assertNotIn("evil", self.text)

    def test_nested_svg(self):
        body = '<svg x="100" y="50" width="100" height="100" viewBox="0 0 10 10"><rect width="20" height="5"/></svg>'
        self.assertEqual(self.box(self.compose_svg(body)[0]), (512, 462, 612, 512))
        self.assertEqual(self.warnings, [])

    def test_symbol(self):
        body = ('<symbol id="s" viewBox="0 0 10 10"><rect width="10" height="10"/></symbol>'
                '<use href="#s" x="20" width="50" height="50"/>')
        self.assertEqual(self.box(self.compose_svg(body)[0]), (432, 412, 482, 462))

    def test_switch_draws_the_first_that_it_can(self):
        body = '<switch><foreignObject requiredExtensions="x"/><g><rect width="9" height="9"/></g><circle r="5"/></switch>'
        self.assertEqual([e.tag for e, _ in self.compose_svg(body)], [SVG + "rect"])

    def test_editor_elements_are_ignored(self):
        body = '<sodipodi:namedview xmlns:sodipodi="http://sodipodi" id="v"/><metadata><x/></metadata>' + RECT
        self.assertEqual(len(self.compose_svg(body)), 1)
        self.assertEqual(self.warnings, [])

    def test_stroke_painted_first(self):
        drawn = self.compose_svg('<rect width="9" height="9" stroke="#0f0" paint-order="stroke"/>')
        self.assertEqual([(e.get("fill"), e.get("stroke")) for e, _ in drawn], [("none", "#00ff00"), ("#000000", None)])

    def test_text(self):
        body = '<text x="10" y="50" style="font-family:Foo;font-size:20px">A &amp; <tspan x="5" dy="9">b</tspan> c</text>'
        element = self.compose_svg(body)[0][0]
        self.assertEqual("".join(element.itertext()), "A & b c")
        self.assertEqual((element.get("font-size"), element.get("font-family")), ("20", "Foo"))
        self.assertEqual(element.find(SVG + "tspan").attrib, {"x": "5", "dy": "9"})


class TestClipping(FlatIconCase):
    def test_clip_around_everything_changes_nothing(self):
        """Many tools clip all artwork to the page."""
        for clip in ('<rect width="200" height="200"/>', '<path d="M0 0H200V200H0z" fill="none"/>', '<use href="#page"/>'):
            with self.subTest(clip=clip):
                body = (f'<defs><rect id="page" width="200" height="200"/><clipPath id="c">{clip}</clipPath></defs>'
                        '<g clip-path="url(#c)"><path d="M10 10h50v50z" stroke="#000"/></g>')
                element = self.compose_svg(body)[0][0]
                self.assertEqual(element.get("d"), "M 10 10 h 50 v 50 z")
                self.assertEqual(self.warnings, [])

    def test_filled_shapes_are_cut(self):
        body = ('<clipPath id="c"><circle cx="100" cy="100" r="50"/></clipPath><g clip-path="url(#c)">' + RECT
                + '<rect width="20" height="20"/></g>')
        drawn = self.compose_svg(body)
        self.assertEqual(len(drawn), 1, "what is outside is gone")
        self.assertEqual(self.box(drawn[0]), (462, 462, 562, 562))
        self.assertEqual(self.warnings, [])
        self.assertNotIn("clip", self.text)

    def test_clip_follows_the_transform_of_its_shape(self):
        body = ('<clipPath id="c" clipPathUnits="objectBoundingBox"><rect width=".5" height="1"/></clipPath>'
                '<rect width="50" height="50" transform="translate(100 0) scale(2)" clip-path="url(#c)"/>')
        self.assertEqual(self.box(self.compose_svg(body)[0]), (512, 412, 562, 512))

    def test_gradient_of_a_cut_shape_stays_in_place(self):
        body = ('<linearGradient id="g"><stop stop-color="#f00"/><stop offset="1" stop-color="#00f"/></linearGradient>'
                '<clipPath id="c"><rect width="100" height="200"/></clipPath>'
                '<rect width="200" height="200" fill="url(#g)" clip-path="url(#c)"/>')
        element = self.compose_svg(body)[0][0]
        gradient = self.ids[element.get("fill")[5:-1]]
        self.assertEqual(gradient.get("gradientUnits"), "userSpaceOnUse")
        matrix = svg_geometry.parse_transform(gradient.get("gradientTransform"))
        self.assertEqual(svg_geometry.apply(matrix, (float(gradient.get("x2")), 0)), (200, 0))

    def test_empty_clip_hides(self):
        self.assertEqual(self.compose_svg('<clipPath id="c"/><g clip-path="url(#c)">' + RECT + '</g>'), [])

    def test_what_cannot_be_cut_is_drawn_whole_and_reported(self):
        hollow = '<path d="M0 0h200v200h-200zM50 50v100h100v-100z"/>'
        round_clip = '<circle cx="100" cy="100" r="50"/>'
        for clip, body in ((hollow, RECT), (round_clip, '<path d="M0 100h200" stroke="#000"/>'), ('<text>a</text>', RECT),
                           (round_clip + '<rect width="9" height="9"/>', RECT)):
            with self.subTest(clip=clip):
                drawn = self.compose_svg(f'<clipPath id="c">{clip}</clipPath><g clip-path="url(#c)">{body}</g>')
                self.assertEqual(self.box(drawn[0])[::2], (412, 612))
                self.assertEqual(len(self.warnings), 1)
                self.assertIn("clip-path", self.warnings[0])

    def test_masks(self):
        page = '<mask id="m" style="mask-type:{}"><rect width="100" height="200" fill="{}"/></mask><g mask="url(#m)">' + RECT + '</g>'
        for kind, color, right in (("luminance", "#fff", 512), ("alpha", "#d9d9d9", 512), ("luminance", "#888", 612)):
            with self.subTest(kind=kind, color=color):
                self.assertEqual(self.box(self.compose_svg(page.format(kind, color))[0])[2], right)
                self.assertEqual(len(self.warnings), 0 if right == 512 else 1)

    def test_clip_that_leads_to_itself(self):
        body = '<clipPath id="c"><rect width="9" height="9" clip-path="url(#c)"/></clipPath><g clip-path="url(#c)">' + RECT + '</g>'
        self.compose_svg(body)
        self.assertGreater(len(self.warnings), 0)


if __name__ == "__main__":
    unittest.main()
