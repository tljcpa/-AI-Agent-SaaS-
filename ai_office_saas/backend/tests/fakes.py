"""测试用的 Fake / Mock Provider。

这些实现不发起任何网络请求，用于在不依赖真实 LLM / OneDrive 的前提下
测试 AgentEngine 的状态机与 ReAct 循环逻辑。
"""
from __future__ import annotations

from typing import Any

from app.adapters.protocols import ToolCallResult, ToolSchema


class FakeLLMProvider:
    """可编程的假 LLM。

    通过预置一个 ToolCallResult 队列来精确控制每一步 tool_call 的返回值，
    从而驱动 AgentEngine 走到我们想要测试的分支。
    """

    def __init__(self, scripted_results: list[ToolCallResult] | None = None) -> None:
        # 预置的脚本结果，按调用顺序逐个弹出。
        self._scripted: list[ToolCallResult] = list(scripted_results or [])
        # 记录每次 tool_call 的入参，便于断言。
        self.calls: list[dict[str, Any]] = []

    async def generate(self, prompt: str, context: dict | None = None) -> str:
        return "fake-generate"

    async def tool_call(
        self,
        messages: list[dict[str, Any]],
        tools: list[ToolSchema],
        context: dict[str, Any] | None = None,
    ) -> ToolCallResult:
        self.calls.append({"messages": list(messages), "tools": list(tools), "context": context})
        if self._scripted:
            return self._scripted.pop(0)
        # 脚本耗尽时返回一个不带工具调用的纯文本结果，使引擎自然结束循环。
        return ToolCallResult(tool_name="", success=True, content="兜底文本回复")


class FakeStorageProvider:
    """内存版 StorageProvider，按 user_id 隔离文件。"""

    def __init__(self, initial: dict[int, dict[str, str]] | None = None) -> None:
        # 结构：{user_id: {filename: text_content}}
        self._files: dict[int, dict[str, str]] = {}
        if initial:
            for uid, mapping in initial.items():
                self._files[uid] = dict(mapping)

    async def save_file(self, user_id: int, filename: str, content: bytes) -> str:
        self._files.setdefault(user_id, {})[filename] = content.decode("utf-8")
        return filename

    async def list_files(self, user_id: int) -> list[str]:
        return list(self._files.get(user_id, {}).keys())

    async def read_text(self, user_id: int, relative_path: str) -> str:
        return self._files.get(user_id, {})[relative_path]


class FakeOfficeProvider:
    """记录调用次数的假 Office Provider。"""

    def __init__(self) -> None:
        self.invocations: list[tuple[str, tuple]] = []

    async def read_word_content(self, user_id: int, file_id: str) -> str:
        self.invocations.append(("read_word_content", (user_id, file_id)))
        return f"word-content::{file_id}"

    async def format_word_document(self, user_id: int, file_id: str, style_instructions: str) -> str:
        self.invocations.append(("format_word_document", (user_id, file_id, style_instructions)))
        return f"formatted::{file_id}"

    async def read_excel_data(self, user_id: int, file_id: str, sheet_name: str) -> str:
        self.invocations.append(("read_excel_data", (user_id, file_id, sheet_name)))
        return f"excel-data::{file_id}::{sheet_name}"

    async def write_excel_data(self, user_id: int, file_id: str, sheet_name: str, data: list) -> str:
        self.invocations.append(("write_excel_data", (user_id, file_id, sheet_name, data)))
        return f"wrote::{len(data)}"


class EventCollector:
    """收集 AgentEngine emit 出来的事件，便于断言状态流转。"""

    def __init__(self) -> None:
        self.events: list[dict] = []

    async def __call__(self, event: dict) -> None:
        self.events.append(event)

    def types(self) -> list[str]:
        return [e.get("type") for e in self.events]
