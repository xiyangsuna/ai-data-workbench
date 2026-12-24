from __future__ import annotations

import argparse
import getpass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import PASSWORDS
from .config import Settings, secret
from .database import initialize_platforms, make_engine, migrate
from .models import User
from .schemas import UserBody


def main():
    parser = argparse.ArgumentParser(description="Workbench administration")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("migrate")
    admin = sub.add_parser("create-admin")
    admin.add_argument("--username", required=True)
    args = parser.parse_args()
    settings = Settings.from_env()
    if args.action == "migrate":
        migrate(settings)
        engine = make_engine(settings)
        initialize_platforms(engine)
        engine.dispose()
        print("Database migration completed")
        return
    body = UserBody(
        username=args.username,
        password=secret("WORKBENCH_ADMIN_PASSWORD")
        or getpass.getpass("Admin password (12+ characters): "),
        role="admin",
    )
    engine = make_engine(settings)
    with Session(engine) as db:
        if db.scalar(select(User.id).where(User.username == body.username)):
            raise SystemExit("Username already exists; no account was changed")
        db.add(
            User(
                username=body.username,
                password_hash=PASSWORDS.hash(body.password),
                role="admin",
            )
        )
        db.commit()
    engine.dispose()
    print("Administrator created; password was not logged")


if __name__ == "__main__":
    main()
