"""Supabase Auth가 발급한 JWT 검증. Auth API를 매 요청마다 호출하지 않고
JWT secret으로 로컬 검증(Supabase 표준 패턴 -- HS256).
"""

import jwt
from fastapi import Header, HTTPException

from shared.config import load_settings

settings = load_settings()


async def get_current_user_id(authorization: str = Header(...)) -> str:
    """`Authorization: Bearer <jwt>` 헤더 검증, 성공하면 user_id(auth.uid()) 반환."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Authorization 헤더 형식이 잘못됨")
    token = authorization.removeprefix("Bearer ")
    try:
        payload = jwt.decode(token, settings.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated")
    except jwt.PyJWTError as e:
        raise HTTPException(status_code=401, detail=f"토큰 검증 실패: {e}")
    return payload["sub"]
