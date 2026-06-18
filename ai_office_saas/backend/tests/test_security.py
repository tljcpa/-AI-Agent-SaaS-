"""认证与安全模块测试：密码哈希、JWT 生成 / 校验。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.core import security
from app.core.config import get_settings


def test_hash_password_roundtrip():
    """密码哈希后能正确校验，且哈希值不等于明文。"""

    plain = "MySecret123"
    hashed = security.hash_password(plain)
    assert hashed != plain
    assert security.verify_password(plain, hashed) is True
    assert security.verify_password("wrong-password", hashed) is False


def test_hash_password_is_salted():
    """同一明文两次哈希结果不同（bcrypt 自带随机盐），但都能校验通过。"""

    plain = "SamePassword"
    h1 = security.hash_password(plain)
    h2 = security.hash_password(plain)
    assert h1 != h2
    assert security.verify_password(plain, h1) is True
    assert security.verify_password(plain, h2) is True


def test_create_and_decode_access_token():
    """签发的 token 可被解码，且 sub 字段与输入一致。"""

    token = security.create_access_token("123")
    payload = security.decode_access_token(token)
    assert payload["sub"] == "123"
    assert "exp" in payload


def test_try_get_subject_valid():
    """合法 token 能取回 subject。"""

    token = security.create_access_token("user-42")
    assert security.try_get_subject(token) == "user-42"


def test_try_get_subject_garbage_returns_none():
    """非法 token 字符串不抛异常，返回 None。"""

    assert security.try_get_subject("not-a-real-jwt") is None


def test_try_get_subject_wrong_secret_returns_none():
    """用错误密钥签发的 token 校验失败，返回 None（而非抛出）。"""

    settings = get_settings()
    forged = jwt.encode(
        {"sub": "999", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "a-totally-different-secret-key-value",
        algorithm=settings.security.jwt_algorithm,
    )
    assert security.try_get_subject(forged) is None


def test_try_get_subject_expired_token_returns_none():
    """已过期 token 校验失败，返回 None。"""

    settings = get_settings()
    expired = jwt.encode(
        {"sub": "5", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        settings.security.jwt_secret,
        algorithm=settings.security.jwt_algorithm,
    )
    assert security.try_get_subject(expired) is None


def test_decode_expired_token_raises():
    """decode_access_token 对过期 token 直接抛出异常（与 try_get_subject 的兜底行为区分）。"""

    settings = get_settings()
    expired = jwt.encode(
        {"sub": "5", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        settings.security.jwt_secret,
        algorithm=settings.security.jwt_algorithm,
    )
    with pytest.raises(jwt.exceptions.InvalidTokenError):
        security.decode_access_token(expired)


def test_token_subject_is_stringified():
    """create_access_token 接收字符串 subject，解码后类型仍为字符串。"""

    token = security.create_access_token("0")
    payload = security.decode_access_token(token)
    assert isinstance(payload["sub"], str)
    assert payload["sub"] == "0"
