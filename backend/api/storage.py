"""Supabase Storage 업로드 헬퍼. service key로 RLS 우회해서 버킷에 바로 씀."""

import uuid

from supabase import Client, create_client

from shared.config import load_settings

settings = load_settings()

_client: Client | None = None


def get_client() -> Client:
    global _client
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_service_key)
    return _client


def upload_image(bucket: str, content: bytes, content_type: str, prefix: str = "") -> str:
    """이미지 바이트를 버킷에 업로드하고, 버킷 안 경로(storage_path)를 반환."""
    ext = "png" if "png" in content_type else "jpg"
    path = f"{prefix}{uuid.uuid4().hex}.{ext}"
    get_client().storage.from_(bucket).upload(path, content, {"content-type": content_type})
    return path
