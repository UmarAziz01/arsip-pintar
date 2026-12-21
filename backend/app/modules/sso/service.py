"""Provisioning user dari login SSO.

Identitas SSO dicocokkan berdasarkan ``email`` (unik di ``users_arsip``)
karena tidak ada kolom ``sso_id``/``provider`` — dan skema DB tidak boleh
diubah.

User baru yang dibuat otomatis (``auto_register``) mendapat:
  - ``password_hash`` bcrypt dari password acak yang tidak pernah dikitabkan
    → login email/password tidak bisa dipakai sampai admin mengatur
    password lewat panel ``/admin/users``.
  - ``is_active=True`` karena provider SSO sudah memverifikasi email.
  - kuota penyimpanan default sistem.

Kalau ``auto_register`` dimatikan, email yang belum punya akun lokal
ditolak — admin harus lebih dulu membuat user-nya di ``/admin/users``.
"""

from __future__ import annotations

import secrets
from typing import Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import hash_password
from app.core.sso import SsoError
from app.modules.dokumen import crud as repo
from app.modules.dokumen import models as m


async def find_or_create_sso_user(
    db: AsyncSession,
    email: str,
    nama: str,
    subject: str = "",
    auto_register: bool = True,
) -> Tuple[m.User, bool]:
    """Cari user berdasarkan email; buat baru kalau belum ada.

    Return ``(user, created)``. Kalau user belum ada dan ``auto_register``
    dimatikan, raise ``SsoError``.
    """
    email = email.strip().lower()
    user = await repo.get_user_by_email_ci(db, email)

    if user is not None:
        # Akun yang sebelumnya dibuat via SSO (atau register biasa) tapi
        # belum aktif → aktifkan, provider SSO sudah memverifikasi email.
        if not user.is_active:
            user.is_active = True
            await db.flush()
        return user, False

    if not auto_register:
        raise SsoError(
            "Akun untuk email ini belum terdaftar. Hubungi administrator "
            "untuk membuat akun terlebih dahulu."
        )

    # Password acak yang tidak diketahui siapa pun (termasuk admin), sehingga
    # akun ini hanya bisa masuk lewat SSO sampai password di-reset.
    unusable_password = secrets.token_urlsafe(32)
    user = await repo.create_user(
        db,
        nama=(nama or email.split("@")[0])[:150],
        email=email,
        password_hash=hash_password(unusable_password),
        kuota_byte=settings.DEFAULT_STORAGE_QUOTA_BYTES,
    )
    user.is_active = True
    await repo.ensure_default_labels(db)
    await db.flush()
    return user, True
