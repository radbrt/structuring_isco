"""Example question evaluator using only the supplied graph neighborhood."""
import json
import sys

request = json.load(sys.stdin)
if request['question']['id'] != 'question:job_task_diversity:v1':
    raise ValueError('This evaluator only answers the job-task-diversity question')
answers = [
    {'target_id': r['target_id'], 'input_sha256': r['input_sha256'],
     'value': len({t['task_id'] for t in r['tasks']}),
     'evidence': ['Counted distinct supplied task_id values'], 'status': 'proposed'}
    for r in request['records']
]
json.dump({'answers': answers}, sys.stdout)
