# -*- coding: utf-8 -*-
"""
rewards_cli.py —— 命令行版（和 auto.py 一样在 cmd / PowerShell 里跑）

与 GUI 共用一个 config.json：
  - 优先关键词 / 基础关键词 / 搜索次数 / 间隔 / 串行并行
    / 勾选的 Profile 全部从 config.json 读取
  - 输出格式尽量贴近 auto.py

用法：
  python rewards_cli.py                # 按 config.json 跑勾选的账号
  python rewards_cli.py --all          # 忽略勾选，跑全部账号
  python rewards_cli.py --profiles Default "Profile 1"
  python rewards_cli.py --count 3 --interval 3 3     # 临时覆盖次数与间隔
  python rewards_cli.py --list         # 只列出账号和邮箱，不搜索
  python rewards_cli.py --config D:\\path\\config.json

与 auto.py 的差别（都是可选项，默认行为对齐 auto.py）：
  - 先跑「优先关键词」（scan_priority_once=True 时只跑一轮），再跑随机搜索次数
  - 每轮之间 Ctrl+C 可立即中断
"""

import argparse
import json
import os
import sys
import time

# 复用 GUI 模块里的全部工具函数与搜索服务，保证两条路径行为一致
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import rewards_gui as g  # noqa: E402


def _decode(p):
    try:
        return p.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return p.decode("gbk")
        except UnicodeDecodeError:
            return p.decode("utf-8", "replace")


# 打包后的版本目录（GUI 的 exe 和它的 config.json 在这里）
_VERSION_DIRS = (
    "RewardsSearchHelper_文件夹版_v4",
    "RewardsSearchHelper_文件夹版",
)


def find_config(explicit=None):
    """定位 config.json。

    优先级：显式 --config > 脚本同目录 > 版本目录（GUI 用的那个）> %APPDATA%。
    这样 CLI 默认就和 GUI 共用同一份配置，不会各跑各的。
    """
    if explicit:
        return os.path.abspath(explicit)
    cand = os.path.join(_HERE, "config.json")
    if os.path.isfile(cand):
        return cand
    for d in _VERSION_DIRS:
        cand = os.path.join(_HERE, d, "config.json")
        if os.path.isfile(cand):
            return cand
    return os.path.join(g.DATA_DIR, "config.json")


def load_cfg(path):
    cfg = dict(g.DEFAULT_CONFIG)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update({k: v for k, v in data.items() if k in g.DEFAULT_CONFIG})
        except Exception as e:
            print(f"[警告] 读取配置失败：{e}（使用默认配置）")
    if not cfg.get("edge_path"):
        cfg["edge_path"] = g.default_edge_path()
    if not cfg.get("user_data_dir"):
        cfg["user_data_dir"] = g.default_user_data_dir()
    return cfg


def build_parser():
    ap = argparse.ArgumentParser(
        description="Microsoft Rewards 搜索助手 · 命令行版（与 GUI 共用 config.json）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python rewards_cli.py\n"
            "  python rewards_cli.py --count 3 --interval 3 3\n"
            "  python rewards_cli.py --all --parallel 2\n"
            "  python rewards_cli.py --list\n"
        ),
    )
    ap.add_argument("--config", help="config.json 路径（默认取脚本同目录）")
    ap.add_argument("--log", metavar="FILE", help="同时把输出写入该文件（供 GUI 实时读取）")
    ap.add_argument("--list", action="store_true", help="只列出账号和邮箱，不进行搜索")
    ap.add_argument("--all", action="store_true", help="忽略勾选，跑全部账号")
    ap.add_argument("--profiles", nargs="+", metavar="PROFILE",
                    help='指定账号，如 --profiles Default "Profile 1"')
    ap.add_argument("--count", type=int, help="覆盖随机搜索次数")
    ap.add_argument("--interval", nargs=2, type=int, metavar=("MIN", "MAX"),
                    help="覆盖间隔区间（秒），例如 --interval 8 15")
    ap.add_argument("--parallel", nargs="?", const=2, type=int, metavar="N",
                    help="并行执行，默认 2 个账号同时；不带此参数则串行")
    ap.add_argument("--no-priority", action="store_true", help="跳过优先关键词，只做随机搜索")
    ap.add_argument("--new-tab", dest="new_tab", action="store_true",
                    default=None, help="强制使用 --new-tab（默认读配置）")
    ap.add_argument("--no-new-tab", dest="new_tab", action="store_false",
                    help="强制不使用 --new-tab")
    return ap


