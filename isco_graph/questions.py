"""Research questions, typed answers and reproducible node-property projections."""
import json
import math
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from .core import digest, export, read_jsonl, validate, write_jsonl

TARGET_TYPES = {"job": "Occupation", "task": "TaskConcept", "task_occurrence": "TaskOccurrence"}
ANSWER_TYPES = {"boolean", "categorical", "number", "integer", "score", "probability"}


def load_graph(path):
    path = Path(path)
    return {n["id"]: n for n in read_jsonl(path / "nodes.jsonl")}, read_jsonl(path / "edges.jsonl")


def save_graph(path, nodes, edges):
    path = Path(path)
    rows = sorted(nodes.values(), key=lambda n: n["id"])
    edges = sorted(edges, key=lambda e: e["id"])
    errors = validate(rows, edges)
    if errors:
        raise ValueError(errors)
    write_jsonl(path / "nodes.jsonl", rows)
    write_jsonl(path / "edges.jsonl", edges)
    export(path, rows, edges)
    manifest = json.loads((path / "manifest.json").read_text())
    manifest["node_counts"] = dict(sorted(Counter(n["type"] for n in rows).items()))
    manifest["edge_counts"] = dict(sorted(Counter(e["type"] for e in edges).items()))
    manifest["enrichment_runs"] = sorted(n["id"] for n in rows if n["type"] == "Run" and n["properties"].get("question_id"))
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def question_errors(spec):
    required = {"id", "version", "property_key", "target_type", "question", "answer_schema"}
    if not isinstance(spec, dict) or required - spec.keys():
        return ["Question requires id, version, property_key, target_type, question, answer_schema"]
    errors = []
    if any(not isinstance(spec[k], str) or not spec[k].strip() for k in required - {"answer_schema"}):
        return ["Question identifiers, version, type and question text must be nonempty strings"]
    if not spec["id"].startswith("question:"):
        errors.append("Question ID must start with question:")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", spec["property_key"]):
        errors.append("property_key must be a lowercase identifier")
    if spec["target_type"] not in TARGET_TYPES:
        errors.append("target_type must be job, task or task_occurrence")
    schema = spec["answer_schema"]
    if not isinstance(schema, dict) or schema.get("type") not in ANSWER_TYPES:
        return errors + ["Unsupported answer schema"]
    kind = schema["type"]
    if kind == "categorical":
        categories = schema.get("categories")
        if not isinstance(categories, list) or not categories or not all(isinstance(v, str) and v for v in categories) or len(set(categories)) != len(categories):
            errors.append("Categorical questions require unique nonempty string categories")
    for key in ("minimum", "maximum"):
        if key in schema and (type(schema[key]) not in {int, float} or not math.isfinite(schema[key])):
            errors.append("Schema bounds must be finite numbers")
    if not errors and schema.get("minimum", -math.inf) > schema.get("maximum", math.inf):
        errors.append("Minimum exceeds maximum")
    if kind in {"score", "probability"} and not {"minimum", "maximum"} <= schema.keys():
        errors.append("Scores and probabilities require explicit bounds")
    if kind == "probability" and (schema.get("minimum") != 0 or schema.get("maximum") != 1):
        errors.append("Probability bounds must be 0 and 1")
    if not isinstance(spec.get("context", {}), dict):
        errors.append("Question context must be an object")
    return errors


def value_errors(value, schema):
    if value is None:
        return []
    kind = schema["type"]
    if kind == "boolean":
        return [] if type(value) is bool else ["Expected boolean or null"]
    if kind == "categorical":
        return [] if isinstance(value, str) and value in schema["categories"] else ["Value is outside defined categories"]
    if type(value) not in {int, float} or not math.isfinite(value):
        return ["Expected finite number or null"]
    if kind == "integer" and type(value) is not int:
        return ["Expected integer"]
    if not schema.get("minimum", -math.inf) <= value <= schema.get("maximum", math.inf):
        return ["Answer is outside declared bounds"]
    return []


def register_question(graph, spec):
    if not isinstance(spec, dict):
        spec = json.loads(Path(spec).read_text())
    errors = question_errors(spec)
    if errors:
        raise ValueError(errors)
    nodes, edges = load_graph(graph)
    question = {"id": spec["id"], "type": "Question", "properties": {k: v for k, v in spec.items() if k != "id"}}
    if question["id"] in nodes and nodes[question["id"]] != question:
        raise ValueError("Question definitions are immutable: use a new ID/version")
    nodes[question["id"]] = question
    save_graph(graph, nodes, edges)
    directory = Path(graph) / "question_definitions"
    directory.mkdir(exist_ok=True)
    (directory / (digest(json.dumps(spec, sort_keys=True)) + ".json")).write_text(json.dumps(spec, indent=2) + "\n")
    return question["id"]


