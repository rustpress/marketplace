import hashlib
import io
import unittest
import zipfile
from unittest import mock

import build_index as b

MANIFEST = """
[package]
id = "a.b"
name = "b"
title = "B"
description = "Does b"
version = "{version}"
[permissions]
required = ["post:write"]
[plugin]
api = "1.0"
"""


def package(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name.replace("__", "/").replace("_dot_", "."), content)
    return buffer.getvalue()


def plugin(version="1.0.0"):
    return package(manifest_dot_toml=MANIFEST.format(version=version), plugin_dot_wasm=b"\0asm")


def theme(**extra):
    manifest = 'id = "t"\nname = "T"\ndescription = "d"\nversion = "1.0.0"\napi = "1.0"\n'
    return package(theme_dot_toml=manifest, templates__index_dot_html="x", **extra)


def entry(data, **changes):
    url = "https://github.com/me/b/releases/download/v1/b.rpk"
    version = {"version": "1.0.0", "url": url, "sha256": hashlib.sha256(data).hexdigest()}
    return {"repository": "me/b", "versions": [version | changes]}


class Tests(unittest.TestCase):
    def check(self, data, value, package_id="a.b"):
        with mock.patch.object(b, "download", return_value=data):
            return b.check_package("plugin", package_id, value)

    def test_describes_packages(self):
        result = self.check(plugin(), entry(plugin()))
        self.assertEqual((result["name"], result["homepage"]), ("B", "https://github.com/me/b"))
        self.assertEqual(result["versions"][0]["permissions"], ["post:write"])
        self.assertEqual(b.describe("theme", "t", "1.0.0", theme())[0]["name"], "T")

    def test_rejects_wrong_files(self):
        good = plugin()
        for data, value, package_id in [
            (plugin("1.0.1"), entry(good), "a.b"),
            (plugin("1.0.1"), entry(plugin("1.0.1")), "a.b"),
            (good, entry(good), "a.c"),
            (good, entry(good), "../a.b"),
            (good, entry(good, url="https://evil.example/b.rpk"), "a.b"),
            (good, entry(good, version="latest"), "a.b"),
            (b"x", entry(b"x"), "a.b"),
        ]:
            with self.assertRaises(b.Problem):
                self.check(data, value, package_id)
        with self.assertRaises(b.Problem):
            b.describe("theme", "t", "1.0.0", theme(install_dot_sh="x"))

    def test_published_versions_are_final(self):
        old = entry(plugin())
        b.check_history(old, entry(plugin(), withdrawn="broken"))
        for new in [None, entry(b"other"), old | {"versions": []}, old | {"repository": "you/b"}]:
            with self.assertRaises(b.Problem):
                b.check_history(old, new)


if __name__ == "__main__":
    unittest.main()
