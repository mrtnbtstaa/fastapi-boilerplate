"""Small operational CLI: ``backend-api-admin``.

Usage:
    backend-api-admin seed-roles
    backend-api-admin create-superuser admin@example.com --password '...'
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import select

from backend_api.core.database import AsyncSessionLocal
from backend_api.core.security import hash_password
from backend_api.models.role import Role, RolePermission
from backend_api.models.user import User

DEFAULT_ROLES: dict[str, tuple[str, list[str]]] = {
    "admin": ("Administrator", ["*"]),
    "viewer": ("Read-only user", ["users:read"]),
}


async def seed_roles() -> None:
    async with AsyncSessionLocal() as db:
        for role_id, (name, permissions) in DEFAULT_ROLES.items():
            role = await db.get(Role, role_id)
            if role is None:
                db.add(Role(id=role_id, name=name, description=f"Default {name} role"))
                await db.flush()

            existing = set(
                (
                    await db.execute(
                        select(RolePermission.permission).where(RolePermission.role_id == role_id)
                    )
                )
                .scalars()
                .all()
            )
            for permission in permissions:
                if permission not in existing:
                    db.add(RolePermission(role_id=role_id, permission=permission))
        await db.commit()
    print(f"Seeded roles: {', '.join(DEFAULT_ROLES)}")


async def create_superuser(
    email: str, password: str, full_name: str | None, role: str | None
) -> int:
    email = email.strip().lower()
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if existing is not None:
            print(f"User {email} already exists", file=sys.stderr)
            return 1

        user = User(
            email=email,
            full_name=full_name,
            hashed_password=hash_password(password),
            is_active=True,
            is_verified=True,
            is_superuser=True,
        )

        if role:
            role_obj = await db.get(Role, role)
            if role_obj is None:
                print(
                    f"Role {role!r} does not exist; run `backend-api-admin seed-roles` first",
                    file=sys.stderr,
                )
                await db.rollback()
                return 1
            user.roles = [role_obj]

        db.add(user)
        await db.commit()
    print(f"Created superuser {email}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="backend-api-admin")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("seed-roles", help="Create/update the default roles")

    create_parser = subparsers.add_parser("create-superuser", help="Create a verified superuser")
    create_parser.add_argument("email")
    create_parser.add_argument("--password", help="Prompted for when omitted")
    create_parser.add_argument("--full-name", default=None)
    create_parser.add_argument("--role", default=None, help="Optional role id, e.g. admin")

    args = parser.parse_args()

    if args.command == "seed-roles":
        asyncio.run(seed_roles())
        return

    password = args.password
    if not password:
        password = getpass.getpass("Password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        raise SystemExit(1)

    raise SystemExit(asyncio.run(create_superuser(args.email, password, args.full_name, args.role)))


if __name__ == "__main__":
    main()