def records_for_question(nodes, edges, question_id):
    question = nodes.get(question_id)
    if not question or question["type"] != "Question":
        raise ValueError("Unknown question")
    spec = question["properties"]
    target_type = TARGET_TYPES[spec["target_type"]]
    owners, activities, occurrences = {}, {}, defaultdict(list)
    for edge in edges:
        if edge["type"] == "HAS_TASK":
            owners[edge["target"]] = edge["source"]
        if edge["type"] == "INSTANCE_OF":
            activities[edge["source"]] = edge["target"]
            occurrences[edge["target"]].append(edge["source"])
    job_tasks = defaultdict(list)
    for task, job in owners.items():
        p = nodes[task]["properties"]
        job_tasks[job].append({"id": task, "task_id": activities[task], "text": p["text"]})
    records = []
    for id, node in sorted(nodes.items()):
        if node["type"] != target_type:
            continue
        p = {k: v for k, v in node["properties"].items() if k != "research"}
        record = {"target_id": id, "target_type": spec["target_type"], "node": p}
        if target_type == "Occupation":
            record["tasks"] = sorted(job_tasks[id], key=lambda t: t["id"])
        else:
            task_ids = [id] if target_type == "TaskOccurrence" else occurrences[id]
            jobs = sorted({owners[t] for t in task_ids})
            record["jobs"] = [{"id": j, "code": nodes[j]["properties"]["code"], "title": nodes[j]["properties"]["title"], "description": nodes[j]["properties"]["description"]} for j in jobs]
        # Include question/schema/context and graph neighborhood, excluding derived properties.
        record["input_sha256"] = digest(json.dumps([question, record], sort_keys=True, ensure_ascii=False))
        records.append(record)
    return records


def make_queue(graph, question_id, out, run_id=None, limit=None):
    nodes, edges = load_graph(graph)
    records = records_for_question(nodes, edges, question_id)
    if run_id:
        run = nodes.get(run_id)
        if run and (run["type"] != "Run" or run["properties"].get("question_id") != question_id):
            raise ValueError("Run belongs to another question")
        done = {n["properties"]["target_id"] for n in nodes.values() if n["type"] == "Answer" and n["properties"]["run_id"] == run_id}
        records = [r for r in records if r["target_id"] not in done]
    if limit is not None:
        if limit < 0:
            raise ValueError("Limit must be nonnegative")
        records = records[:limit]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    question = {"id": question_id, **nodes[question_id]["properties"]}
    (out / "question.json").write_text(json.dumps(question, indent=2) + "\n")
    write_jsonl(out / "requests.jsonl", [{"question": question, **r} for r in records])
    template = {"question_id": question_id, "run": {"id": run_id or "run:replace-with-your-run-id", "method": "human", "created_at": "REPLACE_WITH_TIMESTAMP", "annotator": "REPLACE_WITH_ANNOTATOR", "prompt_version": question["version"]}, "answers": [{"target_id": r["target_id"], "input_sha256": r["input_sha256"], "value": None, "status": "proposed", "confidence": None, "evidence": []} for r in records]}
    (out / "answer_template.json").write_text(json.dumps(template, indent=2) + "\n")
    return len(records)


def answer_errors(p, nodes):
    required = {"question_id", "target_id", "run_id", "value", "input_sha256", "status", "confidence", "evidence"}
    if required - p.keys():
        return ["Missing answer fields"]
    if any(not isinstance(p[k], str) for k in ("question_id", "target_id", "run_id", "input_sha256", "status")):
        return ["Answer references and status must be strings"]
    question, target, run = (nodes.get(p[k]) for k in ("question_id", "target_id", "run_id"))
    if not question or question["type"] != "Question":
        return ["Unknown question"]
    errors = value_errors(p["value"], question["properties"]["answer_schema"])
    if not target or target["type"] != TARGET_TYPES[question["properties"]["target_type"]]:
        errors.append("Target is not of the question's node type")
    if not run or run["type"] != "Run" or run["properties"].get("question_id") != p["question_id"]:
        errors.append("Run is not linked to this question")
    if p["status"] not in {"proposed", "accepted", "rejected"}:
        errors.append("Invalid answer status")
    if p["status"] in {"accepted", "rejected"} and not p.get("reviewer"):
        errors.append("Reviewed answers require a reviewer")
    if p["confidence"] is not None and (type(p["confidence"]) not in {int, float} or not math.isfinite(p["confidence"]) or not 0 <= p["confidence"] <= 1):
        errors.append("Confidence must be null or in [0,1]")
    if not isinstance(p["evidence"], list) or not all(isinstance(v, str) for v in p["evidence"]):
        errors.append("Evidence must be a list of strings")
    return errors


