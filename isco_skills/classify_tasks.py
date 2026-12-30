"""Classify ISCO-08 tasks by primary skill type (analytical / social / other) with TypeSafe Jev.

Usage:
    export TYPESAFE_API_KEY=...
    .venv/bin/python -m isco_skills.classify_tasks --limit 20   # smoke test
    .venv/bin/python -m isco_skills.classify_tasks              # full run (resumable)

Output: JSONL with one row per unique (id, source), including the full probability
distribution so that mixed analytical/social tasks can be found downstream.
"""

import argparse
import asyncio
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(".env")

from typesafe_sdk import AsyncTypeSafeClient, Choice

TASKS = Path("legacy/tasks.txt")
OUT = Path("data/task_skill_types.jsonl")

QUESTION = Choice(
    instructions={
        "question": (
            "Which kind of skill is the primary one required to perform this "
            "occupational task (`task`)? Judge what the worker mainly has to be "
            "good at to do the task well."
        ),
    },
    criteria={
        "analytical": {
            "what": (
                "Cognitive, quantitative or technical problem solving: analysing, "
                "calculating, researching, designing, diagnosing, programming, "
                "evaluating data or evidence, planning, interpreting rules."
            ),
            "examples": [
                "analysing financial data",
                "designing a bridge",
                "diagnosing diseases",
            ],
        },
        "social": {
            "what": (
                "Interpersonal interaction: communicating with, persuading, "
                "negotiating with, teaching, caring for, supervising, coordinating "
                "or serving other people."
            ),
            "examples": [
                "negotiating with interest groups",
                "teaching students",
                "supervising and motivating staff",
            ],
        },
        "other": {
            "what": (
                "Primarily manual, physical, operational or routine work, or "
                "anything that is neither mainly analytical nor mainly social."
            ),
            "examples": [
                "operating a machine",
                "harvesting crops",
                "cleaning rooms",
            ],
        },
    },
)


def load_tasks() -> list[dict]:
    seen, tasks = set(), []
    for line in TASKS.read_text().splitlines():
        row = json.loads(line)
        key = (row["id"], row["source"])
        if key not in seen:
            seen.add(key)
            tasks.append(row)
    return tasks


async def classify(client, sem, row):
    async with sem:
        resp = await client.system_one(
            state={"task": row["source"]}, questions={"skill": QUESTION}
        )
    ans = resp.choices["skill"]
    return {
        **row,
        "skill": ans.choice,
        "confidence": ans.confidence,
        "probabilities": dict(ans.probabilities),
    }


async def main(limit: int | None, concurrency: int):
    tasks = load_tasks()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if OUT.exists():
        for line in OUT.read_text().splitlines():
            r = json.loads(line)
            done.add((r["id"], r["source"]))
    todo = [t for t in tasks if (t["id"], t["source"]) not in done]
    if limit:
        todo = todo[:limit]
    print(f"{len(tasks)} unique tasks, {len(done)} done, classifying {len(todo)}")

    sem = asyncio.Semaphore(concurrency)
    async with AsyncTypeSafeClient() as client:
        with OUT.open("a") as f:
            for coro in asyncio.as_completed([classify(client, sem, t) for t in todo]):
                f.write(json.dumps(await coro, ensure_ascii=False) + "\n")
                f.flush()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int)
    p.add_argument("--concurrency", type=int, default=8)
    a = p.parse_args()
    asyncio.run(main(a.limit, a.concurrency))
