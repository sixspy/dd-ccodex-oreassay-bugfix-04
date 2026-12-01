"""测试公共夹具：每个测试模块独占一个 SQLite 库文件。

各模块在收集期只声明库路径；真正的解析器切换放在模块级 fixture 的
运行期，避免多模块共享 dbmod.DB_PATH_RESOLVER 单槽在收集期互相覆盖。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import db as dbmod  # noqa: E402


@pytest.fixture(scope="module")
def isolated_db(request):
    """为当前模块切换并初始化独立库，模块结束后恢复全局解析器。"""
    path = getattr(request.module, "DB_PATH", None)
    if path is None:
        raise RuntimeError("测试模块须定义模块级 DB_PATH")
    path = Path(path)
    if path.exists():
        path.unlink()
    prev_resolver = dbmod.DB_PATH_RESOLVER
    dbmod.DB_PATH_RESOLVER = lambda: path
    try:
        dbmod.init_db()
        yield path
    finally:
        dbmod.DB_PATH_RESOLVER = prev_resolver