def validate_research(nodes, edges):
    errors, links = [], defaultdict(lambda: defaultdict(list))
    for edge in edges:
        if edge["type"] in {"ANSWERS", "ABOUT", "PRODUCED_BY"}:
            links[edge["source"]][edge["type"]].append(edge["target"])
            if nodes.get(edge["source"], {}).get("type") != "Answer":
                errors.append("Research answer edges must start at an Answer")
    for n in nodes.values():
        if n["type"] == "Question":
            errors.extend(question_errors({"id": n["id"], **n["properties"]}))
        elif n["type"] == "Answer":
            errors.extend(answer_errors(n["properties"], nodes))
            for relation, field in [("ANSWERS", "question_id"), ("ABOUT", "target_id"), ("PRODUCED_BY", "run_id")]:
                if links[n["id"]][relation] != [n["properties"].get(field)]:
                    errors.append("Answer relationship disagrees with " + field)
        for key, projection in n["properties"].get("research", {}).items():
            q = nodes.get(projection.get("question_id"))
            if not q or q["type"] != "Question" or q["properties"]["property_key"] != key:
                errors.append("Invalid materialized question reference")
                continue
            run = nodes.get(projection.get("run_id"))
            if not run or run["type"] != "Run" or run["properties"].get("question_id") != q["id"]:
                errors.append("Invalid materialized run reference")
            if n["type"] != TARGET_TYPES[q["properties"]["target_type"]]:
                errors.append("Projected property has incorrect target type")
            if projection.get("state") not in {"answered", "unknown", "missing", "conflict"}:
                errors.append("Invalid projected answer state")
            elif projection["state"] == "answered":
                errors.extend(value_errors(projection.get("value"), q["properties"]["answer_schema"]))
            elif projection.get("value") is not None:
                errors.append("Unresolved projections must have null values")
            for id in projection.get("answer_ids", []):
                answer = nodes.get(id)
                if not answer or answer["type"] != "Answer" or any(answer["properties"].get(field) != expected for field, expected in [("question_id", q["id"]), ("run_id", projection.get("run_id")), ("target_id", n["id"])]):
                    errors.append("Invalid projected answer reference")
    return errors


def project(nodes, question_id, run_id, statuses=("proposed", "accepted")):
    question = nodes[question_id]["properties"]
    if run_id not in nodes or nodes[run_id]["properties"].get("question_id") != question_id:
        raise ValueError("Unknown run for question")
    by_target = defaultdict(list)
    for n in nodes.values():
        if n["type"] == "Answer" and n["properties"]["question_id"] == question_id and n["properties"]["run_id"] == run_id and n["properties"]["status"] in statuses:
            by_target[n["properties"]["target_id"]].append(n)
    counts = Counter()
    for node in nodes.values():
        if node["type"] != TARGET_TYPES[question["target_type"]]:
            continue
        answers = by_target[node["id"]]
        values = {json.dumps(a["properties"]["value"], sort_keys=True) for a in answers}
        state = "missing" if not answers else "conflict" if len(values) > 1 else "unknown" if answers[0]["properties"]["value"] is None else "answered"
        value = answers[0]["properties"]["value"] if state == "answered" else None
        node["properties"].setdefault("research", {})[question["property_key"]] = {"value": value, "state": state, "question_id": question_id, "run_id": run_id, "answer_ids": sorted(a["id"] for a in answers), "statuses": sorted(set(statuses))}
        counts[state] += 1
    return dict(counts)


def apply_answers(graph, question_id, run_id, statuses=("proposed", "accepted")):
    if not statuses or set(statuses) - {"proposed", "accepted"}:
        raise ValueError("Select proposed and/or accepted answers")
    nodes, edges = load_graph(graph)
    if question_id not in nodes or nodes[question_id]["type"] != "Question":
        raise ValueError("Unknown question")
    counts = project(nodes, question_id, run_id, statuses)
    save_graph(graph, nodes, edges)
    return counts


