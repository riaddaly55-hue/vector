# ADR-0031: Durable job queue and mission recovery after a restart

**Status:** Accepted (2026-12-15). Implements the local adapter of [ADR-0003](0003-local-job-queue.md).

## Context
Missions ran as asyncio tasks held only in the gateway's memory. When the process stopped, the
stored mission still said `running`. On the next start the service marked it `failed` and
cancelled every step that had not started. Nothing recorded which process owned a run, and the
owner could not continue the mission.

## Decision
- **Queue.** A new layer `vector.jobs` sits just above persistence. It stores jobs in a `job`
  table (migration 0020) in `vector.db`. No daemon and no new dependency.
  - Fields: kind, JSON payload, priority, `run_after` (delay or backoff), attempts and
    `max_attempts`, result and error.
  - Lease: an owner id (`host:pid:random`) and `lease_until`.
- **Claiming.** A job is claimed inside a `BEGIN IMMEDIATE` transaction, so each job goes to
  exactly one worker. A test checks this with four threads on four connections.
  - Times are compared in Python, because ISO strings do not sort correctly as text.
- **Dedup.** At most one queued or running job per `dedup_key`. A partial unique index enforces
  this, and the service checks it before inserting.
- **Failure handling.**
  - A retryable failure is queued again with exponential backoff (2^attempt seconds, capped at
    300 s) until the attempts run out.
  - Any other failure is final.
  - The worker renews its lease while a job runs.
- **Recovery.** `JobQueue.recover(rerunnable=...)` runs when the mission service starts. It
  settles jobs left `running` by another owner:
  - kinds declared safe to re-run go back to the queue;
  - every other job becomes `interrupted`.
- **Mission runs are jobs.**
  - Start, approval decisions and resume each enqueue a `mission.run` job with key
    `mission:<id>`. The process claims the job and runs it immediately, so there is no added
    latency.
  - The job ends `succeeded` or `failed` with the run.
  - A run held by another process is refused (`busy`).
- **Missions cut off mid-run.** After a restart, a mission left mid-run becomes `interrupted`, a
  new non-terminal status. It is not marked failed, and nothing runs on its own.
  - A step that was running when the process stopped:
    - goes back to `pending` if its tool is idempotent and writes nothing (side effect `none`,
      `compute` or `network_read`);
    - otherwise it is recorded as `failed` (`interrupted`), because its result was never recorded.
  - Steps that never started stay `pending`.
  - The owner then either:
    - **resumes** it (`POST /api/v1/missions/{id}/resume`, workspace "Resume mission"). Pending
      steps run through the tool service and Guardian exactly as before, and dependants of a
      failed step are skipped by the usual rules; or
    - **cancels** it.
- **Unchanged.**
  - A mission waiting for the owner's approval still waits.
  - No approval is granted by a restart.
  - A Coordinator outcome still waiting for an approval at shutdown is recorded as interrupted,
    as before.

## Consequences
- No mission is left `running` forever, and work that never started is not thrown away.
- The owner decides whether a cut-off mission continues. A restart never increases what runs
  without the owner.
- Verified with a real process killed with SIGKILL while a step ran
  (`test_a_gateway_killed_mid_step_leaves_a_recoverable_record`). The next gateway finds the
  interrupted job and mission, and a resume runs as a new job.
- Limits:
  - single host;
  - research runs use the queue since 2026-12-15 (`research.run`, one per research, optional
    background mode; see research.md). Simulations do not: each is a sandboxed tool execution
    capped at 120 s wall clock (15 s default) inside the scientific worker's own bounded queue,
    and tool executions already recover after a restart, so a job adds no protection yet.
    The memory index sync is a `memory.index_sync` job (2026-12-15), enqueued at start-up
    after recovery and run by the gateway's `Worker` (started in the lifespan, stopped at
    shutdown) in a daemon thread; its counts are stored on the job;
  - the gateway `Worker` runs only `memory.index_sync`; missions and research claim their
    own jobs and run them in process;
  - no Celery or Redis adapter;
  - throughput not measured.
