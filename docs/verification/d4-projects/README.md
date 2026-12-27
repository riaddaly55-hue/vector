# Evidence: long projects (directive 4, capability 15)

2026-12-27. Method and limits: [`docs/projects.md`](../../projects.md). Audited twice, findings fixed. The first review scored
3/5 (slack wrong with few people, small chance of the planned end not shown); fixed, the second review is open.

| Check | Result |
|---|---|
| Critical path of a network of 7 tasks worked out by hand | same length (17 days), same chain, same slack for all 7 |
| 1000 random projects of 7 tasks with 1 to 3 side by side, against the true minimum (every order tried) | never better than possible, the same in 95 %, at most 17 % longer (reviewer: one case of 20 %) |
| Slack of 1362 tasks in 300 random projects with 2 people: each task made that much longer | the end never moved |
| Drawn durations, one task 2-4-12 | half and 80 % points on the days of the exact triangle distribution |
| 600 tasks, through the HUD in a headless browser | adding 100 more takes 0.6 to 1.3 s with a new forecast |
| `tests/test_projects.py` | 45 passed |

Pictures: `board.jpg`, `plan.jpg`, `decisions.jpg`, `detail.jpg` (the generic example), `big_board.jpg`, `big_plan.jpg` (600 made-up
tasks, a trial), `ar_plan.jpg` (Arabic). The titles of the example are English in both languages.
