from __future__ import annotations

import json
from typing import Annotated, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Response
from pydantic import AwareDatetime, Field, model_validator

from .. import db
from .access import OrganizationAccess, active_organization, fail, require_role
from .contracts import CaptionTheme
from .schemas import Name, Payload

router = APIRouter(tags=["agency catalog"])


def document(row):
    value = dict(row)
    for key in ("colors", "safe_zone", "segments", "score_breakdown", "launched_by"):
        if isinstance(value.get(key), str):
            value[key] = json.loads(value[key])
    return value


class ClientWrite(Payload):
    name: Name
    notes: Annotated[str, Field(max_length=5000)] = ""


class ClientPatch(Payload):
    name: Name | None = None
    notes: Annotated[str, Field(max_length=5000)] | None = None
    archived_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def non_null(self):
        if any(getattr(self, k) is None for k in self.model_fields_set & {"name", "notes"}):
            raise ValueError("Name and notes cannot be null")
        return self


class SafeZone(Payload):
    top: float = Field(default=0.1, ge=0, le=0.45, allow_inf_nan=False)
    bottom: float = Field(default=0.2, ge=0, le=0.45, allow_inf_nan=False)
    left: float = Field(default=0.05, ge=0, le=0.45, allow_inf_nan=False)
    right: float = Field(default=0.05, ge=0, le=0.45, allow_inf_nan=False)


class BrandKitWrite(Payload):
    name: Name
    client_id: UUID | None = None
    colors: Annotated[
        list[Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]], Field(max_length=10)
    ] = Field(default_factory=list)
    caption_theme: CaptionTheme = "standard_karaoke"
    font: Literal["Inter", "Montserrat", "Roboto", "Arial"] = "Inter"
    logo_key: Annotated[str, Field(max_length=512)] | None = None
    logo_position: Literal["top_left", "top_right", "bottom_left", "bottom_right"] = "top_right"
    safe_zone: SafeZone = Field(default_factory=SafeZone)


class CampaignWrite(Payload):
    name: Annotated[str, Field(min_length=1, max_length=80)]
    client_id: UUID | None = None
    brand_kit_id: UUID | None = None
    audience: Annotated[str, Field(max_length=400)] = ""
    niche: Annotated[str, Field(max_length=120)] = ""
    tone: Annotated[str, Field(max_length=120)] = ""
    goal: Annotated[str, Field(max_length=400)] = ""
    avoid_topics: Annotated[list[Annotated[str, Field(max_length=200)]], Field(max_length=50)] = (
        Field(default_factory=list)
    )
    example_hooks: Annotated[list[Annotated[str, Field(max_length=400)]], Field(max_length=50)] = (
        Field(default_factory=list)
    )


class CampaignAssociations(Payload):
    client_id: UUID | None = None
    brand_kit_id: UUID | None = None


async def owned_row(conn, table: str, resource_id: UUID, org_id: UUID):
    # Table names are internal constants, never supplied by an HTTP client.
    row = await conn.fetchrow(
        f"select * from public.{table} where id=$1 and org_id=$2", resource_id, org_id
    )
    if row is None:
        fail("resource_not_found", "Resource not found.")
    return row


async def _references(conn, org, client_id, kit_id=None):
    if client_id:
        await owned_row(conn, "clients", client_id, org.org_id)
    if kit_id:
        kit = await owned_row(conn, "brand_kits", kit_id, org.org_id)
        if kit["client_id"] is not None and kit["client_id"] != client_id:
            fail("brand_client_mismatch", "The brand kit belongs to another client.", 422)


