"""``discovery.analyze_dataset``: pattern discovery on a CSV/JSON table, read-only.

The table comes either inline (``text``) or from a workspace file (``path``) read through the
workspace confinement (traversal, symlink and sensitive-name protection), so Guardian checks
``fs.read`` on that file as well as the R0 capability ``discovery.analysis``. The analysis is
pure computation in this process (``vector.discovery.patterns``): it writes nothing, starts no
process and makes no network call. Results are patterns in the given data and hypotheses
labelled as such; nothing is stored.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from pydantic import Field, model_validator

from vector.discovery import ANALYZE_DATASET, NOT_A_DISCOVERY
from vector.discovery import patternreport as pr
from vector.discovery.datasets import MAX_BYTES, DatasetError, load_table
from vector.discovery.patterns import Options
from vector.tools.base import Args, Out, Tool, ToolContext, define
from vector.tools.models import Limits, ToolError

CAPABILITY = "discovery.analysis"
SUFFIXES = (".csv", ".tsv", ".json", ".txt")
MAX_INLINE = 2_000_000
MAX_TESTS_OUT = 300


class AnalyzeDatasetArgs(Args):
    path: str | None = Field(default=None, min_length=1, max_length=1024)
    text: str | None = Field(default=None, min_length=1, max_length=MAX_INLINE)
    format: Literal["auto", "csv", "tsv", "json"] = "auto"
    name: str = Field(default="", max_length=200)
    alpha: float = Field(default=0.05, gt=0, le=0.2)
    replication_alpha: float = Field(default=0.05, gt=0, le=0.2)
    seed: int = Field(default=1729, ge=0, le=2**31 - 1)
    min_n: int = Field(default=20, ge=10, le=10_000)
    max_permutations: int | None = Field(default=None, ge=99, le=19_999)
    bootstrap: int = Field(default=400, ge=100, le=2000)
    max_analysis_rows: int = Field(default=3000, ge=40, le=5000)
    max_change_points: int = Field(default=3, ge=0, le=5)
    time_column: str | None = Field(default=None, max_length=200)
    columns: list[str] | None = Field(default=None, min_length=1, max_length=50)
    include_tests: bool = True
    include_spec_dataset: bool = False

    @model_validator(mode="after")
    def _one_source(self) -> AnalyzeDatasetArgs:
        if (self.path is None) == (self.text is None):
            raise ValueError("give exactly one of 'path' (a workspace file) or 'text' (inline)")
        return self

    def options(self) -> Options:
        return Options(
            alpha=self.alpha,
            replication_alpha=self.replication_alpha,
            seed=self.seed,
            min_n=self.min_n,
            max_analysis_rows=self.max_analysis_rows,
            max_permutations=self.max_permutations,
            bootstrap=self.bootstrap,
            time_column=self.time_column,
            columns=tuple(self.columns) if self.columns else None,
            max_change_points=self.max_change_points,
        )


class AnalyzeDatasetOut(Out):
    schema_id: str
    dataset: dict[str, Any]
    profile: dict[str, Any]
    method: dict[str, Any]
    status_counts: dict[str, int]
    findings: list[dict[str, Any]]
    anomalies: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    hypothesis_groups: list[dict[str, Any]]
    hypothesis_label: str
    tests: list[dict[str, Any]]
    skipped: list[dict[str, Any]]
    spec_dataset: dict[str, Any] | None
    warnings: list[str]
    statements: list[str]
    markdown: str
    text: str


def _scopes(a: AnalyzeDatasetArgs, ctx: ToolContext) -> list[tuple[str, str | None]]:
    if a.path is None:
        return [(CAPABILITY, ANALYZE_DATASET)]
    if ctx.workspace is None:
        raise ToolError("unavailable", "no workspace is configured", status=503)
    return [("fs.read", str(ctx.workspace.resolve(a.path))), (CAPABILITY, ANALYZE_DATASET)]


def _sources(args: Any, out: Any) -> tuple[str, str, str | None, list[str]]:
    sha = out.dataset.get("sha256")
    if getattr(args, "path", None):
        return ("file", str(args.path), sha, [out.text])
    return ("tool", f"{ANALYZE_DATASET}:{str(sha)[:16]}", sha, [out.text])


def _health(ctx: ToolContext) -> tuple[str, list[str]]:
    return "available", []


def analyze_bytes(raw: bytes | str, a: AnalyzeDatasetArgs, name: str) -> AnalyzeDatasetOut:
    try:
        table = load_table(raw, fmt=a.format, name=name)
        res = pr.run(table, a.options())
    except DatasetError as exc:
        raise ToolError(exc.code, exc.message) from exc
    except ValueError as exc:
        raise ToolError("invalid_request", str(exc)[:500]) from exc
    found = res["findings"]
    lines = [
        f"{f['id']} {f['statement']} (q = {f['q_bh']:.3g}, replicated on the held-out half)"
        for f in found[:10]
    ]
    text = (
        f"Dataset {res['dataset']['name']}: {res['dataset']['rows_analysed']} rows, "
        f"{res['dataset']['columns']} columns; {res['method']['tests']} tests, "
        f"{len(found)} pattern(s) survived FDR {a.alpha:g} and hold-out replication; "
        f"{len(res['anomalies'])} anomaly group(s); {len(res['hypotheses'])} hypotheses "
        "(proposed, untested).\n" + "\n".join(lines) + "\n" + " ".join(res["statements"][:1])
    )
    return AnalyzeDatasetOut(
        schema_id=res["schema"],
        dataset=res["dataset"],
        profile=res["profile"],
        method=res["method"],
        status_counts=res["status_counts"],
        findings=found,
        anomalies=res["anomalies"],
        hypotheses=res["hypotheses"],
        hypothesis_groups=res["hypothesis_groups"],
        hypothesis_label=res["hypothesis_label"],
        tests=res["tests"][:MAX_TESTS_OUT] if a.include_tests else [],
        skipped=res["skipped"],
        spec_dataset=res["spec_dataset"] if a.include_spec_dataset else None,
        warnings=res["warnings"],
        statements=[*res["statements"], NOT_A_DISCOVERY],
        markdown=res["markdown"],
        text=text[:4000],
    )


async def _analyze(a: AnalyzeDatasetArgs, ctx: ToolContext) -> AnalyzeDatasetOut:
    def run() -> AnalyzeDatasetOut:
        if a.path is not None:
            ws = ctx.workspace
            if ws is None:
                raise ToolError("unavailable", "no workspace is configured", status=503)
            real = ws.resolve(a.path)
            if real.suffix.lower() not in SUFFIXES:
                raise ToolError(
                    "unsupported_file_type",
                    f"{real.suffix or 'no suffix'}: datasets must be {', '.join(SUFFIXES)}",
                )
            raw, _st, real = ws.read_bytes(a.path, MAX_BYTES)
            return analyze_bytes(raw, a, a.name or ws.relative(real))
        assert a.text is not None
        return analyze_bytes(a.text, a, a.name or "inline")

    return await asyncio.to_thread(run)


_DESC = (
    "Discover patterns in a CSV/TSV/JSON table (inline or a workspace file): profiling "
    "(types, units, missing values, outliers), pairwise associations (Pearson, Spearman, "
    "Cramér's V, eta²), trends (Mann-Kendall, Sen's slope), change points (CUSUM binary "
    "segmentation) and anomalies; seeded permutation tests, Benjamini-Hochberg FDR, bootstrap "
    "intervals and hold-out replication; survivors become labelled, untested hypotheses."
)


def dataset_tools() -> list[Tool]:
    d = define(
        id=ANALYZE_DATASET,
        name="Discovery Analyze Dataset",
        description=_DESC,
        category="discovery",
        input_model=AnalyzeDatasetArgs,
        output_model=AnalyzeDatasetOut,
        capabilities=(CAPABILITY,),
        risk=0,
        side_effect="none",
        status="implemented",
        note="Pure-Python statistics; permutation resolution and row count are bounded.",
        timeout_s=290.0,
        limits=Limits(
            max_input_bytes=200_000, max_output_bytes=2_000_000, max_file_bytes=MAX_BYTES
        ),
        idempotent=True,
        documentation=_DESC
        + " Requires discovery.analysis (R0); a 'path' additionally needs fs.read on that "
        "file (workspace-confined). Read-only: nothing is written or stored. Associations are "
        "not causation; hypotheses are proposals, never findings.",
    )
    return [Tool(d, AnalyzeDatasetArgs, AnalyzeDatasetOut, _analyze, _scopes, _sources, _health)]
