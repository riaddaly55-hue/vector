"""Command-line entry point: ``vector serve | doctor | token-path | version``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from vector import __version__
from vector.kernel.config import PROFILES, load_settings
from vector.kernel.errors import ConfigError
from vector.kernel.logging import configure_logging


def _settings(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    overrides = {}
    if args.profile:
        overrides["profile"] = args.profile
    return load_settings(**overrides)


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from vector.api.app import build_context, create_app

    settings = _settings(args)
    configure_logging(settings.log_level, settings.log_json)
    ctx = build_context(settings)
    app = create_app(settings, ctx)
    host = "127.0.0.1" if settings.host in ("localhost",) else settings.host
    # The fragment (#...) is never sent to the server nor written to logs.
    print(f"\n  V.E.C.T.O.R. {__version__}  profile={settings.profile}")
    cs = settings.codespaces_host()
    base = f"https://{cs}" if cs else f"http://localhost:{settings.port}"
    print(f"  Open the HUD: {base}/#token={ctx.token}")
    if not settings.admin_actions_enabled:
        print("  Preview mode: administrative actions are disabled.")
    print("  (Treat this link like a password.)\n", flush=True)
    uvicorn.run(
        app,
        host=host,
        port=settings.port,
        workers=1,
        ws="wsproto",
        log_config=None,
        access_log=True,
    )
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from vector.doctor import run_doctor

    return run_doctor(_settings(args), as_json=args.json)


def cmd_token_path(args: argparse.Namespace) -> int:
    from vector.api.auth import token_path

    print(token_path(_settings(args).data_dir))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vector", description="V.E.C.T.O.R. platform")
    parser.add_argument("--profile", choices=PROFILES, help="configuration profile")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve", help="run the API + HUD server").set_defaults(func=cmd_serve)
    doctor = sub.add_parser("doctor", help="check environment and installation health")
    doctor.add_argument("--json", action="store_true", help="machine-readable output")
    doctor.set_defaults(func=cmd_doctor)
    sub.add_parser("token-path", help="print where the API token is stored").set_defaults(
        func=cmd_token_path
    )
    sub.add_parser("version", help="print version").set_defaults(
        func=lambda _a: print(__version__) or 0
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
