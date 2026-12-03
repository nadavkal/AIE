"""Headline number and docs/RESULTS.md. Run: python -m bench.score [--set scored|tune] [--check]."""
import argparse, csv, json, statistics, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "bench" / "out"
FAILURE_LINE = 0.616
COLS = "instance_id,set,resolved,aie_outcome,questions_asked,deepseek_usd,claude_usd,wall_s,failure_category,ticket,rerun_of,net_flags,dirty_testbed,aie_commit".split(",")


def _rows(p):
    with open(p, newline="") as f:
        return [{c: "" for c in COLS} | r for r in csv.DictReader(f)]


def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def final_rows(rows, ids):
    """One final row per id (None if no row). If any row has a rerun_of, the (last) re-run row is final;
    otherwise the FIRST row for that id."""
    out = {}
    for i in ids:
        mine = [r for r in rows if r["instance_id"] == i]
        re = [r for r in mine if r.get("rerun_of")]
        out[i] = re[-1] if re else (mine[0] if mine else None)
    return out


def headline(results_csv, sets_json, set_name="scored", extra_csvs=(), gold_csv=None):
    sets = json.load(open(sets_json))
    ids = sets[set_name]
    if set_name == "scored":
        assert len(ids) == 50, len(ids)
    rows = [r for p in (*extra_csvs, results_csv) if Path(p).exists() for r in _rows(p)]
    rows = [r for r in rows if r["set"] == set_name and r["instance_id"] in set(ids)]
    fin = final_rows(rows, ids)
    done = [r for r in fin.values() if r]
    resolved = sum(1 for r in done if r["resolved"] == "True")
    n = len(ids)
    by_id = {r["ticket"]: r for r in rows}
    reruns = [{"id": r["instance_id"], "first": by_id.get(r["rerun_of"], {}).get("failure_category", "?"),
               "final_resolved": fin[r["instance_id"]]["resolved"]} for r in rows if r.get("rerun_of")]
    gold = _rows(gold_csv or OUT / "gold.csv")
    gids = [g["instance_id"] for g in gold]
    tw = max(gids.index(t) for t in sets["tune"] if t in gids) + 1  # tune walk length
    walk = gold[tw:] if set_name == "scored" else gold[:tw]
    excl = [{"id": g["instance_id"],
             "kind": "grader error (retried)" if g["gold_resolved"] == "error" else "gold patch did not resolve",
             "reason": " ".join(g["reason"].split())[:200]}
            for g in walk if g["gold_resolved"] != "True"]
    cost = [_f(r["deepseek_usd"]) + _f(r["claude_usd"]) for r in done]
    cats = {}
    for i, r in fin.items():
        if not r or r["resolved"] != "True":
            c = (r or {}).get("failure_category") or ("no row" if not r else "unspecified")
            cats[c] = cats.get(c, 0) + 1
    return {
        "set": set_name, "n": n, "ids": ids, "final": fin, "resolved": resolved, "rate": resolved / n,
        "failure_line": FAILURE_LINE, "passed": resolved / n >= FAILURE_LINE, "by_category": cats,
        "reruns": reruns, "exclusions": excl,
        "cost_total": sum(cost), "cost_all_attempts": sum(_f(r["deepseek_usd"]) + _f(r["claude_usd"]) for r in rows),
        "cost_median": statistics.median(cost) if cost else 0.0,
        "wall_median_s": statistics.median(_f(r["wall_s"]) for r in done) if done else 0.0,
        "wall_total_s": sum(_f(r["wall_s"]) for r in done),
        "merge_ready": sum(1 for r in done if r["aie_outcome"] == "merge_ready"),
        "questions_asked_total": int(sum(_f(r["questions_asked"]) for r in done)),
        "net_flags_nonzero": [r["instance_id"] for r in done if r["net_flags"] not in ("", "0")],
        "net_flags_zero": [r["instance_id"] for r in done if r["net_flags"] == "0"],
        "net_flags_unknown": [r["instance_id"] for r in done if r["net_flags"] == ""],
        "dirty_testbed": [r["instance_id"] for r in done if r.get("dirty_testbed")],
        "aie_commits": {r["aie_commit"] for r in done if r.get("aie_commit")},
        "missing": [i for i, r in fin.items() if not r],
    }


def headline_line(h):
    return f"AIE resolved {h['resolved']}/{h['n']} ({h['rate']*100:.1f}%) — failure line {FAILURE_LINE*100:.1f}%"


