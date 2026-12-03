#!/usr/bin/env python3
"""Check all packages and build the index that RustPress servers read.

    python tools/build_index.py --output dist/v1/index.json
    python tools/build_index.py --previous ../main/packages

Every version is downloaded and compared with its SHA-256. With --previous,
also checks that published versions were not changed. Needs Python 3.11 and
no other packages.
"""

import argparse
import hashlib
import io
import json
import re
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

MAX_PACKAGE = 32 * 1024 * 1024
MAX_MANIFEST = 256 * 1024
KINDS = {"plugins": "plugin", "themes": "theme"}
ID = {"plugin": r"[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*)+", "theme": r"[a-z0-9][a-z0-9_-]{0,63}"}
VERSION = r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"


class Problem(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Problem(message)


def version_key(version):
    return tuple(int(n) for n in version.split("."))


def read_member(archive, name, limit):
    try:
        with archive.open(name) as file:
            data = file.read(limit + 1)
    except KeyError:
        raise Problem(f"the package has no {name}") from None
    require(len(data) <= limit, f"{name} is too large")
    return data


def describe(kind, package_id, version, data):
    """Check the contents of a package and return what the index says about it."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
        names = [i.filename for i in archive.infolist() if not i.is_dir()]
        manifest_name = "manifest.toml" if kind == "plugin" else "theme.toml"
        manifest = tomllib.loads(read_member(archive, manifest_name, MAX_MANIFEST).decode())
        if kind == "plugin":
            require(
                read_member(archive, "plugin.wasm", MAX_PACKAGE).startswith(b"\0asm"),
                "plugin.wasm is not a WebAssembly file",
            )
        else:
            require("templates/index.html" in names, "templates/index.html is missing")
            extra = [n for n in names if not re.match(r"theme\.toml$|templates/|assets/", n)]
            require(not extra, f"unexpected files: {extra[:5]}")
    except (zipfile.BadZipFile, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
        raise Problem(f"the package cannot be read: {e}") from None

    info = manifest.get("package", {}) if kind == "plugin" else manifest
    api = (manifest.get("plugin", {}) if kind == "plugin" else manifest).get("api")
    require(info.get("id") == package_id, f"the package has the ID {info.get('id')!r}")
    require(info.get("version") == version, f"the package has the version {info.get('version')!r}")
    require(isinstance(api, str) and re.fullmatch(r"\d+\.\d+", api), f"invalid api: {api!r}")
    texts = {
        "name": info.get("title") or info.get("name") or "",
        "description": info.get("description") or "",
        "author": info.get("author") or "",
    }
    for key, limit in {"name": 50, "description": 200, "author": 50}.items():
        require(isinstance(texts[key], str) and len(texts[key]) <= limit, f"{key} is too long")
    require(texts["name"] and texts["description"], "name and description are required")

    release = {"version": version, "api": api}
    if kind == "plugin":
        permissions = manifest.get("permissions", {})
        for key, target in {"required": "permissions", "optional": "optional_permissions"}.items():
            values = permissions.get(key, [])
            require(
                all(isinstance(v, str) and re.fullmatch(r"[a-z_]+:[a-z_]+", v) for v in values),
                f"invalid permissions: {values}",
            )
            release[target] = sorted(values)
    return texts, release


def download(url):
    request = urllib.request.Request(url, headers={"User-Agent": "rustpress-marketplace"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(MAX_PACKAGE + 1)
    require(len(data) <= MAX_PACKAGE, "the package is too large")
    return data


def check_package(kind, package_id, entry):
    require(re.fullmatch(ID[kind], package_id) and package_id != "default", "invalid ID")
    unknown = set(entry) - {"repository", "homepage", "versions"}
    require(not unknown, f"unknown keys: {sorted(unknown)}")
    repository = entry.get("repository", "")
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repository), "repository must look like owner/name")
    homepage = entry.get("homepage", f"https://github.com/{repository}")
    require(homepage.startswith("https://"), "homepage must start with https://")
    versions = entry.get("versions", [])
    require(versions, "there are no versions")

    texts, releases = {}, []
    for item in sorted(versions, key=lambda v: version_key(checked_version(v)), reverse=True):
        version = item["version"]
        unknown = set(item) - {"version", "url", "sha256", "withdrawn"}
        require(not unknown, f"{version}: unknown keys: {sorted(unknown)}")
        prefix = f"https://github.com/{repository}/releases/download/"
        require(item.get("url", "").startswith(prefix), f"{version}: url must start with {prefix}")
        data = download(item["url"])
        digest = hashlib.sha256(data).hexdigest()
        require(digest == item.get("sha256"), f"{version}: the file has the SHA-256 {digest}")
        try:
            described, release = describe(kind, package_id, version, data)
        except Problem as e:
            raise Problem(f"{version}: {e}") from None
        texts = texts or described
        releases.append(release | {"url": item["url"], "sha256": digest, "size": len(data)})
        if reason := item.get("withdrawn"):
            releases[-1]["withdrawn"] = reason
    require(len({r["version"] for r in releases}) == len(releases), "a version is listed twice")
    return {"kind": kind, "id": package_id, **texts, "homepage": homepage, "versions": releases}


def checked_version(item):
    version = item.get("version", "")
    require(re.fullmatch(VERSION, version), f"invalid version: {version!r}")
    return version


def check_history(old, new):
    """Published versions stay as they are. They can only be withdrawn."""
    require(new is not None, "packages cannot be deleted. Withdraw their versions instead")
    require(old["repository"] == new.get("repository"), "the repository cannot be changed")
    current = {v.get("version"): v for v in new.get("versions", [])}
    for item in old["versions"]:
        found = current.get(item["version"], {})
        same = all(found.get(k) == item[k] for k in ("url", "sha256"))
        require(same, f"version {item['version']} is already published and cannot be changed")


def load(root):
    entries = {}
    for folder, kind in KINDS.items():
        for path in sorted((root / folder).glob("*.toml")):
            try:
                entries[kind, path.stem] = tomllib.loads(path.read_text("utf-8"))
            except tomllib.TOMLDecodeError as e:
                raise SystemExit(f"{path}: {e}")
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--packages", type=Path, default=Path("packages"))
    parser.add_argument("--previous", type=Path, help="packages directory of the published state")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    entries = load(args.packages)
    problems, packages = [], []
    for (kind, package_id), old in (load(args.previous) if args.previous else {}).items():
        try:
            check_history(old, entries.get((kind, package_id)))
        except Problem as e:
            problems.append(f"{kind} {package_id}: {e}")
    for (kind, package_id), entry in entries.items():
        try:
            packages.append(check_package(kind, package_id, entry))
            latest = packages[-1]["versions"][0]
            print(f"ok: {kind} {package_id} {latest['version']} {latest.get('permissions', '')}")
        except (Problem, OSError) as e:
            problems.append(f"{kind} {package_id}: {e}")
    if problems:
        sys.exit("\n".join(["", "Problems:", *problems]))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({"packages": packages}, indent=1), "utf-8")


if __name__ == "__main__":
    main()
