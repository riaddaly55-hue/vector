---
name: vector-handoff
description: End-of-session and end-of-milestone handoff for V.E.C.T.O.R. - push, update docs/next-actions.md, and write the report the supervisor reviews. Use when a directive or milestone is finished, before stopping for a usage limit, or when the owner asks for a report.
---

# Session handoff

The supervisor reviews the work from GitHub, not from this session. Work that is not pushed
does not exist for review.

## Steps

1. **Commit and push** every verified change on the current `claude/*` branch
   (`git -c push.negotiate=true push -u origin <branch>`). Never push to `main`; never force.
   Unfinished work: commit it as `WIP: <what>` on the branch rather than leaving it local.
2. **CI**: wait for the run on the last commit and record its result.
3. **Update `docs/next-actions.md`** (keep it short): last session table (commit, what,
   verified by), exact next actions in order, blockers, owner decisions pending.
4. **Capability catalog**: update maturity only for requirements whose evidence changed, at the
   end of a milestone, not after every small commit.
5. **Write the report** below and give it to the owner as the final message.

## Report format (for the supervisor)

```
DIRECTIVE: <number and title>
BRANCH / HEAD: <branch> @ <short sha>    CI: green | red (<run id>)
DONE:
- <item> — evidence: <test file / command + exact result / doc path>
ACCEPTANCE CRITERIA:
- <criterion> — met | partly | not met — <evidence>
EVALUATION: <table or summary with exact numbers, if the directive had one>
FAILED / NOT DONE: <item — cause>
DECISIONS NEEDED FROM THE OWNER: <numbered, each with the options>
NEXT: <the next 1–3 actions>
```

Rules: exact numbers only; label mocked, fixture and rule-based results as such; never call an
in-progress run passed; never include secrets.
