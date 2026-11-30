# -*- coding: utf-8 -*-
"""
Microsoft Rewards 搜索助手（GUI 版）

功能：
  1. 一键开启脚本（可随时停止）
  2. 编辑「优先关键词」列表
  3. 设置搜索间隔时间（区间内随机）
  4. 枚举 Edge 用户（Profile）并勾选，默认全勾选，一键启动只跑勾选的用户
  5. 调整随机搜索次数（以及优先关键词重复轮数）
  6. 串行 / 并行两种账号执行模式（默认串行）
  7. 打包成 exe（见 build.bat / build_exe.ps1）

所有配置保存在 config.json（exe 同目录或脚本同目录，不可写时退到 %APPDATA%）；
运行日志保存在 logs\\rewards_YYYYmmdd_HHMMSS.log 并实时显示在界面里。
"""

import json
import os
import queue
import random
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_NAME = "Microsoft Rewards 搜索助手"
APP_VERSION = "1.0.0"

SEARCH_URL = "https://www.bing.com/search?q={q}&form=TSASDS"

DEFAULT_PRIORITY_KEYWORDS = [
    "附近的演唱会",
    "互联网套餐",
    "租车",
    "机场停车位",
    "度假村",
    "支票账户",
    "邮轮优惠和目的地",
    "二手车优惠信息",
    "优惠券代码和折扣",
    "流媒体平台",
    "tools tipsand deals on home upgrades",
    "鲜花配送",
    "附近的餐厅",
    "video games",
    "plan your future",
    "保险计划",
    "个人贷款",
    "优惠购物清单商品",
    "手机套餐",
    "航班优惠",
]

# 随机搜索用的基础关键词（原 auto.py 中的 keywords）
DEFAULT_KEYWORDS = [
    "Python 教程",
    "STM32 开发",
    "嵌入式 系统",
    "Linux 命令",
    "自动化 测试",
    "RTOS 介绍",
    "C语言 指针",
    "ARM Cortex M",
]

DEFAULT_CONFIG = {
    "edge_path": "",
    "user_data_dir": "",
    "priority_keywords": list(DEFAULT_PRIORITY_KEYWORDS),
    "keywords": list(DEFAULT_KEYWORDS),
    "search_count": 20,
    "scan_priority_once": True,
    "priority_rounds": 1,
    "interval_min": 8,
    "interval_max": 15,
    "parallel": False,
    "parallel_workers": 2,
    "selected_profiles": [],  # 空列表 = 全勾选（首次运行）
    "use_new_tab": True,
}

# 风控方面的安全下限（秒）
MIN_INTERVAL = 3

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def edge_running():
    """当前是否有 msedge.exe 进程在跑（拿不到信息时返回 None）。"""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq msedge.exe", "/NH"],
            capture_output=True, text=True, timeout=5,
            creationflags=CREATE_NO_WINDOW,
            encoding="mbcs", errors="replace",
        ).stdout
        return "msedge.exe" in out.lower()
    except Exception:
        return None


