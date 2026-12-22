from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .access import Role

Name = Annotated[str, Field(min_length=1, max_length=120)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class OrganizationCreate(Payload):
    name: Name
    kind: Literal["agency"] = "agency"


class InviteCreate(Payload):
    email: Annotated[str, Field(min_length=3, max_length=254)]
    role: Literal["admin", "editor", "viewer"] = "editor"

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Invalid email address")
        return value.casefold()


class MemberUpdate(Payload):
    role: Role