def import_answers(graph, batch, require_complete=False):
    if not isinstance(batch, dict):
        batch = json.loads(Path(batch).read_text())
    nodes, edges = load_graph(graph)
    question_id = batch["question_id"]
    records = {r["target_id"]: r for r in records_for_question(nodes, edges, question_id)}
    run = batch["run"]
    if any(not isinstance(run.get(k), str) or not run[k].strip() for k in ("id", "method", "created_at", "annotator", "prompt_version")):
        raise ValueError("Run requires nonempty id, method, created_at, annotator and prompt_version")
    if run["method"] == "ai" and not run.get("model"):
        raise ValueError("AI runs must record their model")
    run_node = {"id": run["id"], "type": "Run", "properties": {**{k: v for k, v in run.items() if k != "id"}, "question_id": question_id}}
    if run_node["id"] in nodes and nodes[run_node["id"]] != run_node:
        raise ValueError("Run metadata is immutable")
    nodes[run_node["id"]] = run_node
    if not isinstance(batch["answers"], list):
        raise ValueError("answers must be a list")
    seen = set()
    edge_ids = {e['id'] for e in edges}
    for row in batch["answers"]:
        props = {"status": "proposed", "confidence": None, "evidence": [], **row, "question_id": question_id, "run_id": run["id"]}
        errors = answer_errors(props, nodes)
        if errors:
            raise ValueError(errors)
        target = props["target_id"]
        if target in seen:
            raise ValueError("A batch can contain only one answer per target")
        seen.add(target)
        if target not in records or props["input_sha256"] != records[target]["input_sha256"]:
            raise ValueError("Stale or incorrect question input hash")
        id = "answer:" + digest(json.dumps(props, sort_keys=True))[:24]
        answer = {"id": id, "type": "Answer", "properties": props}
        if id in nodes and nodes[id] != answer:
            raise ValueError("Answer ID collision")
        nodes[id] = answer
        for relation, destination in [("ANSWERS", question_id), ("ABOUT", target), ("PRODUCED_BY", run["id"])]:
            edge_id = "edge:" + digest(json.dumps([id, relation, destination]))[:24]
            if edge_id not in edge_ids:
                edges.append({"id": edge_id, "source": id, "type": relation, "target": destination, "properties": {}})
                edge_ids.add(edge_id)
    if require_complete:
        answered = {n["properties"]["target_id"] for n in nodes.values() if n["type"] == "Answer" and n["properties"]["run_id"] == run["id"]}
        if answered != set(records):
            raise ValueError(f"Incomplete run: {len(answered)} of {len(records)} targets answered")
    counts = project(nodes, question_id, run["id"])
    save_graph(graph, nodes, edges)
    directory = Path(graph) / "answer_batches"
    directory.mkdir(exist_ok=True)
    (directory / (digest(json.dumps(batch, sort_keys=True)) + ".json")).write_text(json.dumps(batch, indent=2, ensure_ascii=False) + "\n")
    return {"imported": len(batch["answers"]), "properties": counts}


def answer_with(graph, question_id, answerer, run, require_complete=True):
    """Apply a researcher-supplied callable to every target; persist only a valid batch."""
    nodes, edges = load_graph(graph)
    question = {"id": question_id, **nodes[question_id]["properties"]}
    answers = []
    for record in records_for_question(nodes, edges, question_id):
        result = answerer(question, record)
        details = result if isinstance(result, dict) else {"value": result}
        answers.append({**details, "target_id": record["target_id"], "input_sha256": record["input_sha256"]})
    return import_answers(graph, {"question_id": question_id, "run": run, "answers": answers}, require_complete)


def answer_command(graph, question_id, command, run, timeout=300):
    """JSON stdin/stdout adapter; argument list is executed without a shell."""
    nodes, edges = load_graph(graph)
    request = {"question": {"id": question_id, **nodes[question_id]["properties"]}, "records": records_for_question(nodes, edges, question_id)}
    result = subprocess.run(command, input=json.dumps(request), text=True, capture_output=True, check=True, timeout=timeout)
    response = json.loads(result.stdout)
    # The framework owns run/question identity; external programs supply answers only.
    return import_answers(graph, {"question_id": question_id, "run": run, "answers": response["answers"]}, require_complete=True)
