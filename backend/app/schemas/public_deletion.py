from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class PublicAccountDeletionAuthorizeRequest(BaseModel):
    mobile: str = Field(
        ...,
        min_length=1,
        max_length=20,
        description="Registered customer mobile number",
    )
    password: str = Field(
        ...,
        min_length=1,
        max_length=128,
        description="Customer account password",
    )

    @field_validator("mobile")
    @classmethod
    def validate_mobile(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Mobile number cannot be empty")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("Password cannot be empty")
        return v


class PublicAccountDeletionAuthorizeResponse(BaseModel):
    deletion_token: str
    expires_in: int
    message: str


class PublicAccountDeletionConfirmRequest(BaseModel):
    deletion_token: str | None = Field(
        default=None,
        min_length=1,
        max_length=2048,
        description="Short-lived purpose-limited deletion authorization token",
    )
    acknowledged: bool = Field(
        ...,
        description="Explicit user acknowledgement that deletion is permanent",
    )


class PublicAccountDeletionConfirmResponse(BaseModel):
    action: Literal["deleted", "anonymized"]
    message: str
