#!/usr/bin/env python3
"""The Linux icon templates in templates/: each must stay loadable by every desktop.

GNOME Shell and GNOME Files load icons with gdk-pixbuf, which recognizes an SVG by
the start of the file. An icon whose svg start tag came at byte 273, behind a long
comment, showed blank in Ubuntu 26.04's app list, while GTK 4 apps, glycin,
browsers and macOS drew it. Icons are made by copying these templates, so the
templates must not carry that layout.
"""

import glob
import os
import unittest
import xml.etree.ElementTree as ElementTree

TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates")

# The bound the failure stayed inside: a tag at byte 273 was not recognized.
SVG_TAG_WITHIN_BYTES = 256


class TestTemplates(unittest.TestCase):
    def template_paths(self):
        paths = sorted(glob.glob(os.path.join(TEMPLATES_DIR, "*.svg")))
        self.assertGreaterEqual(len(paths), 2, "the templates were not found in " + TEMPLATES_DIR)
        return paths

    def test_svg_start_tag_is_near_the_start(self):
        for path in self.template_paths():
            with open(path, "rb") as f:
                head = f.read(SVG_TAG_WITHIN_BYTES)
            with self.subTest(template=os.path.basename(path)):
                self.assertIn(b"<svg", head, "the svg start tag must begin within the first "
                              + str(SVG_TAG_WITHIN_BYTES) + " bytes; keep comments inside the svg element")

    def test_templates_are_well_formed_ascii(self):
        for path in self.template_paths():
            with open(path, "rb") as f:
                data = f.read()
            with self.subTest(template=os.path.basename(path)):
                data.decode("ascii")
                root = ElementTree.fromstring(data)
                self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")


if __name__ == "__main__":
    unittest.main()
