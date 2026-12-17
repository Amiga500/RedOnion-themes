#!/usr/bin/env python3
"""Tests for make_index.py: python3 -m unittest discover -s tools"""

import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_index  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n preview"


def read(path):
    with open(path, "rb") as f:
        return f.read()


class MakeIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "themes"))

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, archive, entries):
        path = os.path.join(self.root, "themes", archive)
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in entries.items():
                if name.endswith("/"):
                    zf.writestr(zipfile.ZipInfo(name), b"")
                else:
                    zf.writestr(name, data)
        return path

    def theme(self, folder, preview=True, description=None):
        files = {f"{folder}/config.json": b"{}", f"{folder}/skin/background.png": b"x"}
        if preview:
            files[f"{folder}/preview.png"] = PNG
        if description is not None:
            files[f"{folder}/description.txt"] = description.encode()
        return files

    def run_index(self):
        data, errors = make_index.build(self.root)
        return json.loads(data), errors

    def test_one_theme(self):
        path = self.add("Neon by Andy.zip", self.theme("Neon by Andy", description="Bright\n colours "))
        index, errors = self.run_index()
        self.assertEqual(errors, [])
        self.assertEqual(index["version"], 1)
        (t,) = index["themes"]
        self.assertEqual(t["name"], "Neon by Andy")
        self.assertEqual(t["author"], "Andy")
        self.assertEqual(t["file"], "themes/Neon by Andy.zip")
        self.assertEqual(t["size"], os.path.getsize(path))
        self.assertEqual(t["sha256"], hashlib.sha256(read(path)).hexdigest())
        self.assertEqual(t["folders"], ["Neon by Andy"])
        self.assertEqual(t["description"], "Bright colours")
        self.assertEqual(t["preview"], "previews/Neon by Andy.png")
        self.assertEqual(read(os.path.join(self.root, t["preview"])), PNG)

    def test_a_pack_lists_every_folder_and_previews_the_first(self):
        files = self.theme("Cyber by A")
        files.update(self.theme("Cyber [Atomic] by A", preview=False))
        self.add("Cyber (2-pack) by A.zip", files)
        index, errors = self.run_index()
        self.assertEqual(errors, [])
        self.assertEqual(index["themes"][0]["folders"], ["Cyber by A", "Cyber [Atomic] by A"])
        self.assertEqual(index["themes"][0]["author"], "A")

    def test_sorted_without_case(self):
        self.add("beta by x.zip", self.theme("beta by x"))
        self.add("Alpha by x.zip", self.theme("Alpha by x"))
        index, _ = self.run_index()
        self.assertEqual([t["name"] for t in index["themes"]], ["Alpha by x", "beta by x"])

    def test_no_preview_no_author(self):
        self.add("Plain.zip", self.theme("Plain", preview=False))
        index, errors = self.run_index()
        self.assertEqual(errors, [])
        self.assertEqual(index["themes"][0]["preview"], "")
        self.assertEqual(index["themes"][0]["author"], "")

    def refused(self, archive, entries):
        self.add(archive, entries)
        index, errors = self.run_index()
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith(archive), errors)
        self.assertEqual(index["themes"], [])
        return errors[0]

    def test_refused_archives(self):
        cases = {
            "dotdot": {"../evil/config.json": b"{}"},
            "dotdot inside": {"T/../../x": b"x", "T/config.json": b"{}"},
            "absolute": {"/mnt/SDCARD/x/config.json": b"{}"},
            "backslash": {"T\\config.json": b"{}"},
            "loose file": {"readme.txt": b"x", **self.theme("T")},
            "no config": {"T/preview.png": PNG},
            "hidden folder": {".T/config.json": b"{}"},
            "bad folder char": {"T$x/config.json": b"{}"},
        }
        for label, entries in cases.items():
            with self.subTest(label):
                for f in os.listdir(os.path.join(self.root, "themes")):
                    os.remove(os.path.join(self.root, "themes", f))
                self.refused(f"{label}.zip", entries)

    def test_refused_names(self):
        for archive in (".hidden.zip", "a:b.zip", "x" * 121 + ".zip", " lead.zip"):
            with self.subTest(archive):
                for f in os.listdir(os.path.join(self.root, "themes")):
                    os.remove(os.path.join(self.root, "themes", f))
                self.refused(archive, self.theme("T"))

    def test_upper_case_extension_refused(self):
        self.refused("Neon.ZIP", self.theme("Neon"))

    def test_same_folder_in_two_archives(self):
        self.add("A.zip", self.theme("Same by x"))
        self.add("B.zip", self.theme("same BY X"))  # one folder on a FAT card
        index, errors = self.run_index()
        self.assertEqual(len(errors), 1)
        self.assertIn("B.zip", errors[0])
        self.assertEqual([t["name"] for t in index["themes"]], ["A"])

    def test_names_differing_in_case(self):
        self.add("Neon.zip", self.theme("Neon one"))
        self.add("neon.zip", self.theme("Neon two"))
        _, errors = self.run_index()
        self.assertEqual(len(errors), 1)

    def test_damaged_archive(self):
        with open(os.path.join(self.root, "themes", "Broken.zip"), "wb") as f:
            f.write(b"PK\x03\x04 not really")
        _, errors = self.run_index()
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Broken.zip"))

    def test_old_previews_removed(self):
        self.add("Neon.zip", self.theme("Neon"))
        self.run_index()
        os.remove(os.path.join(self.root, "themes", "Neon.zip"))
        self.run_index()
        self.assertEqual(os.listdir(os.path.join(self.root, "previews")), [])

    def test_main_writes_only_without_errors(self):
        self.add("Neon.zip", self.theme("Neon"))
        self.assertEqual(make_index.main(["x", self.root]), 0)
        index_path = os.path.join(self.root, "themes.json")
        before = read(index_path)
        self.add("Bad.zip", {"x/y.png": b"x"})
        self.assertEqual(make_index.main(["x", self.root]), 1)
        self.assertEqual(read(index_path), before)


if __name__ == "__main__":
    unittest.main()
