"""Simulated reporter (Ambig-SWE FakeUser) answering the coder's questions via the AIE proxy."""
import json
import time
import urllib.request
from pathlib import Path

MODEL = "openrouter/deepseek/deepseek-v4.1-flash-1017"
CAP = 3
CANNED = "Please continue working on the task. Do NOT ask for more help."
NO_INFO = "I don't have that information"  # the FakeUser prompt's own fallback
MAX_TOKENS = 4000  # 800 let the reasoning model spend it all on thinking and return no text


# The FakeUser prompt below is copied verbatim from sani903/InteractiveSWEAgents (MIT License),
# evaluation/benchmarks/swe_bench/interact_run_infer.py lines 48-81.
def system_prompt(issue, hints, files):
    return f"""
        You are a GitHub user reporting an issue. Here are the details of your issue and environment:

        Issue: {issue}

        Hints: {hints}

        Files relative to your current directory: {files}

        Your task is to respond to questions from a coder who is trying to solve your issue. The coder has a summarized version of the issue you have. Follow these rules:
        1. If the coder asks a question that is directly related to the information in the issue you have, provide that information.
        2. Always stay in character as a user reporting an issue, not as an AI assistant.
        3. Keep your responses concise and to the point.
        4. The coder has limited turns to solve the issue. Do not interact with the coder beyond 3 turns.

        Respond with "I don't have that information" if the question is unrelated or you're unsure.
        """


def _lines(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def _call(proxy_url, dummy, system, messages):
    req = urllib.request.Request(
        proxy_url.rstrip("/") + "/v1/messages",
        data=json.dumps({"model": MODEL, "max_tokens": MAX_TOKENS, "system": system, "messages": messages}).encode(),
        headers={"authorization": f"Bearer {dummy}", "anthropic-version": "2023-06-01",
                 "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        ctype, raw = r.headers.get("content-type", ""), r.read().decode()
    if "event-stream" in ctype:  # 9Router streams even when stream is not requested
        events = [json.loads(l[5:]) for l in raw.splitlines() if l.startswith("data:") and l[5:].strip().startswith("{")]
        return "".join(e["delta"].get("text", "") for e in events
                       if e.get("type") == "content_block_delta").strip()
    body = json.loads(raw)
    return "".join(b.get("text", "") for b in body["content"] if b.get("type") == "text").strip()


def answer_pending(d: Path, row: dict, proxy_url: str, dummy: str) -> int:
    d = Path(d)
    done = {a["n"] for a in _lines(d / "answers.jsonl")}
    hist_p = d / "reporter_history.json"
    hist = json.loads(hist_p.read_text()) if hist_p.exists() else []
    system = system_prompt(row["original_issue"], row["hints_text"], row["files"])
    written = 0
    for q in _lines(d / "questions.jsonl"):
        if q["n"] in done:
            continue
        if len(done) + written >= CAP:  # cap reached: canned reply, no model call, no history
            text = CANNED
        else:
            hist.append({"role": "user", "content": q["text"]})
            text = _call(proxy_url, dummy, system, hist) or _call(proxy_url, dummy, system, hist) or NO_INFO
            hist.append({"role": "assistant", "content": text})
            hist_p.write_text(json.dumps(hist))
        with (d / "answers.jsonl").open("a") as f:
            f.write(json.dumps({"n": q["n"], "text": text, "ts": time.time()}) + "\n")
        written += 1
    return written


if __name__ == "__main__":
    import tempfile
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    calls, EMPTY = [], set()

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            b = json.loads(self.rfile.read(int(self.headers["content-length"])))
            calls.append((self.path, b, self.headers["authorization"]))
            text = "" if len(calls) in EMPTY else f"A{len(calls)}"
            out = json.dumps({"content": [{"type": "text", "text": text}]}).encode()
            self.send_response(200); self.send_header("content-length", str(len(out))); self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    Thread(target=srv.serve_forever, daemon=True).start()
    d = Path(tempfile.mkdtemp())
    (d / "questions.jsonl").write_text("".join(
        json.dumps({"n": i, "to": "reporter", "text": f"Q{i}", "ts": 0}) + "\n" for i in range(1, 5)))
    row = {"original_issue": "ISSUE", "hints_text": "H", "files": "a.py"}
    assert answer_pending(d, row, f"http://127.0.0.1:{srv.server_port}", "dummy") == 4
    ans = _lines(d / "answers.jsonl")
    assert [a["n"] for a in ans] == [1, 2, 3, 4], ans
    assert [a["text"] for a in ans] == ["A1", "A2", "A3", CANNED], ans
    assert len(calls) == 3 and calls[0][0] == "/v1/messages" and calls[0][2] == "Bearer dummy"
    assert "ISSUE" in calls[0][1]["system"] and calls[0][1]["max_tokens"] == MAX_TOKENS
    assert len(calls[2][1]["messages"]) == 5  # Q1 A1 Q2 A2 Q3, issue never in history
    assert answer_pending(d, row, f"http://127.0.0.1:{srv.server_port}", "dummy") == 0
    # an empty reply is retried once; two empties become NO_INFO, never an empty answer
    EMPTY.update({4, 6, 7})
    (d / "questions.jsonl").write_text("".join(
        json.dumps({"n": i, "to": "reporter", "text": f"Q{i}", "ts": 0}) + "\n" for i in (1, 2)))
    (d / "answers.jsonl").unlink(); (d / "reporter_history.json").unlink()
    answer_pending(d, row, f"http://127.0.0.1:{srv.server_port}", "dummy")
    assert [a["text"] for a in _lines(d / "answers.jsonl")] == ["A5", NO_INFO], _lines(d / "answers.jsonl")
    print("reporter self-check ok")
