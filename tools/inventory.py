"""Build a concise release inventory from frozen sample manifests and deep-verification receipts."""

from collections import Counter

from lab.core import DATA, ROOT, catalog, read, require, save


def inventory():
    parts = {}
    totals = Counter()
    scopes = Counter()
    digests = set()
    for pack in sorted(read(ROOT / "config/packs.json")):
        seal, rows = catalog(pack)
        verified = read(DATA.parent / "reports" / f"verify-{pack}.json")
        require(
            verified["deep"] and verified["seal"] == seal and verified["checked"] == len(rows),
            "缺少深度校验记录 " + pack,
        )
        require(
            verified["stats"].get("zero_test", 0) == len(rows) - seal["scopes"].get("none", 0),
            "空结果控制检验数量不符",
        )
        for r in rows.values():
            require(r["sha256"] not in digests, "跨包重复原件 " + pack + " " + r["id"])
            digests.add(r["sha256"])
        stat = Counter(verified["stats"])
        stat.update(files=len(rows), pdf=sum(r["ext"] == "pdf" for r in rows.values()))
        totals.update(stat)
        scopes.update(seal["scopes"])
        parts[pack] = dict(
            title=seal["title"],
            groups=seal["groups"],
            sha256=seal["sha256"],
            scopes=seal["scopes"],
            stats=stat,
        )
    return dict(packs=parts, stats=totals, scopes=scopes, unique_input_hashes=len(digests))


if __name__ == "__main__":
    data = inventory()
    save(DATA.parent / "reports" / "coverage.json", data)
    print(data["stats"], data["scopes"])
