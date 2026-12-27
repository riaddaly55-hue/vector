# Test results against a simulation: evidence (Directive #4, capability 17)

Before: the virtual laboratory had no place for measured tables ([`beam.jpg`](../d6/d8/beam.jpg)).
Now the view **Test data** compares a table with equations or one of VECTOR's models. Try mode, 2026-12-27.

| Picture | Published data | Result |
|---|---|---|
| `boiling.jpg` | J. D. Forbes 1857, boiling water, 17 rows | 0.28 °C typical difference; row 12 named as far outside; verdict **shifted to one side**: nearly all rows are measured hotter than calculated |
| `enzyme.jpg`, `ar_enzyme.jpg` | M. A. Treloar 1974, 12 rows | V = 212.7, K = 0.0641, as in R's documentation (212.7, 0.0641); agrees within the scatter |
| `fading.jpg` | K. C. Kwan 1976, 11 rows | two-stage decay, solved as rate equations and fitted; verdict **open**: no repeats |

Automated: `backend/tests/test_lab_compare.py`, including certified values of NIST (Misra1a) and the chat in
English and Arabic; `frontend/src/vlab/vlab.test.ts`.

The first independent review of 2026-12-27 scored 3/5 (units of time, a constant shift and a wrong given scatter were not noticed); the
security audit found that a table heading could freeze the server. All is fixed with tests; the third review scored **4/5**. Result sentences are English in Arabic mode, too.
