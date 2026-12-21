"""Model ORM untuk integrasi Google Drive per-user.

Tiga tabel:
- ``google_drive_tokens``  — kredensial OAuth2 user (refresh token terenkripsi)
- ``google_drive_folders`` — cache id folder Drive (root "Arsip Pintar" + 4 label)
- ``google_drive_files``   — mapping dokumen (path MinIO) → file Drive
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
# Impor model Users & Dokumen supaya target foreign key (users_arsip, dokumen)
# selalu terdaftar di metadata — tanpa ini, flush gagal kalau modul ini
# diimpor duluan sebelum app.modules.dokumen.models.
from app.modules.dokumen import models as _dokumen_models  # noqa: F401


class GoogleDriveToken(Base):
    """Token OAuth2 milik satu user (satu akun Drive per user Arsip Pintar)."""

    __tablename__ = "google_drive_tokens"

    id_user: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users_arsip.id", ondelete="CASCADE"),
        primary_key=True,
    )
    # Disimpan terenkripsi (Fernet, kunci diturunkan dari JWT_SECRET_KEY).
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    access_token: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    scope: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    google_email: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GoogleDriveFolder(Base):
    """Cache id folder Drive supaya tidak perlu query ulang tiap upload."""

    __tablename__ = "google_drive_folders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    id_user: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users_arsip.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Label klasifikasi (KRS/KHS/Transkrip/Sertifikat) atau ROOT_FOLDER_LABEL.
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    drive_folder_id: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_folder_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("id_user", "label", name="uq_gdrive_folders_user_label"),
    )


class GoogleDriveFile(Base):
    """Mapping dokumen Arsip Pintar → file di Google Drive."""

    __tablename__ = "google_drive_files"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    id_user: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users_arsip.id", ondelete="CASCADE"), nullable=False, index=True
    )
    id_dokumen: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("dokumen.id", ondelete="CASCADE"), nullable=True, index=True
    )
    # Path object di MinIO — kunci idempoten untuk mirroring.
    object_key: Mapped[str] = mapped_column(String(500), nullable=False)
    drive_file_id: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    drive_web_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    folder_label: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)
    synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    __table_args__ = (
        UniqueConstraint("id_user", "object_key", name="uq_gdrive_files_user_object"),
    )


Index("ix_gdrive_files_user_status", GoogleDriveFile.id_user, GoogleDriveFile.status)
