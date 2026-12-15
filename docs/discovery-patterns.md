# Dataset pattern discovery (`discovery.analyze_dataset`)

Catalog items: `discovery.flow.patterns` (dataset pattern analysis) and `scicomp.ops.data`
(data processing of user datasets).

A CSV/TSV/JSON table goes through these steps: loading, profiling, pattern mining, statistical
verification, ranked findings, discovery hypotheses and a report. The hypotheses are labelled
as hypotheses and are never presented as facts. All of it is pure Python (no NumPy or SciPy),
deterministic for a given seed, read-only, and nothing is stored.

## What works

| step | module | what it does |
|---|---|---|
| load | `vector.discovery.datasets` | CSV/TSV (delimiter sniffed; `;` files accept decimal commas), JSON (row objects, list of lists with header, `{"columns": {...}}`, dict of lists, `{"rows"/"data"/"records": [...]}`). Limits: 5 MB, 20 000 rows (extra rows dropped with a warning), 50 columns. Types: numeric, datetime (ISO 8601 and a few common formats, naive = UTC), categorical (≤ 50 levels and ≤ 50 % unique), text, constant, empty. Missing markers (`NA`, `null`, `-`, `?`, empty, …) are counted and never imputed. A cell that does not parse in a ≥ 95 % numeric column is counted and treated as missing. Units come from headers written as `temp (°C)` or `mass [kg]`. Column names become discovery identifiers (ASCII, ≤ 24 characters) and the original header is kept. |
| profile | `datasets.profile` | Per column: n, missing, mean, sd, quartiles, skewness, a 10-bin histogram, outliers by robust z (median/MAD, \|z\| > 3.5) and by IQR fences. Categorical columns get their top levels. Datetime columns get their range, whether the file is sorted, and the median gap. |
| mine | `vector.discovery.patterns` | numeric × numeric: Pearson r **and** Spearman ρ, each its own test. categorical × categorical: Cramér's V (permuted χ²). numeric × categorical: η² (permuted between-group SS), with group means and the largest pairwise subgroup difference (mean difference and Hedges g). Trend of each numeric column over the time column (the first datetime column, `time_column`, or the row order): the permutation statistic is Spearman ρ against time, and Mann–Kendall S/Z/τ plus Sen's slope (per day for datetimes) are reported for survivors. Change points: binary segmentation with the CUSUM mean-shift statistic, up to 3 per column, each split tested by permutation within its segment. Anomalies: robust-z flags, reported as observations (not tests). |
| verify | `patterns.analyze` | A seeded split puts half of the rows in a **discovery half** and holds out the other half. Permutation p-values, BH and change-point locations use the discovery half only. Every test gets a seeded Monte-Carlo permutation test with Besag–Clifford sequential stopping (stop after 20 exceedances). B_max = 4·m/α (999–9999), so that a BH rejection can be resolved at all. Benjamini–Hochberg FDR (α = 0.05) runs over **all** m tests in one family: both correlation measures, all pairs, trends and change points. Minimum n is 20 complete rows. Categorical levels with < 5 rows are merged into `(other)` or excluded. A test that passes BH must then **replicate on the held-out half**: same direction, one-sided permutation p < 0.05 (a non-directional permutation for V and η²; a mean difference at the found split for change points). Effect sizes get 95 % percentile-bootstrap intervals (400 resamples, all rows). A test whose permutation count was too small to reach the BH threshold is labelled `resolution_limited` and is not counted as a plain failure. |
| rank | | Survivors are ranked by effect strength on a 0–1 scale: \|r\|, \|ρ\|, V, √η², and g/√(g²+4) for change points. For each surviving numeric association, every other measured variable correlated (\|r\| ≥ 0.3) with both variables is listed with the partial correlation. A trend and a change point that both survive on the same series are marked as competing descriptions. |
| hypotheses | `vector.discovery.patternreport` | Each surviving pattern becomes a group of competing hypotheses in the Discovery Engine's hypothesis shape (`id`, `group`, `label`, `statement`, `rule`, `predictions`, `variables`, `competing_with`, `provenance`, …). The group holds the pattern itself (with its evidence numbers, plus a `sign` prediction for numeric associations), a common-cause alternative (naming the measured candidates) and an artifact alternative. Series get trend/step/fluctuation/artifact alternatives. Anomalies get genuine-vs-error alternatives. Every hypothesis carries `label` = the engine's HYPOTHESIS label, `status: proposed` and `verification: untested`. Optionally, the numeric columns behind the findings come back as a `discovery.problem.v0` dataset (`design: observational`), so a discovery project can be started from them. |
| report | `patternreport.markdown` | Markdown with these sections: Dataset (sha256), Profile, Method, surviving findings, failed-test counts, anomalies, hypotheses, warnings. The JSON report is the tool output. |

