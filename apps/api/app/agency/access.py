from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import asyncpg
from fastapi import Depends, HTTPException, Request

from .. import db
from ..auth import CurrentUser, current_user

Role = Literal["viewer", "editor", "admin", "owner"]
ROLE_RANK = {"viewer": 0, "editor": 1, "admin": 2, "owner": 3}


def fail(code: str, message: str, status: int = 404) -> None:
    raise HTTPException(status_code=status, detail={"code": code, "message": message})


@dataclass(frozen=True)
class OrganizationAccess:
    org_id: UUID
    user_id: UUID
    role: Role
    kind: str


def allows(role: Role, minimum: Role) -> bool:
    return ROLE_RANK[role] >= ROLE_RANK[minimum]


def check_role(role: Role, minimum: Role) -> None:
    if not allows(role, minimum):
        fail("role_required", f"The {minimum} role is required.", 403)


def require_role(access: OrganizationAccess, minimum: Role) -> None:
    check_role(access.role, minimum)


async def organization_access(
    conn: asyncpg.Connection,
    org_id: UUID,
    user_id: UUID,
) -> OrganizationAccess:
    row = await conn.fetchrow(
        """select o.id, o.kind, m.role from public.organizations o
           join public.organization_members m on m.org_id = o.id
           where o.id = $1 and m.user_id = $2""",
        org_id,
        user_id,
    )
    if row is None:
        fail("org_not_found", "Organization not found.")
    return OrganizationAccess(row["id"], user_id, row["role"], row["kind"])


async def active_organization(
    request: Request,
    user: CurrentUser = Depends(current_user),
) -> OrganizationAccess:
    header = request.headers.get("X-Org-Id")
    async with db.get_pool().acquire() as conn:
        if header is not None:
            try:
                org_id = UUID(header)
            except ValueError:
                fail("org_not_found", "Organization not found.")
        else:
            org_id = await conn.fetchval(
                "select id from public.organizations where kind = 'personal' and created_by = $1",
                UUID(user.user_id),
            )
            if org_id is None:
                fail("org_not_found", "Organization not found.")
        return await organization_access(conn, org_id, UUID(user.user_id))
