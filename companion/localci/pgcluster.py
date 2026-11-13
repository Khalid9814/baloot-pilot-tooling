#!/usr/bin/env python3
"""Own one loopback-only PostgreSQL cluster per major for disposable local CI."""

from __future__ import annotations

import argparse
import getpass
import ipaddress
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Any


class PgError(RuntimeError):
    pass


DB_NAME = re.compile(r"\A[a-z][a-z0-9_]{0,62}\Z")
TEMPLATE_NAME = re.compile(r"\Alocalci_tpl_(\d+)_([0-9a-f]{12})\Z")
MANAGED_BEGIN = "# BEGIN localci managed settings"
MANAGED_END = "# END localci managed settings"


def validate_database_url(value: str) -> urllib.parse.SplitResult:
    """Parse a PostgreSQL URL and fail closed unless its destination is loopback."""
    try:
        parsed = urllib.parse.urlsplit(value)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise PgError(f"invalid PostgreSQL URL: {exc}") from exc
    if parsed.scheme.lower() not in {"postgres", "postgresql"} or not host:
        raise PgError("expected a PostgreSQL URL with an explicit loopback host")
    if host.lower() != "localhost":
        try:
            if not ipaddress.ip_address(host).is_loopback:
                raise PgError("refusing a PostgreSQL URL with a non-loopback host")
        except ValueError as exc:
            raise PgError("refusing a PostgreSQL URL with a non-numeric loopback host") from exc
    if port is not None and not 1 <= port <= 65535:
        raise PgError("PostgreSQL URL port is outside 1..65535")
    forbidden = {"host", "hostaddr", "service", "servicefile", "options"}
    query_keys = {key.lower() for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)}
    if query_keys & forbidden:
        raise PgError("refusing a PostgreSQL URL with a host or connection override")
    if not parsed.path or parsed.path == "/":
        raise PgError("PostgreSQL URL must name a database")
    return parsed


def quote_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _clean_pg_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("PG") or key.lower() == "database_url" or key.lower().endswith(("_database_url", "_pg_url")):
            env.pop(key, None)
    return env


def _major_version(binary: str) -> int | None:
    try:
        result = subprocess.run([binary, "--version"], check=True, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"\b(?:PostgreSQL\)?\s+)?(\d+)(?:\.\d+)?", result.stdout + result.stderr)
    return int(match.group(1)) if match else None


def find_pg_tool(name: str, major: int | None = None) -> str:
    candidates: list[Path] = []
    extraction = os.environ.get("LOCALCI_PG_EXTRACT_ROOT")
    if extraction and major == 18:
        candidates.append(Path(extraction) / "usr/lib/postgresql/18/bin" / name)
    found = shutil.which(name)
    if found:
        candidates.append(Path(found))
    if major is not None:
        candidates.extend([
            Path(f"/usr/lib/postgresql/{major}/bin/{name}"),
            Path(f"/usr/pgsql-{major}/bin/{name}"),
            Path(f"/opt/homebrew/opt/postgresql@{major}/bin/{name}"),
        ])
    candidates.extend(Path(path) / name for path in ("/usr/local/pgsql/bin",))
    seen: set[str] = set()
    for candidate in candidates:
        value = str(candidate)
        if value in seen or not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        seen.add(value)
        version = _major_version(value)
        if version is not None and (major is None or version == major):
            return value
    expected = f"PostgreSQL {major}" if major else "PostgreSQL"
    raise PgError(f"could not find an executable {name} for {expected}")


def missing_pg_tools(major: int) -> list[str]:
    """Return required PostgreSQL binaries absent for this major."""
    missing: list[str] = []
    for name in ("initdb", "pg_ctl", "psql"):
        try:
            find_pg_tool(name, major)
        except PgError:
            missing.append(name)
    return missing


