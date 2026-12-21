"""CRUD helper untuk tabel dokumen & relasi.

Semua fungsi async + pakai AsyncSession supaya konsisten dengan
``app.core.database.AsyncSessionLocal``.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import hash_api_key, hash_otp
from app.modules.dokumen import models as m
from app.core.minio import delete_object

async def hard_delete_dokumen(
    db: AsyncSession,
    dokumen_id: uuid.UUID,
    user_id: uuid.UUID,
) -> bool:
    # 1. Ambil dokumen milik user
    stmt = select(m.Dokumen).where(
        m.Dokumen.id == dokumen_id,
        m.Dokumen.id_user == user_id,
    )
    res = await db.execute(stmt)
    dokumen = res.scalar_one_or_none()
    if not dokumen:
        return False

    object_key = dokumen.path_minio
    freed_bytes = dokumen.ukuran_byte or 0

    # 2. Hapus file fisik di MinIO terlebih dahulu
    if object_key:
        await delete_object(object_key)

    # 3. Kembalikan kuota penyimpanan user (pastikan tidak negatif)
    user_res = await db.execute(select(m.User).where(m.User.id == user_id))
    user = user_res.scalar_one_or_none()
    if user and freed_bytes > 0:
        user.penyimpanan_terpakai_byte = max(
            0, (user.penyimpanan_terpakai_byte or 0) - freed_bytes
        )

    # 4. Hapus permanen dari PostgreSQL (beserta relasi cascade jika ada)
    await db.delete(dokumen)
    await db.commit()
    return True
    
# ── Labels ────────────────────────────────────────────────────────────────
async def get_or_create_label(db: AsyncSession, nama_label: str) -> m.Label:
    res = await db.execute(select(m.Label).where(m.Label.nama_label == nama_label))
    label = res.scalar_one_or_none()
    if label:
        return label
    label = m.Label(nama_label=nama_label)
    db.add(label)
    await db.flush()
    return label


async def list_labels(db: AsyncSession) -> List[m.Label]:
    res = await db.execute(select(m.Label).order_by(m.Label.id_label))
    return list(res.scalars().all())


async def ensure_default_labels(db: AsyncSession) -> None:
    """Pastikan semua label PRD ada di tabel labels."""
    for name in ("KRS", "KHS", "Transkrip", "Sertifikat"):
        await get_or_create_label(db, nama_label=name)


# ── Users ─────────────────────────────────────────────────────────────────
async def get_user_by_email(db: AsyncSession, email: str) -> Optional[m.User]:
    res = await db.execute(select(m.User).where(m.User.email == email))
    return res.scalar_one_or_none()


async def get_user_by_email_ci(db: AsyncSession, email: str) -> Optional[m.User]:
    """Cari user by email tanpa Attendee case.

    Dipakai alur SSO: email dari provider bisa beda kapitalisasi dari yang
    tersimpan di DB, padahal ``users_arsip.email`` unik.
    """
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    res = await db.execute(
        select(m.User).where(func.lower(m.User.email) == normalized)
    )
    return res.scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> Optional[m.User]:
    res = await db.execute(select(m.User).where(m.User.id == user_id))
    return res.scalar_one_or_none()


async def create_user(
    db: AsyncSession,
    nama: str,
    email: str,
    password_hash: str,
    kuota_byte: int,
) -> m.User:
    user = m.User(
        nama=nama,
        email=email,
        password_hash=password_hash,
        kuota_penyimpanan_byte=kuota_byte,
    )
    db.add(user)
    await db.flush()
    return user


async def increment_used_storage(db: AsyncSession, user_id: uuid.UUID, delta_bytes: int) -> None:
    await db.execute(
        update(m.User)
        .where(m.User.id == user_id)
        .values(penyimpanan_terpakai_byte=m.User.penyimpanan_terpakai_byte + delta_bytes)
    )


async def update_user_profile(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    nama: Optional[str] = None,
    email: Optional[str] = None,
    semester: Optional[str] = None,
) -> Optional[m.User]:
    """Update nama/email user. Kembalikan instance User yang sudah di-refresh
    atau ``None`` jika user tidak ditemukan."""
    values: dict = {}
    if nama is not None:
        values["nama"] = nama
    if email is not None:
        values["email"] = email
    if semester is not None:         # <-- Update semester
        values["semester"] = semester
    if not values:
        return await get_user_by_id(db, user_id)
    await db.execute(update(m.User).where(m.User.id == user_id).values(**values))
    await db.flush()
    return await get_user_by_id(db, user_id)


async def update_user_password(
    db: AsyncSession,
    user_id: uuid.UUID,
    new_password_hash: str,
) -> bool:
    res = await db.execute(
        update(m.User)
        .where(m.User.id == user_id)
        .values(password_hash=new_password_hash)
    )
    return res.rowcount > 0


# ── Api Keys ──────────────────────────────────────────────────────────────
async def create_api_key(db: AsyncSession, user_id: uuid.UUID, plain_key: str) -> m.ApiKey:
    row = m.ApiKey(id_user=user_id, api_key=hash_api_key(plain_key), is_active=True)
    db.add(row)
    await db.flush()
    return row


async def find_active_api_key(db: AsyncSession, plain_key: str) -> Optional[m.ApiKey]:
    res = await db.execute(
        select(m.ApiKey).where(
            m.ApiKey.api_key == hash_api_key(plain_key),
            m.ApiKey.is_active.is_(True),
        )
    )
    return res.scalar_one_or_none()


async def touch_api_key(db: AsyncSession, api_key_id: int) -> None:
    await db.execute(
        update(m.ApiKey)
        .where(m.ApiKey.id_api_key == api_key_id)
        .values(last_used_at=datetime.now(timezone.utc))
    )


async def list_api_keys(db: AsyncSession, user_id: uuid.UUID) -> List[m.ApiKey]:
    res = await db.execute(
        select(m.ApiKey)
        .where(m.ApiKey.id_user == user_id)
        .order_by(m.ApiKey.created_at.desc())
    )
    return list(res.scalars().all())


async def deactivate_api_key(db: AsyncSession, user_id: uuid.UUID, key_id: int) -> bool:
    res = await db.execute(
        update(m.ApiKey)
        .where(m.ApiKey.id_api_key == key_id, m.ApiKey.id_user == user_id)
        .values(is_active=False)
    )
    return res.rowcount > 0


# ── Tags ──────────────────────────────────────────────────────────────────
async def get_or_create_tag(db: AsyncSession, user_id: uuid.UUID, nama: str) -> m.Tag:
    res = await db.execute(
        select(m.Tag).where(m.Tag.id_user == user_id, m.Tag.nama_tag == nama)
    )
    tag = res.scalar_one_or_none()
    if tag:
        return tag
    tag = m.Tag(nama_tag=nama, id_user=user_id)
    db.add(tag)
    await db.flush()
    return tag


async def list_user_tags(db: AsyncSession, user_id: uuid.UUID) -> List[m.Tag]:
    res = await db.execute(
        select(m.Tag).where(m.Tag.id_user == user_id).order_by(m.Tag.nama_tag)
    )
    return list(res.scalars().all())


# ── Dokumen ───────────────────────────────────────────────────────────────
async def create_dokumen_with_metadata(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    label_name: Optional[str],
    label_prediksi_name: str,
    nama_file_asli: str,
    nama_file_sistem: str,
    path_minio: str,
    tipe_file: str,
    ukuran_byte: int,
    sumber_upload: str,
    ocr_text: str,
    confidence: float,
    status: str,
    tag_names: Optional[List[str]] = None,
) -> m.Dokumen:
    """Buat dokumen + metadata OCR/AI.

    ``label_name`` boleh ``None`` (untuk dokumen PERLU_TINJAUAN — label
    final ditentukan user nanti via PATCH /dokumen/{id}). ``label_prediksi_name``
    selalu diisi dari hasil classifier dan dipakai sebagai badge "prediksi"
    di FE sampai user konfirmasi label final.
    """
    # Label final nullable saat PERLU_TINJAUAN; prediksi selalu ada.
    label_final = await get_or_create_label(db, label_name) if label_name else None
    label_pred = await get_or_create_label(db, label_prediksi_name)

    doc = m.Dokumen(
        id_user=user_id,
        id_label_final=label_final.id_label if label_final else None,
        nama_file_asli=nama_file_asli,
        nama_file_sistem=nama_file_sistem,
        path_minio=path_minio,
        tipe_file=tipe_file,
        ukuran_byte=ukuran_byte,
        status=status,
        sumber_upload=sumber_upload,
    )
    db.add(doc)
    await db.flush()

    meta = m.MetadataOcrAi(
        id_dokumen=doc.id,
        id_label_prediksi=label_pred.id_label,
        teks_ocr_raw=ocr_text,
        hasil_akurasi=confidence,
        # Dokumen yang label finalnya adalah prediksi (tidak dikoreksi user)
        # tetap di-flag ``is_manually_labeled=False`` — koreksi user baru di
        # tandai ``True`` saat user memilih label berbeda via PATCH.
        is_manually_labeled=(
            label_final is not None and label_name != label_prediksi_name
        ),
    )
    db.add(meta)
    await db.flush()

    if tag_names:
        for tag_name in {t.strip() for t in tag_names if t and t.strip()}:
            tag = await get_or_create_tag(db, user_id, tag_name)
            db.add(m.DokumenTag(id_dokumen=doc.id, id_tag=tag.id_tag))

    await increment_used_storage(db, user_id, ukuran_byte)
    await db.flush()
    return doc


async def get_dokumen(db: AsyncSession, doc_id: uuid.UUID, user_id: uuid.UUID) -> Optional[m.Dokumen]:
    res = await db.execute(
        select(m.Dokumen)
        .options(
            selectinload(m.Dokumen.ocr_metadata).selectinload(m.MetadataOcrAi.label_prediksi),
            selectinload(m.Dokumen.tag_links).selectinload(m.DokumenTag.tag),
            selectinload(m.Dokumen.label),
        )
        .where(m.Dokumen.id == doc_id, m.Dokumen.id_user == user_id)
    )
    return res.scalar_one_or_none()


async def list_dokumen(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    skip: int = 0,
    limit: int = 50,
    label_id: Optional[int] = None,
    status: Optional[str] = None,
    include_deleted: bool = False,
) -> Tuple[List[m.Dokumen], int]:
    base = select(m.Dokumen).where(m.Dokumen.id_user == user_id)
    count_q = select(func.count()).select_from(m.Dokumen).where(m.Dokumen.id_user == user_id)
    if not include_deleted:
        base = base.where(m.Dokumen.is_deleted.is_(False))
        count_q = count_q.where(m.Dokumen.is_deleted.is_(False))
    if label_id is not None:
        base = base.where(m.Dokumen.id_label_final == label_id)
        count_q = count_q.where(m.Dokumen.id_label_final == label_id)
    if status is not None:
        base = base.where(m.Dokumen.status == status)
        count_q = count_q.where(m.Dokumen.status == status)

    total = (await db.execute(count_q)).scalar_one()
    res = await db.execute(
        base.options(
            selectinload(m.Dokumen.ocr_metadata).selectinload(m.MetadataOcrAi.label_prediksi),
            selectinload(m.Dokumen.tag_links).selectinload(m.DokumenTag.tag),
            selectinload(m.Dokumen.label),
        )
        .order_by(m.Dokumen.waktu_upload.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(res.scalars().all()), int(total)


async def list_review_queue(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    limit: int = 50,
) -> List[m.Dokumen]:
    """Antrian dokumen PERLU_TINJAUAN untuk halaman Upload.

    Returned dengan relasi ``ocr_metadata`` dan ``label_prediksi`` agar
    FE bisa render badge "prediksi: KRS (akurasi 0.42)" tanpa round-trip.
    """
    from sqlalchemy.orm import joinedload
    res = await db.execute(
        select(m.Dokumen)
        .options(
            selectinload(m.Dokumen.ocr_metadata).selectinload(m.MetadataOcrAi.label_prediksi),
            selectinload(m.Dokumen.tag_links).selectinload(m.DokumenTag.tag),
            selectinload(m.Dokumen.label),
        )
        .where(
            m.Dokumen.id_user == user_id,
            m.Dokumen.is_deleted.is_(False),
            m.Dokumen.status == "PERLU_TINJAUAN",
        )
        .order_by(m.Dokumen.waktu_upload.desc())
        .limit(limit)
    )
    return list(res.scalars().all())


async def set_dokumen_status(
    db: AsyncSession,
    doc: m.Dokumen,
    *,
    status: str,
    id_label_final: Optional[int] = None,
    mark_manual_label: bool = True,
) -> m.Dokumen:
    """Update status + (opsional) label final dokumen. Dipakai oleh endpoint
    koreksi label dari antrian PERLU_TINJAUAN → TERKLASIFIKASI."""
    doc.status = status
    if id_label_final is not None:
        doc.id_label_final = id_label_final
        if mark_manual_label:
            await db.execute(
                update(m.MetadataOcrAi)
                .where(m.MetadataOcrAi.id_dokumen == doc.id)
                .values(is_manually_labeled=True)
            )
    await db.flush()
    return doc


async def update_dokumen_metadata(
    db: AsyncSession,
    doc: m.Dokumen,
    *,
    nama_file_sistem: Optional[str] = None,
    id_label_final: Optional[int] = None,
    tags: Optional[List[str]] = None,
) -> m.Dokumen:
    if nama_file_sistem is not None:
        doc.nama_file_sistem = nama_file_sistem
    # ``id_label_final`` bisa ``None`` untuk hapus label (rare), atau
    # int untuk set/pindah label. Untuk pindah label, tandai ``is_manually_labeled``.
    if id_label_final is not None and id_label_final != doc.id_label_final:
        doc.id_label_final = id_label_final
        await db.execute(
            update(m.MetadataOcrAi)
            .where(m.MetadataOcrAi.id_dokumen == doc.id)
            .values(is_manually_labeled=True)
        )
    if tags is not None:
        await db.execute(delete(m.DokumenTag).where(m.DokumenTag.id_dokumen == doc.id))
        for tag_name in {t.strip() for t in tags if t and t.strip()}:
            tag = await get_or_create_tag(db, doc.id_user, tag_name)
            db.add(m.DokumenTag(id_dokumen=doc.id, id_tag=tag.id_tag))
    await db.flush()
    return doc


# async def soft_delete_dokumen(db: AsyncSession, doc: m.Dokumen) -> None:
#     doc.is_deleted = True
#     doc.waktu_hapus = datetime.now(timezone.utc)
#     doc.status = "DIHAPUS"
#     await db.flush()


# ── Search ────────────────────────────────────────────────────────────────
async def search_by_name(
    db: AsyncSession, user_id: uuid.UUID, keyword: str, limit: int = 50
) -> List[m.Dokumen]:
    res = await db.execute(
        select(m.Dokumen)
        .options(selectinload(m.Dokumen.label))
        .where(
            m.Dokumen.id_user == user_id,
            m.Dokumen.is_deleted.is_(False),
            or_(
                m.Dokumen.nama_file_sistem.ilike(f"%{keyword}%"),
                m.Dokumen.nama_file_asli.ilike(f"%{keyword}%"),
            ),
        )
        .order_by(m.Dokumen.waktu_upload.desc())
        .limit(limit)
    )
    return list(res.scalars().all())


async def search_by_label_and_tag(
    db: AsyncSession,
    user_id: uuid.UUID,
    label_id: Optional[int],
    tag_id: Optional[int],
    limit: int = 50,
) -> List[m.Dokumen]:
    q = (
        select(m.Dokumen)
        .options(selectinload(m.Dokumen.label), selectinload(m.Dokumen.tag_links).selectinload(m.DokumenTag.tag))
        .where(m.Dokumen.id_user == user_id, m.Dokumen.is_deleted.is_(False))
    )
    if label_id is not None:
        q = q.where(m.Dokumen.id_label_final == label_id)
    if tag_id is not None:
        q = q.join(m.DokumenTag, m.DokumenTag.id_dokumen == m.Dokumen.id).where(
            m.DokumenTag.id_tag == tag_id
        )
    q = q.order_by(m.Dokumen.waktu_upload.desc()).limit(limit)
    res = await db.execute(q)
    return list(res.scalars().all())




async def search_fulltext(
    db: AsyncSession, user_id: uuid.UUID, tsquery: str, limit: int = 50
) -> List[Tuple[m.Dokumen, str]]:
    """Hybrid Search (FTS + Trigram) dengan Snippet Highlight Tailwind yang Rapi."""
    sql = """
        SELECT d.id,
               REPLACE(
                   REPLACE(
                       ts_headline(
                           'indonesian', 
                           m.teks_ocr_raw, 
                           websearch_to_tsquery('indonesian', :tsq),
                           'MaxFragments=1, MinWords=10, MaxWords=25, StartSel=<b>, StopSel=</b>, FragmentDelimiter=" ... "'
                       ),
                       '<b>', '<mark class="bg-yellow-200 text-yellow-900 font-semibold px-0.5 rounded">'
                   ),
                   '</b>', '</mark>'
               ) AS snippet,
               (
                 ts_rank(m.teks_tsvector, websearch_to_tsquery('indonesian', :tsq)) * 0.6 +
                 similarity(m.teks_ocr_raw, :tsq) * 0.4
               ) AS score
        FROM dokumen d
        JOIN metadata_ocr_ai m ON m.id_dokumen = d.id
        WHERE d.id_user = :uid
          AND d.is_deleted = false
          AND (
            m.teks_tsvector @@ websearch_to_tsquery('indonesian', :tsq)
            OR m.teks_ocr_raw % :tsq
            OR m.teks_ocr_raw ILIKE :wildcard
          )
        ORDER BY score DESC
        LIMIT :lim
    """
    from sqlalchemy import text
    wildcard = f"%{tsquery}%"
    res = await db.execute(text(sql), {"uid": user_id, "tsq": tsquery, "wildcard": wildcard, "lim": limit})
    rows = res.fetchall()
    
    docs: List[Tuple[m.Dokumen, str]] = []
    for row in rows:
        d = await db.execute(
            select(m.Dokumen)
            .options(selectinload(m.Dokumen.label))
            .where(m.Dokumen.id == row.id)
        )
        doc = d.scalar_one_or_none()
        if doc:
            docs.append((doc, row.snippet or ""))
    return docs


# ── Dashboard ─────────────────────────────────────────────────────────────
async def category_stats(db: AsyncSession, user_id: uuid.UUID) -> List[Tuple[str, int, int]]:
    sql = """
        SELECT l.nama_label AS label,
               COUNT(d.id) AS cnt,
               COALESCE(SUM(d.ukuran_byte), 0) AS total_bytes
        FROM labels l
        LEFT JOIN dokumen d
               ON d.id_label_final = l.id_label
              AND d.id_user = :uid
              AND d.is_deleted = false
        GROUP BY l.id_label, l.nama_label
        ORDER BY l.id_label
    """
    from sqlalchemy import text
    res = await db.execute(text(sql), {"uid": user_id})
    return [(r.label, int(r.cnt), int(r.total_bytes)) for r in res.fetchall()]


async def storage_stats(db: AsyncSession, user_id: uuid.UUID) -> Tuple[int, int, int]:
    user = await get_user_by_id(db, user_id)
    if not user:
        return 0, 0, 0
    cnt = (await db.execute(
        select(func.count()).select_from(m.Dokumen).where(
            m.Dokumen.id_user == user_id, m.Dokumen.is_deleted.is_(False)
        )
    )).scalar_one()
    return int(user.penyimpanan_terpakai_byte), int(user.kuota_penyimpanan_byte), int(cnt)


async def create_email_verification(
    db: AsyncSession,
    email: str,
    otp_plain: str,
    expires_minutes: int = 10,
) -> m.EmailVerification:
    # Hanguskan OTP lama untuk email ini yang belum terpakai
    await db.execute(
        update(m.EmailVerification)
        .where(
            m.EmailVerification.email == email,
            m.EmailVerification.is_used.is_(False),
        )
        .values(is_used=True)
    )
    
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    record = m.EmailVerification(
        email=email,
        otp_hash=hash_otp(otp_plain),
        expires_at=expires_at,
        is_used=False,
        attempts=0,
    )
    db.add(record)
    await db.flush()
    return record


async def verify_otp(
    db: AsyncSession,
    email: str,
    otp_plain: str,
    max_attempts: int = 5,
) -> bool:
    """Validasi OTP. Return True jika valid, False/Exception jika gagal."""
    now = datetime.now(timezone.utc)
    res = await db.execute(
        select(m.EmailVerification)
        .where(
            m.EmailVerification.email == email,
            m.EmailVerification.is_used.is_(False),
            m.EmailVerification.expires_at > now,
        )
        .order_by(m.EmailVerification.created_at.desc())
    )
    record = res.scalars().first()
    if not record:
        return False

    if record.attempts >= max_attempts:
        record.is_used = True
        await db.flush()
        return False

    if record.otp_hash != hash_otp(otp_plain):
        record.attempts += 1
        await db.flush()
        return False

    # Tandai OTP telah digunakan
    record.is_used = True
    await db.flush()
    return True


async def activate_user(db: AsyncSession, email: str) -> bool:
    res = await db.execute(
        update(m.User)
        .where(m.User.email == email)
        .values(is_active=True)
    )
    return res.rowcount > 0