def edge_proxy_path(edge_path):
    """由 msedge.exe 推导同版本目录下的 msedge_proxy.exe（找不到返回 None）。

    msedge_proxy.exe 是 Edge 官方提供的「请求转发器」：它不自己去抢 Profile 的
    lockfile，而是把启动请求交给已在运行的 Edge。普通权限/受限沙箱下，
    msedge.exe 常因 lockfile（Error code 5 = 拒绝访问）直接返回 21，
    而 msedge_proxy.exe 能正常把标签页转交出去。
    """
    try:
        d = os.path.dirname(edge_path)
        cand = os.path.join(d, "msedge_proxy.exe")
        if os.path.isfile(cand):
            return cand
        # 万一 exe 不在版本目录里，找一下同级的版本目录
        ver_dirs = sorted(x for x in os.listdir(d) if re.match(r"^\d+(\.\d+)+$", x))
        for v in reversed(ver_dirs):
            cand = os.path.join(d, v, "msedge_proxy.exe")
            if os.path.isfile(cand):
                return cand
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------- #
# 路径 / 配置
# --------------------------------------------------------------------------- #
def app_dir():
    """程序所在目录（打包后为 exe 目录）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def writable_dir():
    """优先使用程序目录；不可写（例如放在 Program Files）时退到 %APPDATA%。"""
    d = app_dir()
    try:
        probe = os.path.join(d, ".dsh_write_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("1")
        os.remove(probe)
        return d
    except OSError:
        base = os.path.expandvars(r"%APPDATA%\MicrosoftRewardsHelper")
        os.makedirs(base, exist_ok=True)
        return base


def find_cli_exe():
    """定位命令行版启动器（launcher.exe / launcher.py）。

    它必须是 **console** 打包的，由 GUI 用 CREATE_NEW_CONSOLE 启动，
    这样 Edge 作为它的子进程才能继承到真实控制台 —— 等价于在 cmd 里跑
    `py rewards_cli.py`。GUI 自己（windowed）是没有控制台的。
    """
    d = app_dir()
    cand = os.path.join(d, "launcher.exe")
    if os.path.isfile(cand):
        return cand
    cand = os.path.join(d, "launcher", "launcher.exe")     # onedir 子目录布局
    if os.path.isfile(cand):
        return cand
    cand = os.path.join(d, "launcher.py")
    if os.path.isfile(cand):
        return cand
    # 源码运行时的回落
    cand = os.path.join(os.path.dirname(os.path.abspath(__file__)), "launcher.py")
    if os.path.isfile(cand):
        return cand
    return None


DATA_DIR = writable_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_DIR = os.path.join(DATA_DIR, "logs")


def default_edge_path():
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return candidates[0]


def default_user_data_dir():
    return os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\User Data")


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for k, v in saved.items():
                    if k in cfg:          # 只接受当前版本认识的键（自动丢弃 simple_mode 等旧键）
                        cfg[k] = v
        except Exception:
            pass
    if not cfg.get("edge_path"):
        cfg["edge_path"] = default_edge_path()
    if not cfg.get("user_data_dir"):
        cfg["user_data_dir"] = default_user_data_dir()
    cfg.setdefault("priority_keywords", list(DEFAULT_PRIORITY_KEYWORDS))
    cfg.setdefault("keywords", list(DEFAULT_KEYWORDS))
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# --------------------------------------------------------------------------- #
# Edge Profile 枚举
# --------------------------------------------------------------------------- #
PROFILE_RE = re.compile(r"^Profile \d+$")


def profile_sort_key(name):
    if name == "Default":
        return (0, 0)
    m = re.search(r"(\d+)", name)
    return (1, int(m.group(1)) if m else 0)


def get_profiles(user_data_dir):
    """获取所有 Edge Profile 目录名，按 Default、Profile 1、Profile 2… 排序。"""
    profiles = []
    try:
        for d in os.listdir(user_data_dir):
            full = os.path.join(user_data_dir, d)
            if not os.path.isdir(full):
                continue
            if d == "Default" or PROFILE_RE.match(d):
                profiles.append(d)
    except OSError:
        return []
    profiles.sort(key=profile_sort_key)
    return profiles


def get_email(user_data_dir, profile):
    """读取 Profile 里的邮箱；读不到返回 ('', 原因)。"""
    pref_path = os.path.join(user_data_dir, profile, "Preferences")
    if not os.path.exists(pref_path):
        return "", "无 Preferences"
    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        return "", "Preferences 解析失败"
    except OSError:
        return "", "Preferences 被占用"
    infos = data.get("account_info") or []
    if infos and isinstance(infos[0], dict):
        email = infos[0].get("email") or ""
        if email:
            return email, ""
    return "", "未登录"


# --------------------------------------------------------------------------- #
# 搜索服务
# --------------------------------------------------------------------------- #
class SearchService:
    """可停止的后台搜索服务。日志/状态通过 queue 交给界面线程。"""

    def __init__(self, cfg, profiles, log_q, status_q, done_q):
        self.cfg = cfg
        self.profiles = profiles
        self.log_q = log_q
        self.status_q = status_q
        self.done_q = done_q
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._procs = []
        self._threads = []
        self._status_snapshot = {}
        self._emails = {}
        self.current_profile = ""
        self.total_searches = 0
        self.done_searches = 0
        self.errors = 0
        self._cmd_count = 0
        self._use_proxy = None  # None=未探测, True=用 proxy, False=不用
        self._proxy_notice = False
        # 启动诊断统计：launch_stats[结果说明] = 次数
        self.launch_stats = {}
        self.launch_total = 0

    # --- 生命周期 --- #
    def start(self):
        t = threading.Thread(target=self._run_all, name="rewards-supervisor", daemon=True)
        self._threads.append(t)
        t.start()
        return t

    def stop(self):
        self._stop.set()

    @property
    def stopping(self):
        return self._stop.is_set()

    # --- 工具方法 --- #
    def log(self, msg, level="info"):
        self.log_q.put((level, msg))

    def _set_profile_status(self, profile, text, percent=None):
        self._status_snapshot[profile] = text
        self.status_q.put((profile, text, percent))

    def _sleep_or_stop(self, seconds):
        """睡 seconds 秒；若中途收到停止请求返回 False。"""
        return self.sleep_interruptible(seconds)

    def sleep_interruptible(self, seconds):
        end = time.monotonic() + seconds
        while not self._stop.is_set():
            remain = end - time.monotonic()
            if remain <= 0:
                return True
            time.sleep(min(0.2, remain))
        return False

    def _launch(self, url, keyword=""):
        """启动 Edge 打开搜索页，并回报启动结果（成功/失败原因都会写进日志）。"""
        cmd = [self.cfg["edge_path"], f"--profile-directory={self.current_profile}"]
        if self.cfg.get("use_new_tab", True):
            cmd.append("--new-tab")
        cmd.append(url)
        self._cmd_count += 1
        if self._cmd_count == 1:
            # 只在第一次打印完整命令行，避免日志被刷屏
            self.log("启动命令：" + " ".join(cmd), "muted")

        had_instance = edge_running()
        try:
            # 注意：这里绝不能重定向 stdout/stderr。
            # 实测把 Edge 的子进程 stdout/stderr 指向 DEVNULL 会让 Edge 的
            # ProcessSingleton 创建 lockfile 失败（Error code 5），直接返回 21。
            # auto.py 能正常打开 Edge 正是因为它没有重定向。
            proc = subprocess.Popen(cmd, creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self.log(f"启动 Edge 失败：{type(e).__name__}: {e}", "error")
            return None, f"Popen 失败：{e}"

        with self._lock:
            self._procs.append(proc)
            if len(self._procs) > 200:
                self._procs = self._procs[-100:]

        # Edge 正常时会把手上的启动请求转交给常驻进程，自身很快退出（退出码 0）。
        # 这里只收集证据，用来判断「Edge 是否真的接收了请求」。
        rc = None
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            rc = proc.poll()
            if rc is not None:
                break
            time.sleep(0.1)

        if rc is None:
            note = "Edge 启动中（进程仍在运行）"
        elif rc == 0:
            note = "已交给 Edge 常驻进程" if had_instance else "Edge 已启动（进程已退出，返回码 0）"
        else:
            note = f"!! Edge 提前退出，返回码 {rc}"

        # 失败时自动改用 msedge_proxy.exe 重试（Edge 官方的请求转发器）
        if rc not in (None, 0) and self._use_proxy is not False:
            proxy = edge_proxy_path(self.cfg["edge_path"])
            if proxy:
                if not self._proxy_notice:
                    self._proxy_notice = True
                    self.log(
                        f"启动结果：{note}，改用 msedge_proxy.exe 重试（之后自动沿用，不再重复提示）",
                        "warn",
                    )
                pcmd = [proxy] + cmd[1:]
                try:
                    pproc = subprocess.Popen(pcmd, creationflags=CREATE_NO_WINDOW)
                    proc = pproc
                    with self._lock:
                        self._procs.append(pproc)
                    prc = None
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline:
                        prc = pproc.poll()
                        if prc is not None:
                            break
                        time.sleep(0.1)
                    if prc in (None, 0):
                        self._use_proxy = True
                        self._record_launch("已通过 msedge_proxy.exe 交给 Edge（成功）")
                        self.log("启动结果：已通过 msedge_proxy.exe 交给 Edge（成功）", "ok")
                        return pproc, "已通过 msedge_proxy.exe 交给 Edge"
                    note = f"{note}；msedge_proxy.exe 也失败，返回码 {prc}"
                except Exception as e:
                    note = f"{note}；msedge_proxy.exe 异常：{e}"
            else:
                note += "（未找到 msedge_proxy.exe，无法自动改用）"

        self._record_launch(note if rc in (0, None) else note)
        self.log(f"启动结果：{note}", "warn" if rc not in (None, 0) else "muted")
        return proc, note

    def _record_launch(self, note):
        self.launch_total += 1
        self.launch_stats[note] = self.launch_stats.get(note, 0) + 1

    def log_launch_summary(self):
        """打印本次运行的 Edge 启动诊断汇总（命令行版结束时调用）。"""
        self.log(f"Edge 启动诊断：共发出 {self.launch_total} 次启动请求", "muted")
        for note, n in sorted(self.launch_stats.items(), key=lambda kv: -kv[1]):
            lvl = "ok" if note.startswith("已通过") or "仍在运行" in note else "warn"
            self.log(f"  {n} 次 → {note}", lvl)
        try:
            alive = edge_running()
        except Exception:
            alive = None
        self.log(f"当前系统里的 msedge.exe：{'正在运行' if alive else ('未运行' if alive is False else '无法检测')}",
                 "muted" if alive else "warn")

    def _launch_dumb(self, url):
        """经 cmd.exe 转发启动 Edge —— 等价于「在命令行里跑 auto.py」。

        GUI 是 PyInstaller --windowed 打包的，**进程本身没有控制台**。
        直接从无控制台的进程 Popen(msedge.exe)，Edge 拿到的控制台句柄无效，
        只会建出一堆没有窗口的空壳进程。

        这里改成让 cmd.exe 去启动 Edge：cmd.exe 是控制台程序，Windows 会给它
        分配一个新的隐藏控制台（CREATE_NEW_CONSOLE），Edge 成为它的子进程后
        继承的就是**有效的控制台环境**，效果与在 cmd 里手敲完全一致。

        用 cmd /s /c + 外层引号，避免路径里的空格/&被 cmd 误解析；
        路径里的 & ^ | < > 需要转义。
        """
        exe = self.cfg["edge_path"]
        args = [f"--profile-directory={self.current_profile}"]
        if self.cfg.get("use_new_tab", True):
            args.append("--new-tab")
        args.append(url)

        def esc(a):
            # cmd 里引号包裹后仍需转义的元字符
            return a.replace("^", "^^").replace("&", "^&").replace("|", "^|") \
                    .replace("<", "^<").replace(">", "^>")

        inner = " ".join([f'"{esc(exe)}"'] + [f'"{esc(a)}"' for a in args])
        cmd = ["cmd.exe", "/s", "/c", f'"{inner}"']
        self._cmd_count += 1
        if self._cmd_count == 1:
            self.log("启动命令（经 cmd.exe）：" + inner, "muted")
        # 路径不存在时 cmd.exe 自己也会失败（但不会抛异常），这里先检查一次，
        # 保证「路径写错」能立刻在日志里报出来，而不是默默空跑。
        if not (os.path.isfile(exe) and exe.lower().endswith((".exe", ".bat", ".cmd"))):
            self.log(f"启动 Edge 失败：找不到可执行文件 {exe}", "error")
            return None, f"找不到 {exe}"
        try:
            proc = subprocess.Popen(
                cmd,
                creationflags=subprocess.CREATE_NEW_CONSOLE | CREATE_NO_WINDOW,
                stdin=subprocess.DEVNULL,
            )
        except Exception as e:
            self.log(f"启动 Edge 失败：{type(e).__name__}: {e}", "error")
            return None, f"Popen 失败：{e}"
        with self._lock:
            self._procs.append(proc)
        return proc, ""

    def _kill_procs(self):
        with self._lock:
            procs, self._procs = self._procs, []
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass

    def _random_suffix(self):
        return random.choice(
            [str(random.randint(0, 999)), str(int(time.time()) % 1024), str(random.randint(10000, 99999))]
        )

    # --- 单个账号 --- #
    def _run_profile(self, profile, email):
        cfg = self.cfg
        self.current_profile = profile
        display = f"{profile}"
        if email:
            display = f"{profile} ({email})"

        priority = cfg["priority_keywords"]
        keywords = cfg["keywords"] or DEFAULT_KEYWORDS
        rounds = cfg["priority_rounds"] if not cfg["scan_priority_once"] else 1
        random_count = cfg["search_count"]
        idx_min, idx_max = cfg["interval_min"], cfg["interval_max"]

        tasks = []  # (标签, 关键词)
        for _ in range(max(0, rounds)):
            for kw in priority:
                tasks.append(("优先", kw))
        for i in range(max(0, random_count)):
            base = random.choice(keywords)
            tasks.append(("随机", f"{base} {self._random_suffix()}"))

        total = len(tasks)
        if total == 0:
            self.log(f"[{display}] 没有需要执行的搜索（优先关键词为空且搜索次数为 0）", "warn")
            self._set_profile_status(profile, "未执行", 100.0)
            return

        local_done = 0
        self.log(f"[{display}] 共 {total} 次搜索（{(idx_min, idx_max)} 秒间隔）")
        self._set_profile_status(profile, f"准备中 (0/{total})", 0.0)

        for i, (kind, keyword) in enumerate(tasks, start=1):
            if self._stop.is_set():
                self.log(f"[{display}] 已停止，剩余 {total - i + 1} 次未执行", "warn")
                self._set_profile_status(profile, f"已停止 ({i-1}/{total})", 100.0 * (i - 1) / total)
                return

            url = SEARCH_URL.format(q=urllib.parse.quote(keyword))
            try:
                # v5 起统一走 _launch（与 auto.py 等价的 Popen），
                # 旧的 simple_mode/cmd.exe 转发路径会因 exe 路径检查误报而空跑，
                # 且 GUI 交给控制台版 launcher 执行后已不再需要它。
                _proc, note = self._launch(url, keyword)
            except Exception as e:
                self.errors += 1
                self.log(f"[{display}] 启动 Edge 失败：{e}", "error")
                self._set_profile_status(profile, "启动失败", None)
                return
            if _proc is None:
                self._set_profile_status(profile, "启动失败", None)
                return
            if note.startswith("!!"):
                self._set_profile_status(profile, "启动异常", None)

            local_done += 1
            with self._lock:
                self.done_searches += 1
            self.log(f"[{display}] 第 {i}/{total} 次搜索（{kind}）：{keyword}")
            show_kw = keyword if len(keyword) <= 16 else keyword[:15] + "…"
            self._set_profile_status(profile, f"{show_kw} ({i}/{total})", 100.0 * i / total)

            if i < total and not self._sleep_or_stop(random.randint(min(idx_min, idx_max), max(idx_min, idx_max))):
                self.log(f"[{display}] 已停止，剩余 {total - i} 次未执行", "warn")
                self._set_profile_status(profile, f"已停止 ({i}/{total})", 100.0 * i / total)
                return

        self._set_profile_status(profile, f"完成 ({total}/{total})", 100.0)
        self.log(f"[{display}] 完成", "ok")

    # --- 全部账号 --- #
    def _run_all(self):
        start = time.monotonic()
        parallel = bool(self.cfg.get("parallel"))
        workers = max(1, int(self.cfg.get("parallel_workers", 2)))
        profiles = list(self.profiles)

        self.log(
            f"===== 开始执行：{len(profiles)} 个账号，"
            f"{'并行' if parallel else '串行'}模式"
            + (f"（{min(workers, len(profiles))} 个同时）" if parallel else "")
        )

        try:
            if parallel and len(profiles) > 1:
                work_q = queue.Queue()
                for p in profiles:
                    work_q.put(p)

                def worker():
                    while not self._stop.is_set():
                        try:
                            p = work_q.get_nowait()
                        except queue.Empty:
                            return
                        email = self._emails.get(p, "")
                        try:
                            self._run_profile(p, email)
                        except Exception as e:
                            self.errors += 1
                            self.log(f"[{p}] 异常：{e}", "error")
                            self._set_profile_status(p, "异常", None)
                        finally:
                            work_q.task_done()

                # 记录队列长度，便于停止时把未跑完的账号标成「未执行」
                self._parallel_total = len(profiles)

                threads = []
                for n in range(min(workers, len(profiles))):
                    t = threading.Thread(target=worker, name=f"rewards-worker-{n}", daemon=True)
                    t.start()
                    threads.append(t)
                while any(t.is_alive() for t in threads):
                    for t in threads:
                        t.join(0.2)
                    if self._stop.is_set():
                        self._kill_procs()
            else:
                for p in profiles:
                    if self._stop.is_set():
                        self._set_profile_status(p, "未执行", None)
                        continue
                    try:
                        self._run_profile(p, self._emails.get(p, ""))
                    except Exception as e:
                        self.errors += 1
                        self.log(f"[{p}] 异常：{e}", "error")
                        self._set_profile_status(p, "异常", None)
        finally:
            elapsed = time.monotonic() - start
            with self._lock:
                done, total = self.done_searches, self.total_searches
            if self._stop.is_set():
                for p in profiles:
                    st = self._status_snapshot.get(p)
                    if st is None:
                        self._set_profile_status(p, "未执行", None)
            if self._stop.is_set():
                self.log(f"===== 已停止。完成 {done}/{total} 次搜索，用时 {elapsed:.0f} 秒", "warn")
            else:
                self.log(f"===== 全部完成。完成 {done}/{total} 次搜索，用时 {elapsed:.0f} 秒", "ok")
            self.done_q.put(True)

    def run(self, emails):
        self._emails = emails
        return self.start()


# --------------------------------------------------------------------------- #
# 日志文件
# --------------------------------------------------------------------------- #
class LogFile:
    def __init__(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.path = os.path.join(LOG_DIR, f"rewards_{datetime.now():%Y%m%d_%H%M%S}.log")
        self._f = open(self.path, "a", encoding="utf-8")

    def write(self, level, msg):
        stamp = datetime.now().strftime("%H:%M:%S")
        try:
            self._f.write(f"[{stamp}][{level}] {msg}\n")
            self._f.flush()
        except Exception:
            pass

    def close(self):
        try:
            self._f.close()
        except Exception:
            pass


LOG_LEVELS = {
    "info": "信息",
    "ok": "完成",
    "warn": "警告",
    "error": "错误",
}


# --------------------------------------------------------------------------- #
# 界面
# --------------------------------------------------------------------------- #
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} v{APP_VERSION}")
        self.geometry("1080x760")
        self.minsize(940, 660)

        self.cfg = load_config()
        self.log_q = queue.Queue()
        self.status_q = queue.Queue()
        self.done_q = queue.Queue()
        self.proc = None            # 命令行版子进程
        self.tail_thread = None     # 读日志文件的线程
        self.run_log_path = None    # 本次运行的日志文件（命令行版实时写入）
        self.total_searches = 0
        self.done_searches = 0
        self._tail_pos = 0
        self._tail_buf = ""
        self._stopping = False
        self.last_log_path = None
        self.profile_rows = {}  # profile -> dict(vars..., row widgets)
        self.start_time = None
        self._closing = False

        self._build_style()
        self._build_ui()
        self._load_cfg_to_ui()
        self.refresh_profiles(default_all=True)
        self._pump()

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- 样式 ---------- #
    def _build_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("Treeview", rowheight=24)
        style.configure("Ok.TLabel", foreground="#1a7f37")
        style.configure("Bad.TLabel", foreground="#c62828")
        style.configure("Muted.TLabel", foreground="#666666")

    # ---------- 布局 ---------- #
    def _build_ui(self):
        outer = ttk.Frame(self, padding=(10, 10, 10, 0))
        outer.pack(fill="both", expand=True)

        # ===== 顶部：路径设置 =====
        pathf = ttk.LabelFrame(outer, text="程序与浏览器设置", padding=8)
        pathf.pack(fill="x")
        pathf.columnconfigure(1, weight=1)
        pathf.columnconfigure(3, weight=1)

        self.edge_path_var = tk.StringVar()
        self.user_data_var = tk.StringVar()

        ttk.Label(pathf, text="Edge 程序：").grid(row=0, column=0, sticky="w")
        ttk.Entry(pathf, textvariable=self.edge_path_var).grid(row=0, column=1, sticky="ew", padx=(0, 6))
        ttk.Button(pathf, text="浏览…", width=8, command=self.pick_edge).grid(row=0, column=2)
        self.edge_state = ttk.Label(pathf, text="", width=14)
        self.edge_state.grid(row=0, column=3, sticky="w", padx=(6, 0))

        ttk.Label(pathf, text="用户数据：").grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Entry(pathf, textvariable=self.user_data_var).grid(row=1, column=1, sticky="ew", padx=(0, 6), pady=(6, 0))
        ttk.Button(pathf, text="浏览…", width=8, command=self.pick_user_data).grid(row=1, column=2, pady=(6, 0))
        self.data_state = ttk.Label(pathf, text="", width=14)
        self.data_state.grid(row=1, column=3, sticky="w", padx=(6, 0), pady=(6, 0))

        self.edge_path_var.trace_add("write", lambda *a: self._check_paths())
        self.user_data_var.trace_add("write", lambda *a: self._check_paths())

        # ===== 中部：左参数 / 右账号 =====
        mid = ttk.Frame(outer)
        mid.pack(fill="both", expand=True, pady=(10, 0))
        mid.columnconfigure(0, weight=3)
        mid.columnconfigure(1, weight=4)
        mid.rowconfigure(0, weight=1)

        self._build_param_panel(mid)
        self._build_profile_panel(mid)

        # ===== 下部：日志 =====
        logf = ttk.LabelFrame(outer, text="运行日志", padding=6)
        logf.pack(fill="both", expand=True, pady=(10, 0))
        logf.columnconfigure(0, weight=1)
        logf.rowconfigure(0, weight=1)

        self.log_text = tk.Text(logf, height=8, wrap="none", state="disabled",
                                font=("Consolas", 9), background="#fbfbfb")
        ysb = ttk.Scrollbar(logf, orient="vertical", command=self.log_text.yview)
        xsb = ttk.Scrollbar(logf, orient="horizontal", command=self.log_text.xview)
        self.log_text.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        logf.grid_rowconfigure(0, weight=1, minsize=60)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")

        self.log_text.tag_configure("ok", foreground="#1a7f37")
        self.log_text.tag_configure("warn", foreground="#b26a00")
        self.log_text.tag_configure("error", foreground="#c62828")
        self.log_text.tag_configure("muted", foreground="#888888")

        logbar = ttk.Frame(logf)
        logbar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(logbar, text="清空日志", command=self.clear_log).pack(side="left")
        ttk.Button(logbar, text="打开日志目录", command=self.open_log_dir).pack(side="left", padx=6)
        self.autoscroll_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(logbar, text="自动滚动", variable=self.autoscroll_var).pack(side="left")

        # ===== 底部：执行栏（固定在窗口底部，不随内容挤压） =====
        bar = ttk.Frame(self, padding=(10, 8, 10, 10))
        bar.pack(side="bottom", fill="x")

        self.start_btn = ttk.Button(bar, text="▶  一键开始", command=self.on_start, width=14)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="■  停止", command=self.on_stop, width=10, state="disabled")
        self.stop_btn.pack(side="left", padx=6)
        ttk.Button(bar, text="💾 保存配置", command=self.on_save, width=12).pack(side="left")
        self.run_btn = ttk.Button(bar, text="📟 打开命令行窗口", command=self.open_cli_window, width=18)
        self.run_btn.pack(side="left", padx=6)
        ttk.Button(bar, text="打开积分页", command=lambda: webbrowser.open("https://rewards.bing.com/"),
                   width=12).pack(side="left")

        self.summary_var = tk.StringVar(value="就绪")
        ttk.Label(bar, textvariable=self.summary_var, style="Muted.TLabel").pack(side="left", padx=12)

        self.pbar = ttk.Progressbar(bar, mode="determinate", length=260)
        self.pbar.pack(side="right")
        self.pbar_var = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.pbar_var, style="Muted.TLabel").pack(side="right", padx=(0, 8))

    def _build_param_panel(self, parent):
        panel = ttk.LabelFrame(parent, text="搜索参数", padding=8)
        panel.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)

        # --- 间隔 ---
        iv = ttk.Frame(panel)
        iv.grid(row=0, column=0, sticky="ew")
        ttk.Label(iv, text="搜索间隔：").pack(side="left")
        self.interval_min_var = tk.StringVar()
        self.interval_max_var = tk.StringVar()
        ttk.Spinbox(iv, from_=MIN_INTERVAL, to=600, width=5, textvariable=self.interval_min_var).pack(side="left")
        ttk.Label(iv, text=" ~ ").pack(side="left")
        ttk.Spinbox(iv, from_=MIN_INTERVAL, to=600, width=5, textvariable=self.interval_max_var).pack(side="left")
        ttk.Label(iv, text=" 秒（区间内随机，最小 %d 秒）" % MIN_INTERVAL, style="Muted.TLabel").pack(side="left")

        # --- 搜索次数 ---
        ct = ttk.Frame(panel)
        ct.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(ct, text="随机搜索次数：").pack(side="left")
        self.search_count_var = tk.StringVar()
        ttk.Spinbox(ct, from_=0, to=200, width=6, textvariable=self.search_count_var).pack(side="left")
        ttk.Label(ct, text="次 / 账号").pack(side="left")

        # --- 优先关键词轮数 ---
        pw = ttk.Frame(panel)
        pw.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.scan_once_var = tk.BooleanVar()
        ttk.Checkbutton(pw, text="优先关键词每个账号只扫一轮（推荐）", variable=self.scan_once_var,
                        command=self._toggle_rounds).pack(side="left")
        self.rounds_frame = ttk.Frame(pw)
        self.rounds_frame.pack(side="left", padx=(10, 0))
        ttk.Label(self.rounds_frame, text="重复轮数：").pack(side="left")
        self.priority_rounds_var = tk.StringVar()
        self.rounds_spin = ttk.Spinbox(self.rounds_frame, from_=1, to=20, width=4,
                                       textvariable=self.priority_rounds_var)
        self.rounds_spin.pack(side="left")

        # --- 优先关键词编辑 ---
        pf = ttk.LabelFrame(panel, text="优先关键词（一行一个，开始随机搜索前先搜索）", padding=6)
        pf.grid(row=3, column=0, sticky="nsew", pady=(10, 0))
        pf.columnconfigure(0, weight=1)
        pf.rowconfigure(0, weight=1)

        self.prio_text = tk.Text(pf, height=12, wrap="none", font=("Microsoft YaHei UI", 9),
                                 undo=True, relief="solid", borderwidth=1)
        psb = ttk.Scrollbar(pf, orient="vertical", command=self.prio_text.yview)
        self.prio_text.configure(yscrollcommand=psb.set)
        self.prio_text.grid(row=0, column=0, sticky="nsew")
        psb.grid(row=0, column=1, sticky="ns")

        pbar = ttk.Frame(pf)
        pbar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Button(pbar, text="恢复默认", command=self.restore_default_keywords).pack(side="left")
        ttk.Button(pbar, text="去重 / 清理空行", command=self.clean_keywords).pack(side="left", padx=6)
        self.prio_count_lbl = ttk.Label(pbar, text="", style="Muted.TLabel")
        self.prio_count_lbl.pack(side="right")
        self.prio_text.bind("<KeyRelease>", lambda e: self._update_prio_count())

        # --- 随机关键词编辑（折叠） ---
        self.random_kw_frame = ttk.LabelFrame(panel, text="随机搜索基础关键词（一行一个，会自动加随机后缀）", padding=6)
        self.random_kw_frame.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.random_kw_frame.columnconfigure(0, weight=1)
        self.kw_text = tk.Text(self.random_kw_frame, height=4, wrap="none", font=("Microsoft YaHei UI", 9),
                               undo=True, relief="solid", borderwidth=1)
        ksb = ttk.Scrollbar(self.random_kw_frame, orient="vertical", command=self.kw_text.yview)
        self.kw_text.configure(yscrollcommand=ksb.set)
        self.kw_text.grid(row=0, column=0, sticky="nsew")
        ksb.grid(row=0, column=1, sticky="ns")
        ttk.Button(self.random_kw_frame, text="恢复默认",
                   command=lambda: self._set_text(self.kw_text, DEFAULT_KEYWORDS)).grid(row=1, column=0, sticky="w",
                                                                                      pady=(6, 0))

    def _build_profile_panel(self, parent):
        panel = ttk.LabelFrame(parent, text="Edge 用户", padding=8)
        panel.grid(row=0, column=1, sticky="nsew")
        panel.columnconfigure(0, weight=1)
        panel.rowconfigure(3, weight=1)

        top = ttk.Frame(panel)
        top.grid(row=0, column=0, sticky="ew")
        ttk.Button(top, text="🔄 刷新用户", command=lambda: self.refresh_profiles(default_all=False)).pack(side="left")
        ttk.Button(top, text="全选", command=lambda: self.set_all(True)).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="全不选", command=lambda: self.set_all(False)).pack(side="left", padx=6)
        ttk.Button(top, text="反选", command=self.invert_selection).pack(side="left")
        self.profile_count_lbl = ttk.Label(top, text="", style="Muted.TLabel")
        self.profile_count_lbl.pack(side="right")

        mode = ttk.Frame(panel)
        mode.grid(row=1, column=0, sticky="ew", pady=(8, 6))
        ttk.Label(mode, text="执行模式：").pack(side="left")
        self.parallel_var = tk.BooleanVar(value=False)
        ttk.Radiobutton(mode, text="串行（默认）", variable=self.parallel_var, value=False,
                        command=self._toggle_parallel).pack(side="left")
        ttk.Radiobutton(mode, text="并行", variable=self.parallel_var, value=True,
                        command=self._toggle_parallel).pack(side="left", padx=(8, 0))
        self.workers_frame = ttk.Frame(mode)
        self.workers_frame.pack(side="left", padx=(12, 0))
        ttk.Label(self.workers_frame, text="同时账号数：").pack(side="left")
        self.workers_var = tk.StringVar(value="2")
        ttk.Spinbox(self.workers_frame, from_=2, to=16, width=4, textvariable=self.workers_var).pack(side="left")
        self.parallel_hint = ttk.Label(mode, text="并行会让多个 Edge 同时搜索，可能触发风控", style="Muted.TLabel")
        self.parallel_hint.pack(side="left", padx=(8, 0))

        simple = ttk.Frame(panel)
        simple.grid(row=2, column=0, sticky="ew", pady=(0, 6))
        self.show_console_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            simple, text="显示命令行窗口", variable=self.show_console_var,
        ).pack(side="left")
        ttk.Label(
            simple,
            text="执行时会打开命令行窗口（与 py auto.py 等价，Edge 才能正常弹窗）",
            style="Muted.TLabel",
        ).pack(side="left", padx=(8, 0))

        cols = ("sel", "profile", "email", "status", "progress")
        self.tree = ttk.Treeview(panel, columns=cols, show="headings", selectmode="browse", height=10)
        headings = {
            "sel": ("勾选", 70),
            "profile": ("Profile", 110),
            "email": ("邮箱", 200),
            "status": ("状态", 150),
            "progress": ("进度", 90),
        }
        for c, (text, w) in headings.items():
            self.tree.heading(c, text=text)
            self.tree.column(c, width=w, anchor="center" if c in ("sel", "progress") else "w",
                             stretch=(c in ("email", "status")))
        tsb = ttk.Scrollbar(panel, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=tsb.set)
        self.tree.grid(row=3, column=0, sticky="nsew")
        tsb.grid(row=2, column=1, sticky="ns")
        self.tree.bind("<Button-1>", self._on_tree_click)
        self.tree.bind("<space>", lambda e: self._toggle_current_row())
        self.tree.bind("<Return>", lambda e: self._run_selected_row())

        tips = ttk.Frame(panel)
        tips.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        ttk.Label(tips, text="单击「勾选」列可切换选中状态；也可选中行后按空格键",
                  style="Muted.TLabel").pack(side="left")

    # ---------- 配置读写 ---------- #
    def _load_cfg_to_ui(self):
        cfg = self.cfg
        self.edge_path_var.set(cfg.get("edge_path", ""))
        self.user_data_var.set(cfg.get("user_data_dir", ""))
        self.interval_min_var.set(str(cfg.get("interval_min", 8)))
        self.interval_max_var.set(str(cfg.get("interval_max", 15)))
        self.search_count_var.set(str(cfg.get("search_count", 20)))
        self.scan_once_var.set(bool(cfg.get("scan_priority_once", True)))
        self.priority_rounds_var.set(str(cfg.get("priority_rounds", 1)))
        self.parallel_var.set(bool(cfg.get("parallel", False)))
        self.workers_var.set(str(cfg.get("parallel_workers", 2)))
        self._set_text(self.prio_text, cfg.get("priority_keywords") or [])
        self._set_text(self.kw_text, cfg.get("keywords") or DEFAULT_KEYWORDS)
        self._update_prio_count()
        self._toggle_rounds()
        self._toggle_parallel()
        self._check_paths()

    @staticmethod
    def _set_text(widget, lines):
        widget.delete("1.0", "end")
        widget.insert("1.0", "\n".join(lines))

    @staticmethod
    def _get_text(widget):
        raw = widget.get("1.0", "end").replace("\r\n", "\n").replace("\r", "\n")
        out = []
        for line in raw.split("\n"):
            line = line.strip()
            if line and line not in out:
                out.append(line)
        return out

    def _collect_cfg(self, strict=False):
        """从界面收集配置；strict=True 时校验失败抛 ValueError。"""
        def to_int(var, name, lo=None, hi=None, default=None):
            raw = var.get().strip()
            if raw == "":
                if default is not None:
                    return default
                raise ValueError(f"「{name}」不能为空")
            try:
                v = int(raw)
            except ValueError:
                raise ValueError(f"「{name}」必须是整数，当前为：{raw}")
            if lo is not None and v < lo:
                raise ValueError(f"「{name}」不能小于 {lo}")
            if hi is not None and v > hi:
                raise ValueError(f"「{name}」不能大于 {hi}")
            return v

        cfg = dict(self.cfg)
        cfg["edge_path"] = self.edge_path_var.get().strip()
        cfg["user_data_dir"] = self.user_data_var.get().strip()
        cfg["priority_keywords"] = self._get_text(self.prio_text)
        cfg["keywords"] = self._get_text(self.kw_text) or list(DEFAULT_KEYWORDS)
        cfg["search_count"] = to_int(self.search_count_var, "随机搜索次数", 0, 200)
        cfg["scan_priority_once"] = bool(self.scan_once_var.get())
        cfg["priority_rounds"] = to_int(self.priority_rounds_var, "优先关键词轮数", 1, 20)
        cfg["interval_min"] = to_int(self.interval_min_var, "间隔最小值", MIN_INTERVAL, 600)
        cfg["interval_max"] = to_int(self.interval_max_var, "间隔最大值", MIN_INTERVAL, 600)
        cfg["parallel"] = bool(self.parallel_var.get())
        cfg["parallel_workers"] = to_int(self.workers_var, "同时账号数", 2, 16)
        cfg["selected_profiles"] = [p for p, r in self.profile_rows.items() if r["sel"].get()]
        cfg["use_new_tab"] = True

        if strict:
            if cfg["interval_min"] > cfg["interval_max"]:
                raise ValueError("间隔最小值不能大于最大值")
            if not cfg["priority_keywords"] and cfg["search_count"] == 0:
                raise ValueError("优先关键词和随机搜索次数都为空/为 0，没有任何可执行的搜索")
        return cfg

    def on_save(self):
        try:
            self.cfg = self._collect_cfg(strict=False)
        except ValueError as e:
            messagebox.showerror("配置有误", str(e), parent=self)
            return
        try:
            save_config(self.cfg)
            self.log("配置已保存到 " + CONFIG_PATH, "muted")
        except OSError as e:
            messagebox.showerror("保存失败", str(e), parent=self)

    # ---------- 路径检查 ---------- #
    def _check_paths(self):
        edge = self.edge_path_var.get().strip()
        if not edge:
            self.edge_state.configure(text="未设置", style="Bad.TLabel")
        elif os.path.isfile(edge):
            self.edge_state.configure(text="✓ 已找到", style="Ok.TLabel")
        else:
            self.edge_state.configure(text="✗ 路径不存在", style="Bad.TLabel")

        data = self.user_data_var.get().strip()
        if not data:
            self.data_state.configure(text="未设置", style="Bad.TLabel")
        elif os.path.isdir(data):
            self.data_state.configure(text="✓ 已找到", style="Ok.TLabel")
        else:
            self.data_state.configure(text="✗ 目录不存在", style="Bad.TLabel")

    def pick_edge(self):
        path = filedialog.askopenfilename(
            title="选择 msedge.exe",
            initialdir=os.path.dirname(self.edge_path_var.get()) or None,
            filetypes=[("Edge 程序", "msedge.exe"), ("可执行文件", "*.exe"), ("所有文件", "*.*")],
            parent=self,
        )
        if path:
            self.edge_path_var.set(os.path.normpath(path))
            self._check_paths()

    def pick_user_data(self):
        path = filedialog.askdirectory(
            title="选择 Edge 用户数据目录（User Data）",
            initialdir=self.user_data_var.get() or None,
            parent=self,
        )
        if path:
            self.user_data_var.set(os.path.normpath(path))
            self._check_paths()
            self.refresh_profiles(default_all=False)

    # ---------- Profile 列表 ---------- #
    def refresh_profiles(self, default_all=False):
        data_dir = self.user_data_var.get().strip()
        old_sel = {p for p in self.profile_rows if self.profile_rows[p]["sel"].get()}
        if default_all:
            saved = self.cfg.get("selected_profiles") or []
            old_sel = set(saved) if saved else None
        profiles = get_profiles(data_dir) if data_dir else []

        for item in self.tree.get_children():
            self.tree.delete(item)
        self.profile_rows.clear()

        for p in profiles:
            email, reason = get_email(data_dir, p)
            if old_sel is None:
                checked = True
            else:
                checked = p in old_sel
            var = tk.BooleanVar(value=checked)
            r = {"sel": var, "email": email, "reason": reason}
            self.profile_rows[p] = r
            self.tree.insert("", "end", iid=p, values=(
                self._box(checked), p, email or f"（{reason}）", "未开始", ""
            ))
        self._update_profile_count()
        self._toggle_parallel()

    @staticmethod
    def _box(on):
        return "☑" if on else "☐"

    def _update_profile_count(self):
        total = len(self.profile_rows)
        sel = sum(1 for r in self.profile_rows.values() if r["sel"].get())
        self.profile_count_lbl.configure(text=f"共 {total} 个，已选 {sel} 个")
        self._update_estimate()

    def _on_tree_click(self, event):
        """单击「勾选」列切换该账号的勾选状态（只在 Button-1 时触发一次，避免被还原）。"""
        region = self.tree.identify_region(event.x, event.y)
        row = self.tree.identify_row(event.y)
        col = self.tree.identify_column(event.x)
        # 选中整行，便于空格键 / 回车键操作
        if row and region in ("cell", "tree"):
            self.tree.selection_set(row)
        if region != "cell" or not row:
            return
        if col == "#1":
            self.toggle_row(row)
            return "break"

    def toggle_row(self, row):
        """切换指定账号行的勾选状态（单元格 + 计数 + 预计时长同步更新）。"""
        r = self.profile_rows.get(row)
        if r is None:
            return
        r["sel"].set(not r["sel"].get())
        self.tree.set(row, "sel", self._box(r["sel"].get()))
        self._update_profile_count()

    def set_all(self, value):
        for p, r in self.profile_rows.items():
            r["sel"].set(value)
            self.tree.set(p, "sel", self._box(value))
        self._update_profile_count()

    def invert_selection(self):
        for p, r in self.profile_rows.items():
            r["sel"].set(not r["sel"].get())
            self.tree.set(p, "sel", self._box(r["sel"].get()))
        self._update_profile_count()

    def _toggle_current_row(self):
        """空格键：切换当前选中行的勾选状态。"""
        sel = self.tree.selection()
        if sel:
            self.toggle_row(sel[0])
        return "break"

    def _run_selected_row(self):
        """回车键：单独运行当前选中的这一行账号。"""
        sel = self.tree.selection()
        if not sel or self.proc is not None:
            return "break"
        self.on_start(profiles=list(sel))
        return "break"

    # ---------- 参数辅助 ---------- #
    def _toggle_rounds(self):
        state = "disabled" if self.scan_once_var.get() else "normal"
        self.rounds_spin.configure(state=state)

    def _toggle_parallel(self):
        running = self.proc is not None
        if self.parallel_var.get() and not running:
            self.workers_frame.pack(side="left", padx=(12, 0))
        else:
            self.workers_frame.pack_forget()
        self._update_estimate()

    def _update_estimate(self):
        if self.proc is not None:
            return
        try:
            minv, maxv = int(self.interval_min_var.get()), int(self.interval_max_var.get())
            count = int(self.search_count_var.get())
            rounds = 1 if self.scan_once_var.get() else int(self.priority_rounds_var.get())
            workers = max(1, int(self.workers_var.get())) if self.parallel_var.get() else 1
            sel = sum(1 for r in self.profile_rows.values() if r["sel"].get())
        except (ValueError, tk.TclError):
            return
        per_user = len(self._get_text(self.prio_text)) * rounds + count
        if per_user == 0 or sel == 0:
            self.summary_var.set("就绪（没有可执行的搜索）")
            return
        avg = (minv + maxv) / 2
        total = per_user * sel
        est = total * avg / workers
        self.summary_var.set(
            f"预计 {sel} 个账号 × {per_user} 次 = {total} 次，约 {est/60:.0f} 分钟"
            + (f"（{min(workers, sel)} 路并行）" if workers > 1 else "（串行）")
        )

    def _update_prio_count(self):
        n = len(self._get_text(self.prio_text))
        self.prio_count_lbl.configure(text=f"共 {n} 条")
        self._update_estimate()

    def restore_default_keywords(self):
        if messagebox.askyesno("恢复默认", "用原始脚本的 20 条优先关键词覆盖当前内容？", parent=self):
            self._set_text(self.prio_text, DEFAULT_PRIORITY_KEYWORDS)
            self._update_prio_count()

    def clean_keywords(self):
        cleaned = self._get_text(self.prio_text)
        self._set_text(self.prio_text, cleaned)
        self._update_prio_count()
        self.log(f"优先关键词已清理：{len(cleaned)} 条", "muted")

    # ---------- 运行控制 ---------- #
    def on_start(self, profiles=None):
        if self.proc is not None:
            messagebox.showinfo("正在运行", "脚本正在运行中，请先停止或等待结束。", parent=self)
            return
        try:
            cfg = self._collect_cfg(strict=True)
        except ValueError as e:
            messagebox.showerror("参数有误", str(e), parent=self)
            return

        if not os.path.isfile(cfg["edge_path"]):
            messagebox.showerror("路径错误", f"找不到 Edge 程序：\n{cfg['edge_path']}\n\n请点击「浏览…」选择 msedge.exe。",
                                 parent=self)
            return
        if not os.path.isdir(cfg["user_data_dir"]):
            messagebox.showerror("路径错误", f"找不到 Edge 用户数据目录：\n{cfg['user_data_dir']}", parent=self)
            return

        targets = profiles if profiles else cfg["selected_profiles"]
        if not targets:
            messagebox.showwarning("未选择用户", "请至少勾选一个 Edge 用户。", parent=self)
            return

        launcher = find_cli_exe()
        if not launcher:
            messagebox.showerror(
                "缺少命令行版",
                "找不到 launcher.exe。\n\n"
                "GUI 本身没有控制台，必须通过命令行版去启动 Edge 才能正常打开窗口。\n"
                "请确认 launcher.exe 与主程序放在同一个文件夹里（整个文件夹要一起复制）。",
                parent=self,
            )
            return

        self.cfg = cfg
        try:
            save_config(cfg)
        except OSError:
            pass

        # 计算总搜索数用于总进度
        per_user = (len(cfg["priority_keywords"]) * (1 if cfg["scan_priority_once"] else cfg["priority_rounds"])
                    + cfg["search_count"])
        self.total_searches = per_user * len(targets)
        self.done_searches = 0

        for p in self.profile_rows:
            self.tree.set(p, "status", "未开始")
            self.tree.set(p, "progress", "")
            self.tree.set(p, "sel", self._box(p in targets) if p in targets else self._box(self.profile_rows[p]["sel"].get()))

        self.run_log_path = os.path.join(LOG_DIR, f"run_{datetime.now():%Y%m%d_%H%M%S}.log")
        self.last_log_path = self.run_log_path
        self._tail_pos = 0
        self._tail_buf = ""
        self._stopping = False
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            open(self.run_log_path, "a", encoding="utf-8").close()
        except OSError as e:
            messagebox.showerror("无法创建日志", f"{self.run_log_path}\n{e}", parent=self)
            return

        script = launcher if launcher.lower().endswith(".exe") else [sys.executable, launcher]
        cmd = list(script) if isinstance(script, list) else [script]
        cmd += ["--cli", "--config", CONFIG_PATH, "--log", self.run_log_path, "--profiles"] + list(targets)
        if cfg.get("parallel") and cfg.get("parallel_workers", 1) > 1:
            cmd += ["--parallel", str(cfg["parallel_workers"])]
        if not cfg.get("use_new_tab", True):
            cmd += ["--no-new-tab"]
        # 命令行版会按 config.json 读关键词/次数/间隔/极简设置，
        # 这里只显式传「账号」和「日志文件」，避免重复参数。

        self.log("启动命令行版：" + " ".join(cmd), "muted")
        self.log("日志文件：" + self.run_log_path, "muted")
        try:
            flags = subprocess.CREATE_NEW_CONSOLE
            if not self.show_console_var.get():
                # 不显示窗口：仍给子进程分配控制台（CREATE_NEW_CONSOLE 语义），
                # 只是不把窗口显示出来，这样 Edge 依然能拿到有效控制台环境。
                flags |= CREATE_NO_WINDOW
            self.proc = subprocess.Popen(cmd, creationflags=flags, cwd=DATA_DIR)
        except Exception as e:
            self.proc = None
            messagebox.showerror("启动失败", f"无法启动命令行版：\n{type(e).__name__}: {e}", parent=self)
            return

        self.start_time = time.monotonic()
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.pbar.configure(maximum=max(1, self.total_searches), value=0)
        self.pbar_var.set(f"0 / {self.total_searches}")
        self.summary_var.set("运行中…（命令行窗口已打开）")
        self.log(
            "已在命令行窗口中开始执行；关闭那个窗口或点「停止」都会结束本次运行。",
            "muted",
        )

    def on_stop(self):
        if self.proc is None:
            return
        if self._stopping:
            return
        self._stopping = True
        self.stop_btn.configure(state="disabled")
        self.summary_var.set("正在停止…")
        self.log("收到停止请求，正在结束命令行版…", "warn")
        try:
            subprocess.run(
                ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10,
            )
        except Exception as e:
            self.log(f"终止进程失败：{e}", "error")

    def open_cli_window(self):
        """打开一个真实的命令行窗口，里面是命令行版的交互菜单。

        这个窗口本身就是一个控制台程序（launcher.exe），在里面执行搜索时，
        Edge 作为它的子进程能继承到有效控制台，与手工 `py auto.py` 完全等价。
        """
        launcher = find_cli_exe()
        if not launcher:
            messagebox.showerror(
                "缺少命令行版",
                "找不到 launcher.exe。\n请确认它与主程序放在同一个文件夹里。",
                parent=self,
            )
            return
        cmd = [launcher] if launcher.lower().endswith(".exe") else [sys.executable, launcher]
        try:
            subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE, cwd=DATA_DIR)
            self.log("已打开命令行窗口（菜单模式）", "muted")
        except Exception as e:
            messagebox.showerror("启动失败", f"{type(e).__name__}: {e}", parent=self)

    def _finish(self):
        proc, self.proc = self.proc, None
        self._read_run_log()   # 收尾：把日志尾部剩下的读完
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self._toggle_parallel()
        elapsed = (time.monotonic() - self.start_time) if self.start_time else 0
        done = self.done_searches
        total = self.total_searches
        self.pbar.configure(value=done)
        self.pbar_var.set(f"{done} / {total}")
        if self._stopping and proc is not None and proc.poll() is None:
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10,
                )
            except Exception:
                pass
        rc = proc.returncode if proc is not None else None
        if self._stopping:
            self.summary_var.set(f"已停止，完成 {done}/{total} 次，用时 {elapsed:.0f} 秒")
        elif rc not in (None, 0):
            self.summary_var.set(f"异常结束（返回码 {rc}），完成 {done}/{total} 次")
            self.log(f"命令行版异常退出，返回码 {rc}", "error")
        else:
            self.summary_var.set(f"全部完成，{done}/{total} 次，用时 {elapsed:.0f} 秒")
            self.log(f"全部完成：{done}/{total} 次，用时 {elapsed:.0f} 秒", "ok")
        self._stopping = False

    # ---------- 读取命令行版的日志文件 ---------- #
    def _read_run_log(self):
        """增量读取命令行版写出的日志，解析成界面日志 + 每行状态 + 总进度。"""
        if not self.run_log_path:
            return
        try:
            size = os.path.getsize(self.run_log_path)
        except OSError:
            return
        if size < self._tail_pos:
            self._tail_pos = 0          # 文件被重写
        if size == self._tail_pos:
            return
        try:
            with open(self.run_log_path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(self._tail_pos)
                chunk = f.read()
                self._tail_pos = f.tell()
        except OSError:
            return
        buf = self._tail_buf + chunk
        lines = buf.split("\n")
        self._tail_buf = lines.pop()            # 末尾不完整的一行留到下次
        for line in lines:
            self._handle_cli_line(line.rstrip("\r"))

    def _handle_cli_line(self, line):
        if not line.strip():
            return
        if line.startswith("配置文件") or line.startswith("Edge 路径"):
            self.log(line, "muted")
            return
        m = re.search(r"\[([^\]]+?)\] 第 (\d+)/(\d+) 次搜索（(优先|随机)）：(.*)$", line)
        if m:
            profile, idx, total, _kind, kw = m.groups()
            self.done_searches += 1
            kw = kw if len(kw) <= 16 else kw[:15] + "…"
            self._apply_status(profile, f"{kw} ({idx}/{total})", 100.0 * int(idx) / max(1, int(total)))
            done = self.done_searches
            self.pbar.configure(value=done)
            self.pbar_var.set(f"{done} / {self.total_searches}")
            self.log(line, "info")
            return
        if "已停止" in line or "收到 Ctrl+C" in line:
            self.log(line, "warn")
            mm = re.search(r"\[([^\]]+?)\] 已停止", line)
            if mm:
                self._apply_status(mm.group(1), "已停止", None)
            return
        if "错误" in line or line.startswith("[错误]"):
            self.log(line, "error")
            return
        if line.startswith("全部搜索完成") or "全部完成" in line or "执行结束" in line:
            self.log(line, "ok")
            return
        if line.startswith("[警告]") or line.startswith("[提示]"):
            self.log(line, "warn")
            return
        if re.match(r"^\s*[* ]\s*(Default|Profile \d+) ->", line):
            mm = re.match(r"^\s*([* ])\s*(Default|Profile \d+) -> (.*)$", line)
            if mm:
                _, profile, email = mm.groups()
                if profile in self.tree.get_children() and email:
                    self.tree.set(profile, "email", email)
                    row = self.profile_rows.get(profile)
                    if isinstance(row, dict) and "email" in row:
                        try:
                            row["email"].set(email)
                        except Exception:
                            pass
            self.log(line, "muted")
            return
        if line.startswith("[") and "] 完成" in line:
            mm = re.match(r"^\[([^\]]+?)\] 完成$", line)
            if mm:
                self._apply_status(mm.group(1), "完成", 100.0)
            self.log(line, "ok")
            return
        self.log(line, "muted")

    def _apply_status(self, profile, text, percent):
        if profile in self.tree.get_children():
            self.tree.set(profile, "status", text)
            if percent is not None:
                self.tree.set(profile, "progress", f"{percent:.0f}%")

    # ---------- 日志 ---------- #
    def log(self, msg, level="info"):
        self.log_q.put((level, msg))

    def _append_log(self, level, msg):
        stamp = datetime.now().strftime("%H:%M:%S")
        tag = level if level in ("ok", "warn", "error", "muted") else ""
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{stamp}  {LOG_LEVELS.get(level, level)}  {msg}\n", tag)
        self.log_text.configure(state="disabled")
        if self.autoscroll_var.get():
            self.log_text.see("end")

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def open_log_dir(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        try:
            os.startfile(LOG_DIR)
        except Exception as e:
            messagebox.showerror("打开失败", str(e), parent=self)

    # ---------- 事件泵 ---------- #
    def _pump(self):
        try:
            while True:
                level, msg = self.log_q.get_nowait()
                self._append_log(level, msg)
        except queue.Empty:
            pass

        if self.proc is not None:
            self._read_run_log()
            # 停止时命令行版不一定会被立刻杀掉（有 20 秒任务、taskkill 也可能慢），
            # 一旦用户点了停止就结束本次运行，避免界面一直卡在「正在停止…」。
            if self.proc.poll() is not None or self._stopping:
                self._finish()
        elif self.done_q.qsize():
            # 兼容旧路径：残留的完成信号
            try:
                self.done_q.get_nowait()
            except queue.Empty:
                pass

        if not self._closing:
            self.after(200, self._pump)

    # ---------- 关闭 ---------- #
    def on_close(self):
        if self.proc is not None:
            if not messagebox.askyesno(
                "正在运行",
                "命令行版仍在执行搜索，确定停止并退出？\n\n"
                "（选择「是」会结束命令行窗口和已经发出的 Edge 标签页）",
                parent=self,
            ):
                return
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                    capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10,
                )
            except Exception:
                pass
            self.proc = None
        self._closing = True
        self.destroy()


def _safe_crash_dir():
    """崩溃日志目录：程序目录不可写时退到 %APPDATA%。"""
    try:
        d = app_dir()
        probe = os.path.join(d, ".crash_probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("1")
        os.remove(probe)
        return d
    except Exception:
        base = os.path.expandvars(r"%APPDATA%\MicrosoftRewardsHelper")
        try:
            os.makedirs(base, exist_ok=True)
        except Exception:
            base = os.path.expanduser("~")
        return base


def _write_crash_log(text):
    try:
        path = os.path.join(_safe_crash_dir(), "startup_error.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
            f.write(text)
        return path
    except Exception:
        return None


def _show_fatal(title, detail):
    """打包成 windowed exe 后没有控制台：任何启动错误都用弹窗告诉用户。"""
    log_path = _write_crash_log(detail)
    msg = detail
    if len(msg) > 1200:
        msg = msg[:1200] + "\n…（完整内容见日志文件）"
    if log_path:
        msg += f"\n\n详细日志：{log_path}"
    try:
        import tkinter.messagebox as mb
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        mb.showerror(title, msg)
        root.destroy()
    except Exception:
        pass


def main():
    if sys.platform != "win32":
        print("该工具仅支持 Windows。")
        return
    try:
        # 高 DPI 下界面不糊
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    try:
        app = App()
        app.mainloop()
    except Exception:
        import traceback
        tb = traceback.format_exc()
        sys.stderr.write(tb)
        _show_fatal("启动失败", "程序启动时出错，请把下面的信息发给开发者：\n\n" + tb)
        raise


if __name__ == "__main__":
    main()
