"""Official SWE-bench grading via swebench 4.1.0 (run with cwd=bench/, logs land in bench/logs/)."""
import json
import subprocess
import sys
from pathlib import Path

from swebench.harness.constants import APPLY_PATCH_FAIL, LOG_INSTANCE

HERE = Path(__file__).parent
MODEL = "aie"


def _run(ids, run_id, preds, model):
    cmd = [sys.executable, "-m", "swebench.harness.run_evaluation",
           "-d", "princeton-nlp/SWE-bench_Verified", "-s", "test", "-n", "swebench",
           "-t", "1800", "--max_workers", "2",
           # instance: never remove sweb.eval images at the end (default env removes ones pulled during the run,
           # including the other worker's fresh pull)
           "--cache_level", "instance", "-p", str(preds), "-id", run_id, "-i", *ids]
    r = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True)
    return {i: _result(HERE / "logs/run_evaluation" / run_id / model / i, i, r.returncode, r.stderr) for i in ids}


def _result(log_dir: Path, i: str, rc=None, stderr="") -> dict:
    try:
        return {"resolved": bool(json.loads((log_dir / "report.json").read_text())[i]["resolved"]), "error": None}
    except Exception as e:  # no/invalid report: the harness raised on this instance
        log = log_dir / LOG_INSTANCE
        if log.exists() and APPLY_PATCH_FAIL in log.read_text(errors="replace"):  # patch's fault, not the grader's
            return {"resolved": False, "error": "patch did not apply"}
        return {"resolved": None, "error": f"no report ({type(e).__name__}); rc={rc}; {stderr[-300:]}"}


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
    import tempfile
    t = Path(tempfile.mkdtemp())
    assert _result(t, "a")["resolved"] is None
    (t / LOG_INSTANCE).write_text(f"x\n{APPLY_PATCH_FAIL}:\nerror: patch failed\n")
    assert _result(t, "a") == {"resolved": False, "error": "patch did not apply"}
    (t / "report.json").write_text(json.dumps({"a": {"resolved": True}}))
    assert _result(t, "a") == {"resolved": True, "error": None}
    print("grade offline checks ok")
    if sys.argv[1:] == ["--offline"]:
        sys.exit()
    r = gold(["psf__requests-2317"], "gold-selfcheck")
    print(r)
    assert r["psf__requests-2317"]["resolved"] is False
    assert grade({"x__y-1": ""}, "empty") == {"x__y-1": {"resolved": False, "error": None}}
    print("grade self-check ok")