def render(h):
    verdict = "PASS" if h["passed"] else "FAIL"
    mr, res = h["merge_ready"], h["resolved"]
    L = [f"# AIE benchmark result ({h['set']} set)", "", f"**{headline_line(h)}**", "",
         f"**{verdict}** against the failure line. Below 61.6% counts as a failure.", ""]
    if h["set"] != "scored":
        L += ["*Report-only run on the tuning set. This is not the launch number.*", ""]
    L += ["## Method", "",
          f"We ran AIE on {h['n']} tasks from Ambig-SWE. "
          "AIE was frozen at git tag `d4-freeze` before the run, and every row records the AIE commit. "
          "The tasks come from walking a task order committed before any tuning (sha256 `ee6d0ed8…`). "
          f"We skipped the tuning tasks and any task whose gold patch does not pass, then took the first {h['n']}. "
          "Each task had a budget of $1. "
          "The coder ran on DeepSeek through 9Router. "
          "The planner and reviewers ran on Claude through the operator's own Claude account. "
          "The simulated reporter ran on DeepSeek. "
          "Every non-empty patch was graded by the official swebench 4.1.0 harness. "
          "Empty patches count as not resolved. "
          "Tasks whose run failed for infrastructure reasons are listed with their category.", ""]
    L += ["## Results", "", "| Task | Resolved | AIE verdict | Questions | Cost (USD) | Minutes | Failure category |",
          "|---|---|---|---|---|---|---|"]
    for i in h["ids"]:
        r = h["final"][i]
        if not r:
            L.append(f"| {i} | no row (counts as not resolved) | | | | | |")
            continue
        c = _f(r["deepseek_usd"]) + _f(r["claude_usd"])
        ok = "yes" if r["resolved"] == "True" else "no"
        L.append(f"| {i} | {ok} | {r['aie_outcome']} | {r['questions_asked']} | {c:.2f} | "
                 f"{_f(r['wall_s'])/60:.1f} | {r['failure_category']} |")
    L += ["", "## Not resolved, by category", ""]
    L += [f"- {c}: {k}" for c, k in sorted(h["by_category"].items())] or ["- none"]
    L += ["", "## Exclusions", "", "Tasks dropped by the gold-patch check. No other task was skipped.", ""]
    L += [f"- {e['id']}: {e['kind']}. Recorded reason: {e['reason'] or 'none'}" for e in h["exclusions"]] or ["- none"]
    L += ["", "## Re-runs", "", "A task is re-run once after a harness, auth or grader failure. The re-run row replaces the first. Without a re-run, the first row counts.", ""]
    L += [f"- {r['id']}: first attempt `{r['first']}`, final resolved = {r['final_resolved']}" for r in h["reruns"]] or ["- none"]
    L += ["", "## Cost and time", "",
          f"- Total cost, final rows: ${h['cost_total']:.2f}",
          f"- Total cost, all attempts including re-runs: ${h['cost_all_attempts']:.2f}",
          f"- Median per task: ${h['cost_median']:.2f}",
          f"- Median time per task: {h['wall_median_s']/60:.1f} min",
          f"- Total time, final rows: {h['wall_total_s']/3600:.1f} h", "",
          "## AIE's own verdict vs the official grade", "",
          f"- Officially resolved: {res}/{h['n']}",
          f"- AIE said merge_ready: {mr}/{h['n']}",
          "- The two can differ. AIE can block a patch the grader accepts, or the reverse.", "",
          "## Questions and network flags", "",
          f"- Questions AIE asked the reporter, total: {h['questions_asked_total']}",
          f"- Tasks with network flags: {', '.join(h['net_flags_nonzero']) or 'none'}",
          f"- Tasks with network flags checked and zero: {len(h['net_flags_zero'])}",
          f"- Tasks where network flags are unknown (not recorded): {', '.join(h['net_flags_unknown']) or 'none'}",
          f"- Tasks run on a dirty testbed: {', '.join(h['dirty_testbed']) or 'none'}",
          f"- AIE commit(s): {', '.join(sorted(h['aie_commits'])) or 'unknown'}", "",
          "## Limits", "",
          "- Ambig-SWE is a public benchmark. Models may have seen it. See [RESULTS_CHECK.md](RESULTS_CHECK.md) for the results check, including the patches identical to the official fix.",
          "- 50 tasks is small. The score swings about ±14 points by chance.",
          "- The 61.6% baseline is not like for like. It ran in OpenHands, not AIE. Its reporter used GPT-4o, ours uses DeepSeek. "
          "Its reporter answered every time the agent paused, ours only answers when AIE asks. "
          "It used an older model (Claude Sonnet 4). AIE uses newer models, so beating the line does not isolate what AIE adds.",
          "- The scored set was not frozen before tuning in the usual sense. "
          "The task order was committed on D0, before any tuning, and the gold filter does not depend on AIE. "
          "So the set was already determined, but the walk revealed it. This differs from the wording in SPECS §7.",
          "- Ambig-SWE's authors say its missing information is harsher than in real tickets.",
          "- Ran on a macOS ARM host with x86 emulation. Environment failures are counted as not resolved and shown above.", ""]
    if h["missing"]:
        L.insert(5, f"*Warning: no row for {len(h['missing'])} task(s): {', '.join(h['missing'])}. They count as not resolved.*\n")
    return "\n".join(L)


