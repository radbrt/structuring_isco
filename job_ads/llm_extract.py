"""LLM-based extraction of tasks / qualities from developer ads (ISCO 25*), rated by Jev 1.14.

Replaces the crude line splitting of `job_ads.pipeline` for the ISCO-vs-ads comparison:
a Claude model reads each whole ad and extracts the work tasks (what the hired person
will DO), personal qualities and qualifications as separate lists. Jev (jev-1.14.0) then
rates every extracted task with the same three Score questions that were used for the
ISCO-08 task descriptions, so the two sets of tasks are directly comparable.

Stages (resumable; outputs in data/ads/llm/):
    sample    year-stratified random ads from sample_extra.jsonl (25* codes)  -> sample.jsonl
    extract   Claude: ad -> {tasks, personal_qualities, qualifications}       -> extracted.jsonl
    rate      Jev: tasks -> analytical/social/manual; qualities -> demanded skill -> rated.jsonl
    isco      re-rate the ISCO-08 25* task descriptions with the same Jev model -> isco_rated.jsonl

    .venv/bin/python -m job_ads.llm_extract sample --per-year 45
    .venv/bin/python -m job_ads.llm_extract extract [--limit N]
    .venv/bin/python -m job_ads.llm_extract rate
    .venv/bin/python -m job_ads.llm_extract isco
"""
import argparse
import asyncio
import json
from pathlib import Path

import anthropic
from dotenv import load_dotenv
from structured_html_markdown import html_to_markdown
from typesafe_sdk import AsyncTypeSafeClient

from isco_skills.classify_scores import QUESTIONS as TASK_Q
from job_ads.pipeline import DEMAND

load_dotenv(".env", override=True)  # the shell may export a different ANTHROPIC_API_KEY

D = Path("data/ads/llm")
EXTRA = Path("data/ads/sample_extra.jsonl")
SAMPLE, EXTRACTED, RATED, ISCO_RATED = (D / f for f in ("sample.jsonl", "extracted.jsonl", "rated.jsonl", "isco_rated.jsonl"))

CLAUDE_MODEL = "claude-opus-5-5"
JEV_MODEL = "jev-1.14.0"
MAX = 3

SYSTEM = """You read job advertisements (mostly Norwegian, some English) for software, systems and IT roles and extract structured lists.

Return three lists, written in the language of the ad and staying close to its wording:

- tasks: the work the hired person will actually DO, one concrete activity per item (split compound bullets such as "design, develop and test" into separate items). Include duties that are only described in running prose (e.g. "you will join the team building X" -> "build X"). Items should be short (a clause, not a paragraph).
- personal_qualities: personal traits and soft skills wanted in the candidate (e.g. "good collaborator", "structured", "service-minded").
- qualifications: formal and technical requirements (education, experience, technologies, languages, certificates).

Rules: use only what the ad says; do not invent or generalise. Leave out the employer's description of itself, benefits, salary, working conditions, application procedure, deadlines and contact details. Do not repeat the same item in two lists. If the ad has no tasks, return an empty tasks list."""

SCHEMA = {
    "type": "object",
    "properties": {k: {"type": "array", "items": {"type": "string"}} for k in ("tasks", "personal_qualities", "qualifications")},
    "required": ["tasks", "personal_qualities", "qualifications"],
    "additionalProperties": False,
}


