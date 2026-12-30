"""Like show_occupations.py, but for the O*NET-style scores (classify_scores.py).

Usage:
    .venv/bin/python -m isco_skills.show_occupations_v2 -n 5 --seed 1
    .venv/bin/python -m isco_skills.show_occupations_v2 2310 2351
    .venv/bin/python -m isco_skills.show_occupations_v2 --top-combo 5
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

scores = {r["occupation"]: r for r in csv.DictReader(open("data/occupation_skill_scores_v2.csv"))}
tasks = defaultdict(list)
for line in open("data/task_skill_scores.jsonl"):
    r = json.loads(line)
    tasks[r["id"][:4]].append(r)

if args.codes:
    codes = args.codes
elif args.top_combo:
    codes = list(scores)[: args.top_combo]  # CSV is sorted by combo_min
else:
    codes = random.Random(args.seed).sample(sorted(scores), args.n)

for code in codes:
    s = scores[code]
    print("=" * 100)
    print(f"{code}  n={s['n_tasks']}  A={s['analytical']} S={s['social']} M={s['manual']}  "
          f"combo_min={s['combo_min']} combo_prod={s['combo_prod']}")
    print(f"      mixed_task_share={s['mixed_task_share']}  A-only={s['analytical_only_share']}  "
          f"S-only={s['social_only_share']}  combo percentile={s['combo_min_pct']}")
    print("-" * 100)
    for t in tasks[code]:
        print(f"{t['id']:<10} A={t['analytical_norm']:.2f} S={t['social_norm']:.2f} M={t['manual_norm']:.2f}")
        print(textwrap.indent(textwrap.fill(t["source"], 90), "           "))
