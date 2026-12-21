"""Test unit untuk klien Google Drive (``app/core/gdrive.py``)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest

from app.core import gdrive as gdrive_mod
from app.core.gdrive import GoogleError


@pytest.fixture(autouse=True)
def override_file(tmp_path, monkeypatch):
    """Override file diarahkan ke tmp — file konfigurasi asli tidak tersentuh."""
    path = tmp_path / "gdrive_config.json"
    monkeypatch.setattr(
        gdrive_mod.settings, "GOOGLE_DRIVE_CONFIG_FILE", str(path), raising=False
    )
    return path


@pytest.fixture
def gdrive_env(monkeypatch):
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_DRIVE_ENABLED", True, raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_ID", "client-123", raising=False)
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_SECRET", "secret-123", raising=False)
    monkeypatch.setattr(
        gdrive_mod.settings,
        "GOOGLE_REDIRECT_URI",
        "https://arsippintar.sinflab.my.id/api/auth/google/callback",
        raising=False,
    )
    monkeypatch.setattr(
        gdrive_mod.settings, "GOOGLE_SCOPES", "https://www.googleapis.com/auth/drive.file"
    )


# ── URL & state ──────────────────────────────────────────────────────────
def test_build_authorize_url_meminta_offline_access(gdrive_env):
    url = gdrive_mod.build_authorize_url("state-abc")
    params = parse_qs(urlsplit(url).query)

    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert params["client_id"] == ["client-123"]
    assert params["redirect_uri"] == [
        "https://arsippintar.sinflab.my.id/api/auth/google/callback"
    ]
    assert params["response_type"] == ["code"]
    assert params["state"] == ["state-abc"]
    # Refresh token hanya diberikan kalau access_type=offline.
    assert params["access_type"] == ["offline"]
    assert params["prompt"] == ["consent"]


def test_state_bolak_balik_terenkripsi():
    state = gdrive_mod.build_state({"n": "nonce-1", "u": "user-1"})
    # Isi state tidak boleh bocor dalam bentuk plaintext.
    assert "user-1" not in state
    assert gdrive_mod.read_state(state) == {"n": "nonce-1", "u": "user-1"}


def test_state_palsu_ditolak():
    with pytest.raises(GoogleError):
        gdrive_mod.read_state("state-palsu")


def test_enkripsi_token_bolak_balik():
    cipher = gdrive_mod.encrypt_secret("refresh-token-rahasia")
    assert "refresh-token-rahasia" not in cipher
    assert gdrive_mod.decrypt_secret(cipher) == "refresh-token-rahasia"


def test_decrypt_token_rusak_ditolak():
    with pytest.raises(GoogleError):
        gdrive_mod.decrypt_secret("bukan-token-terenkripsi")


def test_is_configured_memerlukan_semua_kredensial(gdrive_env, monkeypatch):
    assert gdrive_mod.is_configured() is True
    monkeypatch.setattr(gdrive_mod.settings, "GOOGLE_CLIENT_SECRET", "", raising=False)
    assert gdrive_mod.is_configured() is False


# ── Folder & file (httpx dimock) ─────────────────────────────────────────
class FakeResponse:
    def __init__(self, payload=None, status_code=200, headers=None, text=""):
        self._payload = payload if payload is not None else {}
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text or str(self._payload)

    def json(self):
        return self._payload


class FakeAsyncClient:
    """Stub httpx.AsyncClient — merespons sesuai URL yang dipanggil."""

    calls: list[tuple[str, str, dict]] = []
    get_response = None
    post_response = None
    put_response = None
    patch_response = None

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, headers=None, params=None):
        FakeAsyncClient.calls.append(("GET", url, params or {}))
        return FakeAsyncClient.get_response

    async def post(self, url, headers=None, json=None, params=None, data=None):
        FakeAsyncClient.calls.append(("POST", url, json or {}))
        return FakeAsyncClient.post_response

    async def put(self, url, headers=None, content=None):
        FakeAsyncClient.calls.append(("PUT", url, {"len": len(content or b"")}))
        return FakeAsyncClient.put_response

    async def patch(self, url, headers=None, params=None, json=None):
        FakeAsyncClient.calls.append(("PATCH", url, params or {}))
        return FakeAsyncClient.patch_response


@pytest.fixture
def fake_httpx(monkeypatch):
    FakeAsyncClient.calls = []
    FakeAsyncClient.get_response = None
    FakeAsyncClient.post_response = None
    FakeAsyncClient.put_response = None
    monkeypatch.setattr(gdrive_mod.httpx, "AsyncClient", FakeAsyncClient)
    return FakeAsyncClient


@pytest.mark.asyncio
async def test_find_folder_mengembalikan_id(fake_httpx):
    fake_httpx.get_response = FakeResponse({"files": [{"id": "folder-1", "name": "KRS"}]})

    folder_id = await gdrive_mod.find_folder("token", "KRS", "root")

    assert folder_id == "folder-1"
    method, url, params = fake_httpx.calls[0]
    assert method == "GET"
    assert "name = 'KRS'" in params["q"]
    assert "'root' in parents" in params["q"]


@pytest.mark.asyncio
async def test_find_folder_kosong_kalau_tidak_ada(fake_httpx):
    fake_httpx.get_response = FakeResponse({"files": []})
    assert await gdrive_mod.find_folder("token", "Transkrip", "root") is None


@pytest.mark.asyncio
async def test_create_folder_membuat_dengan_parent(fake_httpx):
    fake_httpx.post_response = FakeResponse({"id": "folder-2"}, status_code=200)

    folder_id = await gdrive_mod.create_folder("token", "KHS", "folder-1")

    assert folder_id == "folder-2"
    method, url, body = fake_httpx.calls[0]
    assert method == "POST"
    assert body["name"] == "KHS"
    assert body["parents"] == ["folder-1"]
    assert body["mimeType"] == gdrive_mod.FOLDER_MIME


@pytest.mark.asyncio
async def test_upload_file_ikmah_resumable(fake_httpx):
    fake_httpx.post_response = FakeResponse(
        {}, status_code=200, headers={"Location": "https://upload.example.com/session"}
    )
    fake_httpx.put_response = FakeResponse(
        {"id": "file-9", "webViewLink": "https://drive.google.com/file/d/file-9/view"},
        status_code=200,
    )

    result = await gdrive_mod.upload_file(
        "token", "khs-2026.pdf", "folder-1", b"%PDF-1.4 data", "application/pdf"
    )

    assert result["id"] == "file-9"
    methods = [c[0] for c in fake_httpx.calls]
    assert methods == ["POST", "PUT"]
    # Metadata file menyertakan parent folder.
    assert fake_httpx.calls[0][2]["parents"] == ["folder-1"]
    assert fake_httpx.calls[0][2]["name"] == "khs-2026.pdf"


@pytest.mark.asyncio
async def test_upload_file_gagal_kalau_google_tolak(fake_httpx):
    fake_httpx.post_response = FakeResponse(
        {"error": {"message": "Storage quota exceeded"}}, status_code=403
    )

    with pytest.raises(GoogleError) as exc:
        await gdrive_mod.upload_file("token", "a.pdf", "folder-1", b"x", "application/pdf")
    assert "quota" in str(exc.value).lower()


@pytest.mark.asyncio
async def test_move_file_mengubah_parent(fake_httpx):
    fake_httpx.patch_response = FakeResponse({}, status_code=200)

    await gdrive_mod.move_file("token", "file-1", "folder-2", "folder-1")

    method, url, params = fake_httpx.calls[-1]
    assert method == "PATCH"
    assert params["addParents"] == "folder-2"
    assert params["removeParents"] == "folder-1"


@pytest.mark.asyncio
async def test_get_about_membaca_email(fake_httpx):
    fake_httpx.get_response = FakeResponse(
        {"user": {"emailAddress": "mhs@kampus.ac.id", "displayName": "Mahasiswa"}}
    )

    about = await gdrive_mod.get_about("token")

    assert about["email"] == "mhs@kampus.ac.id"
    assert about["name"] == "Mahasiswa"


# ── Health-check API key project ─────────────────────────────────────────
@pytest.mark.asyncio
async def test_check_api_key_valid_dan_drive_api_aktif(fake_httpx):
    fake_httpx.get_response = FakeResponse(
        {
            "error": {
                "code": 403,
                "message": "The user does not have sufficient permissions for this file.",
            }
        },
        status_code=403,
    )

    result = await gdrive_mod.check_api_key("AIza-test")

    assert result["valid"] is True
    assert result["drive_api_enabled"] is True
    method, url, params = fake_httpx.calls[0]
    assert method == "GET"
    assert params["key"] == "AIza-test"


@pytest.mark.asyncio
async def test_check_api_key_ditolak_google(fake_httpx):
    fake_httpx.get_response = FakeResponse(
        {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key."}},
        status_code=400,
    )

    result = await gdrive_mod.check_api_key("AIza-salah")

    assert result["valid"] is False
    assert result["drive_api_enabled"] is False


@pytest.mark.asyncio
async def test_check_api_key_kosong_tidak_memanggil_google(fake_httpx):
    result = await gdrive_mod.check_api_key("")

    assert result["valid"] is False
    assert fake_httpx.calls == []
