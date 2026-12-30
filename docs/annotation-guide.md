# Define a question, add a property

Version two treats a researcher-defined question as the unit of enrichment. It can address all jobs, all shared tasks, or all task statements in job context. Its answer becomes a node property, with the question and answer history retained.

## Question definition

```json
{
  "id": "question:task_mode:v1",
  "version": "1",
  "property_key": "task_mode",
  "target_type": "task",
  "question": "What is the primary mode of activity in this task?",
  "answer_schema": {
    "type": "categorical",
    "categories": ["physical", "information", "social", "mixed"]
  },
  "instructions": "Use mixed when no single mode dominates. Return null when uncertain.",
  "context": {}
}
```

`target_type` is `job`, `task` or `task_occurrence`. Shared tasks are answered once, with all associated job descriptions supplied. Occurrence questions receive their specific job context. Job questions receive the job description and complete represented task list.

| Answer type | Values |
| --- | --- |
| `boolean` | true or false |
| `categorical` | One of the declared string categories |
| `number` | Finite numeric value; optional minimum/maximum |
| `integer` | Integer; optional minimum/maximum |
| `score` | Numeric value with explicit minimum/maximum, on a researcher-defined scale |
| `probability` | Numeric value with explicit bounds 0–1 |

Every type permits `null` for an unknown answer. Confidence, if supplied, is a separate number in 0–1. Context and instructions should define any units, anchors, assumptions or conditioning event. Categorical labels and unbounded numeric quantities are first-class types; a score is not implicitly a probability.

Register and queue:

```sh
python3 -m isco_graph question add my_question.json
python3 -m isco_graph question queue question:task_mode:v1 --out data/queues/task-mode
```

The output contains `question.json`, `requests.jsonl` and `answer_template.json`. Each request includes the full question/schema and node context, plus `target_id` and `input_sha256`. The hash protects against answering a changed definition, text or neighborhood.

## Obtain and import answers

Complete the template manually, through an AI pipeline or with a local evaluator:

```json
{
  "question_id": "question:task_mode:v1",
  "run": {
    "id": "run:my-study:batch-001",
    "method": "ai",
    "model": "ACTUAL_MODEL_IDENTIFIER",
    "created_at": "2026-10-07T12:00:00Z",
    "annotator": "my-study-pipeline",
    "prompt_version": "1",
    "prompt_sha256": "OPTIONAL_EXACT_PROMPT_HASH",
    "sampling_parameters": {}
  },
  "answers": [{
    "target_id": "COPY_TARGET_ID_FROM_REQUEST",
    "input_sha256": "COPY_INPUT_HASH_FROM_REQUEST",
    "value": "physical",
    "status": "proposed",
    "confidence": null,
    "evidence": ["COPY_SUPPORTING_TEXT"]
  }]
}
```

AI runs must name the actual model. Human or deterministic calculation runs do not need a model. Add run metadata such as provider, program version, dependencies, sampling parameters or exact prompt hash as needed. Save original responses separately when they matter to the study.

```sh
python3 -m isco_graph question import completed_batch.json --require-complete
```

This validates the whole batch before writing, stores answer nodes/relationships, archives the batch, and adds `properties.research.task_mode` to **every node of the target type**. Each projection records its value, state, question, run and answer IDs. The strict flag requires coverage of all targets across this run's accumulated imports. It does not require non-null answers: a documented abstention is a response.

For partial work, omit the strict flag. Subsequent queues can skip nodes already answered in that run:

```sh
python3 -m isco_graph question queue question:task_mode:v1 \
  --run run:my-study:batch-001 --limit 100 --out data/queues/next-batch
```

A null answer is an intentional response and is not queued again automatically. A changed answer can use a new run; explicitly selecting that run determines the current property. Within one run, different answers to the same node remain a conflict rather than silently replacing each other.

## Program adapter and Python interface

The CLI can run a program with a complete JSON request on stdin:

```sh
python3 -m isco_graph question answer QUESTION_ID \
  --run-file my_run.json --timeout 300 --command python3 my_evaluator.py
```

`--command` comes last. The framework executes an argument list without a shell. The program receives `{"question": {...}, "records": [...]}` and must write only `{"answers": [...]}` to stdout. Every answer must retain the input's target ID/hash; the framework supplies the question/run identity and requires complete coverage. A nonzero exit, timeout, malformed response or invalid answer leaves results unimported. Provider calls and credentials belong in the evaluator chosen by the researcher. The framework includes no mandatory provider or hidden model calls.

The bundled `examples/count_tasks.py` demonstrates this contract for all jobs using an exact count of distinct task IDs. It has already enriched the included dataset. Repeating the identical run is idempotent.

Python callers can pass an answering function:

```python
from isco_graph.questions import answer_with

# answerer(question, record) returns a value or a dictionary containing value,
# and optionally evidence, confidence, status and reviewer.
answer_with("data/graph-v2", question_id, answerer, run_metadata)
```

The function runs for every target; results are validated/imported together. For long campaigns with checkpoints, use queues and partial batches instead.

## Choose an assessment for exploration

Imports materialize proposed and accepted answers from the imported run. This permits immediate exploration of AI output without representing it as reviewed. `rejected` answers are retained but not materialized as values.

```sh
python3 -m isco_graph question apply question:task_mode:v1 --run run:my-study:batch-001
python3 -m isco_graph question apply question:task_mode:v1 --run run:reviewed-study --accepted-only
python3 -m isco_graph explore
```

Accepted/rejected answers need a `reviewer`. Question definitions and run metadata cannot change under an existing ID. New question versions or model runs receive new IDs. Current projections distinguish answered, unknown (null), missing (no selected answer), and conflict (different selected values). False and zero remain valid known values.

## Starting prompt for AI evaluators

Supply the registered question/schema and records with a prompt such as:

> Answer the supplied research question for each target node using its definition, instructions and context. Return a value of the declared type or null when information is insufficient. Preserve target_id and input_sha256 exactly. Support assessments with short excerpts from the provided source. Keep results proposed and do not claim human review. Use the defined score anchors and distinguish values from confidence. Return only the requested JSON answer list. For shared tasks, use all supplied job contexts; abstain if one context-independent answer is not justified.

The framework validates format, types and provenance linkage; study-specific accuracy, sampling, agreement and calibration remain research choices. No fixed physical/remote/automation taxonomy is required.
