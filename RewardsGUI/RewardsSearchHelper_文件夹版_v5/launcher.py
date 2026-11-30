# -*- coding: utf-8 -*-
"""
启动器（PyInstaller console 版）。

作用：在**真实控制台**里执行 rewards_cli，这样 Edge 作为本进程的子进程时
能继承到有效的控制台环境 —— 等价于在 cmd 里手敲 `py rewards_cli.py`。

  launcher.exe              → 打开命令行版菜单（GUI 里的「打开命令行窗口」按钮）
  launcher.exe --cli ...    → 直接执行命令行版（GUI 点「一键开始」时用）

作为 py 模块也可以直接运行：python launcher.py --cli --list
"""

import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)


def _reconfigure():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace", line_buffering=True)
        except Exception:
            pass


MENU_LINES = """\
============================================================
  Microsoft Rewards 搜索助手 · 命令行版
  （与 GUI 共用 config.json，参数可在 GUI 里改）
============================================================

  [1] 按 config.json 执行（跑勾选的账号）
  [2] 只列出账号和邮箱（不搜索）
  [3] 执行全部账号
  [4] 快速测试：只跑 Default，2 次随机，间隔 3 秒
  [5] 自定义参数（手工输入）
  [0] 退出

  提示：任何时候按 Ctrl+C 可安全停止。
"""


def run_cli(argv):
    import rewards_cli

    return rewards_cli.main(argv)


def menu():
    import rewards_cli

    _reconfigure()
    while True:
        print(MENU_LINES)
        try:
            choice = input("请选择> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if choice in ("0", "q", "exit", ""):
            return 0
        if choice == "1":
            argv = []
        elif choice == "2":
            argv = ["--list"]
        elif choice == "3":
            argv = ["--all"]
        elif choice == "4":
            argv = ["--profiles", "Default", "--no-priority", "--count", "2", "--interval", "3", "3"]
        elif choice == "5":
            try:
                raw = input("附加参数（例如 --count 5 --interval 8 15）> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            argv = raw.split()
        else:
            print("无效选项。")
            continue

        print()
        print(f"> python rewards_cli.py {' '.join(argv)}".rstrip())
        print()
        try:
            run_cli(argv)
        except KeyboardInterrupt:
            print("\n已中断。")
        print()
        try:
            input("按回车返回菜单…")
        except (EOFError, KeyboardInterrupt):
            print()
            return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    _reconfigure()
    if argv and argv[0] == "--cli":
        return run_cli(argv[1:])
    return menu()


if __name__ == "__main__":
    _CLI_DIRECT = "--cli" in sys.argv
    try:
        rc = main()
    except KeyboardInterrupt:
        rc = 130
    if not _CLI_DIRECT:
        # 菜单模式下留住窗口，方便看输出（双击运行时尤其需要）
        try:
            input("按回车关闭窗口…")
        except Exception:
            pass
    sys.exit(rc)
