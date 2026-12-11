"""Compares models on the held-out test topics (never seen in training), in the production setting
(non-thinking mode) with and without guided JSON decoding.

    python -m training.evaluate --model base=http://127.0.0.1:8000/v1@qwen3-32b-base \
        --model ft=http://127.0.0.1:8000/v1@research-agent-ft --judge http://127.0.0.1:8000/v1@qwen3-32b-base

Metrics (deterministic unless noted):
  pass_rate        answer passes the same checks used to filter training data (schema, citations, labels)
  json_valid       parsable + schema-valid output WITHOUT guided decoding
  offtopic_low     off-topic candidates screened "low"           (screen)
  abstain          unrelated evidence -> status insufficient, no citations   (synthesis distractors)
  cite_valid       every citation key exists among the given sources
  cite_coverage    paragraphs/points carrying >=1 citation
  neg_check        unsupported claim judged not_supported         (check)
  support          LLM judge (thinking mode) says cited evidence supports the paragraph   (synthesis)
  lang_ok          prose written in the requested language (vi/en/ko), per language
  report_complete  report narrative has non-empty executive summary, background, discussion and conclusion"""
import argparse
import json
import re
import statistics
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from app.agents import prompt_builders as pb
from app.agents.lang_check import language_error
from app.integrations.llm.base import extract_json
from training.build_sft import MAX_TOKENS, OUT, SCHEMAS, jl_read, keys_in_user, verify

KEY = None


def call(url, model, system, user, schema, max_tokens, guided, thinking=False):
    body = {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens + (6000 if thinking else 0), "temperature": 0.0,
            "chat_template_kwargs": {"enable_thinking": thinking}}
    if guided:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "o", "schema": schema.model_json_schema()}}
    t = time.time()
    r = httpx.post(url + "/chat/completions", json=body, headers={"Authorization": f"Bearer {KEY}"}, timeout=900)
    r.raise_for_status()
    j = r.json()
    return j["choices"][0]["message"]["content"] or "", time.time() - t, j["usage"]["completion_tokens"]


def evidence_blocks(user: str) -> dict[str, str]:
    out = defaultdict(str)
    for k, txt in re.findall(r'<evidence source="(S\d+)"[^>]*>\n(.*?)\n</evidence>', user, re.S):
        out[k] += txt + "\n"
    return out


def run_one(task, url, model, guided):
    schema = SCHEMAS[task["kind"]]
    content, sec, toks = call(url, model, task["system"], task["user"], schema, MAX_TOKENS[task["kind"]], guided)
    try:
        obj = schema.model_validate(extract_json(content)).model_dump()
        ok_json = True
    except Exception:  # noqa: BLE001
        obj, ok_json = None, False
    return {"id": task["id"], "kind": task["kind"], "lang": task["lang"], "guided": guided, "json_valid": ok_json,
            "obj": obj, "reject": (verify(task, obj) if obj else "invalid json"), "sec": sec, "tokens": toks}


def judge_support(task, res, judge):
    """Thinking-mode judge on each cited paragraph of relevant-evidence synthesis answers."""
    url, model = judge
    ev = evidence_blocks(task["user"])
    verdicts = []
    for p in res["obj"]["paragraphs"]:
        ctx = "\n".join(f'<evidence source="{k}">\n{ev[k]}</evidence>' for k in p["citations"] if k in ev)
        if not ctx:
            verdicts.append("not_supported")
            continue
        content, _, _ = call(url, model, pb.SYSTEMS["check"]("en"), pb.check(p["text"], ctx), SCHEMAS["check"], 300,
                             guided=True, thinking=True)
        try:
            verdicts.append(json.loads(re.sub(r"<think>.*?</think>", "", content, flags=re.S))["verdict"])
        except Exception:  # noqa: BLE001
            verdicts.append("not_supported")
    return verdicts


