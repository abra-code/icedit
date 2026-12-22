#!/usr/bin/env python3
"""PNG and JPEG layers: read with the standard library, embedded, turned and recolored."""

import base64
import os
import struct
import subprocess
import sys
import unittest
import zlib
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flat_icon_case import RED, SVG, FlatIconCase
from icon_editor import svg_artwork
from icon_editor.bitmap import Bitmap, BitmapError
from icon_editor.core import IconEditor

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "IconExamples")
JPEG = os.path.join(EXAMPLES, "Sunflower-jpeg.icon", "Assets", "sunflower.jpg")
HREF = "{http://www.w3.org/1999/xlink}href"
ADAM7 = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2))
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def exif(orientation, order=">"):
    return (b"MM" if order == ">" else b"II") + struct.pack(order + "HIHHHIHHI", 42, 8, 1, 274, 3, 1, orientation, 0, 0)


def filtered(kind, row, above, step):
    out = bytearray([kind])
    for i, v in enumerate(row):
        a, b = (row[i - step] if i >= step else 0), above[i]
        c = above[i - step] if i >= step else 0
        p = a + b - c
        near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
        out.append((v - (0, a, b, (a + b) // 2, near)[kind]) & 255)
    return bytes(out)


def png(width, height, color_type, depth, pixel, interlaced=False, extra=(), filters=(0, 1, 2, 3, 4)):
    """A PNG whose pixel(x, y) gives the samples of each pixel."""
    data = b""
    bits = CHANNELS[color_type] * depth
    for x0, y0, dx, dy in ADAM7 if interlaced else ((0, 0, 1, 1),):
        columns = range(x0, width, dx)
        if not columns:
            continue
        above = bytes((len(columns) * bits + 7) // 8)
        for n, y in enumerate(range(y0, height, dy)):
            text = "".join(format(s, "0%db" % depth) for x in columns for s in pixel(x, y))
            text += "0" * (-len(text) % 8)
            row = bytes(int(text[i:i + 8], 2) for i in range(0, len(text), 8))
            data += filtered(filters[n % len(filters)], row, above, max(1, bits // 8))
            above = row
    header = struct.pack(">IIBBBBB", width, height, depth, color_type, 0, 0, int(interlaced))
    return b"\x89PNG\r\n\x1a\n" + b"".join(chunk(k, b) for k, b in (
        (b"IHDR", header), *extra, (b"IDAT", zlib.compress(data)), (b"IEND", b"")))


def alpha_of(x, y):
    return (x * 37 + y * 91) % 256


class TestReading(unittest.TestCase):
    def test_alpha_of_every_kind_of_png(self):
        w, h = 13, 11
        expected = [bytes(alpha_of(x, y) for x in range(w)) for y in range(h)]
        palette = [(b"PLTE", bytes(48)), (b"tRNS", bytes([0, 60, 120, 180]))]

        def key(x, y):
            return 0 if (x + y) % 3 == 0 else 255

        keyed = [bytes(key(x, y) for x in range(w)) for y in range(h)]
        for interlaced in (False, True):
            for name, color_type, depth, pixel, extra, want in (
                ("rgba", 6, 8, lambda x, y: (x, y, 200, alpha_of(x, y)), (), expected),
                ("rgba 16", 6, 16, lambda x, y: (x, y * 999, 5, alpha_of(x, y) * 257), (), expected),
                ("gray", 4, 8, lambda x, y: (x * y, alpha_of(x, y)), (), expected),
                ("palette 8", 3, 8, lambda x, y: ((x + y) % 5,), palette,
                 [bytes((0, 60, 120, 180, 255)[(x + y) % 5] for x in range(w)) for y in range(h)]),
                ("palette 2", 3, 2, lambda x, y: ((x * y) % 4,), palette,
                 [bytes((0, 60, 120, 180)[(x * y) % 4] for x in range(w)) for y in range(h)]),
                ("gray key 1", 0, 1, lambda x, y: (int(key(x, y) == 0),), [(b"tRNS", b"\0\1")], keyed),
                ("gray key 16", 0, 16, lambda x, y: (258 if key(x, y) == 0 else 259,), [(b"tRNS", b"\1\2")], keyed),
                ("rgb key", 2, 8, lambda x, y: (1, 2, 3 if key(x, y) == 0 else 4), [(b"tRNS", b"\0\1\0\2\0\3")], keyed),
            ):
                with self.subTest(name=name, interlaced=interlaced):
                    bitmap = Bitmap(png(w, h, color_type, depth, pixel, interlaced, extra))
                    self.assertEqual((bitmap.width, bitmap.height), (w, h))
                    self.assertEqual(bitmap.alpha(), want)

    def test_opaque(self):
        self.assertIsNone(Bitmap(png(3, 3, 2, 8, lambda x, y: (1, 2, 3))).alpha())
        self.assertIsNone(Bitmap(png(3, 3, 6, 8, lambda x, y: (1, 2, 3, 255))).alpha())

    def test_metadata_is_left_out(self):
        data = png(3, 3, 6, 8, lambda x, y: (1, 2, 3, 4), extra=[(b"tEXt", b"secret"), (b"eXIf", exif(6)), (b"gAMA", bytes(4))])
        bitmap = Bitmap(data)
        self.assertEqual(bitmap.orientation, 6)
        self.assertNotIn(b"secret", bitmap.data)
        self.assertNotIn(b"eXIf", bitmap.data)
        self.assertIn(b"gAMA", bitmap.data)

    def test_jpeg(self):
        with open(JPEG, "rb") as f:
            data = f.read()
        plain = Bitmap(data)
        self.assertEqual(plain.orientation, 1)
        for order in "<>":
            note = b"Exif\0\0" + exif(6, order)
            turned = Bitmap(data[:2] + b"\xff\xe1" + struct.pack(">H", len(note) + 2) + note + data[2:])
            self.assertEqual(turned.orientation, 6)
            self.assertEqual(turned.turned_size, (plain.height, plain.width))
            self.assertNotIn(b"Exif", turned.data)
            self.assertEqual(turned.data, plain.data)

    def test_damaged_files(self):
        good = png(9, 9, 6, 8, lambda x, y: (1, 2, 3, 4))
        with open(JPEG, "rb") as f:
            jpeg = f.read()
        for name, data in (("cut png", good[:-20]), ("png start only", good[:8]), ("cut jpeg", jpeg[:300]), ("jpeg start only", jpeg[:3]),
                           ("odd depth", png(1, 1, 6, 8, lambda x, y: (1, 2, 3, 4)).replace(b"\x08\x06\0\0\0", b"\x03\x06\0\0\0")),
                           ("no size", png(0, 0, 6, 8, lambda x, y: ())), ("gif", b"GIF89a"), ("nothing", b"")):
            with self.subTest(name=name), self.assertRaises(BitmapError):
                Bitmap(data)

    def test_pixels_that_do_not_fill_the_picture(self):
        header = struct.pack(">IIBBBBB", 4000, 4000, 8, 6, 0, 0, 0)
        for body in (zlib.compress(b"\0" * 10), b"junk"):
            data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")
            with self.subTest(body=body[:4]), self.assertRaises(BitmapError):
                Bitmap(data).alpha()


class TestCoreUse(FlatIconCase):
    def test_sizes_need_no_sips(self):
        path = os.path.join(self.folder, "a.png")
        with open(path, "wb") as f:
            f.write(png(7, 5, 2, 8, lambda x, y: (1, 2, 3)))
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("sips was run")):
            self.assertEqual(IconEditor._get_image_dimensions(path), (7, 5))
            self.assertGreater(IconEditor._get_image_dimensions(JPEG)[0], 0)


class TestLayers(FlatIconCase):
    def bitmap_layer(self, data, name="a.png", **layer):
        self.write_icon([{"image-name": name, "name": "photo", **layer}], {name: data})
        self.compose()
        return self.drawn()

    def embedded(self, element):
        kind, data = element.get(HREF).split(";base64,")
        return kind, Bitmap(base64.b64decode(data))

    def glyph(self, extra=()):
        """40 x 20, clear on its left half."""
        return png(40, 20, 6, 8, lambda x, y: (0, 0, 9, 0 if x < 20 else 255), extra=extra)

    def test_one_pixel_is_one_point(self):
        drawn = self.bitmap_layer(self.glyph(), position={"scale": 2, "translation-in-points": [10, 0]})
        self.assertEqual(self.box(drawn[0]), (482, 492, 562, 532))
        kind, bitmap = self.embedded(drawn[0][0])
        self.assertEqual((kind, bitmap.data), ("data:image/png", self.glyph()))
        self.assertEqual(self.warnings, [])

    def test_exif_orientation_is_drawn_and_not_embedded(self):
        for orientation, corner in ((1, (492, 502)), (2, (532, 502)), (3, (532, 522)), (4, (492, 522)),
                                    (5, (502, 492)), (6, (522, 492)), (7, (522, 532)), (8, (502, 532))):
            with self.subTest(orientation=orientation):
                drawn = self.bitmap_layer(self.glyph([(b"eXIf", exif(orientation))]))
                self.assertEqual(self.box(drawn[0]), (492, 502, 532, 522) if orientation < 5 else (502, 492, 522, 532))
                self.assertEqual(tuple(round(v) for v in drawn[0][1][4:]), corner, "where the first stored pixel goes")
                self.assertEqual(self.embedded(drawn[0][0])[1].orientation, 1)

    def test_solid_fill_keeps_the_transparency(self):
        element = self.bitmap_layer(self.glyph(), fill=RED)[0][0]
        _, bitmap = self.embedded(element)
        self.assertEqual(bitmap.alpha(), [b"\0" * 20 + b"\xff" * 20] * 20)
        self.assertIn(b"PLTE" + b"\xff\0\0" * 256, bitmap.data)

    def test_gradient_fill_of_a_bitmap(self):
        fill = {"linear-gradient": ["srgb:1,0,0,1", "srgb:0,0,1,0.5"],
                "orientation": {"start": {"x": 0, "y": 0}, "stop": {"x": 1, "y": 0}}}
        for orientation, at in ((1, lambda x, y: x / 40), (2, lambda x, y: 1 - x / 40), (6, lambda x, y: 1 - y / 20)):
            with self.subTest(orientation=orientation):
                element = self.bitmap_layer(self.glyph([(b"eXIf", exif(orientation))]), fill=fill)[0][0]
                data = self.embedded(element)[1].data
                pixels = zlib.decompress(data[data.index(b"IDAT") + 4:data.index(b"IEND") - 8])
                for x, y in ((25, 3), (39, 19)):
                    t = at(x + 0.5, y + 0.5)
                    got = pixels[y * 161 + 1 + 4 * x:][:4]
                    for value, want in zip(got, (255 * (1 - t), 0, 255 * t, 255 * (1 - t / 2))):
                        self.assertAlmostEqual(value, want, delta=1.5)
                self.assertEqual(pixels[1 + 4 * 5 + 3], 0)

    def test_filled_opaque_bitmap_is_a_rectangle(self):
        with open(JPEG, "rb") as f:
            jpeg = f.read()
        size = Bitmap(jpeg)
        element = self.bitmap_layer(jpeg, "a.jpg", fill=RED)[0][0]
        self.assertEqual((element.tag, element.get("width"), element.get("fill")), (SVG + "rect", str(size.width), "#ff0000"))

    def test_tile_edge(self):
        wide = png(1100, 4, 6, 8, lambda x, y: (0, 0, 0, 255 if 400 < x < 700 else 0))
        self.bitmap_layer(wide)
        self.assertEqual(self.warnings, [], "only clear pixels lie past the edge")
        self.bitmap_layer(png(1100, 4, 2, 8, lambda x, y: (0, 0, 0)))
        self.assertEqual(self.warnings, ["layer 'photo': the part of a <image> past the tile's edge is not cut off"])

    def test_size_notes(self):
        with mock.patch.object(svg_artwork, "LARGE_BITMAP_BYTES", 50):
            self.assertEqual(len(self.bitmap_layer(self.glyph())), 1)
        self.assertRegex(self.warnings[0], "^layer 'photo': its bitmap adds [0-9]+ KB to the icon$")
        with mock.patch.object(svg_artwork, "MAX_BITMAP_BYTES", 50):
            self.assertEqual(self.bitmap_layer(self.glyph()), [])
        self.assertIn("too large", self.warnings[0])

    def test_other_formats_are_reported(self):
        self.assertEqual(self.bitmap_layer(b"II*\0" + bytes(50), "a.tiff"), [])
        self.assertIn("only PNG and JPEG", self.warnings[0])

    def test_images_inside_an_svg(self):
        data = "data:image/png;base64," + base64.b64encode(self.glyph()).decode()
        for attributes, box in (
            ('x="10" y="20" width="80" height="80"', (422, 452, 502, 492)),
            ('width="80" height="80" preserveAspectRatio="none"', (412, 412, 492, 492)),
            ('width="80"', (412, 412, 492, 452)), ("", (412, 412, 452, 432)),
        ):
            with self.subTest(attributes=attributes):
                self.assertEqual(self.box(self.compose_svg(f'<image xlink:href="{data}" {attributes}/>')[0]), box)
                self.assertEqual(self.warnings, [])
        for href in ("http://evil/a.png", "file:///etc/passwd", "data:image/svg+xml;base64,AAAA", "data:image/png;base64,AAAA"):
            with self.subTest(href=href):
                self.assertEqual(self.compose_svg(f'<image href="{href}" width="9" height="9"/>'), [])
                self.assertEqual(len(self.warnings), 1)


if __name__ == "__main__":
    unittest.main()
