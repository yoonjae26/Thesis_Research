"""Builds the SFT dataset from REAL papers (OpenAlex) with a verified teacher.

    python -m training.build_sft collect          # papers.jsonl  (OpenAlex, no LLM)
    python -m training.build_sft tasks            # tasks.jsonl   (production-format prompts)
    python -m training.build_sft teach --urls http://127.0.0.1:8000/v1,http://127.0.0.1:8001/v1
    python -m training.build_sft export           # sft_train.jsonl / sft_val.jsonl / eval_tasks.jsonl

Teacher = Qwen3-32B in THINKING mode (slow, careful). Student target = its final JSON only, trained for the
fast NON-thinking mode used in production. Every teacher answer passes deterministic checks before it is kept:
schema, citation keys within the given sources, every paragraph cited, and known labels for the
constructed cases (off-topic candidates must be screened "low", unrelated evidence must give "insufficient"
or "not_supported"). Test topics are held out for evaluation and never exported for training."""
import argparse
import hashlib
import json
import os
import random
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.agents import prompt_builders as pb  # noqa: E402
from app.agents.lang_check import language_error  # noqa: E402
from app.agents.schemas import CheckOut, CompareOut, PlanOut, ReportOut, ScreenOut, SummaryOut, SynthesisOut  # noqa: E402
from app.integrations.llm.base import extract_json  # noqa: E402
from app.integrations.scholarly.openalex import OpenAlexProvider  # noqa: E402
from app.rag.chunker import chunk_pages  # noqa: E402
from app.rag.retriever import Evidence, as_context  # noqa: E402
from training.topics import LANGS, TEST_N, TOPICS  # noqa: E402

OUT = Path(os.environ.get("SFT_DIR", Path(__file__).parent / "data"))
SCHEMAS = {"plan": PlanOut, "screen": ScreenOut, "summary": SummaryOut, "compare": CompareOut,
           "synthesis": SynthesisOut, "check": CheckOut, "report": ReportOut}
MAX_TOKENS = {"plan": 1500, "screen": 1200, "summary": 1200, "compare": 1800, "synthesis": 1200, "check": 300,
              "report": 3000}
MAX_ATTEMPTS = 3   # teacher samples per task; a task is dropped when every sample fails verification
rng = random.Random(7)


