"""AgentState 与 AgentPhase 基础测试。"""
from __future__ import annotations

from app.agent.state import AgentPhase, AgentState


def test_default_phase_is_idle():
    """新建状态默认处于 IDLE 阶段。"""

    state = AgentState(session_id="s1", user_id=1)
    assert state.phase == AgentPhase.IDLE
    assert state.step_count == 0
    assert state.messages == []
    assert state.context == {}
    assert state.waiting_action is None


def test_phase_enum_values():
    """状态机阶段枚举值稳定（前后端约定的字符串契约）。"""

    assert AgentPhase.IDLE.value == "idle"
    assert AgentPhase.EXECUTE.value == "execute"
    assert AgentPhase.WAIT_USER.value == "wait_user"
    assert AgentPhase.DONE.value == "done"
    assert AgentPhase.ERROR.value == "error"


def test_state_is_mutable_and_isolated():
    """两个 state 的可变默认字段互相独立（dataclass field default_factory 保证）。"""

    a = AgentState(session_id="a", user_id=1)
    b = AgentState(session_id="b", user_id=2)
    a.messages.append({"role": "user", "content": "hi"})
    assert a.messages != b.messages
    assert b.messages == []
