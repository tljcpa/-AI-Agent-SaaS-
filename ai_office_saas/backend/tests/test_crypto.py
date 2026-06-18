"""Token 加解密模块测试。"""
from __future__ import annotations

import base64
import importlib
import os

from cryptography.fernet import Fernet


def _reload_crypto_with_key(monkeypatch, key: str):
    """在设置好环境变量后重新加载 crypto 模块，清掉 lru_cache 缓存的 Fernet。"""

    monkeypatch.setenv("TOKEN_ENCRYPT_KEY", key)
    from app.core import crypto

    importlib.reload(crypto)
    return crypto


def test_encrypt_decrypt_roundtrip(monkeypatch):
    """显式提供密钥时，加密再解密应还原明文。"""

    key = Fernet.generate_key().decode("utf-8")
    crypto = _reload_crypto_with_key(monkeypatch, key)
    plaintext = "refresh-token-abc-123"
    cipher = crypto.encrypt_token(plaintext)
    assert cipher != plaintext
    assert crypto.decrypt_token(cipher) == plaintext


def test_ciphertext_changes_each_call(monkeypatch):
    """Fernet 自带随机 IV，同一明文两次加密密文不同，但都能解回。"""

    key = Fernet.generate_key().decode("utf-8")
    crypto = _reload_crypto_with_key(monkeypatch, key)
    c1 = crypto.encrypt_token("same")
    c2 = crypto.encrypt_token("same")
    assert c1 != c2
    assert crypto.decrypt_token(c1) == "same"
    assert crypto.decrypt_token(c2) == "same"


def test_decrypt_with_wrong_key_fails(monkeypatch):
    """用密钥 A 加密的密文，换密钥 B 解密应失败。"""

    key_a = Fernet.generate_key().decode("utf-8")
    crypto = _reload_crypto_with_key(monkeypatch, key_a)
    cipher = crypto.encrypt_token("secret")

    key_b = Fernet.generate_key().decode("utf-8")
    crypto = _reload_crypto_with_key(monkeypatch, key_b)
    try:
        crypto.decrypt_token(cipher)
        raised = False
    except Exception:
        raised = True
    assert raised is True


def test_dev_key_fallback_when_no_env(monkeypatch, tmp_path):
    """开发环境未设置 TOKEN_ENCRYPT_KEY 时回落到本地密钥文件，仍可加解密。"""

    monkeypatch.delenv("TOKEN_ENCRYPT_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "development")
    from app.core import crypto

    importlib.reload(crypto)
    # 把开发密钥文件指向临时目录，避免污染真实 ./data 目录。
    monkeypatch.setattr(crypto, "_DEV_KEY_PATH", tmp_path / ".dev_fernet_key")

    plaintext = "dev-mode-token"
    cipher = crypto.encrypt_token(plaintext)
    assert crypto.decrypt_token(cipher) == plaintext
    # 加载过一次后，开发密钥文件应被创建出来。
    assert (tmp_path / ".dev_fernet_key").exists()


def test_production_without_key_raises(monkeypatch):
    """生产环境未设置 TOKEN_ENCRYPT_KEY 必须直接抛错，禁止回落本地文件密钥。"""

    monkeypatch.delenv("TOKEN_ENCRYPT_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    from app.core import crypto

    importlib.reload(crypto)
    try:
        # 触发 lru_cache 内部的 _build_fernet。
        crypto.encrypt_token("x")
        raised = False
    except RuntimeError:
        raised = True
    assert raised is True
    # 收尾：把模块还原回 development 行为，避免影响其它测试。
    monkeypatch.setenv("APP_ENV", "development")
    importlib.reload(crypto)
