"""Minimal trusted command protocol, replace extract_text with your own local parser."""

import json
import sys
from pathlib import Path

from pypdf import PdfReader


def main():
    source, target, config = map(Path, sys.argv[1:])
    if source.suffix != ".pdf":
        raise ValueError("PDF only")
    settings = json.loads(config.read_bytes())
    reader = PdfReader(str(source))
    pages = [{"number": i, "text": p.extract_text(**settings)} for i, p in enumerate(reader.pages, 1)]
    target.write_bytes(json.dumps({"pages": pages}, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
