"""Task graph analysis: structure checks, cycle detection, ordering, parallelism, blocking.

Parallelism is never assumed from distinct ids. Two tasks are reported as able to run
concurrently only when (a) neither reaches the other through dependencies, (b) they declare
no common output, and (c) at most one of them has side effects (any tool other than reads).
Durations are unknown, so the "critical path" is the longest dependency chain by task count.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from vector.planning.schemas import GraphAnalysis, Issue, TaskNode

READ_ONLY_TOOLS = frozenset({"fs.read", "net.fetch", "model.invoke"})


@dataclass
class Structure:
    issues: list[Issue] = field(default_factory=list)
    cycles: list[list[str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def check_structure(tasks: Sequence[TaskNode]) -> Structure:
    """Duplicate ids, unknown or self dependencies, and cycles (each cycle reported)."""
    s = Structure()
    seen: set[str] = set()
    for t in tasks:
        if t.id in seen:
            s.issues.append(
                Issue(
                    code="duplicate_task_id",
                    severity="error",
                    task=t.id,
                    message=f"task id {t.id} is used more than once",
                )
            )
        seen.add(t.id)
    for t in tasks:
        for d in t.depends_on:
            if d == t.id:
                s.issues.append(
                    Issue(
                        code="self_dependency",
                        severity="error",
                        task=t.id,
                        message=f"{t.id} depends on itself",
                    )
                )
            elif d not in seen:
                s.issues.append(
                    Issue(
                        code="unknown_dependency",
                        severity="error",
                        task=t.id,
                        message=f"{t.id} depends on {d}, which is not a task in this plan",
                    )
                )
        if len(set(t.depends_on)) != len(t.depends_on):
            s.issues.append(
                Issue(
                    code="duplicate_dependency",
                    severity="warning",
                    task=t.id,
                    message=f"{t.id} lists the same dependency more than once",
                )
            )
    s.cycles = find_cycles(tasks)
    for c in s.cycles:
        s.issues.append(
            Issue(
                code="dependency_cycle",
                severity="error",
                task=c[0],
                message="dependency cycle: " + " -> ".join([*c, c[0]]),
            )
        )
    return s


def _edges(tasks: Iterable[TaskNode]) -> dict[str, list[str]]:
    ids = {t.id for t in tasks}
    return {t.id: [d for d in dict.fromkeys(t.depends_on) if d in ids and d != t.id] for t in tasks}


def find_cycles(tasks: Sequence[TaskNode]) -> list[list[str]]:
    """Every elementary cycle found by DFS back-edges (one per back-edge), in task order."""
    deps = _edges(tasks)
    colour: dict[str, int] = dict.fromkeys(deps, 0)
    stack: list[str] = []
    cycles: list[list[str]] = []
    keys: set[frozenset[str]] = set()

    def visit(n: str) -> None:
        colour[n] = 1
        stack.append(n)
        for d in deps[n]:
            if colour[d] == 0:
                visit(d)
            elif colour[d] == 1:
                cyc = stack[stack.index(d) :]
                key = frozenset(cyc)
                if key not in keys:
                    keys.add(key)
                    cycles.append(list(reversed(cyc)))
        stack.pop()
        colour[n] = 2

    for t in tasks:
        if colour.get(t.id) == 0:
            visit(t.id)
    return cycles


def topological_order(tasks: Sequence[TaskNode]) -> list[str] | None:
    """Kahn's algorithm. Ties are broken by the user's priority, then by plan position.
    ``None`` if the graph has a cycle."""
    deps = _edges(tasks)
    pos = {t.id: (t.priority, i) for i, t in enumerate(tasks)}
    waiting = {k: len(v) for k, v in deps.items()}
    users: dict[str, list[str]] = {k: [] for k in deps}
    for k, v in deps.items():
        for d in v:
            users[d].append(k)
    ready = sorted((k for k, n in waiting.items() if n == 0), key=pos.__getitem__)
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for u in users[n]:
            waiting[u] -= 1
            if waiting[u] == 0:
                ready.append(u)
        ready.sort(key=pos.__getitem__)
    return order if len(order) == len(deps) else None


def ancestors(tasks: Sequence[TaskNode]) -> dict[str, set[str]]:
    deps = _edges(tasks)
    memo: dict[str, set[str]] = {}

    def up(n: str, trail: frozenset[str]) -> set[str]:
        if n in memo:
            return memo[n]
        out: set[str] = set()
        for d in deps[n]:
            if d in trail:
                continue  # cycles are reported elsewhere
            out |= {d} | up(d, trail | {d})
        memo[n] = out
        return out

    return {t.id: up(t.id, frozenset({t.id})) for t in tasks}


def side_effecting(t: TaskNode) -> bool:
    return any(tool not in READ_ONLY_TOOLS for tool in t.required_tools)


def can_run_together(a: TaskNode, b: TaskNode, anc: dict[str, set[str]]) -> bool:
    if a.id in anc[b.id] or b.id in anc[a.id]:
        return False
    if set(a.outputs) & set(b.outputs):
        return False
    return not (side_effecting(a) and side_effecting(b))


def analyse(tasks: Sequence[TaskNode]) -> GraphAnalysis:
    """Order, depth levels, concurrent groups, critical chain, bottlenecks, blocked tasks.
    Returns an empty analysis for a cyclic graph (validation reports the cycle)."""
    order = topological_order(tasks)
    if order is None:
        return GraphAnalysis()
    by_id = {t.id: t for t in tasks}
    deps = _edges(tasks)
    depth: dict[str, int] = {}
    prev: dict[str, str | None] = {}
    for n in order:
        best, via = 0, None
        for d in deps[n]:
            if depth[d] + 1 > best:
                best, via = depth[d] + 1, d
        depth[n], prev[n] = best, via
    levels: list[list[str]] = [[] for _ in range(max(depth.values(), default=-1) + 1)]
    for n in order:
        levels[depth[n]].append(n)
    anc = ancestors(tasks)
    groups: list[list[str]] = []
    for level in levels:
        remaining = list(level)
        while remaining:
            group = [remaining.pop(0)]
            for n in list(remaining):
                if all(can_run_together(by_id[n], by_id[g], anc) for g in group):
                    group.append(n)
                    remaining.remove(n)
            if len(group) > 1:
                groups.append(group)
    end = max(order, key=lambda n: (depth[n], -order.index(n))) if order else None
    chain: list[str] = []
    while end is not None:
        chain.append(end)
        end = prev[end]
    chain.reverse()
    dependants: dict[str, int] = dict.fromkeys(deps, 0)
    for a in anc.values():
        for x in a:
            dependants[x] += 1
    bottlenecks = [
        n
        for n in order
        if dependants[n] >= 2 and len(deps) > 2 and dependants[n] >= (len(deps) - 1) // 2
    ]
    return GraphAnalysis(
        order=order,
        levels=levels,
        parallel_groups=groups,
        critical_path=chain if len(chain) > 1 else [],
        bottlenecks=bottlenecks,
        blocked=[t.id for t in tasks if t.status == "blocked"],
    )


def propagate_blocked(tasks: list[TaskNode], reasons: dict[str, list[str]]) -> list[TaskNode]:
    """Mark tasks blocked by their own reasons, then every task that depends on a blocked one.
    ``reasons`` maps a task id to why it cannot proceed (unavailable tool, open question)."""
    order = topological_order(tasks) or [t.id for t in tasks]
    by_id = {t.id: t for t in tasks}
    blocked: dict[str, list[str]] = {}
    for n in order:
        t = by_id[n]
        why = list(reasons.get(n, []))
        why += [f"depends on blocked task {d}" for d in t.depends_on if d in blocked]
        if why:
            blocked[n] = why
    return [
        t.model_copy(
            update={
                "status": "blocked" if t.id in blocked else "proposed",
                "blocked_by": blocked.get(t.id, []),
            }
        )
        for t in tasks
    ]


def redundant_edges(tasks: Sequence[TaskNode]) -> list[tuple[str, str]]:
    """Direct dependencies already implied through another dependency (A->C when A->B->C)."""
    anc = ancestors(tasks)
    out: list[tuple[str, str]] = []
    for t in tasks:
        for d in t.depends_on:
            if any(d in anc.get(o, set()) for o in t.depends_on if o != d):
                out.append((t.id, d))
    return out
