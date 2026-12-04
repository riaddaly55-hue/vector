"""Manual-only live research validation (Day 12.5). NEVER run in CI.

Runs one real research through the actual V.E.C.T.O.R. stack: settings -> build_context ->
WebClient (with the owner's proxy, if configured) -> OpenAlex/arXiv adapters -> Guardian and
the tool service -> document extractor -> Research Engine -> persistence. Nothing is mocked.

Safety:
* Public, free, key-less providers only (OpenAlex, arXiv). No API key, no paid service.
* A fixed public question by default; no project, privacy "public", so no project context or
  user information is sent anywhere.
* A separate data directory (default: <repo>/.live-validation), never the production one.
* Network retrievals are agent actions that need the user's approval. Without
  ``--approve-retrievals`` the script stops and lists them. With it, it approves only the
  pending executions of this research, printing each URL, through Guardian as the user.
* Refuses to run when the CI environment variable is set.

* ``--only-hosts`` sets ``web_only_hosts``: V.E.C.T.O.R.'s WebClient itself refuses every
  URL and redirect hop whose host is not exactly one of these (HTTPS, port 443), before any
  proxy connection, whatever the proxy or environment would allow.
* Egress audit: every TCP connection and every proxy CONNECT the process opens is recorded and
  checked against the list at the end.

Usage (from backend/):
    uv run python ../scripts/live_research_validation.py --live            # plan only
    uv run python ../scripts/live_research_validation.py --live --approve-retrievals \
        --only-hosts api.openalex.org,export.arxiv.org,arxiv.org \
        --proxy-from-env --proxy-remote-dns --ca-file /path/to/proxy-ca.pem
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from typing import Any

QUESTION = "What is the effect of graphene anodes on lithium-ion battery capacity?"
ROUNDS = 3  # searches -> retrievals -> analysis


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--live", action="store_true", help="required: confirms network access")
    ap.add_argument(
        "--approve-retrievals",
        action="store_true",
        help="approve this research's pending searches and retrievals as the user",
    )
    ap.add_argument("--question", default=QUESTION, help="public research question")
    ap.add_argument("--max-sources", type=int, default=4)
    ap.add_argument(
        "--data-dir", default=str(Path(__file__).resolve().parents[1] / ".live-validation")
    )
    ap.add_argument(
        "--proxy-from-env",
        action="store_true",
        help="use HTTPS_PROXY/NO_PROXY (sets web_proxy_from_env)",
    )
    ap.add_argument(
        "--proxy-remote-dns",
        action="store_true",
        help="let the trusted proxy resolve host names (web_proxy_remote_dns)",
    )
    ap.add_argument("--ca-file", default=None, help="extra CA bundle (web_proxy_ca_file)")
    ap.add_argument(
        "--only-hosts",
        default=None,
        help="comma-separated strict host allowlist enforced by the WebClient (web_only_hosts)",
    )
    args = ap.parse_args()

    if os.environ.get("CI"):
        print("refused: live validation never runs in CI", file=sys.stderr)
        return 2
    if not args.live:
        print(
            "refused: pass --live to confirm that this contacts OpenAlex and arXiv", file=sys.stderr
        )
        return 2

    from vector.api.app import build_context, web_proxy
    from vector.guardian import USER
    from vector.kernel.config import load_settings

    settings = load_settings(
        profile="edge-lite",
        data_dir=args.data_dir,
        scholarly_providers=["openalex", "arxiv"],
        web_proxy_from_env=args.proxy_from_env,
        web_proxy_remote_dns=args.proxy_remote_dns,
        web_proxy_ca_file=args.ca_file,
        web_only_hosts=args.only_hosts.split(",") if args.only_hosts else None,
    )
    proxy = web_proxy(settings)
    audit = EgressAudit(
        proxy.host if proxy else None, proxy.port if proxy else None, settings.web_only_hosts
    )
    audit.install()
    config = {
        "question": args.question,
        "privacy": "public",
        "project": None,
        "providers": settings.scholarly_providers,
        "search_backend_url": settings.search_backend_url,
        "proxy": proxy.describe() if proxy else "direct connections",
        "extra_ca_file": bool(settings.web_proxy_ca_file),
        "strict_hosts": settings.web_only_hosts or "none (any public destination)",
        "max_sources": args.max_sources,
        "mode": "model (no model configured: interpretation is expected to be unavailable)",
        "data_dir": str(settings.data_dir),
        "approve_retrievals": args.approve_retrievals,
    }
    print("configuration:", json.dumps(config, indent=1))
    ctx = build_context(settings)
    engine = ctx.research
    options = {"mode": "model", "max_sources": args.max_sources, "agents": True}

    def run(coro: Any) -> dict[str, Any]:
        return asyncio.run(coro)

    try:
        out = run(
            engine.create(args.question, actor="user:owner", privacy="public", options=options)
        )
        rid = out["run"]["research_id"]
        for _ in range(ROUNDS):
            pending = engine.pending_executions(rid)
            if not pending:
                break
            print(f"\npending approvals ({len(pending)}):")
            for eid in pending:
                rec = ctx.tools.get_record(eid)
                print(f"  {rec.tool_id}: {json.dumps(rec.arguments)[:300]}")
            if not args.approve_retrievals:
                print("\nstopped: re-run with --approve-retrievals to approve them")
                break
            for eid, aid in pending.items():
                if aid:
                    ctx.guardian.resolve(aid, True, by=USER)
                rec = asyncio.run(ctx.tools.execute_approved(eid, by="user:owner"))
                err = (rec.error or {}).get("code", "")
                print(f"  executed {rec.tool_id}: {rec.status} {err}")
            out = run(engine.run(rid, actor="user:owner"))
        summarise(engine, out, Path(settings.data_dir))
    finally:
        ctx.close()
    return audit.report(settings.web_only_hosts)


class EgressAudit:
    """Records every outgoing TCP connection and every proxy CONNECT of this process."""

    def __init__(
        self, proxy_host: str | None, proxy_port: int | None, only: list[str] | None
    ) -> None:
        self.proxy = (proxy_host, proxy_port)
        self.only = only
        self.connections: list[str] = []
        self.tunnels: list[str] = []

    def _stop(self, what: str) -> None:
        """With a strict list, an unauthorized destination aborts the process at once."""
        print(f"\nEGRESS VIOLATION: {what} -- stopping immediately", file=sys.stderr, flush=True)
        os._exit(3)

    def install(self) -> None:
        from vector.tools import net

        real_connect = socket.create_connection
        real_tunnel = net.open_tunnel

        def connect(address: Any, *a: Any, **kw: Any) -> socket.socket:
            dest = f"{address[0]}:{address[1]}"
            self.connections.append(dest)
            if self.only is not None and dest != f"{self.proxy[0]}:{self.proxy[1]}":
                self._stop(f"direct connection to {dest}")
            return real_connect(address, *a, **kw)

        def tunnel(proxy: Any, target: str, port: int, timeout: float) -> socket.socket:
            self.tunnels.append(f"{target}:{port}")
            if self.only is not None and f"{target}:{port}" not in {f"{h}:443" for h in self.only}:
                self._stop(f"proxy CONNECT to {target}:{port}")
            return real_tunnel(proxy, target, port, timeout)

        socket.create_connection = connect  # type: ignore[assignment]
        net.open_tunnel = tunnel  # type: ignore[assignment]

    def report(self, only: list[str] | None) -> int:
        proxy = f"{self.proxy[0]}:{self.proxy[1]}"
        direct = [c for c in self.connections if c != proxy]
        print("\negress audit:")
        print(
            f"  TCP connections: {len(self.connections)} (to the proxy: "
            f"{len(self.connections) - len(direct)}, other: {direct or 'none'})"
        )
        counts: dict[str, int] = {}
        for t in self.tunnels:
            counts[t] = counts.get(t, 0) + 1
        print(f"  proxy CONNECT targets: {json.dumps(counts)}")
        if only is None:
            return 0
        allowed = {f"{h}:443" for h in only}
        bad = [t for t in self.tunnels if t not in allowed] + direct
        print(
            "  RESULT:",
            "no destination outside the strict list was contacted"
            if not bad
            else f"VIOLATION {bad}",
        )
        return 1 if bad else 0


def summarise(engine: Any, out: dict[str, Any], data_dir: Path) -> None:
    run = out["run"]
    print(f"\nresearch {run['research_id']} run {run['seq']} ({run['id']}): {run['status']}")
    print("stages:")
    for s in out["stages"]:
        note = s["output"].get("note") or ""
        print(f"  {s['stage']:<18} {s['status']:<12} {note[:90]}")
    research = engine.get(run["research_id"])
    print("sources:")
    for s in research["sources"]:
        doc = engine.source(s["id"]).get("document") or {}
        print(f"  [{s['status']}] {s['kind']} {s['ref'][:90]}")
        if doc:
            print(
                f"      extraction={doc.get('status')} format={doc.get('format')} "
                f"chars={doc.get('text_chars')} sha256={(s.get('content_sha256') or '')[:16]} "
                f"retrieved_at={s.get('retrieved_at')}"
            )
    rep = (out.get("report") or {}).get("body") or {}
    comp = rep.get("completeness", {})
    print("completeness:", json.dumps(comp, indent=1)[:1500])
    print(
        f"evidence items: {len(out['evidence'])}, contradictions: "
        f"{len(out['contradictions'])}, hypotheses: {len(out['hypotheses'])}, "
        f"references: {len(rep.get('references', []))}, "
        f"traceable: {rep.get('traceability', {}).get('traceable')}"
    )
    md = (out.get("report") or {}).get("markdown") or ""
    path = data_dir / f"report-{run['id']}.md"
    path.write_text(md, encoding="utf-8")
    print(f"report written to {path}")
    full = data_dir / f"run-{run['id']}.json"
    full.write_text(
        json.dumps({"research": research, "run": out}, indent=1, default=str), encoding="utf-8"
    )
    print(f"complete run written to {full}")
    acq = next((s for s in out["stages"] if s["stage"] == "acquire"), None)
    if acq:
        for x in acq["output"].get("skipped", []):
            print(f"  skipped (not in the strict list): {x['ref'][:100]}")
        for x in acq["output"].get("failed", []):
            print(f"  failed: {x.get('ref', '')[:100]} {json.dumps(x.get('error'))[:160]}")
    print("NOTE: live sources, rule-based analysis; this is not validated research.")


if __name__ == "__main__":
    raise SystemExit(main())
