import copy
import json
import tempfile
import unittest
from pathlib import Path

from isco_graph.core import ROOT, build, digest, validate
from isco_graph.exploration import ResearchGraph, explore
from isco_graph.questions import (
    answer_command, answer_with, apply_answers, import_answers, load_graph,
    make_queue, question_errors, records_for_question, register_question,
    save_graph, value_errors,
)


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.graph = self.path / 'graph'
        self.graph.mkdir()
        (self.graph / 'manifest.json').write_text('{}')
        nodes, edges = {}, []
        for code in ['1111', '1112', '1113']:
            id = 'isco08:' + code
            nodes[id] = {'id': id, 'type': 'Occupation', 'properties': {'code': code, 'title': 'Job ' + code, 'description': 'Test job', 'task_count': 0 if code == '1113' else 2}}
        for letter, text in [('a', 'Lifting objects'), ('b', 'Evaluating reports')]:
            id = 'activity:' + letter
            nodes[id] = {'id': id, 'type': 'TaskConcept', 'properties': {'text': text}}
            for code in ['1111', '1112']:
                task = 'task:' + code + letter
                nodes[task] = {'id': task, 'type': 'TaskOccurrence', 'properties': {'text': text, 'code': code}}
                for source, type, target in [('isco08:' + code, 'HAS_TASK', task), (task, 'INSTANCE_OF', id)]:
                    edges.append({'id': digest(source + type + target), 'source': source, 'type': type, 'target': target, 'properties': {}})
        save_graph(self.graph, nodes, edges)

    def tearDown(self):
        self.temp.cleanup()

    def spec(self, target='task', schema=None):
        return {'id': 'question:test:v1', 'version': '1', 'property_key': 'test_property', 'target_type': target, 'question': 'A research question?', 'answer_schema': schema or {'type': 'boolean'}, 'context': {}}

    def run_metadata(self, id='run:test'):
        return {'id': id, 'method': 'human', 'created_at': '2026-10-07T00:00:00Z', 'annotator': 'test', 'prompt_version': '1'}

    def batch(self, value=True, run_id='run:test'):
        nodes, edges = load_graph(self.graph)
        records = records_for_question(nodes, edges, 'question:test:v1')
        return {'question_id': 'question:test:v1', 'run': self.run_metadata(run_id), 'answers': [{'target_id': r['target_id'], 'input_sha256': r['input_sha256'], 'value': value} for r in records]}

    def test_base_v2_preserves_source_graph_without_seed_analysis(self):
        out = self.path / 'base'
        manifest = build(ROOT, out)
        self.assertEqual(manifest['node_counts']['Occupation'], 436)
        self.assertEqual(manifest['node_counts']['TaskOccurrence'], 3264)
        self.assertEqual(manifest['node_counts']['TaskConcept'], 3087)
        self.assertNotIn('Skill', manifest['node_counts'])
        self.assertNotIn('Annotation', manifest['node_counts'])
        nodes, edges = load_graph(out)
        self.assertEqual(validate(list(nodes.values()), edges), [])
        self.assertTrue(all(n['properties']['path'].startswith('legacy/') for n in nodes.values() if n['type'] == 'Source'))
        original, _ = load_graph(ROOT / 'data/graph')
        source_types = {'Occupation', 'OccupationGroup', 'TaskOccurrence', 'TaskConcept'}
        self.assertEqual({id for id, n in nodes.items() if n['type'] in source_types}, {id for id, n in original.items() if n['type'] in source_types})

    def test_queue_targets_and_context(self):
        for target, expected in [('task', 2), ('job', 3), ('task_occurrence', 4)]:
            spec = self.spec(target)
            spec['id'] += ':' + target
            register_question(self.graph, spec)
            directory = self.path / target
            self.assertEqual(make_queue(self.graph, spec['id'], directory), expected)
            template = json.loads((directory / 'answer_template.json').read_text())
            self.assertEqual(len(template['answers']), expected)
            request = json.loads((directory / 'requests.jsonl').read_text().splitlines()[0])
            self.assertIn('question', request)
            self.assertIn('input_sha256', request)
            self.assertIn('tasks' if target == 'job' else 'jobs', request)

    def test_categories_numeric_scores_and_probabilities(self):
        for schema, value in [({'type': 'categorical', 'categories': ['a', 'b']}, 'a'), ({'type': 'number'}, -34.7), ({'type': 'integer'}, 10), ({'type': 'score', 'minimum': 0, 'maximum': 10}, 7), ({'type': 'probability', 'minimum': 0, 'maximum': 1}, 0.25)]:
            self.assertEqual(question_errors(self.spec(schema=schema)), [])
            self.assertEqual(value_errors(value, schema), [])
            self.assertEqual(value_errors(None, schema), [])
        self.assertTrue(value_errors('other', {'type': 'categorical', 'categories': ['a']}))
        self.assertTrue(value_errors(True, {'type': 'number'}))
        self.assertTrue(value_errors(float('nan'), {'type': 'number'}))
        self.assertTrue(value_errors(11, {'type': 'score', 'minimum': 0, 'maximum': 10}))
        self.assertTrue(question_errors(self.spec(schema={'type': 'categorical', 'categories': []})))

    def test_import_adds_properties_and_is_idempotent(self):
        register_question(self.graph, self.spec())
        batch = self.batch()
        self.assertEqual(import_answers(self.graph, batch, True)['properties'], {'answered': 2})
        before = (self.graph / 'nodes.jsonl').read_bytes()
        import_answers(self.graph, batch, True)
        self.assertEqual(before, (self.graph / 'nodes.jsonl').read_bytes())
        graph = ResearchGraph(self.graph)
        self.assertTrue(all(r['research.test_property'] is True for r in graph.table('task')))
        self.assertEqual(validate(list(graph.nodes.values()), graph.edges), [])
        self.assertEqual(len(list((self.graph / 'answer_batches').glob('*.json'))), 1)
        with self.assertRaises(ValueError):
            build(ROOT, self.graph)

    def test_partial_queue_resume_and_unknowns(self):
        register_question(self.graph, self.spec())
        batch = self.batch(value=None)
        batch['answers'] = batch['answers'][:1]
        result = import_answers(self.graph, batch)
        self.assertEqual(result['properties'], {'unknown': 1, 'missing': 1})
        self.assertEqual(make_queue(self.graph, 'question:test:v1', self.path / 'pending', run_id='run:test'), 1)
        with self.assertRaises(ValueError):
            import_answers(self.graph, batch, require_complete=True)

    def test_invalid_batch_leaves_graph_untouched(self):
        register_question(self.graph, self.spec())
        batch = self.batch()
        before = (self.graph / 'nodes.jsonl').read_bytes()
        bad = copy.deepcopy(batch)
        bad['answers'][-1]['value'] = 1
        with self.assertRaises(ValueError):
            import_answers(self.graph, bad)
        self.assertEqual(before, (self.graph / 'nodes.jsonl').read_bytes())
        bad = copy.deepcopy(batch)
        bad['answers'][0]['input_sha256'] = 'stale'
        with self.assertRaises(ValueError):
            import_answers(self.graph, bad)
        self.assertEqual(before, (self.graph / 'nodes.jsonl').read_bytes())

    def test_question_immutability_conflicts_and_run_selection(self):
        spec = self.spec()
        register_question(self.graph, spec)
        with self.assertRaises(ValueError):
            register_question(self.graph, spec | {'question': 'Changed meaning'})
        import_answers(self.graph, self.batch(True))
        self.assertEqual(import_answers(self.graph, self.batch(False))['properties'], {'conflict': 2})
        import_answers(self.graph, self.batch(False, 'run:new'))
        graph = ResearchGraph(self.graph)
        self.assertTrue(all(r['research.test_property'] is False for r in graph.table('task')))
        self.assertEqual(apply_answers(self.graph, spec['id'], 'run:test'), {'conflict': 2})
        self.assertEqual(apply_answers(self.graph, spec['id'], 'run:new', ('accepted',)), {'missing': 2})

    def test_jobs_with_same_tasks_and_general_eda(self):
        graph = ResearchGraph(self.graph)
        equivalent = graph.equivalent_jobs()
        self.assertEqual(len(equivalent), 1)
        self.assertEqual(equivalent[0]['job_ids'], ['isco08:1111', 'isco08:1112'])
        self.assertNotIn('isco08:1113', equivalent[0]['job_ids'])
        self.assertEqual(len(graph.components()), 2)
        register_question(self.graph, self.spec(schema={'type': 'categorical', 'categories': ['physical', 'information']}))
        answer_with(self.graph, 'question:test:v1', lambda q, r: 'physical' if 'Lifting' in r['node']['text'] else 'information', self.run_metadata())
        summary = explore(self.graph, self.path / 'eda')
        self.assertEqual(summary['equivalent_job_groups'], 1)
        distributions = json.loads((self.path / 'eda/property_distributions.json').read_text())
        self.assertEqual(distributions[0]['counts'], {'information': 1, 'physical': 1})
        self.assertTrue((self.path / 'eda/job_task_properties.csv').exists())

    def test_command_evaluator_answers_every_job(self):
        register_question(self.graph, ROOT / 'examples/questions/job_task_diversity.json')
        run = json.loads((ROOT / 'examples/local_run.json').read_text())
        result = answer_command(self.graph, 'question:job_task_diversity:v1', ['python3', str(ROOT / 'examples/count_tasks.py')], run)
        self.assertEqual(result['properties'], {'answered': 3})
        rows = {r['id']: r for r in ResearchGraph(self.graph).table('job')}
        self.assertEqual(rows['isco08:1111']['research.task_diversity'], 2)
        self.assertEqual(rows['isco08:1113']['research.task_diversity'], 0)


if __name__ == '__main__':
    unittest.main()
