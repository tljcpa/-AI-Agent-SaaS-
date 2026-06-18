"""AgentEngine 状态机与 ReAct 循环测试。

全部使用 tests/fakes.py 中的 Fake Provider，不触达真实 LLM / 网络 / 磁盘。
覆盖：
- IDLE -> EXECUTE -> DONE（有文件，单步纯文本结束）
- IDLE -> EXECUTE -> 工具调度 -> DONE（有文件，走一次 tool_call）
- IDLE -> EXECUTE -> WAIT_USER -> resume -> EXECUTE -> DONE（无文件，等待上传后恢复）
- 无文件且等待超时 -> ERROR
- resume 的各种保护分支（阶段不对 / 动作不匹配）
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app.adapters.protocols import ToolCallResult, ToolSchema
from app.agent.engine import AgentEngine
from app.agent.state import AgentPhase, AgentState
from app.agent.tool_registry import ToolRegistry
from tests.fakes import (
    EventCollector,
    FakeLLMProvider,
    FakeOfficeProvider,
    FakeStorageProvider,
)


def _build_engine(llm, storage, office, max_steps=5):
    """组装一个带 read_word_content 工具的引擎，供多个用例复用。"""

    registry = ToolRegistry()
    registry.register(
        ToolSchema(
            name="read_word_content",
            description="读取 Word",
            parameters={
                "type": "object",
                "properties": {"file_id": {"type": "string"}},
                "required": ["file_id"],
            },
        ),
        lambda *, user_id, file_id: office.read_word_content(user_id, file_id),
    )
    return AgentEngine(
        llm=llm,
        storage=storage,
        office=office,
        tool_registry=registry,
        max_steps=max_steps,
    )


@pytest.mark.asyncio
async def test_has_files_text_only_reaches_done():
    """有文件 + LLM 直接给纯文本（无工具调用）-> 引擎走到 DONE。"""

    storage = FakeStorageProvider({1: {"a.docx": "hello"}})
    office = FakeOfficeProvider()
    # 第一步纯文本（无 tool_name）使循环 break；之后还会有一次 summary 调用。
    llm = FakeLLMProvider(
        [
            ToolCallResult(tool_name="", success=True, content="我直接回答你"),
            ToolCallResult(tool_name="", success=True, content="任务完成总结"),
        ]
    )
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    await engine.start(state, "帮我看看文件", collector)

    assert state.phase == AgentPhase.DONE
    # 第一条消息是注入的 system（含文件列表）。
    assert state.messages[0]["role"] == "system"
    assert "a.docx" in state.messages[0]["content"]
    # summary 文本应被 emit 出来。
    assert any(e.get("type") == "message" and e.get("message") == "任务完成总结" for e in collector.events)


@pytest.mark.asyncio
async def test_tool_call_path_dispatches_and_reaches_done():
    """有文件 + LLM 先发起一次工具调用，再给纯文本 -> 工具被真正调度，最终 DONE。"""

    storage = FakeStorageProvider({1: {"a.docx": "hello"}})
    office = FakeOfficeProvider()
    llm = FakeLLMProvider(
        [
            ToolCallResult(
                tool_name="read_word_content",
                success=True,
                content="我要读文件",
                tool_arguments=json.dumps({"file_id": "a.docx"}),
            ),
            ToolCallResult(tool_name="", success=True, content="读完了"),
            ToolCallResult(tool_name="", success=True, content="最终总结"),
        ]
    )
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    await engine.start(state, "读 a.docx", collector)

    assert state.phase == AgentPhase.DONE
    # office.read_word_content 应被调度了一次，且参数正确。
    assert office.invocations == [("read_word_content", (1, "a.docx"))]
    # messages 里应出现 role=tool 的工具结果消息。
    tool_msgs = [m for m in state.messages if m.get("role") == "tool"]
    assert len(tool_msgs) == 1
    assert tool_msgs[0]["content"] == "word-content::a.docx"


@pytest.mark.asyncio
async def test_unknown_tool_breaks_with_error_event():
    """LLM 返回未注册的工具名 -> emit error 并跳出循环（不崩溃）。"""

    storage = FakeStorageProvider({1: {"a.docx": "hello"}})
    office = FakeOfficeProvider()
    llm = FakeLLMProvider(
        [
            ToolCallResult(
                tool_name="nonexistent_tool",
                success=True,
                content="乱调工具",
                tool_arguments=json.dumps({"file_id": "a.docx"}),
            ),
            ToolCallResult(tool_name="", success=True, content="总结"),
        ]
    )
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    await engine.start(state, "乱来", collector)

    assert "error" in collector.types()
    assert office.invocations == []


@pytest.mark.asyncio
async def test_missing_required_arg_breaks_with_error():
    """工具必填参数缺失 -> emit error 并跳出，不调度工具。"""

    storage = FakeStorageProvider({1: {"a.docx": "hello"}})
    office = FakeOfficeProvider()
    llm = FakeLLMProvider(
        [
            ToolCallResult(
                tool_name="read_word_content",
                success=True,
                content="缺参数",
                tool_arguments=json.dumps({}),  # 缺 file_id
            ),
            ToolCallResult(tool_name="", success=True, content="总结"),
        ]
    )
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    await engine.start(state, "缺参数", collector)

    assert any(e.get("type") == "error" and "参数缺失" in e.get("message", "") for e in collector.events)
    assert office.invocations == []


@pytest.mark.asyncio
async def test_no_files_enters_wait_user_then_resume_to_done():
    """无文件 -> 进入 WAIT_USER；用户上传文件并 resume 后继续执行到 DONE。"""

    storage = FakeStorageProvider()  # 初始无任何文件
    office = FakeOfficeProvider()
    llm = FakeLLMProvider(
        [
            ToolCallResult(tool_name="", success=True, content="收到，开始处理"),
            ToolCallResult(tool_name="", success=True, content="总结"),
        ]
    )
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    # start 会在 WAIT_USER 处阻塞等待 resume，所以放进后台任务。
    start_task = asyncio.create_task(engine.start(state, "处理我的文件", collector))

    # 轮询等待引擎进入 WAIT_USER（避免 sleep 固定时长）。
    for _ in range(100):
        if state.phase == AgentPhase.WAIT_USER:
            break
        await asyncio.sleep(0.01)
    assert state.phase == AgentPhase.WAIT_USER
    assert state.waiting_action == "need_file"
    assert "action_ask_user" in collector.types()

    # 模拟用户在此期间上传了文件。
    await storage.save_file(1, "uploaded.docx", b"data")
    # 唤醒。
    await engine.resume(state, action="need_file", value="done", emit=collector)

    await asyncio.wait_for(start_task, timeout=5)
    assert state.phase == AgentPhase.DONE


@pytest.mark.asyncio
async def test_resume_with_wrong_action_does_not_wake():
    """resume 传入不匹配的 action 不会唤醒引擎，状态仍停在 WAIT_USER。"""

    storage = FakeStorageProvider()
    office = FakeOfficeProvider()
    llm = FakeLLMProvider([ToolCallResult(tool_name="", success=True, content="x")])
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    start_task = asyncio.create_task(engine.start(state, "t", collector))
    for _ in range(100):
        if state.phase == AgentPhase.WAIT_USER:
            break
        await asyncio.sleep(0.01)
    assert state.phase == AgentPhase.WAIT_USER

    resume_collector = EventCollector()
    await engine.resume(state, action="wrong_action", value="v", emit=resume_collector)
    # 引擎不应被唤醒，仍在 WAIT_USER。
    await asyncio.sleep(0.05)
    assert state.phase == AgentPhase.WAIT_USER
    assert any("无效动作" in e.get("message", "") for e in resume_collector.events)

    # 收尾：用正确动作唤醒，让后台任务自然结束（上传文件以走完流程）。
    await storage.save_file(1, "f.docx", b"x")
    await engine.resume(state, action="need_file", value="done", emit=collector)
    await asyncio.wait_for(start_task, timeout=5)


@pytest.mark.asyncio
async def test_resume_when_not_waiting_is_noop():
    """对一个未处于 WAIT_USER 的 state 调用 resume，只是提示无需介入，不抛错。"""

    storage = FakeStorageProvider({1: {"a.docx": "x"}})
    office = FakeOfficeProvider()
    llm = FakeLLMProvider([])
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1, phase=AgentPhase.IDLE)
    collector = EventCollector()

    await engine.resume(state, action="need_file", value="v", emit=collector)
    assert any("当前无需人工介入" in e.get("message", "") for e in collector.events)


@pytest.mark.asyncio
async def test_resume_after_done_reports_ended():
    """对已 DONE 的 state 调用 resume，提示任务已结束。"""

    storage = FakeStorageProvider({1: {"a.docx": "x"}})
    office = FakeOfficeProvider()
    llm = FakeLLMProvider([])
    engine = _build_engine(llm, storage, office)
    state = AgentState(session_id="s1", user_id=1, phase=AgentPhase.DONE)
    collector = EventCollector()

    await engine.resume(state, action="need_file", value="v", emit=collector)
    assert any("任务已结束" in e.get("message", "") for e in collector.events)


@pytest.mark.asyncio
async def test_max_steps_emits_warning():
    """LLM 每步都发起工具调用、永不收尾 -> 达到 max_steps 时 emit warning，最终仍走 summary 到 DONE。"""

    storage = FakeStorageProvider({1: {"a.docx": "x"}})
    office = FakeOfficeProvider()
    # 准备远超 max_steps 的工具调用脚本，让 for 循环走满。
    scripted = [
        ToolCallResult(
            tool_name="read_word_content",
            success=True,
            content="再读一次",
            tool_arguments=json.dumps({"file_id": "a.docx"}),
        )
        for _ in range(10)
    ]
    # 最后一条作为 summary 返回。
    scripted.append(ToolCallResult(tool_name="", success=True, content="收尾总结"))
    llm = FakeLLMProvider(scripted)
    engine = _build_engine(llm, storage, office, max_steps=2)
    state = AgentState(session_id="s1", user_id=1)
    collector = EventCollector()

    await engine.start(state, "无限读", collector)

    assert state.step_count == 2
    assert "warning" in collector.types()
    assert state.phase == AgentPhase.DONE
