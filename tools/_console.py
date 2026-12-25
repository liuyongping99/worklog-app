# -*- coding: utf-8 -*-
"""守门脚本共用的控制台输出适配。

背景
----
本机（中文 Windows）控制台默认编码是 GBK（cp936），而这些守门脚本大量使用
`✅` / `❌` / `⚠` / `→` 等 emoji 与符号输出。`print()` 编码时抛：

    UnicodeEncodeError: 'gbk' codec can't encode character '\\u2705'

表现为「脚本跑一半崩在最后一行」，很容易被误判成「脚本坏了」而被绕过 ——
而守门脚本一旦被绕过，整套治理体系就失效了。

CI（GitHub Actions / L3 self-hosted）通过设 `PYTHONIOENCODING=utf-8` 规避，
但那是 CI 专属环境；**任何人在本机裸跑 `python tools/check_xxx.py` 都会踩**。

用法
----
在脚本开头（其它 import 之后、任何输出之前）加一行：

    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from _console import setup_console
    setup_console()

`setup_console()` 做两件事：
1. 把 stdout/stderr 切到 UTF-8（errors='replace' 兜底，绝不因编码问题崩）
2. Windows 控制台额外开 VT 转义，让 emoji 在老终端也能显示

已内置 `ensure_utf8_stdout()`，若脚本已有自己的 stdout 处理则用那个。
"""
import io
import os
import sys


def ensure_utf8_stdout():
    """把 stdout/stderr 切到 UTF-8（幂等，可重复调用）。

    返回 True 表示做了切换，False 表示已经是 UTF-8 或无需切换。
    """
    changed = False
    for name in ('stdout', 'stderr'):
        stream = getattr(sys, name, None)
        if stream is None:
            continue
        encoding = (getattr(stream, 'encoding', '') or '').lower().replace('-', '')
        # 已经是 UTF-8 就别动（避免破坏 pytest 的 capture 对象）
        if encoding in ('utf8', 'utf8mb4'):
            continue
        try:
            buffer = getattr(stream, 'buffer', None)
            if buffer is None:
                continue
            setattr(sys, name, io.TextIOWrapper(
                buffer, encoding='utf-8', errors='replace', line_buffering=True))
            changed = True
        except Exception:
            # 万一换不动（某些 IDE 的包装流），至少不要让脚本崩
            continue
    return changed


def setup_console():
    """守门脚本入口统一调用：UTF-8 输出 + Windows VT 转义。

    必须在任何 print() 之前调用。
    """
    ensure_utf8_stdout()
    # Windows 控制台开 VT 转义序列支持（emoji 彩色显示）；旧终端不支持时忽略
    if os.name == 'nt':
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            handle = kernel32.GetStdHandle(-12)  # STD_ERROR_HANDLE
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass


__all__ = ['setup_console', 'ensure_utf8_stdout']
