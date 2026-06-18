"""本地文件存储隔离测试：用户沙箱、目录穿越防护。"""
from __future__ import annotations

import pytest

from app.adapters.storage_local import LocalStorageProvider


@pytest.fixture
def storage(tmp_path):
    """每个用例用独立临时目录构造存储，互不污染。"""

    return LocalStorageProvider(base_path=str(tmp_path / "users"))


@pytest.mark.asyncio
async def test_save_and_list_file(storage):
    """保存文件后能在列表中看到。"""

    name = await storage.save_file(1, "report.txt", b"hello")
    assert name == "report.txt"
    files = await storage.list_files(1)
    assert files == ["report.txt"]


@pytest.mark.asyncio
async def test_read_text_roundtrip(storage):
    """写入的内容能原样读回。"""

    await storage.save_file(7, "note.txt", "你好世界".encode("utf-8"))
    content = await storage.read_text(7, "note.txt")
    assert content == "你好世界"


@pytest.mark.asyncio
async def test_user_isolation(storage):
    """不同 user_id 的文件互相不可见（沙箱隔离）。"""

    await storage.save_file(1, "a.txt", b"user1")
    await storage.save_file(2, "b.txt", b"user2")
    assert await storage.list_files(1) == ["a.txt"]
    assert await storage.list_files(2) == ["b.txt"]


@pytest.mark.asyncio
async def test_filename_path_components_are_stripped(storage):
    """save_file 会用 Path(filename).name 去掉路径成分，防止写到沙箱外。"""

    # 传入带相对路径穿越的文件名，应只保留 basename。
    name = await storage.save_file(1, "../../evil.txt", b"x")
    assert name == "evil.txt"
    files = await storage.list_files(1)
    assert files == ["evil.txt"]


@pytest.mark.asyncio
async def test_read_text_rejects_path_traversal(storage):
    """read_text 对穿越路径应抛出非法路径错误。"""

    await storage.save_file(1, "ok.txt", b"data")
    with pytest.raises(ValueError):
        await storage.read_text(1, "../../etc/passwd")


@pytest.mark.asyncio
async def test_list_files_empty_for_new_user(storage):
    """新用户目录为空时返回空列表，且不报错（目录会被自动创建）。"""

    assert await storage.list_files(999) == []


@pytest.mark.asyncio
async def test_save_does_not_leak_into_sibling_user(storage):
    """user_1 与 user_2 在磁盘上是独立子目录，互不串写。"""

    await storage.save_file(1, "shared_name.txt", b"one")
    await storage.save_file(2, "shared_name.txt", b"two")
    assert await storage.read_text(1, "shared_name.txt") == "one"
    assert await storage.read_text(2, "shared_name.txt") == "two"
