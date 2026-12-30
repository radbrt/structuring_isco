# Graph design and research interpretation

ISCO unit groups classify occupations; they are not individual workers or narrowly specified job roles. The graph calls them `Occupation` nodes, with `level=4` and `classification=ISCO-08`. The ILO describes [436 unit groups in a four-level hierarchy](https://isco.ilo.org/en/isco-08/); the bundled structure contains all of them, including leading-zero armed-forces codes. Codes are strings.

## Model

```mermaid
graph LR
    O[Occupation] -->|IN_GROUP| G[OccupationGroup]
    O -->|HAS_TASK| T[TaskOccurrence]
    T -->|INSTANCE_OF| C[TaskConcept]
    T -->|REQUIRES_SKILL: proposed or accepted| S[Skill]
    A[Annotation] -->|ANNOTATES| T
    A -->|MEASURES| D[Attribute definition]
    A -->|GENERATED_BY| R[Run]
    A -->|SUPERSEDES| P[Prior annotation]
```

| Node | Identity and role |
| --- | --- |
| `Occupation` | `isco08:1111`; title, description, task count, source provenance |
| `OccupationGroup` | `isco08:1`, `isco08:11`, `isco08:111`; full higher-level structure |
| `TaskOccurrence` | `task:isco08:1111(a):<text hash>`; occupation-specific task statement |
| `TaskConcept` | `activity:<normalized text hash>`; shared textual activity |
| `Skill` | `skill:local:financial`; local draft capability, separate from an activity |
| `Attribute` | `attribute:physical`; assessment definition and value kind |
| `Annotation` | Content-derived ID; value, method, evidence, confidence, context, status and run |
| `Run` | Method, version, provenance; AI runs additionally name their model |
| `Source` | File path and SHA-256; occupations/tasks cite line or paragraph references |

Nodes have `id`, `type`, `properties`. Edges have `id`, `source`, `type`, `target`, `properties`. Relationships have extensible properties including status/evidence for inferred skill links. `HAS_TASK` weights start null, with `weight_basis=unknown`.

Occurrence IDs include the legacy extracted-text hash. This preserves conflicting source IDs and keeps IDs stable when another collision is discovered. Source-text edits create new IDs; documented one-character repairs retain IDs derived from legacy text. Assertions can supply `text_sha256` to check canonical task text.

Shared-concept normalization uses NFC Unicode, whitespace collapse and removal of terminal `;.,:` only. It does not case-fold, stem, merge synonyms or assert semantic equivalence. Original wording stays on occurrences. Identical wording can receive different assessments in different occupations. Generic statements such as “planning and directing daily operations” connect very different occupations; shared wording does not imply interchangeable workers.

## Source handling

`jobs_simple.txt` supplies existing descriptions; `tasks.txt` supplies existing tasks. `structure08.html` supplies the complete hierarchy/titles. `groupdefn08.txt` supplies recovered definitions/tasks, corroborating references and explicit repairs. Original files are not rewritten.

The manifest records:

- One duplicated occupation and nine duplicated tasks; original row references survive deduplication.
- Ten recovered unit groups, including three armed-forces groups.
- Eleven unlettered `1120` tasks recovered with synthetic `recovered-NN` markers, rather than invented ISCO letters.
- `3259(d )` normalized to `3259(d)`.
- Two different `7541(j)` statements preserved despite a shared source letter.
- Final letters restored in `2261(d)` (“procedures”) and `5230(e)` (“institution”); `extracted_text` retains legacy wording.
- Nine groups without an enumerated task list: `0110`, `0210`, `0310`, `1439`, `3139`, `3435`, `5249`, `7319`, `8189`.

Every legacy task is compared to its full-text list; this draft has no unmatched tasks. Reconciliation does not rule out errors already in local sources. Some “not elsewhere classified” lists are conditional examples in the standard, not universal requirements for every worker in that group.

`jobs.txt` is fingerprinted as a supporting legacy input. Complete structure titles supersede its partial extracted titles. `main-results.json` and embedding notebooks are excluded from assertions because their labeling context differs from the new task model.

## Skills and overlaps

`config/skills.json` defines an editable local vocabulary. Lexical cues create `REQUIRES_SKILL` edges with `status=proposed`, matched words, run ID and `confidence=null`. Keyword matches are neither assessed proficiency nor proof that a capability is required. Tasks can require multiple skills.

Default reports use accepted skills. `--include-proposed-skills` enables exploration; the seed vocabulary connects 31,003 occupation pairs. These broad links support review of the vocabulary and should not be treated as validated similarity.

Task overlap uses Jaccard similarity of each occupation's **set of distinct task concepts**; skill overlap uses skill sets. Missing links mean unobserved relationships, not proven absence. Zero-intersection pairs are omitted. Composition counts **task occurrences**, reports annotation coverage, and calculates positive share among known values. These measures answer different questions.

## Automation scenarios

Scenario `removed_fraction_by_target` keys can be occurrence IDs, concept IDs or skill IDs. Values are removed **effort fractions** in `[0,1]`, not probabilities. Skill selectors follow the accepted/proposed analysis setting. Unmatched selectors appear in the report.

Each task uses the maximum fraction among matching selectors, avoiding double counting. Occupation exposure is `sum(weight * removed_fraction) / sum(weight)`. Weights default to one per occurrence. Optional `task_weights` must supply every occurrence with finite nonnegative values; these should come from time-use observations or documented estimates. No represented effort means unknown exposure.

Residual overlap sums remaining effort by concept and uses weighted Jaccard: `sum(min(a,b)) / sum(max(a,b))`. Its scale differs from unweighted concept-set Jaccard when a group repeats a concept or effort weights differ. Residual reports retain baseline overlapping pairs even when overlap drops to zero.

These are descriptive sensitivity calculations. They do not estimate wage changes, employment losses, complementarities, adoption constraints, demand responses or equilibrium effects. Task counts are not hours, employment shares, economic values or independent activities. Probability annotations are never automatically converted into effort fractions.

## Growth

Append assessments as immutable annotation nodes. Add dimensions in `config/attributes.json`, build a fresh graph version, then reimport archived batches. The importer supports booleans, bounded scores and probabilities. Categorical labels or unbounded quantities need explicit validation/analysis extensions.

Expand local skills and review links. Accepted skill relationships can carry reviewer, evidence and run provenance in canonical edge records, but a dedicated skill-review importer is not yet included. Preserve curated edge edits as versioned overlays because builds regenerate seed relationships. Existing embeddings can later propose task similarity with model metadata and review; do not silently substitute nearest neighbors for exact equality.

ISCO statements often bundle activities. Future decomposition can add `AtomicTask` and `DECOMPOSES_TO`, preserving the source statement and avoiding invented equal effort shares between subtasks. These are extension points, not populated data.

Add ESCO concepts under their released identifiers and version, with explicit `EXACT_MATCH`, `CLOSE_MATCH` or `BROADER_MATCH` relationships carrying evidence/method/review. Keep local IDs; do not merge merely similar titles. No ESCO mapping is asserted here. Employment, wage and time-use observations should retain geography, period, population, units and uncertainty separately from classification text.

JSONL is the versionable interchange. SQLite is a regenerable query layer. Generic CSV properties are JSON strings for database adaptation, not a vendor-specific bulk import. Preserve nested provenance and context when transforming them.
