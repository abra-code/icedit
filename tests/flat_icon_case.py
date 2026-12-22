"""Shared by the tests of flat icons: makes small icons and composes them."""

import json
import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from icon_editor import flat_svg, svg_artwork, svg_geometry

SVG = "{http://www.w3.org/2000/svg}"
RED = {"solid": "srgb:1,0,0,1"}
SQUARE = '<rect width="200" height="200" fill="#ff0000"/>'


def svg(body, attributes='width="200" height="200"'):
    return f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" {attributes}>{body}</svg>'


class FlatIconCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.icon = os.path.join(self.folder, "Test.icon")
        self.warnings = []

    def write_icon(self, layers=None, assets=None, **top):
        """An icon whose layers are given frontmost first, in one group unless top has groups."""
        os.makedirs(os.path.join(self.icon, "Assets"), exist_ok=True)
        data = {"fill": "none", "groups": [{"layers": layers or []}], "supported-platforms": {"squares": "shared"}}
        data.update(top)
        with open(os.path.join(self.icon, "icon.json"), "w") as f:
            json.dump(data, f)
        for name, content in (assets or {}).items():
            with open(os.path.join(self.icon, "Assets", name), "wb") as f:
                f.write(content.encode() if isinstance(content, str) else content)

    def compose(self):
        self.warnings = []
        self.text = flat_svg.compose(self.icon, self.warnings.append)
        self.root = ElementTree.fromstring(self.text)
        self.ids = {e.get("id"): e for e in self.root.iter() if e.get("id")}
        return self.root

    def compose_svg(self, body, attributes='width="200" height="200"', **layer):
        """Composes an icon with one layer, and returns the elements it draws."""
        self.write_icon([{"image-name": "a.svg", "name": "a", **layer}], {"a.svg": svg(body, attributes)})
        self.compose()
        return self.drawn()

    def drawn(self):
        """(element, matrix onto the artboard) for each thing drawn on the tile, backmost first."""
        found = []

        def walk(element, matrix):
            for child in element:
                here = svg_geometry.multiply(matrix, svg_geometry.parse_transform(child.get("transform")))
                if child.tag == SVG + "g":
                    walk(child, here)
                else:
                    found.append((child, here))

        walk(self.ids["layers"], svg_geometry.IDENTITY)
        return found

    def box(self, drawn):
        """The drawn thing's box on the artboard, without its stroke, rounded."""
        element, matrix = drawn
        if element.tag == SVG + "image":
            outline = svg_geometry.rect_outline(*(float(element.get(k)) for k in ("x", "y", "width", "height")))
        else:
            reader = svg_artwork.ArtworkReader(svg("").encode(), self.fail)
            outline, _, _ = reader.outline(element.tag[len(SVG):], element, (1024, 1024))
        return tuple(round(v, 1) + 0.0 for v in svg_geometry.outline_bounds(outline, matrix))

    def stops(self, element, name="fill"):
        """[(offset, color, opacity)] of the gradient an element is painted with."""
        value = element.get(name)
        self.assertTrue(value.startswith("url(#"), value)
        return [(float(s.get("offset")), s.get("stop-color"), float(s.get("stop-opacity", "1")))
                for s in self.ids[value[5:-1]]]