_OUT_F = None


def out(*parts):
    """打印到控制台，同时（若指定了 --log）写入日志文件并立即刷新。

    实时刷新是为了让 GUI 用 tail 的方式即时读到进度。
    """
    text = " ".join(str(x) for x in parts)
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        print(text.encode("utf-8", "replace").decode("utf-8", "replace"), flush=True)
    if _OUT_F is not None:
        try:
            _OUT_F.write(text + "\n")
            _OUT_F.flush()
        except Exception:
            pass


def _join_profile_names(tokens):
    """把 ["Default", "Profile", "1", "Profile", "15"] 还原成 ["Default", "Profile 1", "Profile 15"]。

    argparse 的 nargs="+" 会把 "Profile 1" 这种带空格的参数在手工输入时拆成两个，
    这里按 "Profile <数字>" 的规律重新拼起来。
    """
    names = []
    i = 0
    while i < len(tokens):
        tok = tokens[i].strip()
        nxt = tokens[i + 1].strip() if i + 1 < len(tokens) else ""
        if tok.lower() == "profile" and nxt.isdigit():
            names.append(f"Profile {nxt}")
            i += 2
            continue
        names.append(tok)
        i += 1
    return names


def main(argv=None):
    global _OUT_F
    args = build_parser().parse_args(argv)

    if args.log:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(args.log)) or ".", exist_ok=True)
            _OUT_F = open(args.log, "w", encoding="utf-8", buffering=1)
        except Exception as e:
            print(f"[警告] 无法写入日志文件 {args.log}：{e}")

    if sys.platform != "win32":
        out("该工具仅支持 Windows。")
        return 1

    cfg_path = find_config(args.config)
    cfg = load_cfg(cfg_path)

    # 命令行覆盖
    if args.count is not None:
        cfg["search_count"] = max(0, args.count)
    if args.interval:
        cfg["interval_min"], cfg["interval_max"] = args.interval
    if args.parallel is not None:
        cfg["parallel"] = True
        cfg["parallel_workers"] = max(1, args.parallel)
        if args.parallel < 2:
            out("[提示] --parallel 小于 2，按串行处理")
            cfg["parallel"] = False
    if args.no_priority:
        cfg["priority_keywords"] = []
    if args.new_tab is not None:
        cfg["use_new_tab"] = bool(args.new_tab)

    edge_path = cfg["edge_path"]
    if not (os.path.isfile(edge_path) and edge_path.lower().endswith((".exe", ".bat", ".cmd"))):
        out(f"[错误] Edge 路径无效：{edge_path}")
        out("       请在 config.json 里把 edge_path 指向 msedge.exe 的完整路径。")
        return 2

    user_data = cfg["user_data_dir"]
    if not os.path.isdir(user_data):
        out(f"[错误] Edge 用户数据目录不存在：{user_data}")
        return 2

    profiles = g.get_profiles(user_data)
    emails = {}
    for p in profiles:
        email, _reason = g.get_email(user_data, p)
        emails[p] = email or "未知邮箱"

    selected = profiles
    if args.profiles:
        if any(" " in w.strip() for w in args.profiles):
            # GUI 一次传一个多词参数："Default" "Profile 1" ...
            wanted_list = [w.strip() for w in args.profiles]
        else:
            # 手工在命令行写：Default Profile 1 Profile 15 ...
            wanted_list = _join_profile_names(args.profiles)
        wanted = set(wanted_list)
        missing = sorted(wanted - set(profiles), key=g.profile_sort_key)
        if missing:
            out(f"[错误] 找不到这些账号：{', '.join(missing)}")
            out(f"       可用账号：{', '.join(profiles) if profiles else '（无）'}")
            return 2
        selected = [p for p in profiles if p in wanted]
    elif not args.all:
        saved = cfg.get("selected_profiles") or []
        if saved:
            selected = [p for p in profiles if p in saved]
            if not selected:
                out("[错误] config.json 里勾选的账号在当前用户数据目录中都不存在："
                      f"{', '.join(saved)}")
                return 2

    out(f"配置文件：{cfg_path}")
    out(f"Edge 路径：{edge_path}")
    out("检测到Edge用户：")
    for p in profiles:
        mark = "*" if p in selected else " "
        out(f" {mark} {p} -> {emails[p]}")
    out()

    if args.list:
        out(f"共 {len(profiles)} 个账号，其中 {len(selected)} 个将被执行（* 标记）。")
        return 0

    if not selected:
        out("[错误] 没有可执行的账号。")
        return 2

    prio = list(cfg.get("priority_keywords") or [])
    count = int(cfg.get("search_count") or 0)
    if not prio and count <= 0:
        out("[错误] 优先关键词为空且随机搜索次数为 0，没有任何可执行的搜索。")
        return 2

    out("=" * 60)
    out(f"模式      ：{'并行 ' + str(cfg['parallel_workers']) + ' 路' if cfg['parallel'] else '串行'}")
    out(f"账号      ：{len(selected)} 个（{', '.join(selected)}）")
    out(f"优先关键词：{len(prio)} 条" + ("" if cfg.get("scan_priority_once", True) else
                                        f" × {cfg.get('priority_rounds', 1)} 轮"))
    out(f"随机搜索  ：{count} 次")
    out(f"间隔      ：{cfg['interval_min']}~{cfg['interval_max']} 秒")
    out("=" * 60)
    out()

    # 直接复用 GUI 的搜索服务，保证「怎么启动 Edge」和 GUI 一模一样
    svc = g.SearchService(cfg, selected, g.queue.Queue(), g.queue.Queue(), g.queue.Queue())
    svc.total_searches = len(selected) * (len(prio) + count)

    _printed = set()

    def drain_logs():
        """把搜服务队列里的日志按 auto.py 风格打到控制台（同一行只打印一次）。"""
        while True:
            try:
                level, msg = svc.log_q.get_nowait()
            except Exception:
                return
            if msg.startswith("启动命令") or msg.startswith("启动结果"):
                # 启动结果必须显示：用户要能一眼看出 Edge 到底开没开
                if level in ("warn", "error"):
                    out(f"  [{msg}]")
                elif os.environ.get("REWARDS_VERBOSE", "1") != "0":
                    out(f"  {msg}")
                continue
            key = (level, msg)
            if key in _printed:
                continue  # 同一行被重复投递（队列重复排空）时只打印一次
            _printed.add(key)
            out(msg)

    t0 = time.time()
    stop_by_user = False
    thread = svc.start()
    # 让 Ctrl+C 能立刻打断：_sleep_or_stop 里是 time.sleep(0.2) 的分片，
    # 主线程 join(0.2) 也能及时返回，所以不需要特殊处理。
    try:
        while thread.is_alive():
            drain_logs()
            thread.join(0.2)
        drain_logs()
    except KeyboardInterrupt:
        stop_by_user = True
        sys.stdout.write("\n")
        out("收到 Ctrl+C，正在停止…")
        svc.stop()
        deadline = time.time() + 30
        while thread.is_alive() and time.time() < deadline:
            drain_logs()
            thread.join(0.2)
        drain_logs()

    try:
        svc.log_launch_summary()
    except Exception:
        pass
    drain_logs()
    elapsed = time.time() - t0
    out()
    if stop_by_user:
        out(f"===== 已中断。完成 {svc.done_searches}/{svc.total_searches} 次搜索，"
              f"用时 {int(elapsed)} 秒")
        return 130
    if svc.errors:
        out(f"===== 执行结束，但有 {svc.errors} 个错误。完成 "
              f"{svc.done_searches}/{svc.total_searches} 次，用时 {int(elapsed)} 秒")
        return 1
    out(f"\n全部搜索完成（{svc.done_searches}/{svc.total_searches} 次，"
          f"用时 {int(elapsed)} 秒）")
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
