from __future__ import annotations

import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from .. import db
from ..auth import CurrentUser, current_user
from ..settings import get_settings
from .access import OrganizationAccess, fail, organization_access, require_role
from .schemas import InviteCreate, MemberUpdate, OrganizationCreate
from .settings import get_agency_settings

router = APIRouter(tags=["organizations"])

# An invitation works as long as its sender could still send it: an administrator who was
# removed must not come back, or bring someone in, with a link kept aside.
INVITE_STATUS = """case
    when i.accepted_at is not null then 'accepted'
    when i.canceled_at is not null then 'canceled'
    when i.expires_at > now() and exists (
        select 1 from public.organization_members m
        where m.org_id = i.org_id and m.user_id = i.invited_by
        and (m.role = 'owner' or (m.role = 'admin' and i.role <> 'admin'))
    ) then 'pending'
    else 'expired' end"""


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


async def _inviter(conn, org_id: UUID, user: CurrentUser) -> OrganizationAccess:
    access = await organization_access(conn, org_id, UUID(user.user_id))
    require_role(access, "admin")
    if access.kind == "personal":
        fail("personal_org", "Personal workspaces have one owner.", 409)
    return access


def _check_invited_role(access: OrganizationAccess, role: str) -> None:
    if role == "admin" and access.role != "owner":
        fail("owner_required", "Only an owner manages the invitation of an administrator.", 403)


async def _lock_invite(conn, access: OrganizationAccess, invite_id: UUID):
    """An invitation the caller may change. The lock keeps it from being accepted meanwhile."""
    invite = await conn.fetchrow(
        "select * from public.organization_invites where id = $1 and org_id = $2 for update",
        invite_id,
        access.org_id,
    )
    if invite is None:
        fail("invite_not_found", "Invitation not found or unavailable.")
    _check_invited_role(access, invite["role"])
    if invite["accepted_at"]:
        fail("invite_accepted", "This person has already joined.", 409)
    return invite


async def _record(conn, invite_id: UUID, kind: str, user: CurrentUser) -> None:
    await conn.execute(
        "insert into public.organization_invite_events(invite_id, kind, actor_user_id) "
        "values ($1, $2, $3)",
        invite_id,
        kind,
        UUID(user.user_id),
    )


def _new_link():
    """A token, what is stored of it, and until when it works."""
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(UTC) + timedelta(days=get_agency_settings().invite_days)
    return token, token_hash(token), expires_at


def _shown_once(invite, token: str):
    url = f"{get_settings().web_base_url.rstrip('/')}/invites/{token}"
    return {**dict(invite), "token": token, "invite_url": url}


@router.get("/orgs/{org_id}/invites")
async def list_invites(org_id: UUID, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn:
        await _inviter(conn, org_id, user)
        rows = await conn.fetch(
            f"""
            select i.id, i.email, i.role, {INVITE_STATUS} as status, i.created_at, i.expires_at,
            (
                select coalesce(jsonb_agg(jsonb_build_object(
                    'kind', e.kind, 'user_id', e.actor_user_id, 'full_name', p.full_name,
                    'created_at', e.created_at
                ) order by e.created_at), '[]')
                from public.organization_invite_events e
                left join public.profiles p on p.user_id = e.actor_user_id
                where e.invite_id = i.id
            ) as history
            from public.organization_invites i where i.org_id = $1
            order by i.created_at desc, i.id
            """,
            org_id,
        )
        return [{**dict(row), "history": json.loads(row["history"])} for row in rows]


@router.post("/orgs/{org_id}/invites", status_code=201)
async def create_invite(
    org_id: UUID,
    payload: InviteCreate,
    user: CurrentUser = Depends(current_user),
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        access = await _inviter(conn, org_id, user)
        _check_invited_role(access, payload.role)
        token, digest, expires_at = _new_link()
        invite = await conn.fetchrow(
            """insert into public.organization_invites
               (org_id, email, role, token_hash, expires_at, invited_by)
               values ($1, $2, $3, $4, $5, $6)
               on conflict (org_id, email) where accepted_at is null and canceled_at is null
               do nothing returning id, expires_at""",
            org_id,
            payload.email,
            payload.role,
            digest,
            expires_at,
            access.user_id,
        )
        if invite is None:
            fail("invite_exists", "This address is already invited: send it again or cancel.", 409)
        await _record(conn, invite["id"], "sent", user)
        return _shown_once(invite, token)


@router.post("/orgs/{org_id}/invites/{invite_id}/resend")
async def resend_invite(org_id: UUID, invite_id: UUID, user: CurrentUser = Depends(current_user)):
    """A new link; the previous one stops working at once."""
    async with db.get_pool().acquire() as conn, conn.transaction():
        access = await _inviter(conn, org_id, user)
        invite = await _lock_invite(conn, access, invite_id)
        if invite["canceled_at"]:
            fail("invite_canceled", "This invitation was canceled: send a new one.", 409)
        token, digest, expires_at = _new_link()
        invite = await conn.fetchrow(
            """update public.organization_invites
               set token_hash = $2, expires_at = $3, invited_by = $4
               where id = $1 returning id, expires_at""",
            invite_id,
            digest,
            expires_at,
            access.user_id,
        )
        await _record(conn, invite_id, "resent", user)
        return _shown_once(invite, token)


@router.delete("/orgs/{org_id}/invites/{invite_id}", status_code=204)
async def cancel_invite(org_id: UUID, invite_id: UUID, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn, conn.transaction():
        access = await _inviter(conn, org_id, user)
        invite = await _lock_invite(conn, access, invite_id)
        if invite["canceled_at"] is None:
            await conn.execute(
                "update public.organization_invites set canceled_at = now() where id = $1",
                invite_id,
            )
            await _record(conn, invite_id, "canceled", user)
    return Response(status_code=204)


@router.post("/invites/{token}/accept")
async def accept_invite(token: str, user: CurrentUser = Depends(current_user)):
    async with db.get_pool().acquire() as conn, conn.transaction():
        invite = await conn.fetchrow(
            f"""select i.* from public.organization_invites i
                where i.token_hash = $1 and {INVITE_STATUS} = 'pending' for update""",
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
        await _record(conn, invite["id"], "accepted", user)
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
        # The creator of a campaign can still edit it by direct table access (RLS).
        # Another owner takes over that key.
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