def jl_write(path: Path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def jl_read(path: Path):
    return [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]


# ------------------------------------------------------------------ 1. collect real papers
def collect():
    """OpenAlex first; topics still short of papers (e.g. after the free daily OpenAlex budget runs out) are
    filled from arXiv. Existing rows are kept, so the command can be re-run."""
    from app.integrations.scholarly.arxiv import ArxivProvider
    oa = OpenAlexProvider(timeout=30, retries=1, api_key=os.environ.get("OPENALEX_API_KEY", ""))
    ax = ArxivProvider(timeout=60, retries=2)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "papers.jsonl"
    rows = jl_read(path) if path.exists() else []
    have = {}
    for r in rows:
        have.setdefault(r["topic"], []).append(r)
    for ti, (query, question) in enumerate(TOPICS):
        if len(have.get(ti, [])) >= 8:
            continue
        recs = []
        for prov, q in ((oa, query), (oa, question), (ax, query)):
            if len(recs) >= 20:
                break
            try:
                recs += prov.search(q, 25, year_from=2018)
            except Exception as e:  # noqa: BLE001
                print("search failed", prov.name, q[:40], str(e)[:80])
            time.sleep(1.0)
        seen = {x["title"].lower() for x in have.get(ti, [])}
        keep = []
        for r in recs:
            if not r.abstract or len(r.abstract) < 400 or len(r.abstract) > 4000 or r.title.lower() in seen:
                continue
            seen.add(r.title.lower())
            keep.append(r)
        add = keep[: 12 - len(have.get(ti, []))]
        print(f"{ti:2d} {query[:50]:50s} +{len(add)} ({', '.join(sorted({r.provider for r in add}))})", flush=True)
        rows += [{"topic": ti, **r.model_dump()} for r in add]
    jl_write(path, rows)
    print("papers", len(rows))


# ------------------------------------------------------------------ 2. tasks in production format
def evidence_of(papers: list[dict], keys: list[str], size=1200, overlap=200) -> list[Evidence]:
    """Abstract chunks exactly as the ingestion step builds them (title + abstract, no page)."""
    ev = []
    for p, k in zip(papers, keys):
        for c in chunk_pages([(None, f"{p['title']}. {p['abstract']}")], size, overlap):
            ev.append(Evidence(f"s{abs(hash(p['title'])) % 997}-d0-c{c.index}", k, 0, None, c.text, 1.0))
    return ev


def tasks():
    papers = jl_read(OUT / "papers.jsonl")
    by_topic: dict[int, list[dict]] = {}
    for p in papers:
        by_topic.setdefault(p["topic"], []).append(p)
    test_topics = set(range(len(TOPICS) - TEST_N, len(TOPICS)))
    out = []

    def add(kind, topic, lang, system, user, meta=None):
        tid = hashlib.md5(f"{kind}|{user}|{lang}".encode()).hexdigest()[:12]
        out.append({"id": tid, "kind": kind, "topic": topic, "split": "test" if topic in test_topics else "train",
                    "lang": lang, "system": system, "user": user, "meta": meta or {}})

    for t, (query, question) in enumerate(TOPICS):
        own = by_topic.get(t, [])
        if len(own) < 5:
            continue
        others = [p for tt, ps in by_topic.items() if tt != t for p in ps]
        langs = LANGS[:] ; rng.shuffle(langs)
        title = query.title()
        # planner
        for lang in langs[:2]:
            add("plan", t, lang, pb.SYSTEMS["plan"](lang, 4), pb.plan(title, question, rng.choice(["", "Papers from 2020 onwards", "Peer-reviewed studies"])))
        # screening: 5 on-topic + 3 off-topic (known label "low")
        for b in range(2):
            on = rng.sample(own, min(5, len(own)))
            off = rng.sample(others, 3)
            cands = [(p, True) for p in on] + [(p, False) for p in off]
            rng.shuffle(cands)
            keys = [f"C{i + 1}" for i in range(len(cands))]
            lang = langs[b % 3]
            add("screen", t, lang, pb.SYSTEMS["screen"](lang), pb.screen(question, "", ["Directly studies the question"], ["Unrelated field"],
                [(k, p["title"], p["year"], p["abstract"]) for k, (p, _) in zip(keys, cands)]),
                {"offtopic": [k for k, (_, on_) in zip(keys, cands) if not on_]})
        # summaries (one per paper, rotating languages)
        for i, p in enumerate(own[:8]):
            key = f"S{i + 1}"
            lang = langs[i % 3]
            ev = evidence_of([p], [key])
            hdr = pb.source_header(key, p["title"], p["authors"], p["year"], p["venue"])
            add("summary", t, lang, pb.SYSTEMS["summary"](lang, key), pb.summary(hdr, as_context(ev, 9000), question),
                {"key": key, "chunks": [e.chunk_id for e in ev]})
        # synthesis: relevant evidence, and a distractor with unrelated evidence (label: insufficient)
        subqs = [question, f"What limitations or open problems are reported regarding: {query}?"]
        for j, sq in enumerate(subqs):
            sel = rng.sample(own, min(5, len(own)))
            keys = [f"S{i + 1}" for i in range(len(sel))]
            lang = langs[j % 3]
            add("synthesis", t, lang, pb.SYSTEMS["synthesis"](lang), pb.synthesis(sq, as_context(evidence_of(sel, keys), 9000)),
                {"keys": keys, "distractor": False})
        dis = rng.sample(others, 4)
        keys = [f"S{i + 1}" for i in range(4)]
        lang = langs[2]
        add("synthesis", t, lang, pb.SYSTEMS["synthesis"](lang), pb.synthesis(question, as_context(evidence_of(dis, keys), 9000)),
            {"keys": keys, "distractor": True})
        # citation check: claim from a paper's own first sentences (positive) vs unrelated paper (negative)
        for j in range(2):
            p, q = rng.choice(own), rng.choice(others)
            sents = re.split(r"(?<=[.!?])\s+", (q if j else p)["abstract"])
            claim = sents[min(1, len(sents) - 1) if j else 0][:300]
            lang = langs[j % 3]
            add("check", t, lang, pb.SYSTEMS["check"](lang), pb.check(claim, as_context(evidence_of([p], ["S1"]), 5000)),
                {"label": "not_supported" if j else None})
        # compare: needs summaries -> filled at teach time from teacher summaries (two-stage)
        add("compare", t, langs[0], pb.SYSTEMS["compare"](langs[0]), "", {"needs_summaries": 5})
    jl_write(OUT / "tasks.jsonl", out)
    from collections import Counter
    print(Counter((x["split"], x["kind"]) for x in out))


# ------------------------------------------------------------------ 3. teacher + verification
class Teacher:
    def __init__(self, urls: list[str], key: str):
        self.urls, self.key, self.i, self.lock = urls, key, 0, threading.Lock()
        self.c = httpx.Client(timeout=600)

    def __call__(self, system, user, schema, max_tokens, thinking=True, guided=True, temperature=0.6) -> tuple[str, str]:
        with self.lock:
            url = self.urls[self.i % len(self.urls)]
            self.i += 1
        body = {"model": "qwen3-32b-base", "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "max_tokens": max_tokens + (6000 if thinking else 0), "temperature": temperature,
                "chat_template_kwargs": {"enable_thinking": thinking}}
        if guided:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "output", "schema": schema.model_json_schema()}}
        for attempt in range(3):
            try:
                r = self.c.post(url + "/chat/completions", json=body, headers={"Authorization": f"Bearer {self.key}"})
                r.raise_for_status()
                m = r.json()["choices"][0]["message"]
                return m.get("content") or "", m.get("reasoning_content") or m.get("reasoning") or ""
            except Exception as e:  # noqa: BLE001
                err = e
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"teacher failed: {err}")


