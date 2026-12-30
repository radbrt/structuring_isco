"""Aggregate O*NET-style task scores (classify_scores.py) to ISCO-08 unit groups.

Per occupation (all on 0..1, means over the occupation's tasks):
  analytical, social, manual : mean normalized task intensity
  combo_min                  : min(analytical, social)   -- high only if BOTH are high
  combo_prod                 : analytical * social
  mixed_task_share           : share of tasks with analytical >= 0.5 AND social >= 0.5
  analytical_only_share / social_only_share : tasks high on one, low (<0.5) on the other
Rank columns (*_pct) are percentiles across occupations, as in Deming's "above median in
both" approach.
"""
import csv
import json
from collections import defaultdict

THRESH = 0.5

groups = defaultdict(list)
for line in open("data/task_skill_scores.jsonl"):
    r = json.loads(line)
    groups[r["id"][:4]].append(r)

rows = []
for occ, ts in groups.items():
    n = len(ts)
    mean = lambda k: sum(t[f"{k}_norm"] for t in ts) / n
    a, s, m = mean("analytical"), mean("social"), mean("manual")
    hi = lambda t, k: t[f"{k}_norm"] >= THRESH
    rows.append({
        "occupation": occ,
        "n_tasks": n,
        "analytical": a,
        "social": s,
        "manual": m,
        "combo_min": min(a, s),
        "combo_prod": a * s,
        "mixed_task_share": sum(hi(t, "analytical") and hi(t, "social") for t in ts) / n,
        "analytical_only_share": sum(hi(t, "analytical") and not hi(t, "social") for t in ts) / n,
        "social_only_share": sum(hi(t, "social") and not hi(t, "analytical") for t in ts) / n,
    })

for k in ("analytical", "social", "combo_min"):
    order = sorted(r[k] for r in rows)
    for r in rows:
        r[f"{k}_pct"] = sum(v < r[k] for v in order) / len(order)

rows.sort(key=lambda r: -r["combo_min"])
with open("data/occupation_skill_scores_v2.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=rows[0])
    w.writeheader()
    for r in rows:
        w.writerow({k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()})

if __name__ == "__main__":
    print(len(rows), "occupations")
    print("occ   n    A    S    M  min  mixed  A-only S-only")
    for r in rows[:10] + rows[len(rows)//2:len(rows)//2+3] + rows[-5:]:
        print(r["occupation"], f"{r['n_tasks']:>2}", *(f"{r[k]:.2f}" for k in ("analytical", "social", "manual", "combo_min", "mixed_task_share", "analytical_only_share", "social_only_share")))
    import statistics as st
    for k in ("analytical", "social", "manual", "combo_min", "mixed_task_share"):
        v = [r[k] for r in rows]
        print(k, "mean", round(st.mean(v), 2), "sd", round(st.pstdev(v), 2))
    print("corr(A,S):", round(st.correlation([r["analytical"] for r in rows], [r["social"] for r in rows]), 2))
