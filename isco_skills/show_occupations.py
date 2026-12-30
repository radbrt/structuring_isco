"""Print a sample of occupations with task texts, task probabilities and occupation scores.

Usage:
    .venv/bin/python -m isco_skills.show_occupations                  # 5 random occupations
    .venv/bin/python -m isco_skills.show_occupations -n 10 --seed 1
    .venv/bin/python -m isco_skills.show_occupations 1323 2412        # specific unit groups
    .venv/bin/python -m isco_skills.show_occupations --top-combo 5    # highest combo scores
"""
import argparse
import csv
import json
import random
import textwrap
from collections import defaultdict

p = argparse.ArgumentParser()
p.add_argument("codes", nargs="*")
p.add_argument("-n", type=int, default=5)
p.add_argument("--seed", type=int)
p.add_argument("--top-combo", type=int)
args = p.parse_args()

scores = {r["occupation"]: r for r in csv.DictReader(open("data/occupation_skill_scores.csv"))}
tasks = defaultdict(list)
for line in open("data/task_skill_types.jsonl"):
    r = json.loads(line)
    tasks[r["id"][:4]].append(r)

if args.codes:
    codes = args.codes
elif args.top_combo:
    codes = list(scores)[: args.top_combo]  # CSV is sorted by combo
else:
    codes = random.Random(args.seed).sample(sorted(scores), args.n)

for code in codes:
    s = scores[code]
    print("=" * 100)
    print(
        f"{code}  n={s['n_tasks']}  A={s['analytical']} S={s['social']} O={s['other']}  "
        f"combo={s['combo']}  balance={s['balance']}  mixed_task_share={s['mixed_task_share']}"
    )
    print("-" * 100)
    for t in tasks[code]:
        pr = t["probabilities"]
        print(f"{t['id']:<10} A={pr['analytical']:.2f} S={pr['social']:.2f} O={pr['other']:.2f}  [{t['skill']}]")
        print(textwrap.indent(textwrap.fill(t["source"], 90), "           "))
