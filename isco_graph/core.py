"""Build source facts and reviewable hypotheses without an API or graph server."""
import csv
import hashlib
import json
import math
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path

VERSION = "0.2.0"
ROOT = Path(__file__).resolve().parents[1]


def source_path(root, name):
    """Support the repository's legacy/ layout and older standalone checkouts."""
    root = Path(root)
    return root / name if (root / name).exists() else root / "legacy" / name


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def normalized(text):
    # Deliberately conservative: no stemming, synonym merging, or case folding.
    return " ".join(unicodedata.normalize("NFC", text).split()).rstrip(";.,:")


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def write_jsonl(path, rows):
    Path(path).write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.parts, self.active = [], [], False

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.active, self.parts = True, []

    def handle_data(self, text):
        if self.active:
            self.parts.append(text)

    def handle_endtag(self, tag):
        if tag == "p" and self.active:
            self.rows.append(" ".join("".join(self.parts).split()))
            self.active = False


def structure(root):
    parser = Paragraphs()
    parser.feed(source_path(root, "structure08.html").read_text())
    titles, refs = {}, defaultdict(list)
    for number, text in enumerate(parser.rows, 1):
        match = re.fullmatch(r"(\d{1,4})\s+(.+)", text)
        if match:
            code, title = match.groups()
            titles[code] = title
            refs[code].append({"source_id": "source:structure08.html", "paragraph": number})
    if Counter(map(len, titles)) != {1: 10, 2: 43, 3: 130, 4: 436}:
        raise ValueError("Unexpected classification coverage in structure08.html")
    return titles, refs


def definitions(root, titles):
    """Only recognize unit headings immediately followed by a definition paragraph."""
    lines = source_path(root, "groupdefn08.txt").read_text().splitlines()
    result = {}
    for i, line in enumerate(lines):
        match = re.fullmatch(r"(\d{4})\s+(.+)", line.strip())
        if not match or match[1] not in titles:
            continue
        j = i + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines):
            continue
        following = lines[j].strip()
        if not following or following.startswith(("Excluded", "Note", "Examples", "Some related", "Tasks", "▪")) or following[0].isdigit():
            continue
        # Definitions in this Word-to-text file are one paragraph per line.
        tasks = []
        k, in_tasks = j + 1, False
        while k < len(lines):
            value = lines[k].strip()
            if value.startswith(("Minor Group", "Sub-major Group", "Major Group")) or re.match(r"^\d{4}\s", value):
                break
            if re.match(r"^(?:Tasks include|In such (?:cases|instances) tasks(?: performed)? would include)", value):
                in_tasks = True
            elif in_tasks and value.startswith(("Examples", "Some related", "Note")):
                in_tasks = False
            elif in_tasks and value:
                tasks.append((k + 1, value))
            k += 1
        result[match[1]] = {"description": following, "line": j + 1, "tasks": tasks}
    return result


