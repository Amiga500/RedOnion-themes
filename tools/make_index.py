#!/usr/bin/env python3
"""Build themes.json and previews/ from the theme archives in themes/.

Each themes/<Name by Author>.zip holds one or more theme folders, each with its
config.json (a "pack" holds several). The index lists every archive with its
size and SHA-256, which the RedOnion theme downloader checks after a download,
and the folders it will create under /mnt/SDCARD/Themes. The first theme's
preview.png is copied to previews/<Name by Author>.png for the download list.

An archive that the downloader could not install safely stops the run with an
error, so a bad upload is noticed before the index is published.

Usage: make_index.py [repository root]   (default: the parent of tools/)
"""

import hashlib
import json
import os
import re
import sys
import zipfile

INDEX_VERSION = 1
MAX_NAME = 120
# Printable, no path separators, no characters FAT or the device scripts refuse
BAD_CHARS = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|`$]')


class ThemeError(Exception):
    pass


def check_name(name, what):
    """A file or folder name the device can use as is under Themes/."""
    if not name or len(name) > MAX_NAME:
        raise ThemeError(f"{what}: empty or longer than {MAX_NAME} characters")
    if name.startswith(".") or name != name.strip():
        raise ThemeError(f"{what}: starts with a dot or a space, or ends with a space")
    if BAD_CHARS.search(name):
        raise ThemeError(f"{what}: contains a character that is not allowed")
    return name


def author_of(name):
    """The part after the last " by ", as Onion's theme names are written."""
    at = name.rfind(" by ")
    return name[at + 4:].strip() if at > 0 else ""


def theme_folders(zf):
    """The theme folders of an archive, in the archive's order."""
    folders = []
    has_config = set()
    for info in zf.infolist():
        path = info.filename
        if path.startswith("/") or "\\" in path:
            raise ThemeError(f"entry {path!r}: absolute path or backslash")
        parts = path.split("/")
        if any(p in ("..", ".") for p in parts):
            raise ThemeError(f"entry {path!r}: '.' or '..' in the path")
        if len(parts) == 1 and not info.is_dir():
            raise ThemeError(f"entry {path!r}: a file outside the theme folders")
        top = parts[0]
        check_name(top, f"folder {top!r}")
        if top not in folders:
            folders.append(top)
        if len(parts) == 2 and parts[1] == "config.json":
            has_config.add(top)
    if not folders:
        raise ThemeError("no theme folder")
    missing = [f for f in folders if f not in has_config]
    if missing:
        raise ThemeError(f"no config.json in {', '.join(missing)}")
    return folders


def description_of(zf, folder):
    for name in ("description.txt",):
        try:
            text = zf.read(f"{folder}/{name}").decode("utf-8", "replace")
        except KeyError:
            continue
        return " ".join(text.split())[:300]
    return ""


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_if_changed(path, data):
    """Written through a temporary file, and only when it changes."""
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    except FileNotFoundError:
        pass
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return True


def build(root):
    themes_dir = os.path.join(root, "themes")
    previews_dir = os.path.join(root, "previews")
    os.makedirs(previews_dir, exist_ok=True)
    # FAT ignores case: two names that differ only in case are the same file
    entries, errors, seen_folders, seen_names = [], [], {}, {}

    archives = sorted((f for f in os.listdir(themes_dir) if f.lower().endswith(".zip")), key=str.lower)
    for archive in archives:
        name = archive[:-4]
        path = os.path.join(themes_dir, archive)
        try:
            check_name(name, "archive name")
            if not archive.endswith(".zip"):
                raise ThemeError("the extension must be .zip in lower case")
            if name.lower() in seen_names:
                raise ThemeError(f"same name as {seen_names[name.lower()]} on a FAT card")
            seen_names[name.lower()] = archive
            with zipfile.ZipFile(path) as zf:
                if zf.testzip() is not None:
                    raise ThemeError("damaged archive")
                folders = theme_folders(zf)
                for folder in folders:
                    if folder.lower() in seen_folders:
                        raise ThemeError(f"folder {folder!r} is also in {seen_folders[folder.lower()]}")
                    seen_folders[folder.lower()] = archive
                preview = ""
                try:
                    data = zf.read(f"{folders[0]}/preview.png")
                    preview = f"previews/{name}.png"
                    write_if_changed(os.path.join(root, preview), data)
                except KeyError:
                    pass
                description = description_of(zf, folders[0])
        except (ThemeError, zipfile.BadZipFile) as e:
            errors.append(f"{archive}: {e}")
            continue
        entries.append({
            "name": name,
            "author": author_of(name),
            "file": f"themes/{archive}",
            "size": os.path.getsize(path),
            "sha256": sha256_of(path),
            "preview": preview,
            "folders": folders,
            "description": description,
        })

    # Previews of archives no longer there
    wanted = {os.path.basename(e["preview"]) for e in entries if e["preview"]}
    for f in os.listdir(previews_dir):
        if f.endswith(".png") and f not in wanted:
            os.remove(os.path.join(previews_dir, f))

    index = {"version": INDEX_VERSION, "themes": entries}
    data = (json.dumps(index, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    return data, errors


def main(argv):
    root = argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data, errors = build(root)
    if errors:
        for e in errors:
            print("error:", e, file=sys.stderr)
        return 1
    changed = write_if_changed(os.path.join(root, "themes.json"), data)
    print("themes.json", "updated" if changed else "unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
