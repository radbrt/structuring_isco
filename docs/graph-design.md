# Version-two framework

[framework-description.md](../framework-description.md) supplies the research assumptions and focus. A job is represented by a set of tasks. Identical task sets represent equivalent jobs. Questions asked of job/task nodes add information to a graph that researchers can progressively refine and explore.

## Job and task identity

The base layer retains the first draft's node identifiers and source extraction:

| Research entity | Stored node type | Purpose |
| --- | --- | --- |
| Job | `Occupation` | ISCO unit group, title, description and linked tasks |
| Shared task | `TaskConcept` | An activity that can belong to several jobs |
| Task in a job | `TaskOccurrence` | Original occupation-specific statement and source provenance |
| Classification group | `OccupationGroup` | ISCO's higher-level hierarchy |

`Occupation → HAS_TASK → TaskOccurrence → INSTANCE_OF → TaskConcept` preserves source context. The research network projects this to `job ↔ shared task`. Counts/degrees and job equivalence use sets of shared task IDs; source-occurrence counts remain separately available. Source nodes retain actual paths in `legacy/`, while original source IDs and job/task identifiers remain stable.

Shared tasks currently have identical text after conservative Unicode, whitespace and terminal-punctuation normalization. This is the initial operational definition of task identity. As semantic identity is refined, researchers can change task membership and rerun exploration. The framework's job-equivalence assumption then applies to the revised task sets. It does not depend on labels such as physical or analytical, or on job-title similarity.

`ResearchGraph.equivalent_jobs()` groups identical **nonempty** task sets. Job identifiers remain separate, preserving classification/provenance, while the analysis reports their equivalence. Jobs without source task lists are left unresolved rather than equated with each other. The included graph currently has no identical complete nonempty job task sets; the implementation is tested with such sets.

## Research questions and answers

```mermaid
flowchart LR
    J[Job] --> O[Task occurrence]
    O --> T[Shared task]
    Q[Versioned research question] --> R[Answering run]
    R --> A[Typed answer]
    A --> Q
    A --> N[Target job or task]
    A --> P[Materialized node property]
    P --> E[Exploration tables and graph summaries]
```

A `Question` specifies its text, instructions, context, target type, property key and answer schema. Definitions are immutable under an ID. New definitions/versions receive new IDs. A property key can be reused across question versions; the current projection explicitly identifies which version/run is selected.

A `Run` records who or what produced answers, when, and with which prompt/version/model. An `Answer` stores a target, typed value, evidence, optional confidence, input hash and status. Edges `ANSWERS`, `ABOUT` and `PRODUCED_BY` connect these entities. Run metadata and answer records remain immutable. Reimporting identical results is idempotent; competing answers within a run remain visible and materialize as conflicts.

The projection stores the selected answer as:

```json
{
  "research": {
    "task_mode": {
      "value": "physical",
      "state": "answered",
      "question_id": "question:task_mode:v1",
      "run_id": "run:study-01",
      "answer_ids": ["answer:..."],
      "statuses": ["accepted", "proposed"]
    }
  }
}
```

This separation gives researchers convenient properties on nodes while keeping the underlying assessments and provenance. Import selects the imported run by default. `question apply` explicitly switches runs or selects accepted answers only. Proposal status does not prevent exploratory use. Unknown, missing, rejected and conflicting statements do not silently become false or zero.

Scores use the bounds defined by the question, including scales such as 0–10 or 0–100. Numeric quantities can be unbounded or have units/bounds chosen by the researcher. Probability is a distinct schema with bounds 0–1, separate from confidence. Categorical questions define their allowable strings. New questions need no framework code edits.

## Exploration

`ResearchGraph` supplies node tables, job/task neighbors, connected components and equivalent jobs. `explore` writes:

| Output | Content |
| --- | --- |
| `jobs.csv` | Job descriptions, task counts, network degree, materialized properties and their provenance/state |
| `tasks.csv` | Shared task text, job degree and properties |
| `task_occurrences.csv` | Source-context tasks and any occurrence properties |
| `components.csv` | Components of the bipartite job/shared-task network, including isolated jobs |
| `equivalent_jobs.csv` | Jobs with identical nonempty task sets |
| `property_distributions.json` | Coverage, states, category counts or numeric summaries for each property/question/run |
| `job_task_properties.csv` | Generic task-property distributions within jobs |
| `summary.json` | Counts, selected assumptions and task-list gaps |

Categorical and boolean summaries count values. Numeric summaries report count, minimum, maximum, mean and median. Missing values are excluded from known summaries and explicitly counted by state. Distinct question versions and runs are reported separately.

Task-property summaries count shared tasks once when the question targets shared tasks; occurrence questions count source occurrences. These are descriptive distributions over represented tasks. Researchers can subsequently add weights, cross-tabulations, scenarios, employment data or more advanced network analysis for a chosen research question. Those choices do not define the core framework.

## Persistence and continued refinement

The version-two graph is in `data/graph-v2`, independently of version one in `data/graph`. JSONL is canonical; SQLite and CSV are generated query/export layers. `question_definitions/` archives definitions, and `answer_batches/` archives imported batches. The manifest records source hashes, extraction code hash, node/edge counts, questions' answering runs and source repairs.

Queues hash the question definition plus the target's source properties and relevant job/task context. Materialized research properties are excluded from this hash, so adding another property does not invalidate previous source-grounded requests. Questions that require other derived properties need a researcher-managed evaluator and should record those dependencies in run metadata; automatic dependency tracking is not implemented.

A build cannot overwrite a graph with definitions/answers. To regenerate, build a new directory, register saved definitions and reimport saved batches. Changes to task text, task membership or question meaning produce stale-input errors. Researchers must decide whether to rerun affected assessments.

The framework leaves graph editing, semantic task merging/splitting and new external ontology mappings to explicit future extensions. It supplies the source graph, enrichment workflow and exploration interface for those extensions. ESCO can later enter with separate identifiers/versioned mappings. Keep original source statements and mapping provenance as the graph evolves.

## Retained base data

The source extraction includes all 436 unit groups, 183 higher-level groups, 3,264 task occurrences and 3,087 shared tasks. It preserves duplicate-row references, both conflicting diving task statements, eleven recovered chief-executive tasks, a normalized malformed ID and two repaired final-character truncations. Nine groups have no enumerated task list in the local source. These cases stay in the manifest. The first draft's domain-specific labeling/automation documentation remains in `docs/v1/` for reference.
