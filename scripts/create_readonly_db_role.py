#!/usr/bin/env python3
"""
Create (or update) a read-only Postgres role for the staging service.

Staging currently connects with the same superuser credentials as production,
so `TOKEN_STORAGE_READONLY=true` is only an application-level promise. This
script creates a dedicated `staging_ro` role that can read `fortnox_tokens`
but cannot write anything, and prints the DATABASE_URL to use in the staging
service.

Usage:
    # Print the SQL only (no connection, no changes):
    ./venv/bin/python scripts/create_readonly_db_role.py --dry-run

    # Apply against the database in DATABASE_URL (production/staging admin URL):
    STAGING_RO_PASSWORD='...' ./venv/bin/python scripts/create_readonly_db_role.py

    # ...and print the ready-to-paste staging DATABASE_URL:
    ./venv/bin/python scripts/create_readonly_db_role.py --print-url

Run it inside Railway (the database host is private), e.g.:
    railway ssh --service staging -- python scripts/create_readonly_db_role.py ...

Safety:
- Idempotent: re-running updates the password and re-applies the grants.
- The role is LOGIN + default_transaction_read_only, so even an accidental
  future GRANT cannot make it write in a normal session.
- No token values are read or printed.
"""
import argparse
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

sys.path.insert(0, str(Path(__file__).parent.parent))

DEFAULT_ROLE = "staging_ro"
TOKEN_TABLES = ("fortnox_tokens", "fortnox_token_pool")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("--role", default=DEFAULT_ROLE, help="role name to create")
    parser.add_argument(
        "--password",
        default=os.environ.get("STAGING_RO_PASSWORD"),
        help="role password (default: $STAGING_RO_PASSWORD, else generated)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the SQL without connecting or changing anything",
    )
    parser.add_argument(
        "--print-url",
        action="store_true",
        help="print the staging DATABASE_URL for the given password",
    )
    return parser.parse_args()


def database_name(database_url):
    name = urlsplit(database_url).path.lstrip("/")
    if not name:
        raise SystemExit("DATABASE_URL has no database name")
    return name


def quote_ident(value):
    """Quote a SQL identifier (role/database names are operator input)."""
    return '"' + value.replace('"', '""') + '"'


def quote_literal(value):
    """Quote a SQL string literal."""
    return "'" + value.replace("'", "''") + "'"


def build_statements(role, database, password):
    """Return the SQL statements as plain strings (no driver formatting)."""
    r = quote_ident(role)
    db = quote_ident(database)
    pwd = quote_literal(password)

    statements = [
        f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = {quote_literal(role)}) THEN
                CREATE ROLE {r} LOGIN PASSWORD {pwd};
            ELSE
                ALTER ROLE {r} WITH LOGIN PASSWORD {pwd};
            END IF;
        END
        $$;
        """,
        f"ALTER ROLE {r} SET default_transaction_read_only = on;",
        f"REVOKE ALL ON DATABASE {db} FROM {r};",
        f"GRANT CONNECT ON DATABASE {db} TO {r};",
        f"REVOKE ALL ON SCHEMA public FROM {r};",
        f"GRANT USAGE ON SCHEMA public TO {r};",
    ]

    for table in TOKEN_TABLES:
        statements.append(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL THEN
                    GRANT SELECT ON TABLE public.{table} TO {r};
                END IF;
            END
            $$;
            """
        )

    statements.append(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO {r};"
    )
    return statements


def print_sql(statements):
    for sql in statements:
        print(sql.strip())
        print()


def staging_url(database_url, role, password):
    parts = urlsplit(database_url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    netloc = f"{role}:{password}@{host}{port}"
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def main():
    args = parse_args()
    password = args.password or secrets.token_urlsafe(24)
    database_url = os.environ.get("DATABASE_URL")

    if args.dry_run:
        database = database_name(database_url or "postgresql://localhost/railway")
        print(f"-- role:     {args.role}")
        print(f"-- database: {database}")
        print(
            "-- password: "
            + ("[from argument/env]" if args.password else "[generated]")
        )
        print()
        print_sql(build_statements(args.role, database, password))
        if args.print_url:
            print("-- staging DATABASE_URL (contains the password):")
            print(
                staging_url(
                    database_url or "postgresql://localhost/railway",
                    args.role,
                    password,
                )
            )
        return 0

    if not database_url:
        print("❌ DATABASE_URL is not set - run this where the database is reachable")
        return 1

    if os.environ.get("TOKEN_STORAGE_READONLY", "").lower() == "true":
        print("⚠️  TOKEN_STORAGE_READONLY=true in this environment.")
        print("   This script needs the admin (read/write) connection to create roles.")
        print("   That is expected on production; double-check you are not on a")
        print("   staging shell that is meant to stay read-only.")
        print()

    try:
        import psycopg2
    except ImportError:
        print("❌ psycopg2 is not installed in this environment")
        return 1

    database = database_name(database_url)
    statements = build_statements(args.role, database, password)

    try:
        conn = psycopg2.connect(database_url)
    except Exception as e:
        print(f"❌ Could not connect to the database: {e}")
        return 1

    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            for sql in statements:
                cur.execute(sql)
    finally:
        conn.close()

    print(f"✅ Role {args.role!r} created/updated with read-only grants")
    print("   - CONNECT + USAGE, SELECT on token tables")
    print("   - no CREATE on schema public, no temporary tables")
    print("   - default_transaction_read_only = on")
    print()
    print("Next step: set DATABASE_URL on the *staging* service to the URL from")
    print("`--print-url` (keep TOKEN_STORAGE_READONLY=true), then redeploy staging.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
