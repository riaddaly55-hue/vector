"""Command-line entry point: ``vector serve | doctor | db | token-path | version``."""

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
    cs = settings.codespaces_host()
    base = f"https://{cs}" if cs else f"http://localhost:{settings.port}"
    rule = "-" * 80
    print(f"\n{rule}\n  V.E.C.T.O.R. {__version__}  profile={settings.profile}")
    print(f"\n  Open the HUD: {base}/#token={ctx.token}\n")
    if not settings.admin_actions_enabled:
        print("  Preview mode: administrative actions are disabled.")
    print(f"  (Treat this link like a password.)\n{rule}\n", flush=True)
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


def cmd_secrets(args: argparse.Namespace) -> int:
    """Store, list or delete secrets in the encrypted vault (master key in the OS keyring).
    Values are read without echo and never printed; every change is audited by name only."""
    import getpass
    import json

    from vector.guardian.audit import AuditLog
    from vector.guardian.vault import VAULT_FILENAME, SecretsVault, VaultError

    settings = _settings(args)
    vault = SecretsVault(settings.data_dir / VAULT_FILENAME)
    if args.secrets_command == "status":
        print(json.dumps(vault.status(), indent=2))
        return 0
    action = f"vault.{args.secrets_command}"
    outcome, detail, code = "ok", {"name": args.name, "via": "cli"}, 0
    try:
        if args.secrets_command == "set":
            value = sys.stdin.readline() if args.stdin else getpass.getpass(f"{args.name}: ")
            vault.set(args.name, value)
            print(f"stored {args.name}; restart the gateway to use it")
        elif vault.delete(args.name):
            print(f"deleted {args.name}; restart the gateway to stop using it")
        else:
            print(f"{args.name} is not stored", file=sys.stderr)
            outcome, code = "refused", 1
            detail["code"] = "not_found"
    except VaultError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        outcome, code = "refused", 1
        detail["code"] = exc.code
    audit = AuditLog(settings.data_dir / "audit.db")
    try:
        audit.append("user:owner", action, outcome, detail)
    finally:
        audit.close()
    return code


def cmd_db(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path

    from vector.persistence import DB_FILENAME, Database, PersistenceError

    settings = _settings(args)
    settings.ensure_directories()
    path = settings.data_dir / DB_FILENAME
    action = args.db_command
    try:
        if action == "verify-backup":
            report = Database.verify_file(Path(args.file))
            print(json.dumps(report.to_dict(), indent=2))
            return 0 if report.ok else 1
        if action == "backups":
            for item in Database(path).list_backups():
                print(item)
            return 0
        db = Database.open(path, migrate=False)
        try:
            if action == "status":
                status = db.migration_status()
                print(
                    json.dumps(
                        {
                            "path": str(path),
                            "schema_version": status.current,
                            "latest": status.latest,
                            "pending": list(status.pending),
                        },
                        indent=2,
                    )
                )
                return 0
            if action == "check":
                report = db.check(full=True)
                print(json.dumps(report.to_dict(), indent=2))
                return 0 if report.ok else 1
            if action == "migrate":
                target = args.target
                status = db.migration_status()
                going_down = target is not None and target < status.current
                if going_down and not args.yes:
                    print(
                        "downgrading drops tables and their data; re-run with --yes "
                        "(a backup is taken first)",
                        file=sys.stderr,
                    )
                    return 2
                if status.current > 0 and (status.pending or going_down):
                    print(f"backup: {db.backup(reason='pre-migrate')}")
                for direction, version in db.migrate(target):
                    print(f"{direction:4} {version:04d}")
                print(f"schema_version={db.migration_status().current}")
                return 0
            if action == "backup":
                dest = Path(args.dest) if args.dest else None
                print(db.backup(dest))
                return 0
            if action == "restore":
                if not args.yes:
                    print(
                        "restore replaces the live database (the current file is kept "
                        "aside, not deleted); re-run with --yes",
                        file=sys.stderr,
                    )
                    return 2
                aside = db.restore(Path(args.file))
                print(f"restored from {args.file}; previous database kept at {aside}")
                return 0
        finally:
            db.close()
    except PersistenceError as exc:
        print(f"database error: {exc}", file=sys.stderr)
        return 1
    return 2  # pragma: no cover - argparse restricts choices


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
    db = sub.add_parser("db", help="database status, integrity, migrations, backup/restore")
    db_sub = db.add_subparsers(dest="db_command", required=True)
    db_sub.add_parser("status", help="schema version and pending migrations")
    db_sub.add_parser("check", help="full integrity, foreign-key and schema check")
    migrate = db_sub.add_parser("migrate", help="migrate to the latest (or --target) version")
    migrate.add_argument("--target", type=int, help="schema version to move to")
    migrate.add_argument("--yes", action="store_true", help="confirm a downgrade")
    backup = db_sub.add_parser("backup", help="online backup (default: <data_dir>/backups)")
    backup.add_argument("dest", nargs="?", help="destination file (must not exist)")
    db_sub.add_parser("backups", help="list backups, newest first")
    verify = db_sub.add_parser("verify-backup", help="check a backup file without opening it rw")
    verify.add_argument("file")
    restore = db_sub.add_parser("restore", help="replace the live database with a backup")
    restore.add_argument("file")
    restore.add_argument("--yes", action="store_true", help="confirm the restore")
    db.set_defaults(func=cmd_db)
    sec = sub.add_parser("secrets", help="encrypted secrets vault (master key in the OS keyring)")
    sec_sub = sec.add_subparsers(dest="secrets_command", required=True)
    sec_sub.add_parser("status", help="vault availability and stored names (never values)")
    sec_set = sec_sub.add_parser("set", help="store a secret (prompted without echo)")
    sec_set.add_argument("name")
    sec_set.add_argument("--stdin", action="store_true", help="read the value from stdin")
    sec_del = sec_sub.add_parser("delete", help="delete a stored secret")
    sec_del.add_argument("name")
    sec.set_defaults(func=cmd_secrets)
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
