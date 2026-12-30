"""Transparent descriptive overlap and explicit automation sensitivity analysis."""
import csv
import json
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path

from .core import read_jsonl


def analyze(graph, out, include_proposed_skills=False, scenario=None, annotation_run=None):
    graph, out = Path(graph), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    nodes = {n["id"]: n for n in read_jsonl(graph / "nodes.jsonl")}
    edges = read_jsonl(graph / "edges.jsonl")
    occupations = {id: n for id, n in nodes.items() if n["type"] == "Occupation"}
    tasks = {id: n for id, n in nodes.items() if n["type"] == "TaskOccurrence"}
    owner, concept, skills = {}, {}, defaultdict(set)
    for edge in edges:
        if edge["type"] == "HAS_TASK":
            owner[edge["target"]] = edge["source"]
        elif edge["type"] == "INSTANCE_OF":
            concept[edge["source"]] = edge["target"]
        elif edge["type"] == "REQUIRES_SKILL" and (edge["properties"].get("status") == "accepted" or (include_proposed_skills and edge["properties"].get("status") == "proposed")):
            skills[edge["source"]].add(edge["target"])
    tasksets, skillsets = defaultdict(set), defaultdict(set)
    for task in tasks:
        tasksets[owner[task]].add(concept[task])
        skillsets[owner[task]].update(skills[task])

    def overlaps(sets):
        inverted = defaultdict(set)
        for occupation, items in sets.items():
            for item in items:
                inverted[item].add(occupation)
        shared = defaultdict(set)
        for item, occs in inverted.items():
            for pair in combinations(sorted(occs), 2):
                shared[pair].add(item)
        return [{"occupation_a": a, "occupation_b": b, "shared_count": len(items), "jaccard": len(items) / len(sets[a] | sets[b]), "shared_ids": sorted(items)} for (a, b), items in sorted(shared.items())]

    def csv_output(name, rows, fields):
        with (out / name).open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({k: json.dumps(v) if isinstance(v, (list, dict)) else v for k, v in row.items()})

    overlap_rows = overlaps(tasksets)
    csv_output("task_overlap.csv", overlap_rows, ["occupation_a", "occupation_b", "shared_count", "jaccard", "shared_ids"])
    skill_rows = overlaps(skillsets)
    csv_output("skill_overlap.csv", skill_rows, ["occupation_a", "occupation_b", "shared_count", "jaccard", "shared_ids"])
    # Accepted statements only, with explicit abstention on conflicting assessments.
    annotations = defaultdict(list)
    superseded = {id for n in nodes.values() if n["type"] == "Annotation" and n["properties"]["status"] in {"accepted", "rejected"} and (annotation_run is None or n["properties"]["run_id"] == annotation_run) for id in n["properties"].get("supersedes", [])}
    for n in nodes.values():
        p = n["properties"]
        if n["type"] == "Annotation" and n["id"] not in superseded and p["status"] == "accepted" and (annotation_run is None or p["run_id"] == annotation_run):
            annotations[(p["target_id"], p["attribute_id"])].append(p)
    if annotation_run and (annotation_run not in nodes or nodes[annotation_run]["type"] != "Run"):
        raise ValueError("Unknown annotation run")
    attrs = [n for n in nodes.values() if n["type"] == "Attribute" and n["properties"]["value_kind"] == "boolean"]
    composition = []
    for occ in sorted(occupations):
        occ_tasks = [t for t in tasks if owner[t] == occ]
        for attr in sorted(attrs, key=lambda n: n["id"]):
            values, conflicts = [], 0
            for task in occ_tasks:
                statements = annotations[(task, attr["id"])] or annotations[(concept[task], attr["id"])]
                distinct = {json.dumps([p["value"], p["context"]], sort_keys=True) for p in statements}
                if len(distinct) > 1:
                    conflicts += 1
                elif statements and statements[0]["value"] is not None:
                    values.append(statements[0]["value"])
            composition.append({"occupation_id": occ, "attribute_id": attr["id"], "task_count": len(occ_tasks), "known_count": len(values), "unknown_count": len(occ_tasks) - len(values), "conflict_count": conflicts, "positive_count": sum(values), "positive_share_of_known": sum(values) / len(values) if values else None, "annotation_coverage": len(values) / len(occ_tasks) if occ_tasks else None})
    csv_output("task_composition.csv", composition, ["occupation_id", "attribute_id", "task_count", "known_count", "unknown_count", "conflict_count", "positive_count", "positive_share_of_known", "annotation_coverage"])
    summary = {"occupation_count": len(occupations), "task_count": len(tasks), "occupation_pairs_with_exact_task_overlap": len(overlap_rows), "occupation_pairs_with_skill_overlap": len(skill_rows), "include_proposed_skills": include_proposed_skills, "annotation_run": annotation_run, "notes": ["Overlap uses distinct exact-text task concepts; semantic equivalence needs review.", "Skill Jaccard measures presence of locally defined skills, not time shares or competence.", "Composition uses accepted annotations only; unknown and conflicting values are excluded from the known denominator.", "A listed task is not a time-use observation. Equal task weighting is a sensitivity baseline only."]}
    if scenario:
        spec = json.loads(Path(scenario).read_text())
        fractions = spec["removed_fraction_by_target"]
        for target, value in fractions.items():
            if target not in nodes or nodes[target]["type"] not in {"TaskOccurrence", "TaskConcept", "Skill"}:
                raise ValueError(f"Invalid scenario target: {target}")
            if type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("Removed effort fractions must be finite and in [0, 1]")
        weights = spec.get("task_weights", {})
        if weights and set(weights) != set(tasks):
            raise ValueError("Provide weights for every task occurrence, or omit task_weights for an equal-task baseline")
        if any(type(w) not in {int, float} or not math.isfinite(w) or w < 0 for w in weights.values()):
            raise ValueError("Weights must be finite nonnegative numbers")
        total, removed, residual = defaultdict(float), defaultdict(float), defaultdict(lambda: defaultdict(float))
        matched = set()
        for task in tasks:
            targets = {task, concept[task]} | skills[task]
            matched.update(targets & fractions.keys())
            fraction = max((fractions.get(t, 0) for t in targets), default=0)
            weight = weights.get(task, 1.0)
            total[owner[task]] += weight
            removed[owner[task]] += weight * fraction
            residual[owner[task]][concept[task]] += weight * (1 - fraction)
        exposure = [{"occupation_id": id, "task_count": occupations[id]["properties"]["task_count"], "baseline_weight": total[id], "removed_weight": removed[id], "remaining_weight": total[id] - removed[id], "removed_task_share": removed[id] / total[id] if total[id] else None, "weight_basis": "supplied_task_effort" if weights else "equal_task_occurrence"} for id in sorted(occupations)]
        csv_output("scenario_exposure.csv", exposure, ["occupation_id", "task_count", "baseline_weight", "removed_weight", "remaining_weight", "removed_task_share", "weight_basis"])
        residual_rows = []
        for row in overlap_rows:
            a, b = row["occupation_a"], row["occupation_b"]
            items = residual[a].keys() | residual[b].keys()
            denominator = sum(max(residual[a].get(t, 0), residual[b].get(t, 0)) for t in items)
            numerator = sum(min(residual[a].get(t, 0), residual[b].get(t, 0)) for t in items)
            residual_rows.append({"occupation_a": a, "occupation_b": b, "residual_weighted_jaccard": numerator / denominator if denominator else None})
        csv_output("scenario_task_overlap.csv", residual_rows, ["occupation_a", "occupation_b", "residual_weighted_jaccard"])
        summary["scenario"] = {"name": spec.get("name"), "assumptions": spec.get("assumptions"), "matched_targets": sorted(matched), "unmatched_targets": sorted(fractions.keys() - matched), "weight_basis": "supplied_task_effort" if weights else "equal_task_occurrence", "interpretation": "Removed share of represented task effort under supplied assumptions; not job-loss probability, employment effect, or productivity gain. Multiple selectors combine using the maximum fraction, without double counting."}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary
