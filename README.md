# Task-centered job analysis framework — version 2

This version follows [framework-description.md](framework-description.md): a job is modeled as a collection of tasks, jobs with the same tasks are equivalent in that model, and researchers enrich the graph by asking questions of its nodes. The central workflow is **define a question → answer it for jobs or tasks → add a property → explore**.

The base ISCO dataset retains **436 jobs**, **3,087 shared tasks**, **3,264 source task occurrences** and the classification hierarchy. Source files now live in `legacy/`. Stable identifiers, extraction repairs and provenance from the first draft are preserved. In this framework, “job” is the research shorthand for an ISCO unit group.

## Explore the included second version

Python 3.10+ and the standard library are sufficient:

```sh
python3 -m isco_graph validate
python3 -m isco_graph question list
python3 -m isco_graph explore
python3 -m unittest discover -s tests -v
```

The default dataset is [data/graph-v2](data/graph-v2); the original draft remains in `data/graph`. Graphs are stored as JSONL and exported to SQLite and generic CSV. [data/exploration-v2](data/exploration-v2) contains job/task tables, connected components, equivalent job groups, property distributions and per-job summaries of task properties.

Four example questions are registered. One has been answered for every job by an exact local calculation: `task_diversity` counts its distinct linked tasks. The other questions have no inferred answers yet. There are no default keyword-generated skills or labels in version two.

## Ask a new question

A definition specifies a question, node type, property name and answer schema. [examples/questions](examples/questions) includes boolean, categorical, integer and numeric-score examples. You can define arbitrary questions without changing framework code.

```sh
python3 -m isco_graph question add examples/questions/task_mode.json
python3 -m isco_graph question queue question:task_mode:v1 --out data/queues/task-mode
```

The queue contains one request for each shared task, with the question, schema, task text, associated jobs and an input hash. It also includes an answer-batch template. Answer it manually or using your AI pipeline, then import the completed batch:

```sh
python3 -m isco_graph question import completed_batch.json --require-complete
python3 -m isco_graph explore
```

Import validates answers and immediately materializes them as node properties under `properties.research.<property_key>`. Each property carries its question/run IDs, answer references and state: `answered`, `unknown`, `missing` or `conflict`. Partial imports are supported; omit `--require-complete` and generate pending requests with `question queue ... --run RUN_ID`.

Proposed answers are usable for exploration. Their status remains visible; `question apply QUESTION_ID --run RUN_ID --accepted-only` selects reviewed answers when that is appropriate. A different run can be selected explicitly without losing earlier answers.

## Run an evaluator on every node

The framework can invoke your own program once with the complete question/input batch on stdin. It must return a JSON answer list on stdout. This works with local calculations or a researcher-managed AI client:

```sh
python3 -m isco_graph question answer question:job_task_diversity:v1 \
  --run-file examples/local_run.json --command python3 examples/count_tasks.py
```

The included evaluator calculates actual graph counts; it makes no model calls. AI runs record the actual model and prompt metadata. [The question guide](docs/annotation-guide.md) documents schemas, queues, adapters and run selection.

## Explore in Python

```python
from isco_graph.exploration import ResearchGraph

graph = ResearchGraph("data/graph-v2")
jobs = graph.table("job")
tasks = graph.table("task")
finance_tasks = graph.neighbors("isco08:1211")
equivalent_jobs = graph.equivalent_jobs()
```

Tables flatten research properties into columns such as `research.task_mode` and `research.task_mode.state`. They are ordinary Python records usable in notebooks or a preferred analysis library. [examples/explore_graph.ipynb](examples/explore_graph.ipynb) provides a starting notebook. No particular downstream economic analysis is built into this workflow.

## Rebuild and extend

Build a fresh base dataset in a separate directory:

```sh
python3 -m isco_graph build --out /tmp/isco-v2
```

Existing question definitions and answer batches are archived inside each enriched graph. Builds refuse to overwrite enriched graphs; replay those artifacts into a fresh version. Input hashes detect changed questions, text or task/job context. The [graph design](docs/graph-design.md) explains shared task identity, equivalent jobs, persistence and future graph refinement.

`analyze` is an alias for the general `explore` command. The original domain-specific reports remain available through `legacy-analyze --graph data/graph`. Earlier documentation is in `docs/v1/`; `build --with-seed-proposals --out /tmp/isco-v1-style` can regenerate its lexical proposals. These are optional experiments rather than the version-two framework's organizing workflow.

## Skill profiles (analytical / social / manual)

A separate line of work rates ISCO-08 task descriptions (`isco_skills/`) and NAV job ads (`job_ads/`) with TypeSafe Jev to study occupations that combine social and analytical skills. See [docs/skill-profiles.md](docs/skill-profiles.md). Requires `TYPESAFE_API_KEY` in `.env`.
