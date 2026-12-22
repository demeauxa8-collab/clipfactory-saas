from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from .. import db
from ..auth import CurrentUser, current_user
from ..settings import get_settings
from .access import fail, organization_access, require_role
from .schemas import InviteCreate, MemberUpdate, OrganizationCreate
from .settings import get_agency_settings

router = APIRouter(tags=["organizations"])


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.get("/orgs")
async def list_organizations(user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn:
        return [
            dict(r)
            for r in await conn.fetch(
                """select o.*, m.role from public.organizations o
               join public.organization_members m on m.org_id = o.id
               where m.user_id = $1 order by o.created_at, o.id""",
                UUID(user.user_id),
            )
        ]


@router.post("/orgs", status_code=201)
async def create_organization(
    payload: OrganizationCreate, user: CurrentUser = Depends(current_user)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        row = await conn.fetchrow(
            """insert into public.organizations(name, kind, created_by)
               values ($1, 'agency', $2) returning *""",
            payload.name,
            UUID(user.user_id),
        )
        await conn.execute(
            "insert into public.organization_members(org_id, user_id, role) "
            "values ($1, $2, 'owner')",
            row["id"],
            UUID(user.user_id),
        )
        return {**dict(row), "role": "owner"}


@router.get("/orgs/{org_id}")
async def get_organization(org_id: UUID, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn:
        access = await organization_access(conn, org_id, UUID(user.user_id))
        row = await conn.fetchrow("select * from public.organizations where id = $1", org_id)
        members = await conn.fetch(
            """select m.user_id,m.role,m.created_at,p.full_name from public.organization_members m
               join public.profiles p on p.user_id=m.user_id
               where m.org_id=$1 order by m.created_at,m.user_id""",
            org_id,
        )
        return {**dict(row), "role": access.role, "members": [dict(r) for r in members]}


@router.post("/orgs/{org_id}/invites", status_code=201)
async def create_invite(
    org_id: UUID,
    payload: InviteCreate,
    user: CurrentUser = Depends(current_user),
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        access = await organization_access(conn, org_id, UUID(user.user_id))
        require_role(access, "admin")
        if access.kind == "personal":
            fail("personal_org", "Personal workspaces have one owner.", 409)
        if payload.role == "admin" and access.role != "owner":
            fail("owner_required", "Only an owner can invite an administrator.", 403)
        token = secrets.token_urlsafe(32)
        row = await conn.fetchrow(
            """insert into public.organization_invites
               (org_id, email, role, token_hash, expires_at, invited_by)
               values ($1, $2, $3, $4, $5, $6) returning id, expires_at""",
            org_id,
            payload.email,
            payload.role,
            token_hash(token),
            datetime.now(UTC) + timedelta(days=get_agency_settings().invite_days),
            UUID(user.user_id),
        )
        return {
            **dict(row),
            "token": token,
            "invite_url": f"{get_settings().web_base_url.rstrip('/')}/invites/{token}",
        }


@router.post("/invites/{token}/accept")
async def accept_invite(token: str, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn, conn.transaction():
        # The sender must still be allowed to send it: an administrator who was removed
        # must not come back, or bring someone in, with an invitation kept aside.
        invite = await conn.fetchrow(
            """select i.* from public.organization_invites i
               join public.organization_members m
                 on m.org_id = i.org_id and m.user_id = i.invited_by
               where i.token_hash = $1 and i.expires_at > now() and i.accepted_at is null
               and (m.role = 'owner' or (m.role = 'admin' and i.role <> 'admin'))
               for update of i""",
            token_hash(token),
        )
        if invite is None or not user.email or invite["email"] != user.email.casefold():
            fail("invite_not_found", "Invitation not found or unavailable.")
        await conn.execute(
            """insert into public.organization_members(org_id, user_id, role)
               values ($1, $2, $3) on conflict do nothing""",
            invite["org_id"],
            UUID(user.user_id),
            invite["role"],
        )
        await conn.execute(
            "update public.organization_invites set accepted_at = now(), "
            "accepted_by = $2 where id = $1",
            invite["id"],
            UUID(user.user_id),
        )
        return {"org_id": invite["org_id"], "accepted": True}


async def _change_member(conn, org_id: UUID, member_id: UUID, user: CurrentUser, role: str | None):
    # Serialize owner changes so concurrent demotions cannot remove the last owner.
    await conn.fetchval("select id from public.organizations where id = $1 for update", org_id)
    access = await organization_access(conn, org_id, UUID(user.user_id))
    old = await conn.fetchval(
        "select role from public.organization_members where org_id = $1 and user_id = $2",
        org_id,
        member_id,
    )
    if old is None:
        fail("member_not_found", "Member not found.")
    require_role(access, "admin")
    if access.kind == "personal":
        fail("personal_org", "Personal workspaces have one owner.", 409)
    if (old in {"owner", "admin"} or role in {"owner", "admin"}) and access.role != "owner":
        fail("owner_required", "Only an owner can manage administrators and owners.", 403)
    if old == "owner" and role != "owner":
        owners = await conn.fetchval(
            "select count(*) from public.organization_members where org_id = $1 and role = 'owner'",
            org_id,
        )
        if owners == 1:
            fail("last_owner", "Keep at least one owner.", 409)
    if role is None:
        await conn.execute(
            "delete from public.organization_members where org_id = $1 and user_id = $2",
            org_id,
            member_id,
        )
    else:
        await conn.execute(
            "update public.organization_members set role = $3 where org_id = $1 and user_id = $2",
            org_id,
            member_id,
            role,
        )
    if role in {None, "viewer"}:
        # campaigns.user_id still opens the routes that predate organizations: POST /jobs,
        # POST /series and direct table access. Another owner takes over that key.
        await conn.execute(
            """
            update public.campaigns set user_id=(
                select user_id from public.organization_members
                where org_id=$1 and role='owner' and user_id<>$2
                order by created_at,user_id limit 1
            ) where org_id=$1 and user_id=$2
            """,
            org_id,
            member_id,
        )


@router.patch("/orgs/{org_id}/members/{member_id}")
async def update_member(
    org_id: UUID,
    member_id: UUID,
    payload: MemberUpdate,
    user: CurrentUser = Depends(current_user),
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await _change_member(conn, org_id, member_id, user, payload.role)
    return {"user_id": member_id, "role": payload.role}


@router.delete("/orgs/{org_id}/members/{member_id}", status_code=204)
async def delete_member(org_id: UUID, member_id: UUID, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await _change_member(conn, org_id, member_id, user, None)
    return Response(status_code=204)
