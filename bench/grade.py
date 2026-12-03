"""Official SWE-bench grading via swebench 4.1.0 (run with cwd=bench/, logs land in bench/logs/)."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
MODEL = "aie"


def _run(ids, run_id, preds, model):
    cmd = [sys.executable, "-m", "swebench.harness.run_evaluation",
           "-d", "princeton-nlp/SWE-bench_Verified", "-s", "test", "-n", "swebench",
           "-t", "1800", "--max_workers", "2", "-p", str(preds), "-id", run_id, "-i", *ids]
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    out = {}
    for i in ids:
        rp = HERE / "logs/run_evaluation" / run_id / model / i / "report.json"
        try:
            out[i] = {"resolved": bool(json.loads(rp.read_text())[i]["resolved"]), "error": None}
        except Exception as e:  # no/invalid report: the harness errored on this instance
            out[i] = {"resolved": None, "error": f"no report ({type(e).__name__}); rc={r.returncode}; {r.stderr[-300:]}"}
    return out


def grade(preds: dict, run_id: str) -> dict:
    res = {i: {"resolved": False, "error": None} for i, p in preds.items() if not p.strip()}  # empty patch: agent failure
    todo = {i: p for i, p in preds.items() if p.strip()}
    if todo:
        f = HERE / "out" / f"preds-{run_id}.jsonl"
        f.write_text("".join(json.dumps({"instance_id": i, "model_name_or_path": MODEL, "model_patch": p}) + "\n"
                             for i, p in todo.items()))
        res.update(_run(list(todo), run_id, f, MODEL))
    return res


def gold(ids: list, run_id: str) -> dict:
    return _run(ids, run_id, "gold", "gold")


if __name__ == "__main__":
    r = gold(["psf__requests-2317"], "gold-selfcheck")
    print(r)
    assert r["psf__requests-2317"]["resolved"] is False
    assert grade({"x__y-1": ""}, "empty") == {"x__y-1": {"resolved": False, "error": None}}
    print("grade self-check ok")
