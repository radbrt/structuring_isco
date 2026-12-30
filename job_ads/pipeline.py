"""Pilot pipeline: NAV job ads (2012-2018, ISCO-08) -> segments -> Jev judgments.

Stages (all resumable, outputs in data/ads/):
  sample    stratified random sample of ads            -> sample.jsonl
  segment   HTML -> markdown -> segments w/ heading    -> segments.jsonl
  rate      Jev: section type + task-style A/S/M + demanded-skill A/S  -> rated.jsonl

Usage:
    .venv/bin/python -m job_ads.pipeline sample --per-year 50 --seed 1
    .venv/bin/python -m job_ads.pipeline add --codes 25 --cap 1500   # ads of all codes starting with 25 (max 1500/code) -> sample_extra.jsonl
    .venv/bin/python -m job_ads.pipeline segment
    .venv/bin/python -m job_ads.pipeline rate [--limit N]
"""
import argparse
import asyncio
import json
import re
import subprocess
from pathlib import Path

from dotenv import load_dotenv
from isco_skills.classify_scores import QUESTIONS as TASK_Q
from typesafe_sdk import AsyncTypeSafeClient, Choice, Score
from structured_html_markdown import html_to_markdown

load_dotenv(".env")

D = Path("data/ads")
PARQUET = D / "ads_2012_2018.parquet"
SAMPLE, SEGMENTS, RATED = D / "sample.jsonl", D / "segments.jsonl", D / "rated.jsonl"
EXTRA = D / "sample_extra.jsonl"  # all ads of chosen occupation codes (see `add`)


def read_ads():
    """Random sample plus any extra occupation-targeted ads, de-duplicated."""
    seen, out = set(), []
    for path in (SAMPLE, EXTRA):
        if path.exists():
            for line in path.read_text().splitlines():
                ad = json.loads(line)
                if ad["stillingsnummer"] not in seen:
                    seen.add(ad["stillingsnummer"])
                    out.append(ad)
    return out
MAX = 3


def sample(per_year, seed):
    sql = f"""
    SELECT stillingsnummer, year, yrkeskode, stillingstittel, text FROM (
      SELECT *, row_number() OVER (PARTITION BY year ORDER BY hash(stillingsnummer || '{seed}')) rn
      FROM '{PARQUET}' WHERE length(text) > 200 AND yrkeskode <> '0'
    ) WHERE rn <= {per_year} ORDER BY year, rn"""
    out = subprocess.run(["duckdb", "-json", "-c", sql], capture_output=True, text=True, check=True).stdout
    with SAMPLE.open("w") as f:
        for r in json.loads(out):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def add(prefixes, cap_per_code):
    """Add ads of all occupation codes starting with any prefix to sample_extra.jsonl.

    Codes with more than `cap_per_code` ads get a random sample of that size (ranked by
    a hash, so a larger cap contains the smaller sample). Not stratified by year.
    """
    cond = " OR ".join(f"yrkeskode LIKE '{p}%'" for p in prefixes)
    cap = f"WHERE rn <= {cap_per_code}" if cap_per_code else ""
    sql = f"""
    SELECT stillingsnummer, year, yrkeskode, stillingstittel, text FROM (
      SELECT *, row_number() OVER (PARTITION BY yrkeskode ORDER BY
             hash(stillingsnummer)) rn
      FROM '{PARQUET}' WHERE ({cond}) AND length(text) > 200
    ) {cap} ORDER BY yrkeskode, year, stillingsnummer"""
    out = subprocess.run(["duckdb", "-json", "-c", sql], capture_output=True, text=True, check=True).stdout
    with EXTRA.open("w") as f:
        for r in json.loads(out):
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


_HEADING = re.compile(r"^(#+\s|\*\*[^*]{2,80}\*\*:?$)")


def clean(line):
    line = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", line)          # links
    line = re.sub(r"^\s*(?:[-*•]\s+|\d+[.)]\s+|#+\s*)", "", line)  # bullets / headings
    return re.sub(r"[*_`]+", "", line).strip()


def segments(text):
    md = html_to_markdown(text) if "<" in text and ">" in text else text
    heading, out = "", []
    for raw in md.splitlines():
        line = clean(raw)
        if not line:
            continue
        is_heading = bool(_HEADING.match(raw.strip())) or (line.endswith(":") and len(line.split()) <= 8)
        if is_heading:
            heading = line.rstrip(":")
            continue
        if len(line.split()) >= 2:
            out.append({"heading": heading, "text": line[:1200]})
    return out


def segment():
    with SEGMENTS.open("w") as f:
        for ad in read_ads():
            for i, s in enumerate(segments(ad["text"])):
                f.write(json.dumps({"ad": ad["stillingsnummer"], "i": i, **s}, ensure_ascii=False) + "\n")


