"""Run the workflow decision layer over all saved 130-document evidence.

No provider is called. This is the first acceptance test for the workflow
policy and gives a reproducible baseline before spending new API calls.
"""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from pathlib import Path

from lab.core import pair, catalog
from tools.field_study import measure
from tools.field_replay import compile_pack
from tools.field_mineru import compile_mineru

from .pipeline import Pipeline


def candidate(item: dict) -> dict:
    from lab.formats import canonical
    prediction = canonical([page["markdown"] for page in item["pages"]], "markdown")
    for target, source in zip(prediction["pages"], item["pages"], strict=True):
        target["warnings"].extend(["source incomplete"] if not source["complete"] else [])
    return {"status": "ok", "elapsed": item.get("document_seconds", 0), "prediction": prediction}


def run_pack(pack: str) -> dict:
    compiled = compile_pack(pack, control=False)
    mineru = compile_mineru(pack)
    methods = {"paddle_vl_18": compiled["methods"]["pp18"], "magpie_qwen4": compiled["methods"]["qwen"], "mineru_cloud_vlm": mineru["methods"]["mineru"]}
    rows = catalog(pack)[1]
    flow = Pipeline()
    summary = Counter()
    docs = {}
    baselines = {}
    for method_name, method_items in methods.items():
        base_counts = Counter()
        base_status = Counter()
        for uid, item in method_items.items():
            _, truth = pair(rows[uid])
            base_item = measure(item, truth, [])
            base_counts.update(base_item["counts"])
            base_status[base_item["status"]] += 1
        baselines[method_name] = {"counts": dict(base_counts), "status": dict(base_status)}
    for uid in rows:
        candidates = {name: candidate(items[uid]) for name, items in methods.items()}
        result = flow.replay(candidates, rows[uid]["pages"], run_id=f"replay-{pack}-{uid}-{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}")
        chosen = []
        for name in result["decision"]["selected"]:
            # A missing selection is a delivery failure. Never synthesize an
            # empty page and then let the text scorer treat it as a normal
            # prediction.
            if name is None:
                chosen.append({"text": "", "tables": [], "warnings": ["flow 没有可用候选", "source incomplete"]})
            else:
                chosen.append(candidates[name]["prediction"]["pages"][len(chosen)])
        chosen_pred = {"paginated": True, "pages": chosen}
        _, truth = pair(rows[uid])
        # Keep the project's official delivery gate and business diagnostics.
        # This is deliberately the same measure() used by field_study.py.
        raw_item = {
            "id": uid,
            "pages": [
                {
                    "number": i + 1,
                    "markdown": p.get("literal", p.get("text", "")),
                    "single": p.get("literal", p.get("text", "")),
                    "complete": "source incomplete" not in p.get("warnings", []),
                    "warnings": p.get("warnings", []),
                    "seconds": 0,
                }
                for i, p in enumerate(chosen)
            ],
            "post_seconds": 0,
        }
        evaluated = measure(raw_item, truth, [])
        summary.update({"documents": 1, "review_pages": result["decision"]["summary"]["review_pages"], "checks": evaluated["counts"].get("checks", 0), "hits": evaluated["counts"].get("hits", 0)})
        summary["critical_pages"] += result["decision"]["summary"]["critical_pages"]
        summary["failed_documents"] += evaluated["status"] == "failed"
        summary["accepted_documents"] += evaluated["status"] == "ok"
        for selected_engine, selected_count in Counter(result["decision"]["selected"]).items():
            summary["selected_" + str(selected_engine)] += selected_count
        for key, value in evaluated.get("ledger", {}).get("counts", {}).items():
            summary["business_" + key] += value
        docs[uid] = {"decision": result["decision"], "score": evaluated["counts"], "business": evaluated.get("ledger", {}).get("counts", {}), "status": evaluated["status"]}
    out = {"pack": pack, "documents": len(docs), "summary": dict(summary), "baselines": baselines, "policy": "conservative-v1", "docs": docs}
    Path("docbench_flow/runs").mkdir(exist_ok=True)
    Path(f"docbench_flow/runs/replay-{pack}-summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=2))
    return out


def main():
    result = {pack: run_pack(pack) for pack in ("pdf100", "ledger30")}
    print(json.dumps({k: v["summary"] for k, v in result.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
