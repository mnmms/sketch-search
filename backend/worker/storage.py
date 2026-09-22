"""Supabase Storage 다운로드 헬퍼(워커용). api/storage.py의 업로드와 짝."""

from supabase import Client, create_client

from shared.config import load_settings

settings = load_settings()

_client: Client | None = None


def get_client() -> Client:
    global _client
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_service_key)
    return _client


def download_image(client: Client, path: str, bucket: str) -> bytes:
    return client.storage.from_(bucket).download(path)
