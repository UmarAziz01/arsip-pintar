"""Pydantic schemas untuk endpoint ``/api/auth/sso/*``."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class SsoStatusOut(BaseModel):
    """Status SSO publik — dipakai FE untuk menampilkan atau menyembunyikan
    tombol SSO di halaman login."""

    enabled: bool
    ready: bool
    button_label: str
    provider_hint: str = ""


class SsoExchangeIn(BaseModel):
    """Kode sekali-pakai hasil redirect callback."""

    code: str = Field(..., min_length=10, max_length=200)


class SsoExchangeOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    created: bool = False
    email: Optional[str] = None