def system_for(t: dict) -> str:
    """The CURRENT production system prompt for a task (prompts evolve; stored copies may be stale)."""
    if t["kind"] == "summary":
        return pb.SYSTEMS["summary"](t["lang"], t["meta"]["key"])
    if t["kind"] == "plan":
        return pb.SYSTEMS["plan"](t["lang"], 4)
    return pb.SYSTEMS[t["kind"]](t["lang"])


def keys_in_user(user: str) -> set[str]:
    return set(re.findall(r'(?:key|source)="(S\d+|C\d+)"', user))


def verify(task: dict, obj: dict) -> str | None:
    """Return None if the answer is acceptable, else the reason it is rejected."""
    kind, meta, valid = task["kind"], task["meta"], keys_in_user(task["user"])
    lang_err = language_error(obj, task["lang"])
    if lang_err:
        return f"language: {lang_err[:60]}"
    def cites_ok(points):
        for p in points:
            if not p["citations"]:
                return "uncited paragraph"
            if set(p["citations"]) - valid:
                return f"invalid citation {set(p['citations']) - valid}"
        return None
    if kind == "screen":
        got = {d["key"]: d["relevance"] for d in obj["decisions"]}
        if set(got) != {k for k in valid if k.startswith("C")}:
            return "screen keys mismatch"
        if any(got[k] != "low" for k in meta["offtopic"]):
            return "off-topic not screened low"
        if sum(v == "low" for k, v in got.items() if k not in meta["offtopic"]) > 2:
            return "too many on-topic rejected"
    elif kind == "summary":
        if not obj["summary"].strip():
            return "empty summary"
        if set(obj["evidence_chunks"]) - set(meta["chunks"]):
            return "invented chunk id"
    elif kind == "synthesis":
        if meta["distractor"]:
            if obj["status"] != "insufficient" or any(p["citations"] for p in obj["paragraphs"]):
                return "distractor not flagged insufficient"
        else:
            if obj["status"] == "insufficient":
                return "relevant evidence marked insufficient"
            if not obj["paragraphs"]:
                return "no paragraphs"
            return cites_ok(obj["paragraphs"])
    elif kind == "compare":
        pts = obj["similarities"] + obj["differences"] + obj["research_gaps"]
        if not obj["similarities"] or not obj["differences"]:
            return "missing similarities/differences"
        return cites_ok(pts)
    elif kind == "check":
        if meta.get("label") and obj["verdict"] != meta["label"]:
            return "negative claim judged supported"
    elif kind == "report":
        for k in ("executive_summary", "background", "discussion", "conclusion"):
            if not obj[k] or not any(p["text"].strip() for p in obj[k]):
                return f"empty section {k}"
        return cites_ok(obj["executive_summary"] + obj["discussion"] + obj["conclusion"])
    elif kind == "plan":
        if not 1 <= len(obj["search_queries"]) <= 4:
            return "query count"
        if any(re.search(r"[가-힣À-ỹ]", q) for q in obj["search_queries"]):
            return "non-English search query"
    return None