def build(root=ROOT, out=None, seed_proposals=False):
    root = Path(root)
    out = Path(out or root / "data/graph-v2")
    existing = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").exists() else {}
    if existing.get("annotation_runs") or existing.get("enrichment_runs") or existing.get("node_counts", {}).get("Question"):
        raise ValueError("This graph has research definitions or answers. Build into a fresh --out directory and replay its question_definitions/answer_batches (or legacy annotation_batches).")
    out.mkdir(parents=True, exist_ok=True)
    titles, title_refs = structure(root)
    full = definitions(root, titles)
    nodes, edges, issues = {}, {}, []

    def node(node_id, type, **properties):
        nodes[node_id] = {"id": node_id, "type": type, "properties": properties}

    def edge(source, type, target, **properties):
        id = "edge:" + digest(json.dumps([source, type, target, properties], sort_keys=True))[:24]
        edges[id] = {"id": id, "source": source, "type": type, "target": target, "properties": properties}

    inputs = ["structure08.html", "groupdefn08.txt", "jobs_simple.txt", "jobs.txt", "tasks.txt"]
    if seed_proposals:
        inputs += ["config/skills.json", "config/attributes.json"]
    fingerprints = {}
    for name in inputs:
        path = root / name if name.startswith("config/") else source_path(root, name)
        fingerprints[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        node("source:" + name, "Source", path=str(path.relative_to(root)), sha256=fingerprints[name], role="configuration" if name.startswith("config/") else "source_document")
    implementation_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    run_id = "run:build:" + digest(json.dumps([VERSION, fingerprints, implementation_hash], sort_keys=True))[:24]
    node(run_id, "Run", method="deterministic_extraction", seed_proposals=seed_proposals, version=VERSION, input_sha256=fingerprints, implementation_sha256=implementation_hash)

    descriptions, job_refs = {}, defaultdict(list)
    for number, row in enumerate(read_jsonl(source_path(root, "jobs_simple.txt")), 1):
        code = row["isco"]
        if code not in titles or len(code) != 4:
            raise ValueError(f"Unknown ISCO code: {code}")
        if code in descriptions:
            if descriptions[code] != row["source"]:
                raise ValueError(f"Conflicting description: {code}")
            issues.append({"kind": "duplicate_job", "code": code, "line": number})
        descriptions[code] = row["source"]
        job_refs[code].append({"source_id": "source:jobs_simple.txt", "line": number})
    # Titles are taken from the full classification, avoiding the old partial extraction.
    for code in sorted(titles):
        if len(code) == 4:
            if code not in descriptions:
                if code not in full:
                    raise ValueError(f"No definition recovered for {code}")
                descriptions[code] = full[code]["description"]
                job_refs[code] = [{"source_id": "source:groupdefn08.txt", "line": full[code]["line"]}]
                issues.append({"kind": "recovered_occupation", "code": code})
            node("isco08:" + code, "Occupation", code=code, title=titles[code], description=descriptions[code], classification="ISCO-08", level=4, provenance=title_refs[code] + job_refs[code])
        else:
            node("isco08:" + code, "OccupationGroup", code=code, title=titles[code], classification="ISCO-08", level=len(code), provenance=title_refs[code])
        if len(code) > 1:
            edge("isco08:" + code, "IN_GROUP", "isco08:" + code[:-1], status="source")

    by_id = defaultdict(dict)
    for number, row in enumerate(read_jsonl(source_path(root, "tasks.txt")), 1):
        match = re.fullmatch(r"(\d{4})\(\s*([a-z]+)\s*\)", row["id"])
        if not match or match[1] not in descriptions:
            raise ValueError(f"Invalid task reference at line {number}: {row['id']}")
        source_id = f"{match[1]}({match[2]})"
        if source_id != row["id"]:
            issues.append({"kind": "normalized_task_id", "original": row["id"], "normalized": source_id, "line": number})
        text = row["source"]
        if text in by_id[source_id]:
            issues.append({"kind": "duplicate_task", "source_task_id": source_id, "line": number})
        record = by_id[source_id].setdefault(text, {"code": match[1], "text": text, "source_task_id": source_id, "provenance": []})
        record["provenance"].append({"source_id": "source:tasks.txt", "line": number, "original_id": row["id"]})
    # Recover lists without letter markers (1120) missed by the old notebook.
    existing_codes = {record["code"] for variants in by_id.values() for record in variants.values()}
    for code in sorted(descriptions.keys() - existing_codes):
        recovered = full.get(code, {}).get("tasks", [])
        for index, (line, text) in enumerate(recovered, 1):
            source_id = f"{code}(recovered-{index:02d})"
            by_id[source_id][text] = {"code": code, "text": text.rstrip(";"), "source_task_id": source_id, "provenance": [{"source_id": "source:groupdefn08.txt", "line": line}]}
        if recovered:
            issues.append({"kind": "recovered_task_list", "code": code, "count": len(recovered)})

    occurrences = []
    for source_id, variants in sorted(by_id.items()):
        collision = len(variants) > 1
        if collision:
            issues.append({"kind": "conflicting_task_id", "source_task_id": source_id, "variants": len(variants), "resolution": "preserve all texts with content-derived suffixes"})
        for text, record in sorted(variants.items()):
            raw_tasks = full.get(record["code"], {}).get("tasks", [])
            clean_raw = [(line, re.sub(r"^\([a-z]\s*\)\s*", "", raw)) for line, raw in raw_tasks]
            matches = [(line, raw) for line, raw in clean_raw if normalized(raw) == normalized(record["text"])]
            if not matches and "recovered-" not in source_id:
                # The old notebook stripped the last character unconditionally.
                repairs = [(line, raw) for line, raw in clean_raw if raw[-1:].isalnum() and raw[:-1].strip() == record["text"]]
                if len(repairs) == 1:
                    record["extracted_text"] = record["text"]
                    record["text"] = repairs[0][1]
                    matches = repairs
                    issues.append({"kind": "repaired_truncated_task", "source_task_id": source_id, "original": text, "repaired": record["text"], "line": repairs[0][0]})
                else:
                    issues.append({"kind": "unmatched_source_task", "source_task_id": source_id})
            record["provenance"].extend({"source_id": "source:groupdefn08.txt", "line": line} for line, _ in matches)
            # Always include text hash so finding a later collision cannot change earlier IDs.
            id = "task:isco08:" + source_id + ":" + digest(text)[:16]
            concept_id = "activity:" + digest(normalized(record["text"]))[:24]
            node(concept_id, "TaskConcept", text=normalized(record["text"]), equivalence="NFC_whitespace_terminal_punctuation_only")
            node(id, "TaskOccurrence", **record, has_source_id_collision=collision, text_sha256=digest(record["text"]))
            edge("isco08:" + record["code"], "HAS_TASK", id, status="source", weight=None, weight_basis="unknown")
            edge(id, "INSTANCE_OF", concept_id, status="exact_text")
            occurrences.append((id, record))
    count = Counter(r["code"] for _, r in occurrences)
    for code in sorted(descriptions):
        nodes["isco08:" + code]["properties"]["task_count"] = count[code]
        if not count[code]:
            issues.append({"kind": "no_enumerated_tasks", "code": code, "title": titles[code]})

    attributes = json.loads((root / "config/attributes.json").read_text()) if seed_proposals else []
    for attribute in attributes:
        node("attribute:" + attribute["id"], "Attribute", **attribute)
    skills = json.loads((root / "config/skills.json").read_text()) if seed_proposals else []
    for skill in skills:
        node("skill:local:" + skill["id"], "Skill", title=skill["title"], scheme="local-draft-v1", definition_status="draft", patterns=skill["patterns"])
    # Positive lexical evidence only. A missing proposal means unknown, never false.
    label_patterns = {
        "physical": [r"\b(?:lifting|carrying|digging|welding|driving|cleaning|washing|loading|unloading)\b"],
        "social_interaction": [r"\b(?:negotiating|teaching|interviewing|instructing|counselling|communicating)\b"],
        "analytical": [r"\b(?:analysing|analyzing|evaluating|calculating|diagnosing)\b"],
    }
    if not seed_proposals:
        label_patterns = {}
    for task_id, record in occurrences:
        for skill in skills:
            evidence = [m.group() for pattern in skill["patterns"] for m in re.finditer(pattern, record["text"], re.I)]
            if evidence:
                edge(task_id, "REQUIRES_SKILL", "skill:local:" + skill["id"], status="proposed", method="lexical-cue-v1", evidence=sorted(set(evidence)), run_id=run_id, confidence=None)
        for attribute, patterns in label_patterns.items():
            evidence = [m.group() for pattern in patterns for m in re.finditer(pattern, record["text"], re.I)]
            if evidence:
                payload = {"target_id": task_id, "attribute_id": "attribute:" + attribute, "value": True, "value_kind": "boolean", "status": "proposed", "method": "lexical-cue-v1", "run_id": run_id, "evidence": sorted(set(evidence)), "confidence": None, "context": {}}
                id = "annotation:" + digest(json.dumps(payload, sort_keys=True))[:24]
                node(id, "Annotation", **payload)
                edge(id, "ANNOTATES", task_id)
                edge(id, "MEASURES", payload["attribute_id"])
                edge(id, "GENERATED_BY", run_id)

    node_rows = sorted(nodes.values(), key=lambda n: n["id"])
    edge_rows = sorted(edges.values(), key=lambda e: e["id"])
    manifest = {"schema_version": VERSION, "framework": "task-centered job analysis", "seed_proposals": seed_proposals, "run_id": run_id, "implementation_sha256": implementation_hash, "inputs": fingerprints, "node_counts": dict(sorted(Counter(n["type"] for n in node_rows).items())), "edge_counts": dict(sorted(Counter(e["type"] for e in edge_rows).items())), "issues": issues, "assumptions": ["A job is modeled as a set of tasks.", "Jobs with the same nonempty represented task set are equivalent in this model.", "Research questions enrich node properties as the graph evolves."], "limitations": ["Shared tasks currently use normalized text identity; semantic refinement is future work.", "Missing task lists do not establish equivalence of jobs.", "Task frequency and duration are not provided by the source."]}
    errors = validate(node_rows, edge_rows)
    if errors:
        raise ValueError(errors)
    write_jsonl(out / "nodes.jsonl", node_rows)
    write_jsonl(out / "edges.jsonl", edge_rows)
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    export(out, node_rows, edge_rows)
    # Queue covers all tasks/attributes. Nothing is silently treated as labelled.
    if seed_proposals:
        write_jsonl(out / "annotation_queue.jsonl", [{"target_id": id, "isco_code": r["code"], "occupation_title": titles[r["code"]], "occupation_description": descriptions[r["code"]], "task_text": r["text"], "text_sha256": digest(r["text"]), "attribute_ids": ["attribute:" + a["id"] for a in attributes]} for id, r in occurrences])
    return manifest


def annotation_errors(p, nodes):
    errors = []
    required = {"target_id", "attribute_id", "value", "value_kind", "status", "method", "run_id", "evidence", "confidence", "context"}
    if required - p.keys():
        return ["Missing annotation fields: " + ", ".join(sorted(required - p.keys()))]
    if any(not isinstance(p[k], str) for k in ("target_id", "attribute_id", "run_id", "status", "value_kind")):
        return ["Annotation references, status and value_kind must be strings"]
    target, attr, run = (nodes.get(p[k]) for k in ("target_id", "attribute_id", "run_id"))
    if not target or target["type"] not in {"TaskOccurrence", "TaskConcept"}:
        errors.append("Annotation target must be a task")
    if not attr or attr["type"] != "Attribute":
        return errors + ["Unknown attribute"]
    if not run or run["type"] != "Run":
        errors.append("Unknown annotation run")
    if p["status"] not in {"proposed", "accepted", "rejected"}:
        errors.append("Invalid review status")
    kind, value = attr["properties"]["value_kind"], p["value"]
    if p["value_kind"] != kind:
        errors.append("Value kind differs from attribute definition")
    if value is not None:
        if kind == "boolean" and type(value) is not bool:
            errors.append("Boolean value must be true, false, or null")
        if kind in {"probability", "score"} and (type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1):
            errors.append("Numeric value must be finite and in [0, 1]")
    confidence = p["confidence"]
    if confidence is not None and (type(confidence) not in {int, float} or not math.isfinite(confidence) or not 0 <= confidence <= 1):
        errors.append("Confidence must be null or finite and in [0, 1]")
    if not isinstance(p["evidence"], list) or not all(isinstance(x, str) for x in p["evidence"]):
        errors.append("Evidence must be a list of text excerpts")
    if not isinstance(p["context"], dict):
        errors.append("Context must be an object")
    elif value is not None and p["attribute_id"] in {"attribute:automation_probability", "attribute:automatable_share"} and not all(p["context"].get(k) for k in ("technology", "horizon", "deployment")):
        errors.append("Automation estimates require technology, horizon, and deployment context")
    if p["status"] in {"accepted", "rejected"} and (not isinstance(p.get("reviewer"), str) or not p["reviewer"].strip()):
        errors.append("Reviewed annotations require a reviewer")
    supersedes = p.get("supersedes", [])
    if not isinstance(supersedes, list) or not all(isinstance(id, str) for id in supersedes):
        errors.append("supersedes must be a list of annotation IDs")
    else:
        if supersedes and p["status"] not in {"accepted", "rejected"}:
            errors.append("Only reviewed assessments can supersede earlier annotations")
        for id in supersedes:
            prior = nodes.get(id)
            if not prior or prior["type"] != "Annotation" or any(prior["properties"].get(k) != p[k] for k in ("target_id", "attribute_id", "context")):
                errors.append("Superseded assessment must exist and have the same target, attribute and context")
    if not isinstance(p["method"], str) or not p["method"]:
        errors.append("Method must be a non-empty string")
    return errors


def validate(node_rows, edge_rows):
    nodes = {n["id"]: n for n in node_rows}
    errors = []
    if len(nodes) != len(node_rows):
        errors.append("Duplicate node IDs")
    if len({e["id"] for e in edge_rows}) != len(edge_rows):
        errors.append("Duplicate edge IDs")
    for edge in edge_rows:
        if edge["source"] not in nodes or edge["target"] not in nodes:
            errors.append(f"Dangling edge {edge['id']}")
    parents, concepts = Counter(), Counter()
    signatures = {
        "HAS_TASK": ({"Occupation"}, {"TaskOccurrence"}),
        "INSTANCE_OF": ({"TaskOccurrence"}, {"TaskConcept"}),
        "IN_GROUP": ({"Occupation", "OccupationGroup"}, {"OccupationGroup"}),
        "REQUIRES_SKILL": ({"TaskOccurrence", "TaskConcept"}, {"Skill"}),
        "ANNOTATES": ({"Annotation"}, {"TaskOccurrence", "TaskConcept"}),
        "MEASURES": ({"Annotation"}, {"Attribute"}),
        "GENERATED_BY": ({"Annotation"}, {"Run"}),
        "SUPERSEDES": ({"Annotation"}, {"Annotation"}),
    }
    annotation_links = defaultdict(lambda: defaultdict(list))
    for edge in edge_rows:
        source, target = nodes.get(edge["source"]), nodes.get(edge["target"])
        if source and target and edge["type"] in signatures:
            allowed_sources, allowed_targets = signatures[edge["type"]]
            if source["type"] not in allowed_sources or target["type"] not in allowed_targets:
                errors.append(f"Invalid endpoints for {edge['type']}: {edge['id']}")
        if edge["type"] in {"ANNOTATES", "MEASURES", "GENERATED_BY"}:
            annotation_links[edge["source"]][edge["type"]].append(edge["target"])
        if edge["type"] == "HAS_TASK":
            parents[edge["target"]] += 1
        if edge["type"] == "INSTANCE_OF":
            concepts[edge["source"]] += 1
    for node in node_rows:
        if node["type"] == "TaskOccurrence" and (parents[node["id"]] != 1 or concepts[node["id"]] != 1):
            errors.append(f"Task must have one occupation and one concept: {node['id']}")
        if node["type"] == "Annotation":
            errors.extend(f"{node['id']}: {e}" for e in annotation_errors(node["properties"], nodes))
            for type, field in [("ANNOTATES", "target_id"), ("MEASURES", "attribute_id"), ("GENERATED_BY", "run_id")]:
                if annotation_links[node["id"]][type] != [node["properties"].get(field)]:
                    errors.append(f"Annotation link disagrees with {field}: {node['id']}")
    from .questions import validate_research
    errors.extend(validate_research(nodes, edge_rows))
    return errors


def export(out, nodes, edges):
    for filename, fields, rows in [("nodes.csv", ["id", "type", "properties"], nodes), ("edges.csv", ["id", "source", "type", "target", "properties"], edges)]:
        with (out / filename).open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({**row, "properties": json.dumps(row["properties"], ensure_ascii=False, sort_keys=True)})
    connection = sqlite3.connect(out / "graph.sqlite")
    try:
        with connection:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("DROP TABLE IF EXISTS edges")
            connection.execute("DROP TABLE IF EXISTS nodes")
            connection.execute("CREATE TABLE nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, properties TEXT NOT NULL)")
            connection.execute("CREATE TABLE edges (id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES nodes(id), type TEXT NOT NULL, target TEXT NOT NULL REFERENCES nodes(id), properties TEXT NOT NULL)")
            connection.executemany("INSERT INTO nodes VALUES (?, ?, ?)", [(n["id"], n["type"], json.dumps(n["properties"], ensure_ascii=False, sort_keys=True)) for n in nodes])
            connection.executemany("INSERT INTO edges VALUES (?, ?, ?, ?, ?)", [(e["id"], e["source"], e["type"], e["target"], json.dumps(e["properties"], ensure_ascii=False, sort_keys=True)) for e in edges])
            connection.execute("CREATE INDEX nodes_type ON nodes(type)")
            connection.execute("CREATE INDEX edges_source_type ON edges(source, type)")
            connection.execute("CREATE INDEX edges_target_type ON edges(target, type)")
    finally:
        connection.close()


def import_annotations(out, path):
    """Append an entire validated batch, retaining competing assessments."""
    out = Path(out)
    nodes, edges = read_jsonl(out / "nodes.jsonl"), read_jsonl(out / "edges.jsonl")
    by_id = {n["id"]: n for n in nodes}
    batch = json.loads(Path(path).read_text())
    run = batch["run"]
    required_run = {"id", "method", "created_at", "annotator", "prompt_version"}
    if required_run - run.keys():
        raise ValueError("Run requires id, method, created_at, annotator, prompt_version")
    if run["method"] == "ai" and not run.get("model"):
        raise ValueError("AI runs require a model identifier")
    run_node = {"id": run["id"], "type": "Run", "properties": {k: v for k, v in run.items() if k != "id"}}
    additions = [run_node]
    lookup = {**by_id, run_node["id"]: run_node}
    new_edges = []
    for row in batch["annotations"]:
        props = {**row, "run_id": run["id"]}
        errors = annotation_errors(props, lookup)
        if errors:
            raise ValueError(errors)
        if row.get("text_sha256"):
            target_text = lookup[row["target_id"]]["properties"]["text"]
            if digest(target_text) != row["text_sha256"]:
                raise ValueError("Annotation refers to stale task text")
        id = "annotation:" + digest(json.dumps(props, sort_keys=True))[:24]
        additions.append({"id": id, "type": "Annotation", "properties": props})
        for type, target in [("ANNOTATES", props["target_id"]), ("MEASURES", props["attribute_id"]), ("GENERATED_BY", run["id"])]:
            new_edges.append({"id": "edge:" + digest(json.dumps([id, type, target]))[:24], "source": id, "type": type, "target": target, "properties": {}})
        for target in props.get("supersedes", []):
            new_edges.append({"id": "edge:" + digest(json.dumps([id, "SUPERSEDES", target]))[:24], "source": id, "type": "SUPERSEDES", "target": target, "properties": {}})
    for node in additions:
        if node["id"] in by_id and node != by_id[node["id"]]:
            raise ValueError(f"Cannot overwrite existing node: {node['id']}")
        by_id[node["id"]] = node
    all_edges = {e["id"]: e for e in edges + new_edges}
    nodes, edges = sorted(by_id.values(), key=lambda n: n["id"]), sorted(all_edges.values(), key=lambda e: e["id"])
    errors = validate(nodes, edges)
    if errors:
        raise ValueError(errors)
    write_jsonl(out / "nodes.jsonl", nodes)
    write_jsonl(out / "edges.jsonl", edges)
    export(out, nodes, edges)
    manifest_path = out / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["node_counts"] = dict(sorted(Counter(n["type"] for n in nodes).items()))
    manifest["edge_counts"] = dict(sorted(Counter(e["type"] for e in edges).items()))
    manifest["annotation_runs"] = sorted(set(manifest.get("annotation_runs", []) + [run["id"]]))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    batch_directory = out / "annotation_batches"
    batch_directory.mkdir(exist_ok=True)
    (batch_directory / (digest(json.dumps(batch, sort_keys=True)) + ".json")).write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n")
    return len(batch["annotations"])
