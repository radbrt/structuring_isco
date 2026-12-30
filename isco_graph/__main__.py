import argparse
import json
from pathlib import Path

from .analysis import analyze
from .core import ROOT, build, import_annotations, read_jsonl, validate
from .exploration import explore
from .questions import answer_command, apply_answers, import_answers, load_graph, make_queue, register_question

DEFAULT_GRAPH = ROOT / 'data/graph-v2'


def main():
    parser = argparse.ArgumentParser(description='Task-centered research graph: define questions, enrich nodes, explore')
    commands = parser.add_subparsers(dest='command', required=True)
    builder = commands.add_parser('build')
    builder.add_argument('--root', type=Path, default=ROOT)
    builder.add_argument('--out', type=Path, default=DEFAULT_GRAPH)
    builder.add_argument('--with-seed-proposals', action='store_true', help='Include version-one lexical skills/attributes')
    for name in ('validate', 'annotate', 'legacy-analyze', 'explore'):
        command = commands.add_parser(name, aliases=['analyze'] if name == 'explore' else [])
        command.add_argument('--graph', type=Path, default=DEFAULT_GRAPH)
        if name == 'annotate':
            command.add_argument('batch', type=Path)
        if name in {'explore', 'legacy-analyze'}:
            command.add_argument('--out', type=Path, default=ROOT / ('data/exploration-v2' if name == 'explore' else 'data/analysis'))
        if name == 'legacy-analyze':
            command.add_argument('--include-proposed-skills', action='store_true')
            command.add_argument('--scenario', type=Path)
            command.add_argument('--annotation-run')
    question = commands.add_parser('question', help='Define and answer a question for jobs or tasks')
    q_commands = question.add_subparsers(dest='action', required=True)
    for name in ('add', 'list', 'queue', 'import', 'apply', 'answer'):
        command = q_commands.add_parser(name)
        command.add_argument('--graph', type=Path, default=DEFAULT_GRAPH)
        if name == 'add':
            command.add_argument('definition', type=Path)
        if name in {'queue', 'apply', 'answer'}:
            command.add_argument('question_id')
        if name == 'queue':
            command.add_argument('--out', type=Path, required=True)
            command.add_argument('--run', help='Skip nodes already answered in this run')
            command.add_argument('--limit', type=int)
        if name == 'import':
            command.add_argument('batch', type=Path)
            command.add_argument('--require-complete', action='store_true')
        if name == 'apply':
            command.add_argument('--run', required=True)
            command.add_argument('--accepted-only', action='store_true')
        if name == 'answer':
            command.add_argument('--run-file', type=Path, required=True)
            command.add_argument('--timeout', type=int, default=300)
            command.add_argument('--command', dest='evaluator', nargs=argparse.REMAINDER, required=True, help='Program and arguments, last on command line; receives JSON stdin and returns JSON answers')
    args = parser.parse_args()
    try:
        if args.command == 'build':
            manifest = build(args.root, args.out, args.with_seed_proposals)
            result = {'node_counts': manifest['node_counts'], 'edge_counts': manifest['edge_counts'], 'issue_count': len(manifest['issues'])}
        elif args.command == 'validate':
            errors = validate(read_jsonl(args.graph / 'nodes.jsonl'), read_jsonl(args.graph / 'edges.jsonl'))
            if errors:
                raise ValueError(errors)
            result = {'valid': True}
        elif args.command == 'annotate':
            result = {'imported': import_annotations(args.graph, args.batch)}
        elif args.command == 'legacy-analyze':
            result = analyze(args.graph, args.out, args.include_proposed_skills, args.scenario, args.annotation_run)
        elif args.command in {'explore', 'analyze'}:
            result = explore(args.graph, args.out)
        elif args.action == 'add':
            result = {'question_id': register_question(args.graph, args.definition)}
        elif args.action == 'list':
            nodes, _ = load_graph(args.graph)
            result = [{'id': n['id'], **n['properties']} for n in nodes.values() if n['type'] == 'Question']
        elif args.action == 'queue':
            result = {'queued': make_queue(args.graph, args.question_id, args.out, args.run, args.limit)}
        elif args.action == 'import':
            result = import_answers(args.graph, args.batch, args.require_complete)
        elif args.action == 'apply':
            result = apply_answers(args.graph, args.question_id, args.run, ('accepted',) if args.accepted_only else ('proposed', 'accepted'))
        else:
            if not args.evaluator:
                raise ValueError('Evaluator command cannot be empty')
            result = answer_command(args.graph, args.question_id, args.evaluator, json.loads(args.run_file.read_text()), args.timeout)
    except (ValueError, KeyError) as error:
        parser.exit(1, str(error) + '\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
