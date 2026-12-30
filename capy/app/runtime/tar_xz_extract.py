#!/usr/bin/env python3
"""Extract a .tar.xz archive with Python stdlib (fallback when tar lacks xz)."""
import sys
import tarfile

def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: tar_xz_extract.py <archive.tar.xz> <dest>")
    src, dest = sys.argv[1], sys.argv[2]
    with tarfile.open(src, "r:xz") as tf:
        for m in tf.getmembers():
            try:
                tf.extract(m, dest)
            except Exception as e:
                sys.stderr.write("extract warn: %s\n" % e)

if __name__ == "__main__":
    main()
