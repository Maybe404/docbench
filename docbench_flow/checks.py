"""Deterministic checks used before any model-based decision.

The checks never invent text. They only produce evidence and route uncertain
pages to review. Candidate predictions remain immutable beside the decision.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

NUMBER = re.compile(r"[+\-−]?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％‰]?")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def compact(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value or "").split())


def number_tokens(value: str) -> list[str]:
    return NUMBER.findall(unicodedata.normalize("NFKC", value or ""))


def table_integrity(table: list[dict[str, Any]]) -> dict[str, Any]:
    """Check a table grid without deciding which parser is correct."""

    if not isinstance(table, list):
        return {"valid": False, "errors": ["表格不是数组"], "cells": 0, "rows": 0, "cols": 0, "holes": []}
    if len(table) > 10000:
        return {"valid": False, "errors": ["表格单元格超过 10000 个"], "cells": len(table), "rows": 0, "cols": 0, "holes": []}
    occupied: dict[tuple[int, int], int] = {}
    errors: list[str] = []
    max_row = max_col = 0
    for index, cell in enumerate(table):
        try:
            row, col = int(cell["r"]), int(cell["c"])
            rs, cs = int(cell.get("rs", 1)), int(cell.get("cs", 1))
        except (KeyError, TypeError, ValueError):
            errors.append(f"cell[{index}] 坐标或跨度无效")
            continue
        if row < 1 or col < 1 or rs < 1 or cs < 1 or row > 10000 or col > 10000 or rs > 1000 or cs > 1000:
            errors.append(f"cell[{index}] 坐标或跨度越界")
            continue
        if row + rs - 1 > 10000 or col + cs - 1 > 10000 or (row + rs - 1) * (col + cs - 1) > 1_000_000:
            errors.append(f"cell[{index}] 表格面积超过限制")
            continue
        for r in range(row, row + rs):
            for c in range(col, col + cs):
                key = (r, c)
                if key in occupied:
                    errors.append(f"格位重叠 {key}")
                occupied[key] = index
                max_row, max_col = max(max_row, r), max(max_col, c)
    holes = []
    if max_row and max_col and max_row * max_col <= 1_000_000:
        for r in range(1, max_row + 1):
            for c in range(1, max_col + 1):
                if (r, c) not in occupied:
                    holes.append((r, c))
                    if len(holes) >= 50:
                        break
            if len(holes) >= 50:
                break
        if holes:
            errors.append("网格存在空洞")
    return {"valid": not errors, "errors": errors[:20], "cells": len(table), "rows": max_row, "cols": max_col, "holes": holes[:50]}


def usable_table(table: list[dict[str, Any]]) -> bool:
    """A valid empty table is not evidence that a parser recovered a table."""
    check = table_integrity(table)
    return bool(table) and check["valid"] and check["rows"] > 0 and check["cols"] > 0


def inspect_prediction(prediction: dict[str, Any], expected_pages: int) -> dict[str, Any]:
    pages = prediction.get("pages") if isinstance(prediction, dict) else None
    pages = pages if isinstance(pages, list) else []
    warnings: list[str] = []
    nonempty = 0
    tables = 0
    bad_tables = 0
    controls = 0
    numbers: list[list[str]] = []
    text_lengths: list[int] = []
    for page in pages:
        text = page.get("text", "") if isinstance(page, dict) else ""
        text = text if isinstance(text, str) else ""
        nonempty += bool(text.strip() or (isinstance(page, dict) and page.get("tables")))
        controls += len(CONTROL.findall(text))
        numbers.append(number_tokens(text))
        text_lengths.append(len(text))
        for table in page.get("tables", []) if isinstance(page, dict) else []:
            tables += 1
            check = table_integrity(table)
            bad_tables += not check["valid"]
            if not check["valid"]:
                warnings.extend(check["errors"][:3])
        warnings.extend(str(x) for x in page.get("warnings", []) if x) if isinstance(page, dict) else warnings.append("页对象不是字典")
    if len(pages) != expected_pages:
        warnings.append(f"页数不符，预期 {expected_pages}，得到 {len(pages)}")
    if controls:
        warnings.append(f"包含 {controls} 个控制字符")
    return {
        "pages": len(pages), "expected_pages": expected_pages,
        "page_count_ok": len(pages) == expected_pages,
        "nonempty_pages": nonempty, "empty_pages": max(0, expected_pages - nonempty),
        "tables": tables, "bad_tables": bad_tables, "control_chars": controls,
        "numbers": numbers, "number_count": sum(map(len, numbers)),
        "text_lengths": text_lengths, "warnings": warnings[:50],
        "clean": len(pages) == expected_pages and not warnings and nonempty == expected_pages,
    }


def _numeric_disagreement(inspections: dict[str, dict[str, Any]], page: int) -> bool:
    def normalized(token: str) -> tuple[str, str]:
        token = unicodedata.normalize("NFKC", token).replace("−", "-").replace("，", ",").replace("．", ".")
        suffix = token[-1] if token[-1:] in ("%", "‰") else ""
        value = token[:-1] if suffix else token
        try:
            from decimal import Decimal

            value = str(Decimal(value.replace(",", "")))
        except (ValueError, ArithmeticError):
            value = value
        return value, suffix

    # Markdown and HTML projections frequently duplicate or split the same
    # number. Compare multisets of normalized values, then only flag a page if
    # the candidates disagree on a value or on a substantial number of tokens.
    values = [Counter(normalized(x) for x in v["numbers"][page]) for v in inspections.values() if page < len(v["numbers"])]
    if len(values) < 2:
        return False
    for i, left in enumerate(values):
        for right in values[i + 1 :]:
            # A repeated number caused by a text/table projection is not a
            # disagreement. First compare the normalized value sets, then use
            # counts only when the sets differ.
            if set(left) == set(right):
                continue
            different = sum((left - right).values()) + sum((right - left).values())
            scale = max(sum(left.values()), sum(right.values()), 1)
            if different and (different >= 1 and (different >= 2 or different / scale > 0.12)):
                return True
    return False


def decide(candidates: dict[str, dict[str, Any]], expected_pages: int, primary: str = "paddle_vl_18") -> dict[str, Any]:
    """Choose conservatively and return all reasons needed for a review UI."""

    if expected_pages < 1:
        raise ValueError("预期页数必须为正数")
    if not candidates:
        return {
            "policy": "conservative-v1",
            "primary": primary,
            "selected": [None] * expected_pages,
            "inspections": {},
            "reviews": [{"page": i, "severity": "critical", "reasons": ["没有候选引擎结果"], "candidates": {}} for i in range(1, expected_pages + 1)],
            "status": "review",
            "summary": {"pages": expected_pages, "review_pages": expected_pages, "critical_pages": expected_pages},
        }

    inspections = {name: inspect_prediction(item.get("prediction", {}), expected_pages) for name, item in candidates.items()}
    order = [primary, "mineru_cloud_vlm", "magpie_qwen4"]
    order.extend(x for x in candidates if x not in order)
    selected = []
    reviews = []
    def pages_for(name: str) -> list:
        prediction = candidates[name].get("prediction", {})
        return prediction.get("pages", []) if isinstance(prediction, dict) and isinstance(prediction.get("pages", []), list) else []
    for page_no in range(expected_pages):
        available = [name for name in order if name in candidates and page_no < len(pages_for(name))]
        page_scores = {}
        for name in available:
            page = pages_for(name)[page_no]
            if not isinstance(page, dict):
                continue
            score = int(bool(page.get("text", "").strip() or any(usable_table(t) for t in page.get("tables", [])))) * 4
            score += int(not page.get("warnings")) * 2
            score += int(not CONTROL.search(page.get("text", "")))
            score += sum(usable_table(t) for t in page.get("tables", []))
            page_scores[name] = score
        conflicts = _numeric_disagreement(inspections, page_no)
        reason = []
        best = None
        if primary in available:
            primary_page = pages_for(primary)[page_no]
            primary_warnings = [str(x) for x in primary_page.get("warnings", [])] if isinstance(primary_page, dict) else ["页对象不是字典"]
            hard_primary_failure = not isinstance(primary_page, dict) or not (primary_page.get("text", "").strip() or any(usable_table(t) for t in primary_page.get("tables", [])))
            hard_primary_failure = hard_primary_failure or any("截断" in x or "页数不符" in x or "source incomplete" in x or "控制字符" in x for x in primary_warnings)
            primary_page_bad_table = any(not table_integrity(t)["valid"] for t in primary_page.get("tables", [])) if isinstance(primary_page, dict) else True
            primary_page_control = bool(CONTROL.search(primary_page.get("text", ""))) if isinstance(primary_page, dict) else True
            hard_primary_failure = hard_primary_failure or primary_page_bad_table or primary_page_control or not inspections[primary]["page_count_ok"] or candidates[primary].get("status") == "failed"
            alternative_tables = []
            for name in available:
                if name == primary:
                    continue
                other_page = pages_for(name)[page_no]
                tables = other_page.get("tables", [])
                if not isinstance(other_page, dict):
                    continue
                other_warnings = [str(x) for x in other_page.get("warnings", [])]
                other_bad_table = any(not table_integrity(t)["valid"] for t in other_page.get("tables", []))
                other_control = bool(CONTROL.search(other_page.get("text", "")))
                good_status = (
                    candidates[name].get("status") not in ("failed",)
                    and inspections[name]["page_count_ok"]
                    and inspections[name]["control_chars"] == 0
                    and inspections[name]["bad_tables"] == 0
                    and not other_bad_table
                    and not other_control
                    and not any("截断" in x or "source incomplete" in x or "page incomplete" in x or "页数不符" in x for x in other_warnings)
                )
                if tables and good_status and all(usable_table(t) for t in tables):
                    alternative_tables.append(name)
            if isinstance(primary_page, dict) and not primary_page.get("tables") and alternative_tables:
                reason.append("主候选没有结构化表格，其他候选有可校验表格")
                hard_primary_failure = True
            if not hard_primary_failure:
                best = primary
        if best is None and available:
            mineru_page = pages_for("mineru_cloud_vlm")[page_no] if "mineru_cloud_vlm" in available and page_no < len(pages_for("mineru_cloud_vlm")) else {}
            if not isinstance(mineru_page, dict):
                mineru_page = {}
            mineru_warnings = [str(x) for x in mineru_page.get("warnings", [])] if isinstance(mineru_page, dict) else ["invalid page"]
            mineru_good = (
                "mineru_cloud_vlm" in available
                and candidates["mineru_cloud_vlm"].get("status") not in ("failed",)
                and inspections["mineru_cloud_vlm"]["page_count_ok"]
                and inspections["mineru_cloud_vlm"]["control_chars"] == 0
                and inspections["mineru_cloud_vlm"]["bad_tables"] == 0
                and not any("截断" in x or "source incomplete" in x or "page incomplete" in x or "页数不符" in x for x in mineru_warnings)
                and any(usable_table(t) for t in mineru_page.get("tables", []))
            )
            if mineru_good:
                best = "mineru_cloud_vlm"
            else:
                best = max(available, key=lambda n: (page_scores[n], -order.index(n)))
        if not available:
            reason.append("所有候选都缺少本页")
        if conflicts:
            reason.append("不同候选的数字序列不一致")
        if best and inspections[best]["bad_tables"]:
            reason.append("候选表格存在格位风险")
        if best and candidates[best].get("status") in ("partial", "failed"):
            reason.append("候选引擎存在失败页")
        if best and page_no < len(pages_for(best)):
            selected_page = pages_for(best)[page_no]
            if isinstance(selected_page, dict) and selected_page.get("warnings"):
                reason.append("选中页带有解析警告")
            if isinstance(selected_page, dict) and CONTROL.search(selected_page.get("text", "")):
                reason.append("选中页包含控制字符")
            if isinstance(selected_page, dict) and any(not table_integrity(t)["valid"] for t in selected_page.get("tables", [])):
                reason.append("选中页表格结构无效")
        if best and not inspections[best]["page_count_ok"]:
            reason.append("候选文档页数不符")
        # A number disagreement is a review signal. Treat it as business
        # critical only when at least two candidates expose structured tables,
        # otherwise page numbers, chart axes and repeated text projections can
        # create a false critical alarm.
        structured_candidates = sum(
            any(usable_table(t) for t in candidates[name]["prediction"]["pages"][page_no].get("tables", []))
            for name in available
        )
        if reason:
            severe_reason = (
                conflicts and structured_candidates >= 2
            ) or any(x in reason for x in ("所有候选都缺少本页", "候选文档页数不符", "选中页包含控制字符", "选中页表格结构无效"))
            severity = "critical" if severe_reason else "review"
            reviews.append({"page": page_no + 1, "severity": severity, "reasons": reason, "candidates": page_scores})
        selected.append(best)
    return {
        "policy": "conservative-v1", "primary": primary, "selected": selected,
        "inspections": inspections, "reviews": reviews,
        "status": "review" if reviews else "accepted",
        "summary": {"pages": expected_pages, "review_pages": len(reviews), "critical_pages": sum(x["severity"] == "critical" for x in reviews)},
    }


def consensus_report(decision_result: dict[str, Any]) -> dict[str, Any]:
    counts = Counter(decision_result["selected"])
    return {"selected_by_engine": dict(counts), "review_pages": decision_result["summary"]["review_pages"], "status": decision_result["status"]}
