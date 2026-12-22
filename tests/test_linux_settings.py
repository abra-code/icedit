#!/usr/bin/env python3
"""linux.json and the commands that read and write it."""

import contextlib
import io
import json
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from flat_icon_case import RED, SQUARE, FlatIconCase, svg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestLinuxSettings(FlatIconCase):
    def setUp(self):
        super().setUp()
        self.write_icon([{"image-name": "a.svg"}], {"a.svg": svg(SQUARE)}, fill=RED)
        self.path = os.path.join(self.icon, "linux.json")
        with open(os.path.join(self.icon, "icon.json"), "rb") as f:
            self.icon_json = f.read()

    def tearDown(self):
        with open(os.path.join(self.icon, "icon.json"), "rb") as f:
            self.assertEqual(f.read(), self.icon_json, "icon.json must stay as it is")

    def run_icedit(self, *arguments):
        """Runs the command-line tool in this process, which is much faster than starting it."""
        with open(os.path.join(ROOT, "icedit")) as f:
            code = compile(f.read(), "icedit", "exec")
        out, err, before = io.StringIO(), io.StringIO(), sys.argv
        sys.argv = ["icedit", *arguments]
        status = 0
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                exec(code, {"__name__": "__main__"})
        except SystemExit as stop:
            status = stop.code or 0
        finally:
            sys.argv = before
        return types.SimpleNamespace(returncode=status, stdout=out.getvalue(), stderr=err.getvalue())

    def ok(self, command, *arguments):
        result = self.run_icedit(command, self.icon, *arguments)
        self.assertEqual((result.returncode, result.stderr), (0, ""), result.stderr)
        return result.stdout

    def refused(self, command, *arguments):
        result = self.run_icedit(command, self.icon, *arguments)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(result.stderr.startswith("Error: "), result.stderr)
        self.assertEqual(result.stdout, "")
        return result.stderr

    def info(self):
        return json.loads(self.ok("linux_info"))

    def saved(self):
        with open(self.path) as f:
            return json.load(f)

    def put(self, text):
        with open(self.path, "w") as f:
            f.write(text)

    def composed(self):
        output = os.path.join(self.folder, "out.svg")
        result = self.run_icedit("compose_linux", self.icon, "--output", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(output) as f:
            return f.read(), result.stderr

    def test_templates(self):
        result = self.run_icedit("linux_templates")
        self.assertEqual((result.returncode, result.stdout), (0, "rounded-tile\tRounded Tile\ncircle-tile\tCircle Tile\n"))

    def test_info_without_the_file(self):
        self.assertEqual(self.info(), {
            "template": "rounded-tile", "face_fill": None, "side_fill": None, "effective_face_fill": RED,
            "effective_side_fill": {"solid": "srgb:0.55000,0.00000,0.00000,1.00000"}, "read_only": False, "error": None})
        self.assertFalse(os.path.exists(self.path))

    def test_setting_what_already_holds_writes_nothing(self):
        self.ok("set_linux_fill", "icon")
        self.ok("set_linux_side", "automatic")
        self.ok("set_linux_template", "rounded-tile")
        self.assertFalse(os.path.exists(self.path))

    def test_set_all_and_back(self):
        self.ok("set_linux_template", "circle-tile")
        self.assertEqual(self.saved(), {"version": 1, "template": "circle-tile"})
        self.ok("set_linux_fill", "gradient", "#ff0000", "--color2", "#0000ff")
        self.ok("set_linux_side", "solid", "#00ff00")
        face = {"linear-gradient": ["extended-srgb:1.00000,0.00000,0.00000,1.00000", "extended-srgb:0.00000,0.00000,1.00000,1.00000"],
                "orientation": {"start": {"x": 0.5, "y": 0}, "stop": {"x": 0.5, "y": 1}}}
        side = {"solid": "extended-srgb:0.00000,1.00000,0.00000,1.00000"}
        self.assertEqual(self.saved(), {"version": 1, "template": "circle-tile", "face-fill": face, "side-fill": side})
        info = self.info()
        self.assertEqual((info["template"], info["face_fill"], info["effective_side_fill"]), ("circle-tile", face, side))
        text, warnings = self.composed()
        self.assertEqual(warnings, "")
        self.assertIn("<circle", text)
        for color in ("#ff0000", "#0000ff", "#00ff00"):
            self.assertIn(color, text)
        self.ok("set_linux_fill", "icon")
        self.ok("set_linux_side", "automatic")
        self.assertEqual(self.saved(), {"version": 1, "template": "circle-tile"})

    def test_only_what_is_set_is_written(self):
        self.ok("set_linux_side", "solid", "#00ff00")
        self.assertEqual(self.saved(), {"version": 1, "side-fill": {"solid": "extended-srgb:0.00000,1.00000,0.00000,1.00000"}})
        self.assertEqual(self.info()["template"], "rounded-tile")

    def test_ambiguous_color_is_a_warning_line(self):
        result = self.run_icedit("set_linux_fill", self.icon, "solid", "blue")
        self.assertEqual(result.returncode, 0)
        self.assertRegex(result.stderr, r"\AWarning: Color 'blue' is ambiguous\..*\n\Z")

    def test_other_fills(self):
        self.ok("set_linux_fill", "solid", "#fff")
        self.assertEqual(self.saved()["face-fill"], {"solid": "extended-srgb:1.00000,1.00000,1.00000,1.00000"})
        self.ok("set_linux_fill", "auto-gradient", "display-p3:0,1,0,1")
        self.assertEqual(self.saved()["face-fill"], {"automatic-gradient": "display-p3:0,1,0,1"})
        self.ok("set_linux_fill", "gradient", "#fff", "--color2", "#000", "--start", "0,0.25", "--stop=-0.5,1")
        self.assertEqual(self.saved()["face-fill"]["orientation"], {"start": {"x": 0, "y": 0.25}, "stop": {"x": -0.5, "y": 1}})

    def test_wrong_arguments_change_nothing(self):
        for arguments in (
            ("set_linux_template", "no-tile"), ("set_linux_template", "../templates/circle-tile"),
            ("set_linux_fill", "solid"), ("set_linux_fill", "solid", "nocolor"), ("set_linux_fill", "solid", "#12345z"),
            ("set_linux_fill", "solid", "srgb:a,b"), ("set_linux_fill", "rainbow", "#fff"),
            ("set_linux_fill", "gradient", "#fff"), ("set_linux_fill", "gradient", "#fff", "--color2", "#000", "--start", "1"),
            ("set_linux_fill", "gradient", "#fff", "--color2", "#000", "--stop", "nan,0"),
            ("set_linux_side", "solid"), ("set_linux_side", "darker"),
        ):
            with self.subTest(arguments=arguments):
                self.refused(*arguments)
                self.assertFalse(os.path.exists(self.path))

    def test_not_an_icon(self):
        for command in (("linux_info",), ("set_linux_template", "circle-tile"), ("set_linux_fill", "icon"), ("set_linux_side", "automatic")):
            with self.subTest(command=command):
                result = self.run_icedit(command[0], self.folder, *command[1:])
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("Error: "))
        self.assertNotIn("linux.json", os.listdir(self.folder))

    def test_files_that_are_never_written_over(self):
        for name, text, reason in (
            ("newer", '{"version": 2, "template": "circle-tile", "new": 1}', "newer"), ("broken", '{"version": 1', "read"),
            ("empty", "", "read"), ("a list", "[]", "object"), ("odd version", '{"version": "1"}', "version"),
            ("not a number", '{"version": 1, "x": NaN}', "NaN"),
        ):
            with self.subTest(name=name):
                self.put(text)
                info = self.info()
                self.assertTrue(info["read_only"])
                self.assertIn(reason, info["error"])
                self.assertEqual(info["effective_face_fill"], RED)
                self.assertEqual(info["template"], "circle-tile" if name == "newer" else "rounded-tile")
                for command in (("set_linux_template", "rounded-tile"), ("set_linux_fill", "solid", "#fff"),
                                ("set_linux_fill", "icon"), ("set_linux_side", "automatic")):
                    self.refused(*command)
                with open(self.path) as f:
                    self.assertEqual(f.read(), text)
                _, warnings = self.composed()
                self.assertTrue(warnings.startswith("Warning: linux.json: "), warnings)

    def test_a_link_is_not_followed(self):
        other = os.path.join(self.folder, "other.json")
        with open(other, "w") as f:
            f.write('{"version": 1, "template": "circle-tile"}')
        os.symlink(other, self.path)
        self.assertTrue(self.info()["read_only"])
        self.refused("set_linux_side", "automatic")

    def test_wrong_values_are_reported_and_can_be_replaced(self):
        self.put('{"version": 1, "template": "gone", "face-fill": {"solid": "x"}, "side-fill": 5, "mine": [1]}')
        info = self.info()
        self.assertFalse(info["read_only"])
        for word in ("gone", "face-fill", "side-fill"):
            self.assertIn(word, info["error"])
        self.assertEqual((info["template"], info["face_fill"], info["side_fill"]), ("rounded-tile", None, None))
        self.composed()
        self.ok("set_linux_template", "circle-tile")
        self.ok("set_linux_fill", "icon")
        self.ok("set_linux_side", "automatic")
        self.assertEqual(self.saved(), {"version": 1, "template": "circle-tile", "mine": [1]})
        self.assertIsNone(self.info()["error"])

    def test_read_only_file_is_an_error(self):
        self.put('{"version": 1}')
        os.chmod(self.path, 0o444)
        self.refused("set_linux_template", "circle-tile")
        self.assertEqual(self.saved(), {"version": 1})

    def test_broken_background_is_white_and_reported(self):
        self.write_icon(fill={"solid": "nonsense"})
        with open(os.path.join(self.icon, "icon.json"), "rb") as f:
            self.icon_json = f.read()
        self.assertEqual(self.info()["effective_face_fill"], {"solid": "srgb:1.00000,1.00000,1.00000,1.00000"})
        text, warnings = self.composed()
        self.assertIn("#ffffff", text)
        self.assertIn("background", warnings)


if __name__ == "__main__":
    unittest.main()