class PgManager:
    def __init__(self, major: int = 16, root: Path | None = None, port: int | None = None):
        if major < 10:
            raise PgError(f"unsupported PostgreSQL major: {major}")
        if port is not None and not 1 <= port <= 65535:
            raise PgError(f"unsupported PostgreSQL port: {port}")
        self.major = major
        self.requested_port = port
        override = os.environ.get("LOCALCI_PG_ROOT")
        base_root = Path(override) if override else Path.home() / "work" / "localci-pg"
        self.root = (root or (base_root / str(major))).expanduser()
        self.root = self.root.absolute()
        self.data = self.root / "data"
        self.state_path = self.root / "state.json"
        self.marker_path = self.root / ".localci-managed.json"
        self.log_path = self.root / "postgresql.log"
        self.username = getpass.getuser()

    def _write_json(self, path: Path, value: dict[str, Any]) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    def _ensure_root(self, initialize: bool = False) -> None:
        if self.root.is_symlink():
            raise PgError(f"refusing symlink cluster root: {self.root}")
        if not self.root.exists():
            if not initialize:
                raise PgError(f"PostgreSQL {self.major} cluster is not initialized; run `pgcluster.py --major {self.major} up` first")
            self.root.mkdir(parents=True, mode=0o700)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        if not self.marker_path.exists():
            contents = list(self.root.iterdir())
            if contents or not initialize:
                raise PgError(f"refusing to use unmarked directory as localci cluster: {self.root}")
            self._write_json(self.marker_path, {
                "schema": 1,
                "root": str(self.root.resolve()),
                "owner_uid": getattr(os, "getuid", lambda: None)(),
            })
        try:
            marker = json.loads(self.marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PgError(f"invalid localci cluster marker: {exc}") from exc
        if marker.get("schema") != 1 or marker.get("root") != str(self.root.resolve()):
            raise PgError("localci cluster marker does not match this directory")
        owner_uid = getattr(os, "getuid", lambda: None)()
        if owner_uid is not None and marker.get("owner_uid") != owner_uid:
            raise PgError("localci cluster belongs to a different operating-system user")

    def _load_state(self, initialize: bool = False) -> dict[str, Any]:
        self._ensure_root(initialize=initialize)
        if not self.state_path.exists():
            if not initialize or self.data.exists():
                raise PgError("localci cluster state is missing; refusing to guess ownership")
            state: dict[str, Any] = {
                "schema": 1,
                "root": str(self.root.resolve()),
                "data_dir": str(self.data),
                "port": None,
                "username": self.username,
                "active_template": None,
                "templates": [],
                "databases": [],
            }
            return state
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PgError(f"invalid localci cluster state: {exc}") from exc
        if state.get("schema") != 1 or state.get("root") != str(self.root.resolve()) or state.get("data_dir") != str(self.data):
            raise PgError("localci cluster state does not match this directory")
        if state.get("username") != self.username:
            raise PgError("localci cluster was initialized for another operating-system user")
        return state

    def _save_state(self, state: dict[str, Any]) -> None:
        self._write_json(self.state_path, state)

    def _allocate_port(self) -> int:
        rng = random.SystemRandom()
        for _ in range(200):
            port = rng.randrange(55000, 60000)
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
            finally:
                sock.close()
        raise PgError("could not reserve a free loopback port in 55000..59999")

    def _write_server_config(self, port: int) -> None:
        config = self.data / "postgresql.conf"
        hba = self.data / "pg_hba.conf"
        if not config.is_file() or not hba.is_file():
            raise PgError("PostgreSQL data directory is incomplete")
        text = config.read_text(encoding="utf-8")
        start = text.find(MANAGED_BEGIN)
        if start >= 0:
            end = text.find(MANAGED_END, start)
            if end < 0:
                raise PgError("managed PostgreSQL config block is incomplete")
            end += len(MANAGED_END)
            if end < len(text) and text[end] == "\n":
                end += 1
            text = text[:start] + text[end:]
        block = (
            f"{MANAGED_BEGIN}\n"
            "listen_addresses = '127.0.0.1'\n"
            "unix_socket_directories = ''\n"
            f"port = {port}\n"
            "timezone = 'UTC'\n"
            "log_timezone = 'UTC'\n"
            f"{MANAGED_END}\n"
        )
        config.write_text(text.rstrip() + "\n\n" + block, encoding="utf-8")
        hba.write_text(
            "# localci-managed: this disposable cluster accepts loopback only\n"
            "local all all trust\n"
            "host all all 127.0.0.1/32 trust\n"
            "host all all ::1/128 trust\n",
            encoding="utf-8",
        )

    def _pgctl(self) -> str:
        return find_pg_tool("pg_ctl", self.major)

    def _psql(self) -> str:
        return find_pg_tool("psql", self.major)

    def _is_running(self) -> bool:
        if not self.data.exists():
            return False
        result = subprocess.run(
            [self._pgctl(), "-D", str(self.data), "status"],
            env=_clean_pg_env(), capture_output=True, text=True,
        )
        return result.returncode == 0

    def _psql_query(self, state: dict[str, Any], database: str, query: str) -> str:
        result = subprocess.run(
            [self._psql(), "--no-psqlrc", "-X", "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1",
             "-p", str(state["port"]), "-U", self.username, "-d", database, "-At", "-c", query],
            env=_clean_pg_env(), capture_output=True, text=True,
        )
        if result.returncode:
            detail = (result.stderr or result.stdout).strip()
            raise PgError(f"psql failed ({result.returncode}): {detail}")
        return result.stdout.strip()

    def _verify_server(self, state: dict[str, Any]) -> None:
        version = self._psql_query(state, "postgres", "SHOW server_version_num")
        timezone = self._psql_query(state, "postgres", "SHOW timezone")
        listen = self._psql_query(state, "postgres", "SHOW listen_addresses")
        port = self._psql_query(state, "postgres", "SHOW port")
        try:
            actual_major = int(version) // 10000
        except ValueError as exc:
            raise PgError(f"could not determine PostgreSQL server major from server_version_num={version!r}") from exc
        if actual_major != self.major:
            raise PgError(f"expected PostgreSQL {self.major}, got server_version_num={version}")
        if timezone != "UTC":
            raise PgError(f"PostgreSQL cluster timezone must be UTC, SHOW timezone returned {timezone!r}")
        if listen != "127.0.0.1":
            raise PgError(f"PostgreSQL cluster must listen only on 127.0.0.1, got {listen!r}")
        if port != str(state["port"]):
            raise PgError(f"PostgreSQL port mismatch: state={state['port']} server={port}")

    def up(self) -> str:
        state = self._load_state(initialize=True)
        if not self.data.exists():
            self.data.mkdir(mode=0o700)
            initdb = find_pg_tool("initdb", self.major)
            result = subprocess.run(
                [initdb, "-D", str(self.data), "--username", self.username, "--encoding", "UTF8",
                 "--locale", "C.UTF-8", "--auth-local", "trust", "--auth-host", "trust"],
                env=_clean_pg_env(), capture_output=True, text=True,
            )
            if result.returncode:
                raise PgError(f"initdb failed ({result.returncode}): {(result.stderr or result.stdout).strip()}")
        elif not (self.data / "PG_VERSION").is_file():
            raise PgError("existing data directory has no PG_VERSION; refusing to initialize over it")
        version = (self.data / "PG_VERSION").read_text(encoding="utf-8").strip()
        if version != str(self.major):
            raise PgError(f"localci data directory is PostgreSQL {version}, expected {self.major}")
        if self.requested_port is not None:
            if state.get("port") not in (None, self.requested_port):
                raise PgError(f"cluster port is {state['port']}, requested {self.requested_port}")
            state["port"] = self.requested_port
        elif not state.get("port"):
            state["port"] = self._allocate_port()
        if self._is_running():
            self._verify_server(state)
            self._save_state(state)
            return self.url(state, "postgres")
        if not self._port_is_free(int(state["port"])):
            if self.requested_port is not None:
                raise PgError(f"requested loopback PostgreSQL port {self.requested_port} is already in use")
            state["port"] = self._allocate_port()
        self._write_server_config(int(state["port"]))
        self._save_state(state)
        result = subprocess.run(
            [self._pgctl(), "-D", str(self.data), "-l", str(self.log_path), "-w", "-t", "60", "start"],
            env=_clean_pg_env(), capture_output=True, text=True,
        )
        if result.returncode:
            log_tail = ""
            if self.log_path.exists():
                log_tail = "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-30:])
            raise PgError(f"pg_ctl start failed ({result.returncode}): {(result.stderr or result.stdout).strip()}\n{log_tail}")
        self._verify_server(state)
        self._save_state(state)
        return self.url(state, "postgres")

    @staticmethod
    def _port_is_free(port: int) -> bool:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False
        finally:
            sock.close()

    def down(self) -> str:
        state = self._load_state()
        if not self._is_running():
            return f"localci PostgreSQL {self.major} is already down"
        result = subprocess.run(
            [self._pgctl(), "-D", str(self.data), "-m", "fast", "-w", "-t", "60", "stop"],
            env=_clean_pg_env(), capture_output=True, text=True,
        )
        if result.returncode:
            raise PgError(f"pg_ctl stop failed ({result.returncode}): {(result.stderr or result.stdout).strip()}")
        return f"stopped localci PostgreSQL {self.major}"

    def _database_exists(self, state: dict[str, Any], name: str) -> bool:
        safe_name = name.replace("'", "''")
        return self._psql_query(state, "postgres", f"SELECT 1 FROM pg_database WHERE datname = '{safe_name}'") == "1"

    def _create_database(self, state: dict[str, Any], name: str, template: str | None = None) -> None:
        query = f"CREATE DATABASE {quote_ident(name)}"
        if template:
            query += f" TEMPLATE {quote_ident(template)}"
        self._psql_query(state, "postgres", query)

    def create_workflow_role(self, name: str, password: str | None = None) -> None:
        if not DB_NAME.fullmatch(name):
            raise PgError(f"workflow PostgreSQL role has an unsupported identity: {name!r}")
        state = self._load_state()
        escaped = name.replace("'", "''")
        exists = self._psql_query(state, "postgres", f"SELECT 1 FROM pg_roles WHERE rolname = '{escaped}'") == "1"
        if exists:
            return
        query = f"CREATE ROLE {quote_ident(name)} LOGIN SUPERUSER"
        if password is not None:
            query += " PASSWORD '" + password.replace("'", "''") + "'"
        self._psql_query(state, "postgres", query)

    def create_workflow_database(self, name: str, owner: str) -> bool:
        if not DB_NAME.fullmatch(name) or not DB_NAME.fullmatch(owner):
            raise PgError("workflow database and owner must be PostgreSQL identifiers")
        self.create_workflow_role(owner)
        state = self._load_state()
        if self._database_exists(state, name):
            return False
        self._psql_query(state, "postgres", f"CREATE DATABASE {quote_ident(name)} OWNER {quote_ident(owner)}")
        state["databases"].append(name)
        self._save_state(state)
        return True

    def cleanup_workflow_databases(self) -> list[str]:
        """Drop lane databases, preserving only PostgreSQL's initialized defaults."""
        state = self._load_state()
        rows = self._psql_query(state, "postgres", "SELECT datname FROM pg_database ORDER BY datname").splitlines()
        protected = {"postgres", "template0", "template1"}
        created = [name for name in rows if name not in protected]
        for name in created:
            self._psql_query(state, "postgres", f"DROP DATABASE {quote_ident(name)} WITH (FORCE)")
        state["databases"] = []
        state["templates"] = []
        state["active_template"] = None
        self._save_state(state)
        return created

    def _drop_created_database(self, state: dict[str, Any], name: str) -> None:
        self._psql_query(state, "postgres", f"DROP DATABASE {quote_ident(name)}")

    def url(self, state: dict[str, Any], database: str) -> str:
        user = urllib.parse.quote(self.username, safe="")
        return f"postgresql://{user}@127.0.0.1:{state['port']}/{database}?schema=public"

    def template(self, worktree: Path) -> tuple[str, bool]:
        worktree = worktree.resolve()
        if not worktree.is_dir():
            raise PgError(f"worktree is not a directory: {worktree}")
        sha_result = subprocess.run(
            ["git", "-C", str(worktree), "rev-parse", "--verify", "HEAD"],
            capture_output=True, text=True,
        )
        if sha_result.returncode:
            raise PgError(f"could not read worktree HEAD: {sha_result.stderr.strip()}")
        sha = sha_result.stdout.strip()
        if not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
            raise PgError("git rev-parse returned an invalid worktree SHA")
        template_name = f"localci_tpl_{self.major}_{sha[:12].lower()}"
        db_url = self.up()
        state = self._load_state()
        if self._database_exists(state, template_name):
            if template_name not in state["templates"]:
                raise PgError(f"database {template_name} exists but is not registered as a localci template; refusing to adopt it")
            timezone = self._psql_query(state, template_name, "SHOW timezone")
            if timezone != "UTC":
                raise PgError(f"existing template {template_name} has timezone {timezone!r}, expected UTC")
            state["active_template"] = template_name
            self._save_state(state)
            return template_name, True
        if template_name not in state["templates"]:
            state["templates"].append(template_name)
            self._save_state(state)
        try:
            self._create_database(state, template_name)
        except PgError:
            state["templates"].remove(template_name)
            self._save_state(state)
            raise
        migrate_env = _clean_pg_env()
        migrate_env["DATABASE_URL"] = db_url.rsplit("/postgres?", 1)[0] + f"/{template_name}?schema=public"
        migrate_env["TZ"] = "UTC"
        command = ["npm", "--prefix", "apps/api", "run", "db:migrate:deploy"]
        result = subprocess.run(command, cwd=worktree, env=migrate_env, text=True)
        if result.returncode:
            try:
                self._drop_created_database(state, template_name)
            except PgError as cleanup_error:
                raise PgError(f"migration failed with exit {result.returncode}; cleanup also failed: {cleanup_error}")
            state["templates"].remove(template_name)
            self._save_state(state)
            raise PgError(f"template migration command failed with exit {result.returncode}: {' '.join(command)}")
        timezone = self._psql_query(state, template_name, "SHOW timezone")
        if timezone != "UTC":
            try:
                self._drop_created_database(state, template_name)
            except PgError as cleanup_error:
                raise PgError(f"new template has timezone {timezone!r}, and cleanup failed: {cleanup_error}")
            state["templates"].remove(template_name)
            self._save_state(state)
            raise PgError(f"new template has timezone {timezone!r}, expected UTC")
        state["active_template"] = template_name
        self._save_state(state)
        return template_name, False

    def new(self, name: str) -> str:
        if (not DB_NAME.fullmatch(name) or name.startswith("localci_tpl_")
                or not (name.startswith("localci_") or "_disposable_" in name)):
            raise PgError("database names must use localci_ or an existing *_disposable_* workflow namespace")
        self.up()
        state = self._load_state()
        template = state.get("active_template")
        if not template or not TEMPLATE_NAME.fullmatch(template) or not self._database_exists(state, template):
            raise PgError(f"no migrated PostgreSQL {self.major} template is active; run `pgcluster.py --major {self.major} template <repo-worktree>` first")
        if TEMPLATE_NAME.fullmatch(template).group(1) != str(self.major):
            raise PgError(f"active template {template} does not belong to PostgreSQL {self.major}")
        if self._database_exists(state, name):
            raise PgError(f"database {name} already exists; refusing to touch it")
        self._create_database(state, name, template)
        state["databases"].append(name)
        self._save_state(state)
        if self._psql_query(state, name, "SHOW timezone") != "UTC":
            try:
                self._drop_created_database(state, name)
            finally:
                state["databases"].remove(name)
                self._save_state(state)
            raise PgError(f"new database {name} did not inherit timezone UTC")
        return self.url(state, name)

    def drop(self, name: str) -> str:
        if (not DB_NAME.fullmatch(name) or name.startswith("localci_tpl_")
                or not (name.startswith("localci_") or "_disposable_" in name)):
            raise PgError("drop accepts only managed localci_ or *_disposable_* databases; templates are protected")
        self.up()
        state = self._load_state()
        if name not in state["databases"]:
            raise PgError(f"database {name} is not registered as created by localci; refusing to touch it")
        if self._database_exists(state, name):
            self._drop_created_database(state, name)
        state["databases"].remove(name)
        self._save_state(state)
        return f"dropped {name}"


def run_qualification(command: list[str], major: int = 18) -> int:
    """Run one PG18 qualification with an isolated, disposable cluster root."""
    if major != 18:
        raise PgError("disposable qualification runs are restricted to PostgreSQL 18")
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise PgError("qualification requires a command after `--`")

    root = Path(tempfile.mkdtemp(prefix="localci-pg18-"))
    manager = PgManager(major, root=root)
    env = _clean_pg_env()
    env["LOCALCI_PG_ROOT"] = str(root)
    try:
        result = subprocess.run(command, env=env, check=False)
        return_code = result.returncode
    finally:
        try:
            if manager.root.is_symlink():
                raise PgError("disposable cluster root became a symlink")
            if manager.data.exists():
                if manager.data.is_symlink():
                    raise PgError("disposable data directory became a symlink")
                manager._load_state()
                if manager._is_running():
                    manager.down()
                    if manager._is_running():
                        raise PgError("PostgreSQL still reports as running after shutdown")
        except (PgError, OSError, subprocess.SubprocessError) as exc:
            raise PgError(f"could not stop disposable PostgreSQL 18; preserving {root}: {exc}") from exc
        shutil.rmtree(root)
    return return_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--major", type=int, default=16, help="PostgreSQL major version (default: 16)")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("up", help="initialize or start the local loopback PostgreSQL cluster")
    sub.add_parser("down", help="stop only the localci-managed cluster")
    template_parser = sub.add_parser("template", help="create or reuse the migrated worktree template")
    template_parser.add_argument("repo_worktree", type=Path)
    new_parser = sub.add_parser("new", help="create a disposable workflow-namespaced database from the active template")
    new_parser.add_argument("name")
    drop_parser = sub.add_parser("drop", help="drop a database created by localci")
    drop_parser.add_argument("name")
    qualification_parser = sub.add_parser(
        "qualification", help="run one command with a fresh disposable PostgreSQL 18 cluster"
    )
    qualification_parser.add_argument("qualification_command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.action == "qualification":
        try:
            return run_qualification(args.qualification_command, args.major)
        except (PgError, OSError, subprocess.SubprocessError) as exc:
            print(f"pgcluster.py: error: {exc}", file=sys.stderr)
            return 2
    manager = PgManager(args.major)
    try:
        if args.action == "up":
            print(manager.up())
        elif args.action == "down":
            print(manager.down())
        elif args.action == "template":
            name, reused = manager.template(args.repo_worktree)
            print(f"{'reused' if reused else 'created'} {name}")
        elif args.action == "new":
            print(manager.new(args.name))
        elif args.action == "drop":
            print(manager.drop(args.name))
    except (PgError, OSError) as exc:
        print(f"pgcluster.py: error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