def read_jsonl(path):
    return [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []


def sample(per_year, seed):
    import hashlib
    ads = [a for a in read_jsonl(EXTRA) if len(a["text"]) > 600]
    key = lambda a: hashlib.md5(f"{seed}{a['stillingsnummer']}".encode()).hexdigest()
    D.mkdir(parents=True, exist_ok=True)
    with SAMPLE.open("w") as f:
        for y in range(2012, 2019):
            for a in sorted((a for a in ads if a["year"] == y), key=key)[:per_year]:
                f.write(json.dumps(a, ensure_ascii=False) + "\n")


def ad_markdown(text):
    return html_to_markdown(text) if "<" in text and ">" in text else text


async def extract_one(client, sem, ad):
    title = ad.get("stillingstittel") or ""
    content = f"Job title field: {title}\n\n{ad_markdown(ad['text'])}"
    async with sem:
        r = await client.messages.create(
            model=CLAUDE_MODEL, max_tokens=4000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            system=SYSTEM, messages=[{"role": "user", "content": content}],
        )
    if r.stop_reason != "end_turn":
        return {"ad": ad["stillingsnummer"], "error": r.stop_reason}
    out = json.loads(next(b.text for b in r.content if b.type == "text"))
    return {"ad": ad["stillingsnummer"], **out, "tok_in": r.usage.input_tokens, "tok_out": r.usage.output_tokens}


async def extract(limit, concurrency):
    done = {r["ad"] for r in read_jsonl(EXTRACTED)}
    todo = [a for a in read_jsonl(SAMPLE) if a["stillingsnummer"] not in done][: limit or None]
    print(f"{len(done)} done, extracting {len(todo)} ads with {CLAUDE_MODEL}")
    sem, ti, to = asyncio.Semaphore(concurrency), 0, 0
    async with anthropic.AsyncAnthropic() as client:
        with EXTRACTED.open("a") as f:
            for coro in asyncio.as_completed([extract_one(client, sem, a) for a in todo]):
                r = await coro
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                ti, to = ti + r.get("tok_in", 0), to + r.get("tok_out", 0)
    print(f"tokens: {ti/1e6:.2f}M in, {to/1e6:.2f}M out  (~${ti/1e6*4 + to/1e6*20:.2f} at $4/$20 per M)")


async def jev_rate(client, sem, state, questions):
    async with sem:
        for attempt in range(3):
            try:
                r = await client.system_one(state=state, questions=questions, model=JEV_MODEL)
                return r
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(2 ** attempt)


def scores(r, names):
    return {k: round(r.scores[k].score / MAX, 4) for k in names}


async def rate_item(client, sem, ad, kind, i, text):
    if kind == "task":
        r = await jev_rate(client, sem, {"task": text}, TASK_Q)
        return {"ad": ad, "kind": kind, "i": i, "text": text, **scores(r, TASK_Q)}
    r = await jev_rate(client, sem, {"heading": "", "text": text}, DEMAND)
    return {"ad": ad, "kind": kind, "i": i, "text": text, **scores(r, DEMAND)}


async def rate(concurrency):
    done = {(r["ad"], r["kind"], r["i"]) for r in read_jsonl(RATED)}
    jobs = []
    for e in read_jsonl(EXTRACTED):
        if "error" in e:
            continue
        for kind, key in (("task", "tasks"), ("quality", "personal_qualities"), ("qualification", "qualifications")):
            for i, t in enumerate(e[key]):
                if (e["ad"], kind, i) not in done:
                    jobs.append((e["ad"], kind, i, t))
    print(f"{len(done)} done, rating {len(jobs)} items with {JEV_MODEL}")
    sem = asyncio.Semaphore(concurrency)
    async with AsyncTypeSafeClient() as client:
        with RATED.open("a") as f:
            for coro in asyncio.as_completed([rate_item(client, sem, *j) for j in jobs]):
                f.write(json.dumps(await coro, ensure_ascii=False) + "\n")
                f.flush()


async def isco(concurrency):
    done = {(r["id"], r["source"]) for r in read_jsonl(ISCO_RATED)}
    tasks = [t for t in read_jsonl(Path("data/task_skill_scores.jsonl")) if t["id"].startswith("25") and (t["id"], t["source"]) not in done]
    print(f"{len(done)} done, re-rating {len(tasks)} ISCO 25* tasks with {JEV_MODEL}")
    sem = asyncio.Semaphore(concurrency)

    async def one(t):
        r = await jev_rate(client, sem, {"task": t["source"]}, TASK_Q)
        return {"id": t["id"], "source": t["source"], **scores(r, TASK_Q), "prev": {k: t[f"{k}_norm"] for k in TASK_Q}}

    async with AsyncTypeSafeClient() as client:
        with ISCO_RATED.open("a") as f:
            for coro in asyncio.as_completed([one(t) for t in tasks]):
                f.write(json.dumps(await coro, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["sample", "extract", "rate", "isco"])
    p.add_argument("--per-year", type=int, default=45)
    p.add_argument("--seed", default="1")
    p.add_argument("--limit", type=int)
    p.add_argument("--concurrency", type=int, default=8)
    a = p.parse_args()
    if a.stage == "sample":
        sample(a.per_year, a.seed)
    elif a.stage == "extract":
        asyncio.run(extract(a.limit, a.concurrency))
    elif a.stage == "rate":
        asyncio.run(rate(a.concurrency * 2))
    else:
        asyncio.run(isco(a.concurrency * 2))