@router.get("/clients")
async def list_clients(
    archived: bool = False, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn:
        rows = await conn.fetch(
            """
            select * from public.clients where org_id=$1 and ($2 or archived_at is null) order
            by created_at,id
            """,
            org.org_id,
            archived,
        )
        return [dict(r) for r in rows]


@router.post("/clients", status_code=201)
async def create_client(
    payload: ClientWrite, org: OrganizationAccess = Depends(active_organization)
):
    require_role(org, "editor")
    async with db.get_pool().acquire() as conn:
        return dict(
            await conn.fetchrow(
                "insert into public.clients(org_id,name,notes) values ($1,$2,$3) returning *",
                org.org_id,
                payload.name,
                payload.notes,
            )
        )


@router.get("/clients/{client_id}")
async def get_client(client_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        return dict(await owned_row(conn, "clients", client_id, org.org_id))


@router.patch("/clients/{client_id}")
async def update_client(
    client_id: UUID, payload: ClientPatch, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await conn.fetchval(
            "select id from public.clients where id=$1 and org_id=$2 for update",
            client_id,
            org.org_id,
        )
        row = await owned_row(conn, "clients", client_id, org.org_id)
        require_role(org, "editor")
        data = {**dict(row), **payload.model_dump(exclude_unset=True)}
        return dict(
            await conn.fetchrow(
                """
                update public.clients set name=$3,notes=$4,archived_at=$5 where id=$1 and
                org_id=$2 returning *
                """,
                client_id,
                org.org_id,
                data["name"],
                data["notes"],
                data["archived_at"],
            )
        )


@router.delete("/clients/{client_id}", status_code=204)
async def archive_client(client_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        await owned_row(conn, "clients", client_id, org.org_id)
        require_role(org, "editor")
        await conn.execute(
            """
            update public.clients set archived_at=coalesce(archived_at,now()) where id=$1 and
            org_id=$2
            """,
            client_id,
            org.org_id,
        )
    return Response(status_code=204)


@router.get("/brand-kits")
async def list_brand_kits(org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        return [
            document(r)
            for r in await conn.fetch(
                "select * from public.brand_kits where org_id=$1 order by created_at,id", org.org_id
            )
        ]


async def _write_kit(conn, org, payload, kit_id=None):
    await _references(conn, org, payload.client_id)
    require_role(org, "editor")
    if payload.logo_key and (
        not payload.logo_key.startswith(f"logos/{org.org_id}/")
        or ".." in payload.logo_key
        or "\x00" in payload.logo_key
    ):
        fail("invalid_logo_key", "Logo keys must belong to this organization.", 422)
    values = (
        org.org_id,
        payload.client_id,
        payload.name,
        json.dumps(payload.colors),
        payload.caption_theme,
        payload.font,
        payload.logo_key,
        payload.logo_position,
        payload.safe_zone.model_dump_json(),
    )
    if kit_id is None:
        row = await conn.fetchrow(
            """
            insert into public.brand_kits(org_id,client_id,name,colors,caption_theme,font,
            logo_key,logo_position,safe_zone)
            values ($1,$2,$3,$4::jsonb,$5,$6,$7,$8,$9::jsonb) returning *
            """,
            *values,
        )
    else:
        existing = await conn.fetchval(
            """
            select count(*) from public.campaigns where brand_kit_id=$1 and client_id is
            distinct from $2
            """,
            kit_id,
            payload.client_id,
        )
        if payload.client_id and existing:
            fail("brand_in_use", "The kit is attached to a different campaign client.", 409)
        row = await conn.fetchrow(
            """
            update public.brand_kits set client_id=$2,name=$3,colors=$4::jsonb,caption_theme=$5,
            font=$6,logo_key=$7,logo_position=$8,safe_zone=$9::jsonb
            where org_id=$1 and id=$10 returning *
            """,
            *values,
            kit_id,
        )
    return document(row)


@router.post("/brand-kits", status_code=201)
async def create_brand_kit(
    payload: BrandKitWrite, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        return await _write_kit(conn, org, payload)


@router.get("/brand-kits/{kit_id}")
async def get_brand_kit(kit_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        return document(await owned_row(conn, "brand_kits", kit_id, org.org_id))


@router.put("/brand-kits/{kit_id}")
async def update_brand_kit(
    kit_id: UUID, payload: BrandKitWrite, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await owned_row(conn, "brand_kits", kit_id, org.org_id)
        return await _write_kit(conn, org, payload, kit_id)


@router.delete("/brand-kits/{kit_id}", status_code=204)
async def delete_brand_kit(kit_id: UUID, org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        await owned_row(conn, "brand_kits", kit_id, org.org_id)
        require_role(org, "editor")
        try:
            await conn.execute(
                "delete from public.brand_kits where id=$1 and org_id=$2", kit_id, org.org_id
            )
        except asyncpg.ForeignKeyViolationError as exc:
            from fastapi import HTTPException

            raise HTTPException(
                409, detail={"code": "brand_in_use", "message": "The brand kit is in use."}
            ) from exc
    return Response(status_code=204)


@router.get("/org-campaigns")
async def list_org_campaigns(org: OrganizationAccess = Depends(active_organization)):
    async with db.get_pool().acquire() as conn:
        return [
            dict(r)
            for r in await conn.fetch(
                "select * from public.campaigns where org_id=$1 order by created_at,id", org.org_id
            )
        ]


@router.post("/org-campaigns", status_code=201)
async def create_org_campaign(
    payload: CampaignWrite, org: OrganizationAccess = Depends(active_organization)
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        await _references(conn, org, payload.client_id, payload.brand_kit_id)
        require_role(org, "editor")
        return dict(
            await conn.fetchrow(
                """
                insert into public.campaigns(org_id,user_id,name,client_id,brand_kit_id,audience,
                niche,tone,goal,avoid_topics,example_hooks)
                values ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) returning *
                """,
                org.org_id,
                org.user_id,
                payload.name,
                payload.client_id,
                payload.brand_kit_id,
                payload.audience,
                payload.niche,
                payload.tone,
                payload.goal,
                payload.avoid_topics,
                payload.example_hooks,
            )
        )


@router.patch("/org-campaigns/{campaign_id}")
async def associate_campaign(
    campaign_id: UUID,
    payload: CampaignAssociations,
    org: OrganizationAccess = Depends(active_organization),
):
    async with db.get_pool().acquire() as conn, conn.transaction():
        row = await owned_row(conn, "campaigns", campaign_id, org.org_id)
        require_role(org, "editor")
        data = {**dict(row), **payload.model_dump(exclude_unset=True)}
        await _references(conn, org, data["client_id"], data["brand_kit_id"])
        return dict(
            await conn.fetchrow(
                """
                update public.campaigns set client_id=$3,brand_kit_id=$4 where id=$1 and
                org_id=$2 returning *
                """,
                campaign_id,
                org.org_id,
                data["client_id"],
                data["brand_kit_id"],
            )
        )
