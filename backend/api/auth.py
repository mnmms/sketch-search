"""Supabase Auth가 발급한 JWT 검증. Auth API를 매 요청마다 호출하지 않고 로컬 검증.

신규 Supabase 프로젝트는 비대칭 키(ES256)로 서명하므로 프로젝트 JWKS 공개키로 검증하고,
레거시 HS256 토큰은 JWT secret으로 검증한다. JWKS는 PyJWKClient가 캐시함.
"""

import jwt
from fastapi import Header, HTTPException

from shared.config import load_settings

settings = load_settings()
_jwks = jwt.PyJWKClient(f"{settings.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json")


async def get_current_user_id(authorization: str = Header(...)) -> str:
    """`Authorization: Bearer <jwt>` 헤더 검증, 성공하면 user_id(auth.uid()) 반환."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization 헤더 형식이 잘못됨")
    token = authorization.removeprefix("Bearer ")
    try:
        if jwt.get_unverified_header(token).get("alg") == "HS256":
            key, algorithms = settings.supabase_jwt_secret, ["HS256"]
        else:
            key, algorithms = _jwks.get_signing_key_from_jwt(token).key, ["ES256", "RS256"]
        payload = jwt.decode(token, key, algorithms=algorithms, audience="authenticated")
    except jwt.PyJWTError as e:
        raise HTTPException(status_code=401, detail=f"토큰 검증 실패: {e}")
    return payload["sub"]


async def get_optional_user_id(authorization: str | None = Header(None)) -> str | None:
    """로그인 없는 요청(구매자 검색)은 None. 헤더가 있으면 get_current_user_id와 똑같이 검증."""
    return None if authorization is None else await get_current_user_id(authorization)
