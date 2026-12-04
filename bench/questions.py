"""Dump, per scored task, what AIE saw (cut-down ticket), what it assumed (plan.json unknowns), and what the
full original issue said. Input for the hand labeling in docs/QUESTIONS.md. Usage: python -m bench.questions OUT.json"""
import json
import sys

from .check import TICKETS
from .score import OUT, headline
from .tasks import task


def dump():
    h = headline(OUT / "results.csv", OUT / "sets.json")
    rows = []
    for i in h["ids"]:
        r, t = h["final"][i], task(i)
        plan = TICKETS / r["ticket"] / "plan.json"
        rows.append({"instance_id": i, "resolved": r["resolved"] == "True", "aie_outcome": r["aie_outcome"],
                     "ticket": t["problem_statement"], "full_issue": t["original_issue"],
                     "hints": t["hints_text"] or "",
                     "unknowns": json.loads(plan.read_text()).get("unknowns", []) if plan.exists() else None})
    return rows


if __name__ == "__main__":
    rows = dump()
    json.dump(rows, open(sys.argv[1], "w"), indent=1)
    print(f"{len(rows)} tasks, {sum(len(r['unknowns'] or []) for r in rows)} unknowns, "
          f"{sum(r['unknowns'] is None for r in rows)} without plan.json")
