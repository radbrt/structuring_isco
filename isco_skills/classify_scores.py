"""O*NET-style task intensity scores with TypeSafe Jev.

Instead of one competing Choice (analytical vs social vs other), each task is rated
independently on three dimensions, so a task can be high on both analytical AND social.

Usage:
    .venv/bin/python -m isco_skills.classify_scores --limit 20
    .venv/bin/python -m isco_skills.classify_scores            # full run, resumable

Output: data/task_skill_scores.jsonl with raw scores (0..3) and normalized (0..1).
"""
import argparse
import asyncio
import json
from pathlib import Path

from isco_skills.classify_tasks import load_tasks  # also loads .env
from typesafe_sdk import AsyncTypeSafeClient, Score

OUT = Path("data/task_skill_scores.jsonl")

QUESTIONS = {
    "analytical": Score(
        instructions=(
            "How much analytical, cognitive or technical reasoning does performing "
            "this occupational task (`task`) require? Ignore any interaction with "
            "people and any physical effort; judge only the thinking involved."
        ),
        criteria=[
            "The task needs no real reasoning: it is physical, repetitive or follows a fixed routine, e.g. carrying goods, sweeping a floor.",
            "The task needs simple judgment or following procedures, e.g. checking items against a list, operating equipment, recording figures.",
            "The task needs substantial analysis or problem solving, e.g. diagnosing faults, drafting plans, interpreting regulations, calculating costs.",
            "The task is mainly expert analysis, research, design or quantitative modelling, e.g. developing theories, designing structures, analysing complex data, programming.",
        ],
    ),
    "social": Score(
        instructions=(
            "How much interaction with other people, and skill in dealing with them, "
            "does performing this occupational task (`task`) require? Ignore the "
            "analytical difficulty and physical effort; judge only the interpersonal "
            "side."
        ),
        criteria=[
            "The task involves no interaction with other people, e.g. cutting stone, operating a machine alone.",
            "The task involves routine or incidental contact with others, e.g. giving simple information, handing over goods, taking an order.",
            "The task requires real interpersonal skill, e.g. advising clients, instructing or supervising a team, handling complaints, coordinating with colleagues.",
            "The task is mainly about people: negotiating, persuading, teaching, caring for or counselling people, leading and motivating staff, resolving conflicts.",
        ],
    ),
    "manual": Score(
        instructions=(
            "How much physical, manual or hands-on operational work does performing "
            "this occupational task (`task`) involve? Ignore the thinking and the "
            "interaction with people."
        ),
        criteria=[
            "The task is purely mental or verbal, e.g. writing a report, giving a lecture.",
            "The task involves some hands-on activity but it is incidental, e.g. using a keyboard, handling documents, demonstrating a technique.",
            "The task involves substantial manual or physical work, e.g. examining or treating a patient, assembling or repairing items, driving a vehicle.",
            "The task is mainly physical or manual labour, e.g. cutting, lifting, digging, harvesting, operating heavy equipment.",
        ],
    ),
}
MAX = 3


async def rate(client, sem, row):
    async with sem:
        resp = await client.system_one(state={"task": row["source"]}, questions=QUESTIONS)
    out = {**row}
    for name in QUESTIONS:
        a = resp.scores[name]
        out[name] = round(a.score, 4)
        out[f"{name}_norm"] = round(a.score / MAX, 4)
        out[f"{name}_confidence"] = round(a.confidence, 3)
    return out


async def main(limit, concurrency):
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
    print(f"{len(tasks)} unique tasks, {len(done)} done, rating {len(todo)}")

    sem = asyncio.Semaphore(concurrency)
    async with AsyncTypeSafeClient() as client:
        with OUT.open("a") as f:
            for coro in asyncio.as_completed([rate(client, sem, t) for t in todo]):
                f.write(json.dumps(await coro, ensure_ascii=False) + "\n")
                f.flush()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int)
    p.add_argument("--concurrency", type=int, default=8)
    a = p.parse_args()
    asyncio.run(main(a.limit, a.concurrency))
