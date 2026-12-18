"""Export candidates only, run a clean interpreter and seal reproducible decisions."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "private" / "judge"
SOURCE = ROOT / "lab" / "crosscheck.py"


def encode(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def export(substitute=None):
    base = ROOT / "private" / "field11"
    (retry,) = read(base / "retry.json")
    data = []
    link = []
    for collection in ("rescore", "live"):
        auto, visual, primary, _ = read(base / (collection + ".json"))
        replacement = read(OUT / "qwen.json")[int(collection == "live")] if substitute else None
        if substitute == "auto":
            auto = replacement
        if substitute == "visual":
            visual = replacement
        for folder in sorted((ROOT / "runs" / primary / "items").iterdir()):
            if not folder.is_dir():
                continue
            sources = []
            doc = []
            for run in [primary, auto, visual]:
                path = ROOT / "runs" / run / "items" / folder.name
                rec = read(path / "record.json")
                if (
                    rec["status"] != "ok"
                    and run == visual
                    and substitute != "visual"
                    and collection == "live"
                ):
                    run = retry
                    path = ROOT / "runs" / run / "items" / folder.name
                    rec = read(path / "record.json")
                if rec["status"] != "ok":
                    raise ValueError("missing prediction")
                raw = (path / rec["attempt"] / "prediction.json").read_bytes()
                pred = json.loads(raw)
                if not pred["paginated"]:
                    raise ValueError("unpaginated")
                sources.append([run, digest(raw)])
                doc.append([{k: p[k] for k in ("text", "tables")} for p in pred["pages"]])
            data.append(doc)
            link.append([folder.name, sources])
    return data, link


def freeze(substitute=None):
    data, link = export(substitute)
    if len(data) != 15 or sum(len(d[0]) for d in data) != 29:
        raise ValueError("wrong sample set")
    raw = encode(data)
    code = SOURCE.read_bytes()
    # stdin has only anonymous predictions, with no labels, IDs or old verdicts.
    driver = (
        code.decode()
        + """
import sys,json
print(json.dumps([[judge(doc),judge([doc[1],doc[0],doc[2]]),judge([doc[2],doc[0],doc[1]])] for doc in json.load(sys.stdin)],ensure_ascii=True))
"""
    )
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-c", driver], input=raw, capture_output=True, check=True
    )
    seal = encode(
        dict(candidates=digest(raw), code=digest(code), link=link, decisions=json.loads(result.stdout))
    )
    folder = OUT / digest(seal)
    folder.mkdir(parents=True, exist_ok=True)
    for filename, payload in [("inputs.json", raw), ("policy.py", code), ("decisions.json", seal)]:
        path = folder / filename
        if path.exists():
            if path.read_bytes() != payload:
                raise ValueError("seal changed")
        else:
            with path.open("xb") as f:
                f.write(payload)
    print(folder.name)


if __name__ == "__main__":
    freeze(sys.argv[1] if len(sys.argv) > 1 else None)
