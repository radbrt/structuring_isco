# Skill profiles: analytical / social / manual

Goal: study occupations that combine **social and analytical** skills (starting point:
Deming, *The Growing Importance of Social Skills in the Labor Market*, `ssrn-2645569.pdf`)
by rating text with TypeSafe **Jev** (a System One model that returns typed judgments and
probabilities). Two parts, which share the same questions so that they can be compared:

| Part | Package | Text rated | Unit of analysis |
|---|---|---|---|
| ISCO-08 | `isco_skills/` | 3,253 task descriptions from the ISCO-08 standard | 426 unit groups (4 digit) |
| Job ads | `job_ads/` | NAV job ads 2012–2018 (ISCO-08 coded), split into lines | ads, occupation × year |

All commands run from the repository root with `.venv/bin/python -m <package>.<module>`.
The API key is read from `.env` (`TYPESAFE_API_KEY`, git-ignored). All scripts append to
JSONL and are **resumable**: re-running skips what is already rated.

## 1. ISCO-08 tasks (`isco_skills/`)

Input: `legacy/tasks.txt` (one JSON per line: `source` text, `id` like `1112(a)`; the first
four digits of the id are the occupation). Duplicates removed on `(id, source)`.

| Module | What it does | Output |
|---|---|---|
| `classify_tasks` | **v1**: one Choice per task (analytical / social / other). Keeps probabilities. | `data/task_skill_types.jsonl` |
| `classify_scores` | **v2 (preferred)**: three independent Score questions per task (analytical, social, manual; 4 levels, 0–3, normalised to 0–1). A task can be high on both. | `data/task_skill_scores.jsonl` |
| `occupation_scores` | v1 aggregation | `data/occupation_skill_scores.csv` |
| `occupation_scores_v2` | v2 aggregation (below) | `data/occupation_skill_scores_v2.csv` |
| `show_occupations[_v2]` | Print an occupation's tasks with scores | stdout |

Why v2: a single Choice makes analytical and social compete, so almost every task was
rated 1.00/0.00 and "mixed" tasks hardly existed (e.g. university lecturing came out as
`mixed_task_share` 0.0). Independent scores fix that.

### Occupation measures (v2 CSV)

All on 0–1, means over the occupation's tasks.

- `analytical`, `social`, `manual`: mean task intensity.
- `combo_min` = min(analytical, social); `combo_prod` = analytical × social. High only
  when **both** are high.
- `mixed_task_share`: share of tasks with analytical ≥ 0.5 **and** social ≥ 0.5
  (threshold is arbitrary, `THRESH` in the script).
- `analytical_only_share`, `social_only_share`: tasks high on one, < 0.5 on the other.
  Separates a *blended* job (every task needs both) from a *split* job (some tasks purely
  analytical, others purely social). `combo_min` alone cannot tell them apart.
