"""Pilot analysis: ad-derived skill profiles vs the ISCO-08 description-based profiles."""
import csv
import json
import statistics as st
from collections import defaultdict

D = "data/ads/"
import os
ads = {r["stillingsnummer"]: r for f in ("sample.jsonl", "sample_extra.jsonl") if os.path.exists(D + f)
       for r in map(json.loads, open(D + f))}
isco = {r["occupation"]: r for r in csv.DictReader(open("data/occupation_skill_scores_v2.csv"))}
by_ad = defaultdict(list)
for r in map(json.loads, open(D + "rated.jsonl")):
    by_ad[r["ad"]].append(r)

mean = lambda xs: sum(xs) / len(xs) if xs else None
rows = []
for ad, segs in by_ad.items():
    a = ads[ad]
    duties = [s for s in segs if s["section"] == "duties"]
    traits = [s for s in segs if s["section"] == "personal_traits"]
    reqs = [s for s in segs if s["section"] == "requirements"]
    row = {"ad": ad, "year": a["year"], "code": a["yrkeskode"], "n_seg": len(segs),
           "n_duties": len(duties), "n_traits": len(traits), "n_reqs": len(reqs),
           "A": mean([s["analytical"] for s in duties]), "S": mean([s["social"] for s in duties]),
           "M": mean([s["manual"] for s in duties]),
           "mixed_share": mean([s["analytical"] >= .5 and s["social"] >= .5 for s in duties]),
           "trait_social": mean([s["social_demand"] >= .5 for s in traits]),
           "req_analytical": mean([s["analytical_demand"] >= .5 for s in reqs])}
    if a["yrkeskode"] in isco:
        i = isco[a["yrkeskode"]]
        row.update(iA=float(i["analytical"]), iS=float(i["social"]), iM=float(i["manual"]))
    rows.append(row)

def avg(rs, k):
    v = [r[k] for r in rs if r.get(k) is not None]
    return f"{mean(v):.2f}" if v else "  - "

print("== Structure drift by year (mean per ad) ==")
print("year  ads  segs duties traits reqs | duty:A    S    M  mixed | trait_social req_analytical")
for y in sorted({r["year"] for r in rows}):
    rs = [r for r in rows if r["year"] == y]
    print(y, f"{len(rs):>4} {avg(rs,'n_seg'):>5} {avg(rs,'n_duties'):>5} {avg(rs,'n_traits'):>5} {avg(rs,'n_reqs'):>5} |",
          *(avg(rs, k) for k in ("A", "S", "M", "mixed_share")), "|", avg(rs, "trait_social"), "   ", avg(rs, "req_analytical"))

print("\n== Ads vs ISCO description profile (ads with >=1 duty segment, matched code) ==")
m = [r for r in rows if r["A"] is not None and "iA" in r]
print("n ads:", len(m))
for ad_k, is_k in (("A", "iA"), ("S", "iS"), ("M", "iM")):
    print(f"corr(ad {ad_k}, ISCO {is_k}) = {st.correlation([r[ad_k] for r in m], [r[is_k] for r in m]):.2f}   "
          f"mean ad {mean([r[ad_k] for r in m]):.2f} vs ISCO {mean([r[is_k] for r in m]):.2f}")

print("\n== By ISCO major group (1 digit) ==")
print("grp  n   adA  adS  adM | isA  isS  isM | trait_social")
for g in sorted({r["code"][0] for r in m}):
    rs = [r for r in m if r["code"][0] == g]
    print(g, f"{len(rs):>3}", *(avg(rs, k) for k in ("A", "S", "M")), "|", *(avg(rs, k) for k in ("iA", "iS", "iM")), "|", avg(rs, "trait_social"))
