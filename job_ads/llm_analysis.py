"""Compare ISCO-08 task descriptions with LLM-extracted tasks from job ads (ISCO 25*)."""
import json
import random
from collections import defaultdict

import numpy as np

D = "data/ads/llm/"
rd = lambda f: [json.loads(l) for l in open(D + f)]
ads = {a["stillingsnummer"]: a for a in rd("sample.jsonl")}
rated = rd("rated.jsonl")
isco = rd("isco_rated.jsonl")
K = ("analytical", "social", "manual")

def stats(rows):
    A, S, M = (np.array([r[k] for r in rows]) for k in K)
    primary = np.stack([A, S, M]).argmax(0)
    return {"A": A.mean(), "S": S.mean(), "M": M.mean(),
            "both>=.5": np.mean((A >= .5) & (S >= .5)),
            "A-only": np.mean((A >= .5) & (S < .5)), "S-only": np.mean((S >= .5) & (A < .5)),
            "primary A": np.mean(primary == 0), "primary S": np.mean(primary == 1), "primary M": np.mean(primary == 2),
            "A>S": np.mean(A > S)}

def fmt(d, ci=None):
    return "  ".join(f"{k} {v:.2f}" + (f" [{ci[k][0]:.2f},{ci[k][1]:.2f}]" if ci and k in ci else "") for k, v in d.items())

def ad_level_boot(by_ad, n=1000, seed=0):
    """Mean of per-ad means, bootstrapped over ads (every ad counts once)."""
    rng = random.Random(seed)
    per_ad = [stats(rows) for rows in by_ad.values()]
    keys = per_ad[0].keys()
    point = {k: np.mean([p[k] for p in per_ad]) for k in keys}
    boots = defaultdict(list)
    for _ in range(n):
        s = [per_ad[rng.randrange(len(per_ad))] for _ in per_ad]
        for k in keys:
            boots[k].append(np.mean([p[k] for p in s]))
    return point, {k: (np.percentile(v, 2.5), np.percentile(v, 97.5)) for k, v in boots.items()}

def group(code_filter):
    by_ad = defaultdict(list)
    for r in rated:
        if r["kind"] == "task" and code_filter(ads[r["ad"]]["yrkeskode"]):
            by_ad[r["ad"]].append(r)
    return by_ad

print("ISCO tasks rated with jev-1.14.0 vs previous model version (same tasks)")
print("  prev  :", "  ".join(f"{k} {np.mean([r['prev'][k] for r in isco]):.2f}" for k in K))
print("  1.14.0:", "  ".join(f"{k} {np.mean([r[k] for r in isco]):.2f}" for k in K))

for label, isco_f, ad_f in (("ALL 25*", lambda i: True, lambda c: True),
                            ("2512 software developers", lambda i: i.startswith("2512"), lambda c: c == "2512"),
                            ("2511 systems analysts/architects", lambda i: i.startswith("2511"), lambda c: c == "2511")):
    it = [r for r in isco if isco_f(r["id"])]
    by_ad = group(ad_f)
    print(f"\n=== {label} ===")
    print(f"ISCO task descriptions (n={len(it)} tasks):\n  ", fmt(stats(it)))
    if by_ad:
        p, ci = ad_level_boot(by_ad)
        n_t = sum(len(v) for v in by_ad.values())
        print(f"Ads, LLM-extracted tasks (n={len(by_ad)} ads, {n_t} tasks; mean of per-ad means, 95% CI over ads):\n  ", fmt(p, ci))

print("\n=== What ads ask of the candidate (all 25*; per-ad means, then mean over ads) ===")
for kind in ("quality", "qualification"):
    by_ad = defaultdict(list)
    for r in rated:
        if r["kind"] == kind:
            by_ad[r["ad"]].append(r)
    soc = [np.mean([r["social_demand"] for r in v]) for v in by_ad.values()]
    ana = [np.mean([r["analytical_demand"] for r in v]) for v in by_ad.values()]
    print(f"{kind:14} ads {len(by_ad):>3}  social_demand {np.mean(soc):.2f}  analytical_demand {np.mean(ana):.2f}")

n = defaultdict(int)
for r in rated:
    n[r["kind"]] += 1
print("\nitems rated:", dict(n))
