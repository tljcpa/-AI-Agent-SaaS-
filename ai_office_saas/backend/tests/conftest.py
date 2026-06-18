"""pytest 公共配置与 fixture。

说明：
- 设置 APP_ENV=development，确保 config.yaml 缺失时回落到 config.yaml.example，
  且不触发生产环境的强校验（jwt_secret 长度、LLM_API_KEY 等）。
- 所有测试都不依赖外部 LLM / 网络；需要 LLM 的地方使用 tests/fakes.py 中的 FakeLLMProvider。
"""
from __future__ import annotations

import os

import pytest

# 必须在导入任何 app.* 之前设置，保证 get_settings() 读取到正确的运行环境。
os.environ.setdefault("APP_ENV", "development")


@pytest.fixture(autouse=True)
def _ensure_dev_env(monkeypatch):
    """每个测试用例都强制运行在 development 环境，避免单个用例改环境后污染其它用例。"""

    monkeypatch.setenv("APP_ENV", "development")
    yield
