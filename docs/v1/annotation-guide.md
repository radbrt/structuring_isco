# Task assessments and AI labeling

`config/attributes.json` defines `physical`, `remote_feasible`, `social_interaction`, `analytical`, `routine_intensity`, `automation_probability` and `automatable_share`. Definitions are separate graph nodes. Physical, analytical and social categories can overlap.

| Field | Meaning |
| --- | --- |
| `value_kind=boolean` | `true`, `false` or `null` for unknown/abstention |
| `value_kind=score` | Bounded intensity/share, currently `[0,1]` |
| `value_kind=probability` | Probability of a defined event under stated context, currently `[0,1]` |
| `confidence` | Optional confidence in the assessment, distinct from its value; null unless defensible |
| `status` | `proposed`, `accepted` or `rejected` |
| `evidence` | List of supporting text excerpts |
| `context` | Work setting, technology, geography, horizon and other assumptions |
| `text_sha256` | Optional stale-text guard; included in the queue |
| `supersedes` | Earlier annotations replaced by a reviewed assessment in the same context |

Unknown is not false or zero. Proposed assessments are excluded from default composition reports. Missing lexical cues generate no negatives. Remote/automation dimensions have no seed values because they require context. All 469 initial labels are positive lexical proposals on physical, social or analytical dimensions.

## Batch format

Build `data/graph/annotation_queue.jsonl`. Select queue records and supply their task text, occupation description/title, IDs, hashes and attribute definitions to annotators. Save exact prompts, responses, model settings and assumptions. Use actual response metadata; do not invent model identities or review claims.

```json
{
  "run": {
    "id": "run:my-study:batch-001",
    "method": "ai",
    "model": "ACTUAL_MODEL_IDENTIFIER",
    "created_at": "ACTUAL_ISO_TIMESTAMP",
    "annotator": "my-study-pipeline",
    "prompt_version": "task-assessment-v1",
    "prompt_sha256": "OPTIONAL_EXACT_PROMPT_HASH",
    "sampling_parameters": {},
    "source_dataset_version": "manifest run ID or commit"
  },
  "annotations": [{
    "target_id": "COPY_TASK_ID_FROM_QUEUE",
    "attribute_id": "attribute:remote_feasible",
    "value": null,
    "value_kind": "boolean",
    "status": "proposed",
    "method": "ai",
    "evidence": [],
    "confidence": null,
    "context": {"work_setting": "unspecified"},
    "text_sha256": "COPY_TEXT_HASH_FROM_QUEUE"
  }]
}
```

This template has placeholders. [examples/annotation_batch.json](../../examples/annotation_batch.json) is a valid illustrative batch on an actual task; its values are not AI results or reviewed observations.

```sh
python3 -m isco_graph annotate my_batch.json
python3 -m isco_graph validate
python3 -m isco_graph legacy-analyze --annotation-run run:my-study:batch-001
```

Validation checks IDs, types, bounds, status, run linkage, reviewer and optional hashes before changing the graph. Non-null automation estimates require nonempty `technology`, `horizon` and `deployment`; abstentions may omit them. Reimporting identical batches is idempotent. A run ID cannot be reused with changed metadata. Evidence is stored for review, not independently verified or calibrated.

Successful batches are archived under the graph's `annotation_batches/`; version them with the graph. After modifying extraction/dimensions, build a fresh directory and reimport saved batches, inspecting stale IDs/text. Builds refuse to overwrite an annotated graph.

## Starting prompt

Follow this prompt with selected definitions, queue records and an output schema:

> Assess each task in the supplied occupation context using the attribute definitions exactly. Multiple dimensions can be positive. Distinguish activities from abilities. Missing evidence does not imply a negative label: return null when information or assumptions are insufficient. Consider that a statement may bundle several activities. Cite short excerpts from the task, record assumptions in context and keep every assessment proposed. Do not infer remote feasibility solely from an occupation title. Distinguish scores and effort shares from probabilities, and both from confidence. Automation estimates require the supplied technology, horizon and deployment assumptions; otherwise abstain. Do not create IDs, change text or claim human review. Return only the requested JSON batch.

The project supplies a queue/import workflow, not a provider-specific client. `build` and `analyze` make no model calls.

## Review and revision

Reviewers submit a new run with `status=accepted` or `rejected` and a nonempty `reviewer`. Original proposals stay in the graph. To replace an assessment, set `supersedes: ["annotation:..."]`; earlier nodes must match target, attribute and context. A rejected review can retire an earlier statement without making its rejected value count as accepted.

Without supersession, accepted assessments with different values **or contexts** conflict and are excluded from known denominators. Identical-context agreement counts once. Use `--annotation-run` to analyze different contexts separately. Occurrence-specific assessments take precedence over shared concept labels; concept labeling needs a justification that context does not change the assessment.

Composition reports cover booleans. Numeric values remain queryable in SQLite/JSONL; aggregation requires explicit scales, context and effort weights. Scenario files take effort fractions directly rather than treating probabilities as effort shares.

For a research campaign, begin with a stratified reviewed sample, define ambiguous cases, measure independent annotator agreement, and calibrate probabilities against suitable outcomes. Freeze attribute/prompt versions per run, especially when evaluating composite tasks and generic management statements.
