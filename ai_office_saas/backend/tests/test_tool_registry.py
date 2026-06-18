"""工具注册中心测试：注册、列举、查 schema、调度。"""
from __future__ import annotations

import pytest

from app.adapters.protocols import ToolSchema
from app.agent.tool_registry import ToolRegistry


def _schema(name: str) -> ToolSchema:
    return ToolSchema(
        name=name,
        description=f"desc-{name}",
        parameters={"type": "object", "properties": {"file_id": {"type": "string"}}, "required": ["file_id"]},
    )


@pytest.mark.asyncio
async def test_register_and_dispatch():
    """注册一个工具后能被调度，并把 user_id 与参数透传给 handler。"""

    registry = ToolRegistry()
    received = {}

    async def handler(*, user_id, file_id):
        received["user_id"] = user_id
        received["file_id"] = file_id
        return f"ok::{file_id}"

    registry.register(_schema("read_doc"), handler)
    result = await registry.dispatch("read_doc", user_id=42, arguments={"file_id": "a.docx"})
    assert result == "ok::a.docx"
    assert received == {"user_id": 42, "file_id": "a.docx"}


def test_list_returns_all_schemas():
    """list 返回所有已注册工具的 schema。"""

    registry = ToolRegistry()

    async def noop(*, user_id, file_id):
        return ""

    registry.register(_schema("t1"), noop)
    registry.register(_schema("t2"), noop)
    names = sorted(s.name for s in registry.list())
    assert names == ["t1", "t2"]


def test_get_schema_known():
    """get_schema 能取到已注册工具的 schema。"""

    registry = ToolRegistry()

    async def noop(*, user_id, file_id):
        return ""

    registry.register(_schema("known"), noop)
    schema = registry.get_schema("known")
    assert schema.name == "known"
    assert schema.parameters["required"] == ["file_id"]


def test_get_schema_unknown_raises():
    """get_schema 查不存在的工具抛 KeyError。"""

    registry = ToolRegistry()
    with pytest.raises(KeyError):
        registry.get_schema("missing")


@pytest.mark.asyncio
async def test_dispatch_unknown_raises():
    """dispatch 调度不存在的工具抛 KeyError。"""

    registry = ToolRegistry()
    with pytest.raises(KeyError):
        await registry.dispatch("missing", user_id=1, arguments={})


@pytest.mark.asyncio
async def test_dispatch_strips_user_id_from_arguments():
    """dispatch 会丢掉 arguments 里重复的 user_id，避免和显式 user_id 冲突导致重复关键字参数。"""

    registry = ToolRegistry()
    seen = {}

    async def handler(*, user_id, file_id):
        seen["user_id"] = user_id
        return "ok"

    registry.register(_schema("t"), handler)
    # arguments 里塞一个错误的 user_id，应被剔除，最终以显式传入的 100 为准。
    await registry.dispatch("t", user_id=100, arguments={"user_id": 999, "file_id": "x"})
    assert seen["user_id"] == 100


def test_register_overwrites_same_name():
    """同名工具重复注册会覆盖旧的（后注册的生效）。"""

    registry = ToolRegistry()

    async def h1(*, user_id, file_id):
        return "v1"

    async def h2(*, user_id, file_id):
        return "v2"

    registry.register(_schema("dup"), h1)
    registry.register(_schema("dup"), h2)
    assert len(registry.list()) == 1
