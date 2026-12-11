"""`insureco db-init`: the database's extension, schemas, roles and grants.

Runs as the master user and is idempotent: a role whose secret already holds a URL
keeps its password, so a second run changes no role's password. Each role's URL goes
to its secret only after the SQL has committed. A failure between the two leaves an
empty secret on a first run, which the next run fills; during `--rotate` it leaves
the old URL against the new password, so the error says to run `--rotate` again.
"""

import secrets as random
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from insureco.connect import connect
from insureco.db_secrets import Secrets

DATABASE = "insureco"
APP, AGENT, MEMORY = "insureco_app", "insureco_agent", "insureco_memory"
ROLES = (APP, AGENT, MEMORY)
# The schemas a role searches. `vector` lives in `public`, so the agent and
# memory roles need it on their path.
SEARCH_PATH = {
    APP: ("app",),
    AGENT: ("agent", "public"),
    MEMORY: ("agent", "public"),
}
OWNS = {APP: "app", AGENT: "agent"}
STORE_TABLES = ("store", "store_vectors")
CA_BUNDLE = (
    Path(__file__).resolve().parents[2] / "infra" / "certs" / "global-bundle.pem"
)


class DbInitError(Exception):
    """The database can't be set up as asked."""


def secret_name(env_name: str, role: str) -> str:
    """The secret holding ``role``'s URL; the data stack creates it empty."""
    return f"insureco-{env_name}/database/{role}"


@dataclass(frozen=True)
class Login:
    role: str
    password: str
    new: bool  # the password is fresh, so the role and its secret both change


def role_url(role: str, password: str, host: str, port: str) -> str:
    """A role's URL: verified TLS, and no options, since search_path is on the role."""
    return (
        f"postgresql://{role}:{quote(password, safe='')}@{host}:{port}/{DATABASE}"
        f"?sslmode=verify-full&sslrootcert={quote(str(CA_BUNDLE), safe='/')}"
    )


def password_of(url: str) -> str:
    password = urlsplit(url).password
    if not password:
        raise DbInitError("A role's secret holds a URL without a password.")
    return unquote(password)


def choose_logins(secrets: Secrets, env_name: str, rotate: bool) -> list[Login]:
    """Reuse each role's password from its secret, or make a new one."""
    logins = []
    for role in ROLES:
        stored = secrets.read(secret_name(env_name, role))
        if stored and not rotate:
            logins.append(Login(role, password_of(stored), new=False))
        else:
            logins.append(Login(role, random.token_urlsafe(32), new=True))
    return logins


def reconcile_roles(cursor: psycopg.Cursor, logins: list[Login]) -> list[str]:
    """Create each missing role and set the password of any with a fresh one."""
    cursor.execute(
        "SELECT rolname FROM pg_roles WHERE rolname = ANY(%s)",
        ([login.role for login in logins],),
    )
    existing = {row[0] for row in cursor.fetchall()}
    done = []
    for login in logins:
        role, password = sql.Identifier(login.role), sql.Literal(login.password)
        if login.role not in existing:
            cursor.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(role, password)
            )
            done.append(f"created role {login.role}")
        elif login.new:
            cursor.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, password))
            done.append(f"changed the password of {login.role}")
    return done


def reconcile_schemas(cursor: psycopg.Cursor) -> None:
    """The extension, the two schemas and who owns and may reach them.

    Every statement is idempotent by nature, so none needs to look first.
    """
    cursor.execute("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public")
    for role in OWNS:
        # PG16+: the master (not a superuser on Aurora) may only make a role own
        # a schema if it can SET ROLE to it, which creating the role doesn't give.
        cursor.execute(
            sql.SQL("GRANT {} TO CURRENT_USER WITH SET TRUE").format(
                sql.Identifier(role)
            )
        )
    for role, schema in OWNS.items():
        names = (sql.Identifier(schema), sql.Identifier(role))
        cursor.execute(
            sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION {}").format(*names)
        )
        cursor.execute(sql.SQL("ALTER SCHEMA {} OWNER TO {}").format(*names))
        cursor.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(names[0]))
    for role, schemas in SEARCH_PATH.items():
        path = sql.SQL(", ").join(sql.Identifier(schema) for schema in schemas)
        cursor.execute(
            sql.SQL("ALTER ROLE {} SET search_path = {}").format(
                sql.Identifier(role), path
            )
        )


def grant_memory(cursor: psycopg.Cursor) -> list[str]:
    """Let `insureco_memory` read the store tables, and only those.

    Default privileges can't pick tables: they would also expose the worker's
    checkpoints, which hold claim text. So the grant waits for the tables, which
    the worker creates when it first runs `setup()`.
    """
    memory = sql.Identifier(MEMORY)
    cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA agent, public TO {}").format(memory))
    waiting = []
    for table in STORE_TABLES:
        cursor.execute("SELECT to_regclass(%s)", (f"agent.{table}",))
        row = cursor.fetchone()
        if row and row[0]:
            cursor.execute(
                sql.SQL("GRANT SELECT ON agent.{} TO {}").format(
                    sql.Identifier(table), memory
                )
            )
        else:
            waiting.append(table)
    return waiting


@dataclass(frozen=True)
class Result:
    changes: list[str]  # empty when the run changed nothing
    notes: list[str]


def run_db_init(
    admin_url: str, secrets: Secrets, env_name: str, rotate: bool = False
) -> Result:
    """Set the database up and fill the role secrets."""
    target = conninfo_to_dict(admin_url)
    host, port = str(target.get("host") or ""), str(target.get("port") or 5432)
    if not host:
        raise DbInitError("ADMIN_DATABASE_URL has no host.")
    logins = choose_logins(secrets, env_name, rotate)
    with connect(admin_url) as connection, connection.cursor() as cursor:
        done = reconcile_roles(cursor, logins)
        reconcile_schemas(cursor)
        waiting = grant_memory(cursor)
    for login in logins:
        if login.new:
            try:
                secrets.write(
                    secret_name(env_name, login.role),
                    role_url(login.role, login.password, host, port),
                )
            except Exception as error:
                raise DbInitError(
                    f"{login.role} has a new password but its secret was not "
                    f"updated ({type(error).__name__}). Run db-init --rotate again."
                ) from error
            done.append(f"wrote the secret for {login.role}")
    notes = [
        f"agent.{table} isn't there yet: run db-init again after the worker's "
        "first start, so insureco_memory can read it"
        for table in waiting
    ]
    return Result(done, notes)
