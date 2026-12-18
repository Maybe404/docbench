"""Local, cached PP-OCR controls for this study. Run in a separate Paddle environment."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from importlib.metadata import version
from pathlib import Path


def write(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    temp.replace(path)


def run(name, manifest, out, models):
    os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
    os.environ["OMP_NUM_THREADS"] = "3"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    import cv2
    from paddleocr import PaddleOCR

    out.mkdir(parents=True, exist_ok=True)
    options = dict(
        device="cpu",
        cpu_threads=3,
        enable_mkldnn=False,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        text_detection_model_name=name + "_det",
        text_detection_model_dir=str(models / (name + "_det")),
        text_recognition_model_name=name + "_rec",
        text_recognition_model_dir=str(models / (name + "_rec")),
    )
    config = dict(
        name=name,
        packages={x: version(x) for x in ("paddleocr", "paddlepaddle", "paddlex")},
        weights={
            k: hashlib.sha256(
                (models / (name + "_" + k) / "inference.pdiparams").read_bytes()
            ).hexdigest()
            for k in ("det", "rec")
        },
        args=options,
    )
    meta = out / "meta.json"
    if meta.exists():
        saved = json.loads(meta.read_bytes())
        if not all(saved.get(k) == v for k, v in config.items()):
            raise ValueError("模型或依赖已变化，请使用新目录")
    start = time.perf_counter()
    engine = PaddleOCR(**options)
    if not meta.exists():
        write(meta, dict(config, initialization_s=time.perf_counter() - start))
    for i, row in enumerate(json.loads(manifest.read_bytes())):
        if not re.fullmatch("[A-Za-z0-9_-]{1,80}", row["id"]) or not row["images"]:
            raise ValueError("无效样本")
        path = out / (row["id"] + ".json")
        if path.exists():
            entry = json.loads(path.read_bytes())
            if not all(entry.get(k) == row[k] for k in ("id", "pack", "input_sha256", "images")):
                raise ValueError("同名缓存与原件不符")
            continue
        start = time.perf_counter()
        raw = []
        for key in row["images"]:
            if not re.fullmatch(r"[a-f0-9]{64}\.png", key):
                raise ValueError("无效渲染文件名")
            f = manifest.parent / key
            if key != hashlib.sha256(f.read_bytes()).hexdigest() + ".png":
                raise ValueError("渲染输入不符")
            (pred,) = engine.predict(cv2.imread(str(f)))
            record = pred.json["res"]
            if "rec_texts" not in record:
                raise ValueError("无文字字段")
            raw.append(record)
        elapsed = time.perf_counter() - start
        write(path, dict(elapsed=elapsed, raw=raw, **row))
        print(i, row["id"], round(elapsed, 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["PP-OCRv5_mobile", "PP-OCRv6_medium"])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--models", type=Path, default=Path.home() / ".paddlex/official_models")
    args = parser.parse_args()
    run(args.name, args.manifest, args.out, args.models)
