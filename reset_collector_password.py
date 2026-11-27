"""Reset one registered Collector account's password from an interactive terminal."""

import getpass
import sys

import psycopg

import web_app


def main() -> None:
    if not sys.stdin.isatty():
        raise SystemExit("Run this script from an interactive terminal.")
    if not web_app.DATABASE_URL:
        raise SystemExit("DATABASE_URL is not configured in .env.")

    email = input("Collector email: ").strip().casefold()
    if not email:
        raise SystemExit("Enter the account email.")

    with psycopg.connect(web_app.DATABASE_URL, connect_timeout=5) as connection:
        account = connection.execute(
            "SELECT id FROM collector_accounts WHERE email = %s",
            (email,),
        ).fetchone()
    if account is None:
        raise SystemExit("No Collector account was found for that email.")

    print(f"Found Collector account ID {account[0]}.")
    if input("Type RESET to continue: ").strip() != "RESET":
        raise SystemExit("Password reset cancelled.")

    password = getpass.getpass("New password (12–256 characters): ")
    confirmation = getpass.getpass("Confirm new password: ")
    if not 12 <= len(password) <= 256:
        raise SystemExit("Use a password between 12 and 256 characters.")
    if password != confirmation:
        raise SystemExit("The passwords do not match.")

    password_hash = web_app._hash_collector_password(password)
    with psycopg.connect(web_app.DATABASE_URL, connect_timeout=5) as connection:
        updated = connection.execute(
            """
            UPDATE collector_accounts
            SET password_hash = %s
            WHERE id = %s AND email = %s
            RETURNING id
            """,
            (password_hash, account[0], email),
        ).fetchone()
    if updated is None:
        raise SystemExit("The account changed before reset; no password was updated.")
    print("Password updated. Sign in with the Collector email and this new password.")


if __name__ == "__main__":
    main()