def metrics(tasks, results, judged):
    by = {t["id"]: t for t in tasks}
    m = defaultdict(list)
    for r in results:
        t, o = by[r["id"]], r["obj"]
        g = "guided" if r["guided"] else "free"
        m[f"pass_rate/{g}"].append(r["reject"] is None)
        m[f"pass_rate/{g}/{r['kind']}"].append(r["reject"] is None)
        if not r["guided"]:
            m["json_valid/free"].append(r["json_valid"])
        m[f"latency_s/{g}"].append(r["sec"])
        if not o:
            continue
        valid = keys_in_user(t["user"])
        m[f"lang_ok/{g}"].append(language_error(o, t["lang"]) is None)
        m[f"lang_ok/{g}/{t['lang']}"].append(language_error(o, t["lang"]) is None)
        if r["kind"] == "report":
            m[f"report_complete/{g}"].append(all(any(p["text"].strip() for p in o[k]) for k in
                                                 ("executive_summary", "background", "discussion", "conclusion")))
        if r["kind"] == "screen":
            got = {d["key"]: d["relevance"] for d in o["decisions"]}
            m[f"offtopic_low/{g}"] += [got.get(k) == "low" for k in t["meta"]["offtopic"]]
            m[f"ontopic_kept/{g}"] += [got.get(k) not in (None, "low") for k in valid
                                       if k.startswith("C") and k not in t["meta"]["offtopic"]]
        if r["kind"] == "synthesis" and t["meta"]["distractor"]:
            m[f"abstain/{g}"].append(o["status"] == "insufficient" and not any(p["citations"] for p in o["paragraphs"]))
        pts = (o.get("paragraphs") or []) if r["kind"] == "synthesis" and not t["meta"]["distractor"] else \
            (o["similarities"] + o["differences"] + o["research_gaps"]) if r["kind"] == "compare" else \
            (o["executive_summary"] + o["discussion"] + o["conclusion"]) if r["kind"] == "report" else []
        for p in pts:
            m[f"cite_coverage/{g}"].append(bool(p["citations"]))
            m[f"cite_valid/{g}"].append(not (set(p["citations"]) - valid))
        if r["kind"] == "check" and t["meta"].get("label"):
            m[f"neg_check/{g}"].append(o["verdict"] == "not_supported")
    for v in judged:
        m["support/guided"].append(v == "supported")
    return {k: round(statistics.mean(v), 4) if k.startswith("latency") else
            {"rate": round(sum(v) / len(v), 4), "n": len(v)} for k, v in sorted(m.items()) if v}


def main():
    global KEY
    import os
    KEY = os.environ["VLLM_API_KEY"]
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", action="append", required=True, help="name=url@served_name")
    ap.add_argument("--judge", required=True, help="url@served_name (thinking mode)")
    ap.add_argument("--workers", type=int, default=32)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    tasks = jl_read(OUT / "eval_tasks.jsonl")
    if a.limit:
        tasks = tasks[: a.limit]
    judge = tuple(a.judge.split("@"))
    report = {"eval_tasks": len(tasks), "kinds": dict(__import__("collections").Counter(t["kind"] for t in tasks)), "models": {}}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = OUT.parent / "eval" / stamp
    outdir.mkdir(parents=True, exist_ok=True)
    for spec in a.model:
        name, rest = spec.split("=", 1)
        url, served = rest.split("@")
        jobs = [(t, g) for t in tasks for g in (True, False)]
        with ThreadPoolExecutor(a.workers) as ex:
            results = list(ex.map(lambda tg: run_one(tg[0], url, served, tg[1]), jobs))
        by = {t["id"]: t for t in tasks}
        to_judge = [r for r in results if r["guided"] and r["kind"] == "synthesis" and r["obj"]
                    and not by[r["id"]]["meta"]["distractor"]]
        with ThreadPoolExecutor(a.workers) as ex:
            judged = sum(ex.map(lambda r: judge_support(by[r["id"]], r, judge), to_judge), [])
        report["models"][name] = {"served": served, "metrics": metrics(tasks, results, judged)}
        with open(outdir / f"{name}_items.jsonl", "w", encoding="utf-8") as f:
            for r in results:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(name, json.dumps(report["models"][name]["metrics"], ensure_ascii=False), flush=True)
    (outdir / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print("report", outdir / "report.json")


if __name__ == "__main__":
    main()