def teach(urls: list[str], workers: int):
    key = os.environ["VLLM_API_KEY"]
    teacher = Teacher(urls, key)
    tasks_ = jl_read(OUT / "tasks.jsonl")
    done_path = OUT / "teacher.jsonl"
    done = {r["id"]: r for r in jl_read(done_path)} if done_path.exists() else {}
    lock = threading.Lock()
    f = open(done_path, "a", encoding="utf-8")

    def run(t):
        schema = SCHEMAS[t["kind"]]
        t = {**t, "system": system_for(t), "attempt": t.get("attempt", 0) + 1}
        content, reasoning = teacher(t["system"], t["user"], schema, MAX_TOKENS[t["kind"]])
        try:
            obj = schema.model_validate(extract_json(content)).model_dump()
            reason = verify(t, obj)
        except Exception as e:  # noqa: BLE001
            obj, reason = None, f"schema: {str(e)[:120]}"
        row = {**t, "answer": obj, "rejected": reason, "reasoning_chars": len(reasoning)}
        with lock:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
        return row

    def reverify(r):
        """Apply the current rules to an earlier answer (rules may have become stricter)."""
        if r["answer"] is not None and not r["rejected"]:
            r["rejected"] = verify(r, r["answer"])
        return r
    done = {k: reverify(r) for k, r in done.items()}

    def todo(cands):
        return [{**t, "attempt": done[t["id"]].get("attempt", 1)} if t["id"] in done else t for t in cands
                if t["id"] not in done or (done[t["id"]]["rejected"] and done[t["id"]].get("attempt", 1) < MAX_ATTEMPTS)]

    def run_all(cands, label):
        for rnd in range(MAX_ATTEMPTS):
            batch = todo(cands)
            print(label, "round", rnd + 1, "todo", len(batch), flush=True)
            if not batch:
                break
            with ThreadPoolExecutor(workers) as ex:
                for n, fut in enumerate(as_completed([ex.submit(run, t) for t in batch]), 1):
                    r = fut.result()
                    if n % 50 == 0:
                        print(n, "done", time.strftime("%H:%M:%S"), flush=True)
                    done[r["id"]] = r

    run_all([t for t in tasks_ if t["kind"] not in ("compare", "report")], "stage1")
    # stage 2: compare tasks from accepted teacher summaries of the same topic
    summ: dict[int, list[dict]] = {}
    for r in done.values():
        if r["kind"] == "summary" and not r["rejected"]:
            summ.setdefault(r["topic"], []).append({"cite_key": r["meta"]["key"], **r["answer"]})
    stage2 = []
    for t in tasks_:
        if t["kind"] != "compare" or len(summ.get(t["topic"], [])) < 3:
            continue
        s = sorted(summ[t["topic"]], key=lambda x: int(x["cite_key"][1:]))[:5]
        t = {**t, "user": pb.compare(TOPICS[t["topic"]][1], s)}
        t["id"] = hashlib.md5(t["user"].encode()).hexdigest()[:12]
        stage2.append(t)
    run_all(stage2, "stage2")
    # stage 3: report narrative from accepted summaries, comparison and syntheses of the same topic
    comp = {r["topic"]: r["answer"] for r in done.values() if r["kind"] == "compare" and not r["rejected"]}
    syn: dict[int, list[dict]] = {}
    for r in done.values():
        if r["kind"] == "synthesis" and not r["rejected"] and not r["meta"]["distractor"]:
            q = r["user"].split("\n", 1)[0].removeprefix("Sub-question: ")
            syn.setdefault(r["topic"], []).append({"question": q, **r["answer"]})
    stage3 = []
    for ti, s in summ.items():
        s = sorted(s, key=lambda x: int(x["cite_key"][1:]))[:6]
        if len(s) < 3 or ti not in syn:
            continue
        keys = {x["cite_key"] for x in s}
        sy = [{**x, "paragraphs": [p for p in x["paragraphs"] if set(p["citations"]) <= keys]} for x in syn[ti]]
        langs = LANGS[:]
        random.Random(ti).shuffle(langs)
        for lang in langs[:2]:
            user = pb.report(TOPICS[ti][1], "", s, comp.get(ti), sy)
            tid = hashlib.md5(f"report|{user}|{lang}".encode()).hexdigest()[:12]
            split = "test" if ti >= len(TOPICS) - TEST_N else "train"
            stage3.append({"id": tid, "kind": "report", "topic": ti, "split": split, "lang": lang,
                           "system": pb.SYSTEMS["report"](lang), "user": user, "meta": {}})
    run_all(stage3, "stage3")
    f.close()
    rows = list(done.values())
    from collections import Counter
    print("accepted", Counter(r["kind"] for r in rows if not r["rejected"]))
    print("rejected", Counter(r["rejected"].split(":")[0] for r in rows if r["rejected"]))


