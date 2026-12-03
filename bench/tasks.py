"""Ambig-SWE task loading and the committed, seeded task order."""
import hashlib
import json
import random
from pathlib import Path

HERE = Path(__file__).parent
SEED = 20261203


def load_tasks(path=HERE / "data" / "summ.xlsx"):
    import openpyxl
    ws = openpyxl.load_workbook(path, read_only=True).active
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    return [dict(zip(header, r)) for r in rows if r and r[0]]


def make_order(ids, seed=SEED):
    order = sorted(ids)
    random.Random(seed).shuffle(order)
    return order


def order_sha(ids):
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


if __name__ == "__main__":
    ids = make_order([t["instance_id"] for t in load_tasks()])
    assert len(ids) == len(set(ids)) == 500, len(ids)
    out = {"seed": SEED, "ids": ids, "sha256": order_sha(ids)}
    (HERE / "out" / "order.json").write_text(json.dumps(out, indent=1) + "\n")
    print(out["sha256"], ids[:3])