The report always carries these warnings: correlation is not causation; multiple testing (BH
limits the expected false-discovery proportion and does not make any single finding certain);
confounders (only measured ones can be checked); the hold-out half is not an independent
replication; permutation tests assume exchangeable rows, which autocorrelated series violate;
patterns found by search are hypotheses to test on new data.

## How to use it

Tool `discovery.analyze_dataset` (category `discovery`, risk R0, `side_effect: none`):

```json
{"path": "data/measurements.csv"}
{"text": "date,temp (C),yield\n2024-01-01,20.1,40.3\n...", "time_column": "date"}
```

Exactly one of `path` (a `.csv/.tsv/.json/.txt` workspace file) or `text` (inline, ≤ 2 MB)
must be given. Options: `format`, `name`, `alpha`, `replication_alpha`, `seed`, `min_n`,
`max_permutations`, `bootstrap`, `max_analysis_rows` (≤ 5000; larger tables are analysed on a
seeded row sample, in row order), `max_change_points`, `time_column`, `columns`,
`include_tests`, `include_spec_dataset`.

Guardian checks the capability `discovery.analysis`. When `path` is given it also checks
`fs.read` on the resolved file, and the file is read through the workspace confinement
(traversal, symlink and sensitive-name protection). The tool writes nothing and runs no
process.

REST (token required, through the tool service and Guardian):

* `POST /api/v1/discovery/datasets/analyze` takes the same body and returns
  `{"execution": …, "output": …}`.
* `POST /api/v1/discovery/datasets/analyze?format=markdown` returns the Markdown report.
* `GET /api/v1/discovery/capabilities` now lists `data_tools`.

Library:

```python
from vector.discovery.datasets import load_table
from vector.discovery.patternreport import run
out = run(load_table(csv_text, name="x.csv"))   # findings, hypotheses, markdown, ...
```

## Verification

The tests are in `backend/tests/test_discovery_patterns.py`.

* Hand-computed values:
  * Pearson 6/√60 and Spearman 7/√90 (with ties);
  * χ² = 3.2 and V = √(3.2/20);
  * η² = 54/58;
  * Mann–Kendall S = 10 with var = 50/3 and Z;
  * Sen slope;
  * BH q-values;
  * robust z;
  * Hedges g.
* SciPy cross-check (skipped when SciPy is absent): `pearsonr`, `spearmanr`, Kendall τ-b (from
  S) and `theilslopes`. It passes with the `numerical` extra.
* Calibration: over 200 seeded null datasets, the permutation p is below 0.05 about 5 % of the
  time. The tests also cover seed reproducibility and sequential stopping.
* Planted ground truth (240 rows): a real linear relation (population r = 0.928 inside the
  bootstrap CI), a step change at row 150 (found within ±5 rows, shift 5 inside the CI), the
  resulting trend (marked as competing with the step), an anomaly at row 78, and four noise
  columns plus a random categorical. **No noise-only test survives.** A pure-noise table (8
  numeric + 1 categorical, more than 60 tests) yields zero findings. A subgroup difference (treated vs
  control, +2) is recovered.
* The tool runs through the tool service/Guardian inline and from a workspace file, with the
  same findings for the same bytes. Path traversal, unsupported types, both or no sources, and
  empty data are refused. The API test covers JSON, Markdown and extra-field rejection.

## Limits (honest)

* Pure-Python permutation tests are slow. 3000 rows × 20 numeric columns (420 tests) took
  about 40 s on the development machine. A shared work budget (2·10⁸ row-permutations) bounds
  the run. When it runs out, later tests get fewer permutations and may come out as
  `resolution_limited`.
* Permutation tests assume exchangeability. Trend and change-point p-values are optimistic for
  autocorrelated series, and no block permutation is implemented.
* The hold-out half comes from the same dataset, so shared biases (selection, measurement)
  pass through.
* Associations are pairwise. Only measured confounders get a partial correlation, and there
  is no multivariate model, interaction search or causal discovery.
* Datetime parsing covers ISO 8601 and a few fixed formats. Ambiguous `dd/mm` vs `mm/dd` dates
  stay text.
* Nothing is persisted. The hypotheses are not inserted into a discovery project automatically
  (they share its shape, and `spec_dataset` can start one).
