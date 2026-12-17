"""Handle untrusted documents away from the Web and scoring processes."""

import sys

from .media import inspect, render


def main():
    mode, ext, n, dpi, renderer = sys.argv[1:]
    data = sys.stdin.buffer.read()
    if mode in ("render", "model"):
        png = render(data, ext, int(n), int(dpi), mode == "render", renderer)
        if ext == "pdf" and renderer == "mupdf":
            import pymupdf

            if pymupdf.TOOLS.mupdf_warnings(reset=True):
                print("render warnings", file=sys.stderr)
        sys.stdout.buffer.write(png)
    else:
        print(inspect(data, ext))


if __name__ == "__main__":
    main()