- `*_pct`: percentile across occupations (cf. Deming's "above median in both").

### Caveats

- Level descriptions and the 0.5 cutoff are our own; scores are relative, not calibrated
  against O*NET.
- Labels have only been spot-checked.
- 426 of 436 unit groups have tasks in the source; others are absent.

## 2. Job ads (`job_ads/`)

Input: `/Users/radbrt/data/nav_open/stillinger_all_merged.csv` (4.4 GB, `;`-separated,
`stillingsbeskrivelse_vasket` = text, `yrkeskode` = occupation). Only `isco_versjon =
ISCO-08` (2012 onwards) is used; it was exported once to
`data/ads/ads_2012_2018.parquet` (git-ignored, ~1.0M ads) with DuckDB. Ads before 2012 are
ISCO-88.

### Data notes

- **Format drift**: HTML share goes 59% (2012) → 99% (2018); average length 1,175 →
  2,617 characters; later ads have scraped metadata appended (employer, place, deadline).
  Anything text-based must be checked against this before reading trends.
- `yrkeskode` has 402 distinct codes; 389 exist in our ISCO set (90% of ads). Unmatched are
  mostly Norwegian splits: **2223** (nurses; 6.6% of ads) and **2224** (vernepleiere; 2.1%)
  have no ISCO-08 counterpart in our data; code `0` (unknown) ~3,000 ads. Not mapped yet.
- Texts are Norwegian; Jev handles this well. `#` replaces anonymised details.

### Pipeline (`job_ads.pipeline`)

```sh
.venv/bin/python -m job_ads.pipeline sample --per-year 100 --seed 1   # -> data/ads/sample.jsonl
.venv/bin/python -m job_ads.pipeline segment                          # -> data/ads/segments.jsonl
.venv/bin/python -m job_ads.pipeline rate [--limit N]                 # -> data/ads/rated.jsonl
.venv/bin/python -m job_ads.analysis                                  # pilot tables
```

1. **sample**: random ads per year, ranked by a hash, so a larger `--per-year` with the
   same `--seed` **contains** the smaller sample (earlier ratings are reused).
2. **segment**: HTML → Markdown with `structured_html_markdown`
   (`../spacy-html-tokenizer/markdown_preprocessor`, installed editable in `.venv`), then
   one segment per line, each with its nearest preceding heading as context.
3. **rate**: one Jev call per segment, 8 questions in parallel:
   - `section` (Choice): duties / requirements / personal_traits / employer / offer /
     application / other
   - `analytical`, `social`, `manual`: the same Score questions as the ISCO tasks. Only
     meaningful for `duties` segments.
   - `social_demand`, `analytical_demand`: how much social/analytical skill the line
     *demands of the candidate*, for requirements and personal-trait lines.

   Each rated row also records `tok_in`/`tok_out`.

Aggregation (`job_ads.analysis`): per ad, mean task scores over `duties` segments;
share of trait lines with `social_demand ≥ 0.5`; compared to the ISCO v2 profile of the
ad's occupation.

### Occupation-targeted samples (`add`)

NAV codes most software ads as 2511 (17.7k ads) and few as 2512 (1.2k), so a random
sample has almost no ads for a given occupation. `add --codes 25 --cap 1500` adds every ad
whose code starts with `25` (ICT professionals; max 1,500 per code, random) to
`data/ads/sample_extra.jsonl`; `segment`/`rate`/`analysis` read it in addition to
`sample.jsonl`. ~5.6k ads, ~123k segments, ~170M input tokens.

### Pilot findings (350 ads, 50 per year)

- Ad duty-scores vs ISCO description scores per ad: r = 0.70 (A), 0.65 (S), 0.72 (M).
- By major group the pattern matches ISCO; ads are a bit more social in low-skill groups.
- Mean duty scores show no clear 2012–2018 trend at this sample size, while lines per ad
  almost double (13 → 24).
- Section labelling has errors (e.g. a training duty labelled `offer`).

### Cost / tokens

No price information is available through the API or docs. Per segment (8 questions) is
about 1,365 input and 145 output tokens (the question text dominates; there is also a
fixed overhead of ~250 tokens per call). Ads have ~18 segments, so about 25k input tokens
per ad. The pipeline prints token totals so cost can be calibrated against the account
balance.

### Ideas not yet done

- Validate a sample of lines/ads against a stronger (more expensive) model.
- Separate stated personal traits from tasks; test whether "social skills" in ads are
  boilerplate.
- Ads vs ISCO description per occupation: where do ads diverge from the standard?
- Cluster ad lines to find task types ISCO does not describe.
- A cheaper ad-level variant (whole ad as state, one call per ad) for the full population.


## 3. Developer ads (ISCO 25*): LLM extraction + Jev 1.14 (`job_ads.llm_extract`, `job_ads.llm_analysis`)

Question: are the ISCO-08 tasks for ICT professionals (predominantly analytical) an
over-emphasis relative to real job ads?

Method: 315 ads (45 per year 2012-2018, random among the 25* ads in `sample_extra.jsonl`,
> 600 characters). `claude-opus-5-5` (effort low, JSON schema output) reads each whole ad
(HTML to markdown first) and returns `tasks`, `personal_qualities`, `qualifications`.
`jev-1.14.0` rates every task with the same three Score questions used for ISCO; the 56
ISCO 25* task descriptions were re-rated with 1.14.0 so both sides use the same model.
Per-ad means are averaged over ads (each ad counts once); CIs bootstrap over ads.
`ANTHROPIC_API_KEY` is read from `.env` with override, because the shell may export another key.
Cost of the extraction: about $5 (0.52M tokens in, 0.14M out).

Files: `data/ads/llm/{sample,extracted,rated,isco_rated}.jsonl`.

Results: see `.venv/bin/python -m job_ads.llm_analysis`. Short version: analytical is
still the main skill in ads, but less dominant than in ISCO, and social is the primary
skill for roughly a quarter of ad tasks vs 5% of the ISCO tasks.
