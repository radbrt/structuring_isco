"""General-purpose tables and network summaries for an evolving task graph."""
import csv
import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from .core import digest
from .questions import load_graph


class ResearchGraph:
    """Small Python interface; outputs are plain records usable with pandas/networkx."""
    def __init__(self, path):
        self.nodes, self.edges = load_graph(path)
        self.job_tasks = defaultdict(set)
        self.task_jobs = defaultdict(set)
        concept = {e["source"]: e["target"] for e in self.edges if e["type"] == "INSTANCE_OF"}
        self.occurrence_jobs = {}
        for edge in self.edges:
            if edge["type"] == "HAS_TASK":
                job, occurrence = edge["source"], edge["target"]
                self.occurrence_jobs[occurrence] = job
                task = concept[occurrence]
                self.job_tasks[job].add(task)
                self.task_jobs[task].add(job)
        self.occurrence_tasks = concept

    def table(self, target_type):
        types = {"job": "Occupation", "task": "TaskConcept", "task_occurrence": "TaskOccurrence"}
        if target_type not in types:
            raise ValueError("Expected job, task or task_occurrence")
        rows = []
        for id, node in sorted(self.nodes.items()):
            if node["type"] != types[target_type]:
                continue
            props = node["properties"]
            row = {"id": id, **{k: v for k, v in props.items() if k != "research"}}
            row["network_degree"] = len(self.job_tasks[id]) if target_type == "job" else len(self.task_jobs[id]) if target_type == "task" else 1
            for key, item in props.get("research", {}).items():
                row["research." + key] = item["value"]
                for field in ("state", "question_id", "run_id"):
                    row["research." + key + "." + field] = item[field]
            rows.append(row)
        return rows

    def neighbors(self, id):
        if id not in self.nodes:
            raise ValueError("Unknown node")
        if self.nodes[id]["type"] not in {"Occupation", "TaskConcept"}:
            raise ValueError("Neighbors in the research network require a job or shared task")
        return sorted(self.job_tasks[id] if self.nodes[id]["type"] == "Occupation" else self.task_jobs[id])

    def equivalent_jobs(self):
        """Identical nonempty task sets are equivalent under the project assumption."""
        groups = defaultdict(list)
        for id, node in self.nodes.items():
            if node["type"] == "Occupation" and self.job_tasks[id]:
                groups[tuple(sorted(self.job_tasks[id]))].append(id)
        return [{"task_set_id": "taskset:" + digest(json.dumps(tasks))[:24], "task_ids": list(tasks), "job_ids": sorted(jobs), "job_count": len(jobs)} for tasks, jobs in sorted(groups.items()) if len(jobs) > 1]

    def components(self):
        remaining = {id for id, n in self.nodes.items() if n["type"] in {"Occupation", "TaskConcept"}}
        components = []
        while remaining:
            start = min(remaining)
            pending, members = [start], set()
            remaining.remove(start)
            while pending:
                id = pending.pop()
                members.add(id)
                for neighbor in self.neighbors(id):
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        pending.append(neighbor)
            jobs = sorted(id for id in members if self.nodes[id]["type"] == "Occupation")
            tasks = sorted(members - set(jobs))
            components.append({"component_id": "component:" + digest(json.dumps(sorted(members)))[:16], "job_count": len(jobs), "task_count": len(tasks), "job_ids": jobs, "task_ids": tasks})
        return sorted(components, key=lambda c: (-c["job_count"], c["component_id"]))


def describe(values, schema):
    result = {"known_count": len(values)}
    if schema["type"] in {"boolean", "categorical"}:
        result["counts"] = dict(sorted(Counter(v if isinstance(v, str) else json.dumps(v) for v in values).items()))
    elif values:
        result.update(minimum=min(values), maximum=max(values), mean=statistics.mean(values), median=statistics.median(values))
    return result


def write_csv(path, rows, fields=None):
    fields = fields or sorted({key for row in rows for key in row}) or ["id"]
    with Path(path).open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()})


def explore(graph, out):
    graph = ResearchGraph(graph)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for target in ("job", "task", "task_occurrence"):
        write_csv(out / (target + "s.csv"), graph.table(target))
    components, equivalent = graph.components(), graph.equivalent_jobs()
    write_csv(out / "components.csv", components, ["component_id", "job_count", "task_count", "job_ids", "task_ids"])
    write_csv(out / "equivalent_jobs.csv", equivalent, ["task_set_id", "job_count", "job_ids", "task_ids"])
    property_groups = defaultdict(list)
    for node in graph.nodes.values():
        for key, p in node["properties"].get("research", {}).items():
            property_groups[(key, p["question_id"], p["run_id"])].append(p)
    distributions = []
    for (key, question_id, run_id), items in sorted(property_groups.items()):
        q = graph.nodes[question_id]["properties"]
        states = Counter(p["state"] for p in items)
        values = [p["value"] for p in items if p["state"] == "answered"]
        distributions.append({"property_key": key, "question_id": question_id, "run_id": run_id, "target_type": q["target_type"], "node_count": len(items), "states": dict(states), **describe(values, q["answer_schema"])})
    (out / "property_distributions.json").write_text(json.dumps(distributions, indent=2, ensure_ascii=False) + "\n")
    # Summarize any question on tasks by job. Shared tasks count once; occurrence
    # questions count source statements. Different questions/runs stay separate.
    aggregates = defaultdict(list)
    for id, node in graph.nodes.items():
        if node["type"] not in {"TaskConcept", "TaskOccurrence"}:
            continue
        jobs = graph.task_jobs[id] if node["type"] == "TaskConcept" else {graph.occurrence_jobs[id]}
        for key, p in node["properties"].get("research", {}).items():
            for job in jobs:
                aggregates[(job, key, p["question_id"], p["run_id"])].append(p)
    rows = []
    for (job, key, question_id, run_id), items in sorted(aggregates.items()):
        q = graph.nodes[question_id]["properties"]
        values = [p["value"] for p in items if p["state"] == "answered"]
        rows.append({"job_id": job, "property_key": key, "question_id": question_id, "run_id": run_id, "task_count": len(items), "states": dict(Counter(p["state"] for p in items)), **describe(values, q["answer_schema"])})
    write_csv(out / "job_task_properties.csv", rows, ["job_id", "property_key", "question_id", "run_id", "task_count", "states", "known_count", "counts", "minimum", "maximum", "mean", "median"])
    jobs_without_tasks = sorted(n["id"] for n in graph.nodes.values() if n["type"] == "Occupation" and not graph.job_tasks[n["id"]])
    summary = {"framework_version": "2", "job_count": len(graph.table("job")), "task_count": len(graph.table("task")), "task_occurrence_count": len(graph.table("task_occurrence")), "job_task_link_count": sum(map(len, graph.job_tasks.values())), "component_count": len(components), "equivalent_job_groups": len(equivalent), "jobs_without_task_lists": jobs_without_tasks, "question_count": sum(n["type"] == "Question" for n in graph.nodes.values()), "answer_count": sum(n["type"] == "Answer" for n in graph.nodes.values()), "materialized_properties": len(distributions), "equivalence_assumption": "Jobs with identical nonempty sets of represented tasks are equivalent. Missing task lists do not establish equivalence.", "task_identity": "Current shared tasks use normalized source text; semantic task refinement can change the research graph."}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary
