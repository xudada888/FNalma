#!/usr/bin/env python3
"""Minimal .deb extractor (ar + tar) used as a fallback when dpkg-deb is unavailable."""

import io
import os
import sys
import tarfile


def iter_ar(data):
    if not data.startswith(b"!<arch>\n"):
        raise SystemExit("not an ar archive")
    pos = 8
    while pos + 60 <= len(data):
        hdr = data[pos:pos + 60]
        pos += 60
        name = hdr[:16].decode("ascii", "replace").strip()
        try:
            size = int(hdr[48:58].decode("ascii").strip() or 0)
        except ValueError:
            break
        content = data[pos:pos + size]
        pos += size
        if pos % 2:
            pos += 1
        yield name, content


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: deb_extract.py <file.deb> <dest>")
    deb, dest = sys.argv[1], sys.argv[2]
    with open(deb, "rb") as f:
        data = f.read()
    os.makedirs(dest, exist_ok=True)
    found = False
    for name, content in iter_ar(data):
        if not name.startswith("data.tar"):
            continue
        found = True
        if name.endswith(".xz"):
            mode = "r:xz"
        elif name.endswith(".gz"):
            mode = "r:gz"
        elif name.endswith(".bz2"):
            mode = "r:bz2"
        else:
            mode = "r:"
        with tarfile.open(fileobj=io.BytesIO(content), mode=mode) as tf:
            for m in tf.getmembers():
                target = os.path.normpath(os.path.join(dest, m.name))
                if not target.startswith(os.path.normpath(dest)):
                    continue
                try:
                    tf.extract(m, dest)
                except Exception:
                    pass
        break
    if not found:
        raise SystemExit("no data.tar member in " + deb)


if __name__ == "__main__":
    main()
