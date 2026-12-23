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
from flat_icon_case import RED, SVG, FlatIconCase, svg
from icon_editor import bitmap as bitmap_module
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


def segment(marker, body):
    return bytes([0xFF, marker]) + struct.pack(">H", len(body) + 2) + body


def jpeg(notes=(), scans=(b"\x12\xff\x00\x34\xff\xd0\x56",), between=b"", end=b"\xff\xd9"):
    """A JPEG in structure only, 7 wide and 5 high: what stands for its picture is not one."""
    parts = [b"\xff\xd8", segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\0\0"), *notes,
             segment(0xDB, bytes(65)), segment(0xC2, struct.pack(">BHHB", 8, 5, 7, 1) + b"\1\x11\0")]
    for i, scan in enumerate(scans):
        parts += [between if i else b"", segment(0xC4, bytes(17)), segment(0xDA, b"\1\1\0\0\x3f\0"), scan]
    return b"".join(parts) + end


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

    def test_header_that_no_viewer_takes(self):
        good = png(3, 3, 6, 8, lambda x, y: (1, 2, 3, 4))
        self.assertEqual(Bitmap(good).width, 3)
        large = chunk(b"IHDR", struct.pack(">IIBBBBB", 4000, 4000, 8, 6, 0, 0, 0))
        for name, data in (("a second header", good[:33] + large + good[33:]),
                           ("a header after the pixels", good[:-12] + large + good[-12:]),
                           ("compression", good[:33].replace(b"\x08\x06\0\0\0", b"\x08\x06\1\0\0") + good[33:]),
                           ("filter", good[:33].replace(b"\x08\x06\0\0\0", b"\x08\x06\0\1\0") + good[33:]),
                           ("interlacing", good[:33].replace(b"\x08\x06\0\0\0", b"\x08\x06\0\0\2") + good[33:]),
                           ("width", good[:16] + struct.pack(">I", 2 ** 31) + good[20:])):
            with self.subTest(name=name), self.assertRaises(BitmapError):
                Bitmap(data)

    def test_limit_counts_the_bytes_read_of_each_pixel(self):
        key = [(b"tRNS", bytes(6))]
        with mock.patch.object(bitmap_module, "MAX_PIXELS", 300):
            self.assertIsNotNone(Bitmap(png(30, 10, 6, 16, lambda x, y: (1, 2, 3, 4))).alpha(), "one byte of each pixel")
            self.assertIsNotNone(Bitmap(png(10, 10, 2, 8, lambda x, y: (0, 0, x), extra=key)).alpha(), "three bytes")
            for name, data in (("rgba", png(31, 10, 6, 8, lambda x, y: (1, 2, 3, 4))),
                               ("color key", png(11, 10, 2, 8, lambda x, y: (0, 0, x), extra=key)),
                               ("color key 16", png(10, 6, 2, 16, lambda x, y: (0, 0, x), extra=key)),
                               ("gray key 16", png(16, 10, 0, 16, lambda x, y: (x,), extra=[(b"tRNS", bytes(2))]))):
                with self.subTest(name=name), self.assertRaisesRegex(BitmapError, "too large"):
                    Bitmap(data).alpha()

    def test_jpeg_keeps_only_what_draws_the_picture(self):
        profile = segment(0xE2, b"ICC_PROFILE\0\1\1colors")
        adobe = segment(0xEE, b"Adobe\0\x64\0\0\0\0\1")
        notes = [segment(0xE0, b"JFXX\0\x13private thumbnail"), profile, segment(0xE2, b"MPF\0private index"),
                 segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0private"), adobe, segment(0xEE, b"private"),
                 segment(0xED, b"Photoshop 3.0\0private"), segment(0xFE, b"private comment")]
        plain = jpeg([profile, adobe])
        self.assertEqual(Bitmap(plain).data, plain)
        self.assertEqual((Bitmap(plain).width, Bitmap(plain).height), (7, 5))
        for name, data in (("notes", jpeg(notes)), ("a film after the picture", jpeg(notes) + b"private film \xff\xd8\xff\xd9"),
                           ("filling", jpeg(notes).replace(profile, b"\xff\xff\xff" + profile))):
            with self.subTest(name=name):
                self.assertEqual(Bitmap(data).data, plain)
        with self.subTest(name="notes between the parts of the picture"):
            two = jpeg([profile, adobe], scans=(b"\x12\xff\x00", b"\x34\xff\xd7\xff\xff\x00"))
            self.assertEqual(Bitmap(jpeg(notes, scans=(b"\x12\xff\x00", b"\x34\xff\xd7\xff\xff\x00"),
                                         between=segment(0xFE, b"private")) + b"private").data, two)
        with self.subTest(name="thumbnail in JFIF"):
            thumbnail = b"\xff\xd8" + segment(0xE0, b"JFIF\0\1\1\0\0\1\0\1\1\1private") + plain[20:]
            self.assertEqual(Bitmap(thumbnail).data, plain)
        with self.subTest(name="cut short"):
            for cut in (jpeg(end=b""), jpeg(scans=(b"\x12", b"\x34"), end=b"")[:-3], jpeg(end=b"\xff")):
                self.assertEqual(Bitmap(cut).data, cut, "kept as far as it goes")

    def test_numbers_out_of_range(self):
        bitmap = Bitmap(png(4, 4, 6, 8, lambda x, y: (1, 2, 3, 99)))
        stops = ((0.0, (1.0, 0.0, 0.0, 1.0)), (1.0, (0.0, 0.0, 1.0, 1.0)))
        far = (float("inf"), float("-inf"), float("nan"), 1.7e308, -1.7e308)
        for value in far:
            with self.subTest(value=value):
                for polygon in ([(0, 0), (value, 0), (2, 9)], [(0, 0), (9, value), (0, 9)], [(-value, 0), (value, 2), (0, 9)]):
                    try:
                        self.assertIn(bitmap.shows_outside(polygon), (True, False))
                    except BitmapError:
                        pass
                for start, stop in (((0, 0), (value, 0)), ((value, 0), (1, 1)), ((0, value), (0, -value)), ((value, value), (value, value))):
                    try:
                        self.assertEqual(bitmap.in_gradient(start, stop, stops).width, 4)
                    except BitmapError:
                        pass
        with self.assertRaises(BitmapError):
            bitmap.shows_outside([(0, 0), (float("inf"), 0), (2, 9)])
        with self.assertRaises(BitmapError):
            bitmap.in_gradient((0, 0), (float("nan"), 0), stops)
        with self.assertRaises(BitmapError):
            bitmap.in_color((float("nan"), 0.0, 0.0, 1.0))
        self.assertEqual(bitmap.in_gradient((0, 0), (1e-200, 0), stops).width, 4)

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
            # Too large to draw on a desktop, but its size is still wanted to scale a new layer
            with open(path, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 9000, 10, 8, 2, 0, 0, 0))
                        + chunk(b"IDAT", zlib.compress(b"")) + chunk(b"IEND", b""))
            self.assertEqual(IconEditor._get_image_dimensions(path), (9000, 10))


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

    def test_gradient_whose_ends_are_too_close_to_tell_apart(self):
        fill = {"linear-gradient": ["srgb:1,0,0,1", "srgb:0,0,1,1"],
                "orientation": {"start": {"x": 0, "y": 0}, "stop": {"x": 1e-200, "y": 0}}}
        element = self.bitmap_layer(self.glyph(), fill=fill)[0][0]
        self.assertIn(b"PLTE" + b"\0\0\xff" * 256, self.embedded(element)[1].data, "the last color")

    def test_bitmap_drawn_many_times_is_read_once(self):
        data = "data:image/png;base64," + base64.b64encode(self.glyph()).decode()
        body = f'<defs><image id="i" xlink:href=" {data}"/></defs>' + '<use xlink:href="#i"/>' * 5
        with mock.patch.object(svg_artwork, "Bitmap", side_effect=Bitmap) as read:
            self.assertEqual(len(self.compose_svg(body)), 5)
        self.assertEqual(read.call_count, 1)
        self.assertEqual(self.warnings, [])
        broken = body.replace(data, "data:image/png;base64,AAAA")
        with mock.patch.object(svg_artwork, "Bitmap", side_effect=Bitmap) as read:
            self.assertEqual(self.compose_svg(broken), [])
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len(self.warnings), 1)

    def test_limits_on_a_bitmap_drawn_many_times(self):
        data = "data:image/png;base64," + base64.b64encode(self.glyph()).decode()
        body = f'<defs><image id="i" xlink:href="{data}"/></defs>' + '<use xlink:href="#i"/>' * 5
        with mock.patch.object(svg_artwork, "MAX_SEE_THROUGH_PIXELS", 3 * 40 * 20):
            self.assertEqual(len(self.compose_svg(body)), 3)
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("pixels together", self.warnings[0])
        opaque = "data:image/png;base64," + base64.b64encode(png(40, 20, 2, 8, lambda x, y: (0, 0, 9))).decode()
        with mock.patch.object(svg_artwork, "MAX_SEE_THROUGH_PIXELS", 3 * 40 * 20):
            self.assertEqual(len(self.compose_svg(body.replace(data, opaque))), 5, "its pixels are never read")
        self.assertEqual(self.warnings, [])
        with mock.patch.object(svg_artwork, "MAX_SEE_THROUGH_PIXELS", 3 * 40 * 20), mock.patch.object(bitmap_module, "MAX_PIXELS", 40 * 20 - 1):
            self.assertEqual(len(self.compose_svg(body)), 5, "too large to read, so its pixels are never read either")
        self.assertEqual(self.warnings, [])
        with mock.patch.object(svg_artwork, "MAX_LAYERS_BYTES", 5 * len(data) - 200):
            with mock.patch.object(svg_artwork.ArtworkWriter, "write", side_effect=AssertionError("written before the check")):
                self.assertEqual(self.compose_svg(body), [])
            self.assertIn("the icon's layers take", self.warnings[0])

    def test_layers_that_do_not_fit_together(self):
        fill = {"linear-gradient": ["srgb:1,0,0,1", "srgb:0,0,1,1"]}
        square = svg('<rect width="200" height="200"/>')
        layers = [{"image-name": n, "name": n, "fill": fill} for n in ("c.svg", "b.svg", "a.svg")]
        assets = {"a.svg": square, "b.svg": svg('<path d="M0 0%s"/>' % (" L9 9 L0 5" * 200)), "c.svg": square}
        self.write_icon(layers, assets)
        with mock.patch.object(svg_artwork, "MAX_LAYERS_BYTES", 1500):
            self.compose()
        self.assertEqual(len(self.drawn()), 2, "the one that is too much is left out, a small one after it is not")
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("layer 'b.svg': not drawn: with it the icon's layers take", self.warnings[0])
        self.assertEqual(len([i for i in self.ids if i.startswith("layer-") and "gradient" in i]), 2, "nor is its gradient kept")
        self.compose()
        self.assertEqual((len(self.drawn()), self.warnings), (3, []))

    def test_layers_are_measured_as_written(self):
        # Each level of see-through groups indents the shapes in it further, more than they take themselves
        body = '<g opacity="0.5"><rect width="9" height="9"/>' * 40 + '<rect width="9" height="9"/>' + "</g>" * 40
        self.assertEqual(len(self.compose_svg(body, glass=False)), 41)
        drawn = len(self.text.encode())
        self.write_icon([])
        self.compose()
        written = drawn - len(self.text.encode())
        for room, count in ((written, 41), (written - 100, 0)):
            with mock.patch.object(svg_artwork, "MAX_LAYERS_BYTES", room):
                self.assertEqual(len(self.compose_svg(body, glass=False)), count)

    def test_bitmap_of_too_many_pixels_is_not_passed_on(self):
        self.assertEqual(Bitmap(self.sized(8192, 8192)).width, 8192)
        for width, height in ((8193, 1), (1, 8193), (30000, 30000)):
            with self.subTest(width=width, height=height):
                self.assertEqual(self.bitmap_layer(self.sized(width, height)), [])
                self.assertIn("%d by %d pixels, larger than 8192 by 8192" % (width, height), self.warnings[0])
        with self.assertRaisesRegex(BitmapError, "larger than"):
            Bitmap(jpeg().replace(struct.pack(">HH", 5, 7), struct.pack(">HH", 65535, 65535)))

    def sized(self, width, height):
        """An opaque PNG of a size, without the pixels for it."""
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(b"")) + chunk(b"IEND", b""))

    def test_wrong_checksums_are_put_right(self):
        good = self.glyph()
        bad = bytearray(good)
        bad[29:33] = b"\0\0\0\0"  # of the header
        bad[-4:] = b"\0\0\0\0"
        self.assertNotEqual(bytes(bad), good)
        self.assertEqual(Bitmap(bytes(bad)).data, good)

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