def write_md(h, path=ROOT / "docs" / "RESULTS.md"):
    Path(path).write_text(render(h))


def check():
    cols = "instance_id,set,resolved,aie_outcome,questions_asked,deepseek_usd,claude_usd,wall_s,failure_category,ticket,rerun_of,net_flags,dirty_testbed,aie_commit".split(",")
    ids = [f"t__t-{i}" for i in range(50)]
    def row(i, res, t, rerun="", cat=""):
        return dict(instance_id=i, set="scored", resolved=res, aie_outcome="merge_ready", questions_asked="0",
                    deepseek_usd="0.01", claude_usd="0.1", wall_s="60", failure_category=cat, ticket=t,
                    rerun_of=rerun, net_flags="0", dirty_testbed="", aie_commit="abc")
    rows = [row(ids[i], "True", f"T{i}") for i in range(40)]
    rows += [row(ids[40], "False", "H40", cat="harness"), row(ids[40], "True", "R40", rerun="H40")]  # rerun resolves
    rows += [row(ids[41], "True", "R41a"), row(ids[41], "False", "R41b")]  # no rerun_of: FIRST row wins
    rows += [dict(row(ids[42], "True", "OTHER"), set="tune")]  # other set ignored
    rows += [row(ids[i], "False", f"F{i}", cat="agent") for i in range(42, 48)]
    rows[0]["net_flags"] = ""
    rows += [row(ids[48], "", "E48")]  # empty counts as not resolved
    # ids[49]: no row at all
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        with open(d / "r.csv", "w", newline="") as f:
            w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(rows)
        json.dump({"scored": ids, "tune": [f"x{i}" for i in range(21)]}, open(d / "s.json", "w"))
        (d / "g.csv").write_text("instance_id,gold_resolved,reason\n" + "".join(f"x{i},True,\n" for i in range(21)) + "bad__bad-1,False,gold failed\n")
        h = headline(d / "r.csv", d / "s.json", gold_csv=d / "g.csv")
        assert h["n"] == 50 and h["resolved"] == 42 and h["rate"] == 42 / 50, h["resolved"]
        assert h["passed"] and h["missing"] == [ids[49]]
        assert [e["id"] for e in h["exclusions"]] == ["bad__bad-1"] and len(h["reruns"]) == 1
        assert h["by_category"] == {"agent": 6, "no row": 1, "unspecified": 1}, h["by_category"]
        assert headline_line(h) == "AIE resolved 42/50 (84.0%) — failure line 61.6%"
        assert h["net_flags_unknown"] == [ids[0]] and len(h["net_flags_zero"]) == 48
        write_md(h, d / "RESULTS.md")
        assert "**PASS**" in (d / "RESULTS.md").read_text()
    print("check OK:", headline_line(h))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="scored", choices=["scored", "tune"])
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        return check()
    if a.set == "tune":  # older tune rows live in results_v1.csv; report-only, never touches RESULTS.md
        h = headline(OUT / "results.csv", OUT / "sets.json", "tune", extra_csvs=[OUT / "results_v1.csv"])
        print("Note: tune recheck rows have no rerun_of, so this shows first-run results.\n")
        print(render(h))
    else:
        h = headline(OUT / "results.csv", OUT / "sets.json")
        write_md(h)
        print(headline_line(h))


if __name__ == "__main__":
    main()