# ------------------------------------------------------------------ 4. export
def export():
    rows = {r["id"]: r for r in jl_read(OUT / "teacher.jsonl")}.values()   # last attempt per task wins
    train = [r for r in rows if r["split"] == "train" and not r["rejected"]]
    test_tasks = [r for r in rows if r["split"] == "test"]   # evaluation uses the task, not the teacher answer
    rng.shuffle(train)
    n_val = max(20, len(train) // 20)
    def fmt(r):
        return {"id": r["id"], "kind": r["kind"], "lang": r["lang"],
                "messages": [{"role": "system", "content": system_for(r)}, {"role": "user", "content": r["user"]},
                             {"role": "assistant", "content": json.dumps(r["answer"], ensure_ascii=False)}]}
    jl_write(OUT / "sft_val.jsonl", [fmt(r) for r in train[:n_val]])
    jl_write(OUT / "sft_train.jsonl", [fmt(r) for r in train[n_val:]])
    jl_write(OUT / "eval_tasks.jsonl", [{**{k: r[k] for k in ("id", "kind", "topic", "lang", "user", "meta")},
                                         "system": system_for(r)} for r in test_tasks])
    from collections import Counter
    print("train", len(train) - n_val, "val", n_val, "eval tasks", len(test_tasks), Counter(r["kind"] for r in train))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["collect", "tasks", "teach", "export"])
    ap.add_argument("--urls", default="http://127.0.0.1:8000/v1")
    ap.add_argument("--workers", type=int, default=48)
    a = ap.parse_args()
    {"collect": collect, "tasks": tasks, "export": export}.get(a.cmd, lambda: teach(a.urls.split(","), a.workers))()
