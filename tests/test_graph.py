import csv
from contextlib import closing
import json
import shutil
import sqlite3
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from isco_graph.analysis import analyze
from isco_graph.core import ROOT, annotation_errors, build, digest, import_annotations, read_jsonl, validate


class GraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory()
        cls.graph = Path(cls.workspace.name) / "graph"
        cls.manifest = build(ROOT, cls.graph, seed_proposals=True)
        cls.nodes = read_jsonl(cls.graph / "nodes.jsonl")
        cls.edges = read_jsonl(cls.graph / "edges.jsonl")
        cls.by_id = {n["id"]: n for n in cls.nodes}
        cls.tasks = [n for n in cls.nodes if n["type"] == "TaskOccurrence"]

    @classmethod
    def tearDownClass(cls):
        cls.workspace.cleanup()

    def test_source_coverage_and_provenance(self):
        self.assertEqual(validate(self.nodes, self.edges), [])
        counts = self.manifest["node_counts"]
        self.assertEqual(counts["Occupation"], 436)
        self.assertEqual(counts["OccupationGroup"], 183)
        self.assertEqual(counts["TaskOccurrence"], 3264)
        self.assertEqual(self.by_id["isco08:0110"]["properties"]["code"], "0110")
        self.assertEqual(self.by_id["isco08:0110"]["properties"]["task_count"], 0)
        self.assertEqual(self.by_id["isco08:1120"]["properties"]["task_count"], 11)
        self.assertTrue(all(n["properties"]["provenance"] for n in self.tasks))
        issues = Counter(i["kind"] for i in self.manifest["issues"])
        self.assertEqual(issues["repaired_truncated_task"], 2)
        self.assertEqual(issues["unmatched_source_task"], 0)

    def test_duplicate_records_collapse_but_collisions_survive(self):
        diving = [n for n in self.tasks if n["properties"]["source_task_id"] == "7541(j)"]
        self.assertEqual(len(diving), 2)
        self.assertEqual(len({n["id"] for n in diving}), 2)
        duplicates = [n for n in self.tasks if n["properties"]["source_task_id"] == "1112(a)"]
        self.assertEqual(len(duplicates), 1)
        legacy_refs = [r for r in duplicates[0]["properties"]["provenance"] if r["source_id"] == "source:tasks.txt"]
        self.assertEqual(len(legacy_refs), 2)

    def test_rebuild_is_deterministic_and_sqlite_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            build(ROOT, Path(directory), seed_proposals=True)
            for name in ["nodes.jsonl", "edges.jsonl", "manifest.json", "annotation_queue.jsonl"]:
                self.assertEqual((Path(directory) / name).read_bytes(), (self.graph / name).read_bytes())
        with closing(sqlite3.connect(self.graph / "graph.sqlite")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM nodes").fetchone()[0], len(self.nodes))
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def batch(self, value, run="run:test", status="accepted", target=None, attribute="physical", context=None):
        task = self.by_id[target] if target else self.tasks[0]
        return {"run": {"id": run, "method": "human", "created_at": "2026-10-07T00:00:00Z", "annotator": "test-reviewer", "prompt_version": "test-v1"}, "annotations": [{"target_id": task["id"], "attribute_id": "attribute:" + attribute, "value": value, "value_kind": "score" if attribute == "automatable_share" else "boolean", "status": status, "method": "human", "evidence": [task["properties"]["text"]], "confidence": None, "context": context or {}, "reviewer": "test-reviewer", "text_sha256": digest(task["properties"]["text"])}]}

    def test_invalid_numeric_types_and_automation_context(self):
        properties = self.batch(True)["annotations"][0] | {"run_id": self.manifest["run_id"]}
        self.assertEqual(annotation_errors(properties, self.by_id), [])
        self.assertTrue(annotation_errors(properties | {"value": 1}, self.by_id))
        score = properties | {"attribute_id": "attribute:automatable_share", "value_kind": "score", "value": 0.5}
        self.assertTrue(annotation_errors(score, self.by_id))
        self.assertEqual(annotation_errors(score | {"value": None}, self.by_id), [])
        context = {"technology": "specified system", "horizon": "2030", "deployment": "test"}
        self.assertEqual(annotation_errors(score | {"context": context}, self.by_id), [])
        for bad in [True, -0.1, 1.1, float("nan"), float("inf")]:
            self.assertTrue(annotation_errors(score | {"context": context, "value": bad}, self.by_id))

    def test_import_is_idempotent_retains_conflicts_and_rejects_stale_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            graph = path / "graph"
            shutil.copytree(self.graph, graph)
            batch_path = path / "batch.json"
            batch = self.batch(True)
            batch_path.write_text(json.dumps(batch))
            import_annotations(graph, batch_path)
            first = (graph / "nodes.jsonl").read_bytes()
            import_annotations(graph, batch_path)
            self.assertEqual(first, (graph / "nodes.jsonl").read_bytes())
            with self.assertRaises(ValueError):
                build(ROOT, graph)
            batch = self.batch(False, run="run:disagreement")
            batch_path.write_text(json.dumps(batch))
            import_annotations(graph, batch_path)
            analyze(graph, path / "analysis")
            with (path / "analysis/task_composition.csv").open() as file:
                rows = list(csv.DictReader(file))
            result = next(r for r in rows if r["occupation_id"] == "isco08:" + self.tasks[0]["properties"]["code"] and r["attribute_id"] == "attribute:physical")
            self.assertEqual(result["conflict_count"], "1")
            self.assertEqual(result["known_count"], "0")
            before = (graph / "nodes.jsonl").read_bytes()
            batch["annotations"][0]["text_sha256"] = "stale"
            batch_path.write_text(json.dumps(batch))
            with self.assertRaises(ValueError):
                import_annotations(graph, batch_path)
            self.assertEqual(before, (graph / "nodes.jsonl").read_bytes())

    def test_review_can_supersede_an_assessment_without_deleting_history(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            graph = path / "graph"
            shutil.copytree(self.graph, graph)
            batch_path = path / "batch.json"
            batch_path.write_text(json.dumps(self.batch(True)))
            import_annotations(graph, batch_path)
            prior = next(n for n in read_jsonl(graph / "nodes.jsonl") if n["type"] == "Annotation" and n["properties"]["run_id"] == "run:test")
            batch = self.batch(False, run="run:review")
            batch["annotations"][0]["supersedes"] = [prior["id"]]
            batch_path.write_text(json.dumps(batch))
            import_annotations(graph, batch_path)
            self.assertIn(prior["id"], {n["id"] for n in read_jsonl(graph / "nodes.jsonl")})
            analyze(graph, path / "analysis")
            with (path / "analysis/task_composition.csv").open() as file:
                result = next(r for r in csv.DictReader(file) if r["occupation_id"] == "isco08:" + self.tasks[0]["properties"]["code"] and r["attribute_id"] == "attribute:physical")
            self.assertEqual(result["known_count"], "1")
            self.assertEqual(result["positive_count"], "0")
            self.assertEqual(result["conflict_count"], "0")

    def test_analysis_excludes_proposals_and_missing_data(self):
        with tempfile.TemporaryDirectory() as directory:
            summary = analyze(self.graph, directory)
            self.assertEqual(summary["occupation_pairs_with_skill_overlap"], 0)
            self.assertEqual(summary["occupation_pairs_with_exact_task_overlap"], 230)
            with (Path(directory) / "task_composition.csv").open() as file:
                rows = list(csv.DictReader(file))
            self.assertTrue(all(r["known_count"] == "0" for r in rows))
            self.assertTrue(all(r["positive_share_of_known"] == "" for r in rows))

    def test_scenario_does_not_double_count_and_zero_tasks_are_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            task = self.tasks[0]
            concept = next(e["target"] for e in self.edges if e["source"] == task["id"] and e["type"] == "INSTANCE_OF")
            scenario = path / "scenario.json"
            scenario.write_text(json.dumps({"removed_fraction_by_target": {task["id"]: 0.25, concept: 0.5}}))
            analyze(self.graph, path / "analysis", scenario=scenario)
            with (path / "analysis/scenario_exposure.csv").open() as file:
                rows = {r["occupation_id"]: r for r in csv.DictReader(file)}
            result = rows["isco08:" + task["properties"]["code"]]
            self.assertEqual(float(result["removed_weight"]), 0.5)
            self.assertEqual(rows["isco08:0110"]["removed_task_share"], "")
            scenario.write_text(json.dumps({"removed_fraction_by_target": {task["id"]: 1.5}}))
            with self.assertRaises(ValueError):
                analyze(self.graph, path / "bad", scenario=scenario)

    def test_graph_rejects_dangling_and_wrong_endpoint_types(self):
        broken = self.edges + [{"id": "broken", "source": "isco08:1111", "target": "missing", "type": "HAS_TASK", "properties": {}}]
        self.assertTrue(validate(self.nodes, broken))
        wrong = self.edges + [{"id": "wrong", "source": "isco08:1111", "target": "skill:local:financial", "type": "HAS_TASK", "properties": {}}]
        self.assertTrue(validate(self.nodes, wrong))


if __name__ == "__main__":
    unittest.main()
