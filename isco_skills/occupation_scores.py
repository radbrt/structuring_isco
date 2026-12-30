"""Aggregate task-level skill probabilities to ISCO-08 unit groups (4-digit).

Per occupation:
  analytical, social, other : mean task probability (sums to 1)
  combo                     : min(analytical, social); high only if BOTH skill types
                              carry weight, unlike a ratio or difference
  balance                   : 1 - |analytical - social| / (analytical + social)
  mixed_task_share          : share of tasks where both analytical and social >= 0.25
"""
import csv
import json
from collections import defaultdict

groups = defaultdict(list)
for line in open("data/task_skill_types.jsonl"):
    r = json.loads(line)
    groups[r["id"][:4]].append(r["probabilities"])

rows = []
for occ, ps in groups.items():
    n = len(ps)
    a, s, o = (sum(p[k] for p in ps) / n for k in ("analytical", "social", "other"))
    rows.append({
        "occupation": occ,
        "n_tasks": n,
        "analytical": a,
        "social": s,
        "other": o,
        "combo": min(a, s),
        "balance": 1 - abs(a - s) / (a + s) if a + s else 0,
        "mixed_task_share": sum(min(p["analytical"], p["social"]) >= 0.25 for p in ps) / n,
    })
rows.sort(key=lambda r: -r["combo"])

with open("data/occupation_skill_scores.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=rows[0])
    w.writeheader()
    for r in rows:
        w.writerow({k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()})

print(len(rows), "occupations")
for r in rows[:12] + rows[-6:]:
    print(r["occupation"], r["n_tasks"], *(f"{r[k]:.2f}" for k in ("analytical", "social", "other", "combo", "mixed_task_share")))