SECTION = Choice(
    instructions=(
        "In a Norwegian job advertisement, what kind of content is this line (`text`)? "
        "`heading` is the nearest preceding heading, possibly empty."
    ),
    criteria={
        "duties": "What the employee will do: work tasks, responsibilities, areas of responsibility.",
        "requirements": "Formal requirements: education, authorisation, certificates, years of experience, languages, driving licence.",
        "personal_traits": "Personal qualities and soft skills wanted in the candidate, e.g. 'service-minded', 'good collaborator', 'structured'.",
        "employer": "Description of the employer, its business, size, values or the team.",
        "offer": "What the employer offers: pay, benefits, working hours, position size, working environment, start date.",
        "application": "How to apply, deadline, contact persons, references to attachments, practical information about the posting.",
        "other": "Anything else, boilerplate, or text that fits none of the above.",
    },
)


def _retarget(q):
    return Score(instructions=q.instructions.replace("(`task`)", "(`text`)"), criteria=q.criteria)


DEMAND = {
    "social_demand": Score(
        instructions=(
            "How much social or interpersonal skill does this line (`text`) from a job advertisement "
            "demand of the candidate? Count both stated tasks involving people and stated personal qualities "
            "about dealing with people."
        ),
        criteria=[
            "Nothing about dealing with people is asked for.",
            "A passing or generic mention, e.g. 'service-minded', 'contact with customers'.",
            "A clear demand, e.g. 'good collaboration skills', 'advise customers', 'guide colleagues'.",
            "A central demand: communication, leadership of people, negotiation, teaching, care or counselling are the core of what is asked.",
        ],
    ),
    "analytical_demand": Score(
        instructions=(
            "How much analytical, cognitive or technical skill does this line (`text`) from a job advertisement "
            "demand of the candidate? Count stated tasks and qualifications involving reasoning, analysis, "
            "problem solving or technical expertise."
        ),
        criteria=[
            "No reasoning or expertise is asked for.",
            "A passing or generic mention, e.g. 'structured', 'follow procedures'.",
            "A clear demand, e.g. 'analytical skills', 'solve technical problems', 'relevant degree'.",
            "A central demand: research, expert analysis, design, modelling, programming or advanced technical expertise.",
        ],
    ),
}


async def rate_one(client, sem, seg):
    state = {"heading": seg["heading"], "text": seg["text"]}
    qs = {"section": SECTION, **{k: _retarget(v) for k, v in TASK_Q.items()}, **DEMAND}
    async with sem:
        for attempt in range(3):
            try:
                r = await client.system_one(state=state, questions=qs)
                break
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(2 ** attempt)
    out = {**seg, "section": r.choices["section"].choice,
           "section_p": round(r.choices["section"].confidence, 3),
           "tok_in": r.usage.input_tokens, "tok_out": r.usage.output_tokens}
    for k in [*TASK_Q, *DEMAND]:
        out[k] = round(r.scores[k].score / MAX, 4)
    return out


async def rate(limit, concurrency):
    done = set()
    if RATED.exists():
        done = {(r["ad"], r["i"]) for r in map(json.loads, RATED.read_text().splitlines())}
    todo = [s for s in map(json.loads, SEGMENTS.read_text().splitlines()) if (s["ad"], s["i"]) not in done]
    if limit:
        todo = todo[:limit]
    print(f"{len(done)} done, rating {len(todo)} segments")
    sem = asyncio.Semaphore(concurrency)
    tok_in = tok_out = n = 0
    async with AsyncTypeSafeClient() as client:
        with RATED.open("a") as f:
            for coro in asyncio.as_completed([rate_one(client, sem, s) for s in todo]):
                out = await coro
                f.write(json.dumps(out, ensure_ascii=False) + "\n")
                f.flush()
                tok_in, tok_out, n = tok_in + out["tok_in"], tok_out + out["tok_out"], n + 1
                if n % 2000 == 0:
                    print(f"{n}/{len(todo)} segments, {tok_in/1e6:.1f}M tokens in, {tok_out/1e6:.1f}M out", flush=True)
    print(f"done: {n} segments, {tok_in/1e6:.2f}M tokens in, {tok_out/1e6:.2f}M out")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["sample", "add", "segment", "rate"])
    p.add_argument("--codes", nargs="*", default=[], help="code prefixes, e.g. 25 or 2512")
    p.add_argument("--cap", type=int, default=0, help="max ads per code for `add` (0 = all)")
    p.add_argument("--per-year", type=int, default=50)
    p.add_argument("--seed", default="1")
    p.add_argument("--limit", type=int)
    p.add_argument("--concurrency", type=int, default=16)
    a = p.parse_args()
    if a.stage == "sample":
        sample(a.per_year, a.seed)
    elif a.stage == "add":
        add(a.codes, a.cap)
    elif a.stage == "segment":
        segment()
    else:
        asyncio.run(rate(a.limit, a.concurrency))
