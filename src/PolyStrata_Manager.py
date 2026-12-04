# -*- coding: utf-8 -*-
"""
PolyStrata 本地模型管理器 v1.3.3
Windows 10/11 + Python 3.10+
仅调用 PolyStrata 官方 START-HERE.bat / terminal\\run-*.bat。
"""
from __future__ import annotations

import os
import re
import sys
import json
import time
import queue
import shutil
import threading
import subprocess
import urllib.request
import urllib.error
import webbrowser
import zipfile
import hashlib
import stat
import datetime
import urllib.parse
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

if os.name != "nt":
    raise SystemExit("本程序仅支持 Windows 10/11。")

import ctypes
from ctypes import wintypes

APP_TITLE = "PolyStrata 本地模型管理器 v1.3.3"
CONFIG_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "PolyStrataManager" / "settings.json"
CREATE_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
SW_HIDE, SW_SHOW = 0, 5
WM_CLOSE = 0x0010

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

def win_console_hwnd(pid: int):
    # 控制台窗口通常属于 conhost.exe，而不是启动它的 cmd.exe。
    # AttachConsole + GetConsoleWindow 比仅按 PID 枚举窗口更可靠。
    try:
        if kernel32.AttachConsole(pid):
            hwnd = kernel32.GetConsoleWindow()
            kernel32.FreeConsole()
            if hwnd and user32.IsWindow(hwnd):
                return hwnd
    except Exception:
        try:
            kernel32.FreeConsole()
        except Exception:
            pass

    # 兼容无法 AttachConsole 的情况：回退到窗口 PID 枚举。
    found = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def enum_proc(hwnd, _):
        proc_id = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
        if proc_id.value == pid and user32.IsWindow(hwnd):
            found.append(hwnd)
        return True
    user32.EnumWindows(enum_proc, 0)
    return found[0] if found else None

# 控制台窗口隐藏时同步切换扩展窗口样式，确保任务栏按钮消失；
# 重新显示时恢复原始样式，避免影响窗口正常显示。
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
_window_exstyle_cache = {}

def _get_window_exstyle(hwnd):
    getter = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    getter.restype = ctypes.c_ssize_t
    getter.argtypes = [wintypes.HWND, ctypes.c_int]
    return getter(hwnd, GWL_EXSTYLE)

def _set_window_exstyle(hwnd, style):
    setter = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    setter.restype = ctypes.c_ssize_t
    setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    setter(hwnd, GWL_EXSTYLE, style)
    user32.SetWindowPos(
        hwnd, None, 0, 0, 0, 0,
        SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
    )

def hide_window(hwnd):
    if hwnd and user32.IsWindow(hwnd):
        try:
            if hwnd not in _window_exstyle_cache:
                _window_exstyle_cache[hwnd] = _get_window_exstyle(hwnd)
            style = _window_exstyle_cache[hwnd]
            style = (style & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW
            _set_window_exstyle(hwnd, style)
        except Exception:
            pass
        # SW_HIDE 会真正隐藏窗口，而不是最小化到任务栏。
        user32.ShowWindow(hwnd, SW_HIDE)

def show_window(hwnd):
    if hwnd and user32.IsWindow(hwnd):
        try:
            if hwnd in _window_exstyle_cache:
                _set_window_exstyle(hwnd, _window_exstyle_cache.pop(hwnd))
        except Exception:
            pass
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetForegroundWindow(hwnd)

def send_close(hwnd):
    if hwnd:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)

def load_settings():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_settings(data):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def find_generated_run_bat(poly_dir: Path, before: set[Path]):
    terminal = poly_dir / "terminal"
    candidates = list(terminal.glob("run-*.bat")) if terminal.exists() else []
    if not candidates:
        return None
    # setup 后优先取最新生成/修改的脚本；同目录多模型时取最近修改者。
    return max(candidates, key=lambda p: p.stat().st_mtime)


def parse_context_tokens(value: str) -> int:
    """
    Parse a user-entered context size.
    Supported examples:
      1M / 1.5M       -> Mi tokens (1M = 1,048,576)
      1024K / 128K    -> Ki tokens
      1048576 tokens  -> explicit token count
      128             -> legacy/UI convention: 128K
    """
    raw = str(value).strip().upper().replace(",", "").replace("_", "").replace(" ", "")
    if not raw:
        raise ValueError("上下文长度不能为空。")

    multiplier = Decimal(1024)  # bare values continue to mean K for compatibility
    number = raw

    if raw.endswith("TOKENS"):
        multiplier = Decimal(1)
        number = raw[:-6]
    elif raw.endswith("TOKEN"):
        multiplier = Decimal(1)
        number = raw[:-5]
    elif raw.endswith("M"):
        multiplier = Decimal(1024 * 1024)
        number = raw[:-1]
    elif raw.endswith("K"):
        multiplier = Decimal(1024)
        number = raw[:-1]

    try:
        amount = Decimal(number)
    except InvalidOperation:
        raise ValueError("无法识别上下文长度。示例：128K、512K、1M、1.5M 或 1048576 Tokens。")

    if not amount.is_finite() or amount <= 0:
        raise ValueError("上下文长度必须是大于 0 的有效数字。")

    tokens = int((amount * multiplier).to_integral_value(rounding=ROUND_HALF_UP))
    if tokens < 1:
        raise ValueError("上下文长度换算后的 Token 数必须大于 0。")
    if tokens > 2147483647:
        raise ValueError("上下文长度超出可传递给 PolyStrata 的整数范围。")
    return tokens


GITHUB_API = "https://api.github.com/repos/simplexai-labs/PolyStrata"
MAX_ZIP_ENTRIES = 100000
MAX_ZIP_UNCOMPRESSED = 2 * 1024 * 1024 * 1024
MAX_ZIP_MEMBER = 1024 * 1024 * 1024
MAX_NOTES_BYTES = 160 * 1024


def _safe_zip_member_name(name: str) -> str:
    name = name.replace("\\", "/")
    if not name or name.startswith("/") or "\x00" in name:
        raise ValueError("ZIP 中包含空路径或绝对路径。")
    parts = name.split("/")
    parts = [part for part in parts if part]
    if not parts or any(part in (".", "..") for part in parts):
        raise ValueError(f"ZIP 中包含不安全路径：{name}")
    for part in parts:
        if any(ch in part for ch in '<>:"|?*') or part.endswith((".", " ")):
            raise ValueError(f"ZIP 中包含 Windows 不安全路径组件：{name}")
        stem = part.split(".", 1)[0].upper()
        if stem in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?:COM|LPT)[1-9]", stem):
            raise ValueError(f"ZIP 中包含 Windows 保留设备名：{name}")
    if re.match(r"^[A-Za-z]:", parts[0]):
        raise ValueError(f"ZIP 中包含 Windows 盘符路径：{name}")
    return "/".join(parts)


def _version_from_text(text: str):
    patterns = [
        r"(?im)^\s*(?:version|polystrata[_ -]?version)\s*[:=]\s*[\"']?([0-9]+(?:\.[0-9]+){1,4}(?:[-+._a-zA-Z0-9]*)?)",
        r"(?i)PolyStrata[-_ ]v?([0-9]+(?:\.[0-9]+){1,4}(?:[-+._a-zA-Z0-9]*)?)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1).strip(" .-_")
    return None


def _version_key(value):
    if not value:
        return None
    nums = re.findall(r"\d+", value)
    return tuple(int(x) for x in nums) if nums else None


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_zip_text(zf, info):
    if info.file_size > MAX_NOTES_BYTES:
        return ""
    with zf.open(info, "r") as f:
        return _decode_text(f.read(MAX_NOTES_BYTES + 1))[:MAX_NOTES_BYTES]


def inspect_poly_zip(zip_path: Path, current_dir: Path):
    """Inspect an archive without extracting or executing it."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if not infos or len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("ZIP 文件为空，或文件数量超过安全限制。")
        total_size = 0
        roots = set()
        normalized = set()
        files = []
        for info in infos:
            name = _safe_zip_member_name(info.filename)
            key = name.casefold()
            if key in normalized:
                raise ValueError(f"ZIP 中存在重复或大小写冲突的路径：{name}")
            normalized.add(key)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise ValueError(f"ZIP 中包含符号链接，已拒绝：{name}")
            if info.file_size > MAX_ZIP_MEMBER:
                raise ValueError(f"ZIP 单个文件超过 1 GiB 安全限制：{name}")
            if info.file_size and (info.compress_size == 0 or info.file_size / max(info.compress_size, 1) > 1000):
                raise ValueError(f"ZIP 文件压缩比异常，疑似压缩炸弹：{name}")
            total_size += info.file_size
            if total_size > MAX_ZIP_UNCOMPRESSED:
                raise ValueError("ZIP 解压后总大小超过 2 GiB 安全限制。")
            parts = name.split("/")
            if len(parts) < 2 and not info.is_dir():
                raise ValueError("ZIP 必须包含一个顶层项目目录。")
            roots.add(parts[0])
            if not info.is_dir():
                files.append((name, info))
        if len(roots) != 1:
            raise ValueError("ZIP 必须只有一个顶层项目目录；不支持混合目录结构。")
        root = next(iter(roots))
        rel_files = {name[len(root)+1:].casefold(): (name, info) for name, info in files if name.startswith(root + "/")}
        required_start = "start-here.bat" in rel_files
        required_update = "update.bat" in rel_files
        has_setup = "terminal/setup.py" in rel_files or "setup.py" in rel_files
        if not (required_start and required_update and has_setup):
            raise ValueError("未识别为有效 PolyStrata ZIP：需要 START-HERE.bat、UPDATE.bat 和 setup.py（terminal/setup.py 或根目录 setup.py）。")

        root_label = root
        target_version = None
        if root.casefold().startswith("polystrata-"):
            suffix = root[len("PolyStrata-"):].lstrip("vV")
            if re.match(r"^\d+(?:[.-]\d+)*", suffix):
                target_version = suffix
        notes = []
        version_candidates = []
        for rel, (full, info) in rel_files.items():
            base = rel.rsplit("/", 1)[-1]
            if rel in ("version", "version.txt", "version.json", "terminal/version", "terminal/version.txt", "terminal/version.json", "pyproject.toml", "terminal/pyproject.toml", "setup.cfg", "terminal/setup.cfg"):
                version_candidates.append((full, info))
            if ("changelog" in base or "release_notes" in base or "release-notes" in base or base in ("changes.md", "更新日志.md")) and base.endswith((".md", ".txt", ".rst")):
                try:
                    txt = _read_zip_text(zf, info).strip()
                    if txt:
                        notes.append((full, txt))
                except Exception:
                    pass
        for full, info in version_candidates:
            try:
                candidate = _version_from_text(_read_zip_text(zf, info))
                if candidate:
                    target_version = candidate
                    break
            except Exception:
                pass

        current_version = None
        if current_dir and current_dir.exists():
            if current_dir.name.casefold().startswith("polystrata-"):
                suffix = current_dir.name[len("PolyStrata-"):].lstrip("vV")
                if re.match(r"^\d+(?:[.-]\d+)*", suffix):
                    current_version = suffix
            for candidate in (current_dir / "VERSION", current_dir / "version.txt", current_dir / "terminal" / "VERSION", current_dir / "terminal" / "version.txt"):
                try:
                    if candidate.is_file():
                        current_version = _version_from_text(candidate.read_text(encoding="utf-8", errors="replace")) or candidate.read_text(encoding="utf-8", errors="replace").strip()
                        break
                except Exception:
                    pass
        engine_current = "无法可靠识别"
        engine_target = "无法在执行官方更新前可靠确定"
        sha256 = hashlib.sha256()
        with open(zip_path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                sha256.update(chunk)
        return {
            "root": root,
            "root_label": root_label,
            "target_version": target_version or "无法从 ZIP 中识别",
            "current_version": current_version or "无法从本地安装识别",
            "engine_current": engine_current,
            "engine_target": engine_target,
            "notes": notes,
            "sha256": sha256.hexdigest(),
            "entry_count": len(infos),
            "uncompressed_size": total_size,
            "zip_path": str(zip_path),
            "current_dir": str(current_dir) if current_dir else "",
        }


def fetch_github_notes(info: dict):
    """Best-effort metadata lookup. Never required for offline update."""
    root = info.get("root", "")
    if root.casefold().endswith("-main"):
        url = GITHUB_API + "/commits/main"
        req = urllib.request.Request(url, headers={"User-Agent": "PolyStrata-Manager/1.3.3", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=4) as response:
            data = json.loads(response.read(1024 * 1024).decode("utf-8"))
        commit = data.get("sha", "")
        message = data.get("commit", {}).get("message", "").splitlines()[0:8]
        return "GitHub main 当前提交（仅供参考，不能证明本地 ZIP 对应此提交）：\n" + commit + "\n" + "\n".join(message)
    if root.casefold().startswith("polystrata-"):
        tag = root[len("PolyStrata-"):]
        if tag and tag.casefold() != "main":
            encoded = urllib.parse.quote(tag, safe="")
            url = GITHUB_API + "/releases/tags/" + encoded
            req = urllib.request.Request(url, headers={"User-Agent": "PolyStrata-Manager/1.3.3", "Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=4) as response:
                data = json.loads(response.read(2 * 1024 * 1024).decode("utf-8"))
            body = data.get("body", "")
            return ("GitHub Release：" + str(data.get("tag_name", tag)) + "\n" + body)[:MAX_NOTES_BYTES]
    return ""


def safe_extract_poly_zip(zip_path: Path, target_dir: Path, cancel_event=None, progress_callback=None):
    """Extract only after validation, manually writing regular files under target_dir."""
    target_dir.mkdir(parents=False, exist_ok=False)
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if not infos or len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError("ZIP 文件数量超过安全限制。")
            root = None
            seen = set()
            total_size = 0
            extracted_count = 0
            file_count = sum(1 for item in infos if not item.is_dir())
            for info in infos:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("用户取消了解压操作。")
                name = _safe_zip_member_name(info.filename)
                key = name.casefold()
                if key in seen:
                    raise ValueError(f"ZIP 中存在重复路径：{name}")
                seen.add(key)
                mode = (info.external_attr >> 16) & 0xFFFF
                file_type = stat.S_IFMT(mode)
                if stat.S_ISLNK(mode) or file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                    raise ValueError(f"ZIP 中包含链接或特殊文件：{name}")
                if info.file_size > MAX_ZIP_MEMBER:
                    raise ValueError(f"ZIP 单个文件超过 1 GiB 安全限制：{name}")
                if info.file_size and (info.compress_size == 0 or info.file_size / max(info.compress_size, 1) > 1000):
                    raise ValueError(f"ZIP 文件压缩比异常，疑似压缩炸弹：{name}")
                total_size += info.file_size
                if total_size > MAX_ZIP_UNCOMPRESSED:
                    raise ValueError("ZIP 解压后总大小超过 2 GiB 安全限制。")
                parts = name.split("/")
                if root is None:
                    root = parts[0]
                if parts[0] != root:
                    raise ValueError("ZIP 顶层目录发生变化。")
                rel_parts = parts[1:]
                if not rel_parts:
                    continue
                dest = target_dir.joinpath(*rel_parts)
                resolved_parent = dest.parent.resolve()
                if not resolved_parent.is_relative_to(target_dir.resolve()):
                    raise ValueError(f"解压路径越界：{name}")
                if info.is_dir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(dest, "xb") as out:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise InterruptedError("用户取消了解压操作。")
                        chunk = src.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                extracted_count += 1
                if progress_callback is not None:
                    progress_callback(extracted_count, file_count)
        start = target_dir / "START-HERE.bat"
        setup = target_dir / "terminal" / "setup.py"
        if not start.is_file() or not ((target_dir / "UPDATE.bat").is_file()) or not (setup.is_file() or (target_dir / "setup.py").is_file()):
            raise ValueError("解压后未通过 PolyStrata 必要文件检查。")
    except Exception:
        # Keep a partial directory for diagnostics; caller decides whether to remove it.
        raise


def _is_reparse_point(path: Path):
    try:
        st = os.lstat(path)
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
        return bool(getattr(st, "st_file_attributes", 0) & reparse_flag)
    except OSError:
        return False


def safe_to_delete_old_install(old_dir: Path, new_dir: Path):
    original_old = Path(old_dir)
    if original_old.is_symlink() or _is_reparse_point(original_old):
        return False, "旧安装目录本身是符号链接/重解析点，拒绝自动删除。"
    for ancestor in original_old.parents:
        if ancestor == Path(ancestor.anchor):
            break
        if ancestor.is_symlink() or _is_reparse_point(ancestor):
            return False, f"旧安装目录位于链接/重解析目录下，拒绝自动删除：{ancestor}"
    old = original_old.resolve()
    new = Path(new_dir).resolve()
    if old == new or old.parent != new.parent:
        return False, "旧目录与新目录不满足同级目录保护条件。"
    if old == Path(old.anchor) or len(old.parts) < 3:
        return False, "拒绝删除磁盘根目录或过浅目录。"
    if not old.is_dir():
        return False, "旧安装目录不存在。"
    walk_errors = []
    for root, dirs, files in os.walk(old, topdown=True, onerror=walk_errors.append, followlinks=False):
        for name in list(dirs):
            item = Path(root) / name
            if item.is_symlink() or _is_reparse_point(item):
                return False, f"旧目录包含目录链接/重解析点，无法确认其目标数据是否安全：{item}"
            if name.casefold() in ("polystrata-data", "models", "model-data"):
                return False, f"旧目录中发现疑似模型数据目录：{item}。为保护数据，禁止自动删除。"
        for name in files:
            item = Path(root) / name
            if item.is_symlink() or _is_reparse_point(item):
                return False, f"旧目录包含文件链接/重解析点，拒绝自动删除：{item}"
            try:
                file_size = item.stat().st_size
            except OSError:
                return False, f"无法检查旧目录文件，拒绝自动删除：{item}"
            if item.suffix.casefold() in (".gguf", ".safetensors", ".pt", ".pth", ".ggml", ".model", ".bin") or file_size > 1024 * 1024 * 1024:
                return False, f"旧目录中发现疑似模型权重或超大文件：{item}。为保护自定义模型，禁止自动删除。"
    if walk_errors:
        return False, f"无法完整检查旧目录，拒绝自动删除：{walk_errors[0]}"
    return True, ""


class Manager(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("900x800")
        self.minsize(760, 680)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.events = queue.Queue()
        self.server_proc = None
        self.server_hwnd = None
        self.server_run_bat = None
        self.server_log = None
        self.setup_running = False
        self.server_running = False
        self.stop_requested = False
        self.pending_auto_load = False
        self.update_running = False
        self.update_proc = None
        self.update_target_dir = None
        self.update_old_dir = None
        self.update_cancel_event = None

        saved = load_settings()
        self.configured_signature = saved.get("configured_signature")
        self.poly_var = tk.StringVar(value=saved.get("poly_dir", ""))
        self.model_var = tk.StringVar(value=saved.get("model_path", ""))
        # UI accepts custom K/M values. M means 1,048,576 tokens.
        # Migrate legacy settings that stored a bare token count (e.g. 32768).
        old_context = str(saved.get("context_k", saved.get("context", "32K")))
        try:
            if old_context.strip().isdigit() and int(old_context.strip()) >= 1024:
                old_tokens = int(old_context.strip())
                old_context = f"{old_tokens / 1024:g}K"
            elif old_context.strip().isdigit():
                old_context = f"{old_context.strip()}K"
            else:
                parse_context_tokens(old_context)
        except Exception:
            old_context = "32K"
        self.context_var = tk.StringVar(value=old_context)
        self.kv_var = tk.StringVar(value="自动（由模型/引擎决定）")
        # Migrate legacy GB setting to MB; custom numeric MB values are accepted.
        old_reserve = saved.get("reserve_mb")
        if old_reserve is None:
            try:
                old_reserve = str(int(round(float(saved.get("reserve_gb", "2")) * 1024)))
            except Exception:
                old_reserve = "1024"
        self.reserve_var = tk.StringVar(value=str(old_reserve))
        self.gpu_var = tk.StringVar(value=saved.get("gpu", "自动"))
        self.port_var = tk.StringVar(value=str(saved.get("port", "8080")))
        self.browser_var = tk.BooleanVar(value=saved.get("open_browser", True))
        self.auto_hide_var = tk.BooleanVar(value=True)

        self._build_ui()
        self.after(150, self._drain_events)
        self._set_status("尚未加载模型", "secondary")

    def _build_ui(self):
        root = ttk.Frame(self, padding=14)
        root.pack(fill="both", expand=True)

        ttk.Label(root, text="PolyStrata 本地模型管理器", font=("Microsoft YaHei UI", 17, "bold")).pack(anchor="w")
        ttk.Label(root, text="调用 PolyStrata 官方配置与启动脚本；不会自行替换推理引擎。", foreground="#666").pack(anchor="w", pady=(2, 12))

        paths = ttk.LabelFrame(root, text="路径设置", padding=10)
        paths.pack(fill="x", pady=(0, 10))
        self._path_row(paths, "PolyStrata 安装目录", self.poly_var, self.browse_poly)
        self._path_row(paths, "本地 GGUF 文件 / 分片目录", self.model_var, self.browse_model)

        opts = ttk.LabelFrame(root, text="模型运行设置", padding=10)
        opts.pack(fill="x", pady=(0, 10))
        row = ttk.Frame(opts); row.pack(fill="x", pady=4)
        ttk.Label(row, text="上下文长度", width=18).pack(side="left")
        self.context_entry = ttk.Entry(row, textvariable=self.context_var, width=20)
        self.context_entry.pack(side="left")
        ttk.Label(
            row,
            text="自定义：128K、512K、1M、1.5M 或 1048576 Tokens（无单位数字按 K）",
            foreground="#666"
        ).pack(side="left", padx=8)

        row = ttk.Frame(opts); row.pack(fill="x", pady=4)
        ttk.Label(row, text="KV Cache 量化", width=18).pack(side="left")
        ttk.Combobox(row, textvariable=self.kv_var, values=("自动（由模型/引擎决定）",), state="readonly", width=31).pack(side="left")
        ttk.Label(row, text="当前官方通用 CLI 未公开 --kv 参数，暂不伪造选项。", foreground="#9a5b00").pack(side="left", padx=8)

        row = ttk.Frame(opts); row.pack(fill="x", pady=4)
        ttk.Label(row, text="最低剩余显存", width=18).pack(side="left")
        ttk.Combobox(row, textvariable=self.reserve_var, values=("1024","900","800","700","600","500","400","300"), width=10).pack(side="left")
        ttk.Label(row, text="MB（可直接输入自定义数值，建议范围 300–1024 MB）", foreground="#666").pack(side="left", padx=8)

        row = ttk.Frame(opts); row.pack(fill="x", pady=4)
        ttk.Label(row, text="GPU 选择", width=18).pack(side="left")
        ttk.Entry(row, textvariable=self.gpu_var, width=18).pack(side="left")
        ttk.Label(row, text="自动 或 GPU 编号，例如 0；多卡请在 PolyStrata 中配置", foreground="#666").pack(side="left", padx=8)

        row = ttk.Frame(opts); row.pack(fill="x", pady=4)
        ttk.Label(row, text="服务端口", width=18).pack(side="left")
        ttk.Entry(row, textvariable=self.port_var, width=10).pack(side="left")
        ttk.Checkbutton(row, text="服务就绪后自动打开浏览器", variable=self.browser_var).pack(side="left", padx=16)

        actions = ttk.LabelFrame(root, text="模型管理", padding=10)
        actions.pack(fill="x", pady=(0, 10))
        btnrow = ttk.Frame(actions); btnrow.pack(fill="x")
        self.setup_btn = ttk.Button(btnrow, text="配置 / 更新模型设置", command=self.configure_model)
        self.setup_btn.pack(side="left", padx=(0, 8))
        self.load_btn = ttk.Button(btnrow, text="加载模型", command=self.load_model)
        self.load_btn.pack(side="left", padx=8)
        self.unload_btn = ttk.Button(btnrow, text="卸载模型", command=self.unload_model, state="disabled")
        self.unload_btn.pack(side="left", padx=8)
        self.show_btn = ttk.Button(btnrow, text="显示/隐藏运行窗口", command=self.toggle_server_window, state="disabled")
        self.show_btn.pack(side="left", padx=8)
        self.log_btn = ttk.Button(btnrow, text="打开模型日志", command=self.open_log)
        self.log_btn.pack(side="left", padx=8)
        self.update_btn = ttk.Button(btnrow, text="更新 PolyStrata…", command=self.update_polystrata)
        self.update_btn.pack(side="left", padx=8)
        self.cancel_update_btn = ttk.Button(btnrow, text="取消更新进程…", command=self.cancel_update, state="disabled")
        self.cancel_update_btn.pack(side="left", padx=8)

        status = ttk.LabelFrame(root, text="运行状态", padding=10)
        status.pack(fill="x", pady=(0, 10))
        self.status_label = ttk.Label(status, text="尚未加载模型", font=("Microsoft YaHei UI", 10, "bold"))
        self.status_label.pack(anchor="w")
        self.detail_label = ttk.Label(status, text="API 地址：http://127.0.0.1:8080", foreground="#666")
        self.detail_label.pack(anchor="w", pady=(4, 0))

        logs = ttk.LabelFrame(root, text="管理器日志", padding=8)
        logs.pack(fill="both", expand=True)
        self.log_text = tk.Text(logs, height=12, wrap="word", state="disabled", font=("Consolas", 9))
        self.log_text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(logs, command=self.log_text.yview)
        scroll.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=scroll.set)
        self._log("就绪。首次配置可能需要较长时间，PolyStrata 可能会安装引擎或准备模型。")

    def _path_row(self, parent, label, var, callback):
        row = ttk.Frame(parent); row.pack(fill="x", pady=4)
        ttk.Label(row, text=label, width=26).pack(side="left")
        ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row, text="浏览…", command=callback).pack(side="left")

    def browse_poly(self):
        p = filedialog.askdirectory(title="选择 PolyStrata 安装目录")
        if p: self.poly_var.set(p)

    def browse_model(self):
        choice = messagebox.askyesnocancel("选择本地 GGUF", "选择“是”浏览单个 GGUF 文件；选择“否”浏览包含 GGUF 分片的目录。")
        if choice is True:
            p = filedialog.askopenfilename(title="选择 GGUF 文件", filetypes=[("GGUF 模型", "*.gguf"), ("所有文件", "*.*")])
        elif choice is False:
            p = filedialog.askdirectory(title="选择 GGUF 分片目录")
        else:
            return
        if p: self.model_var.set(p)

    def _poly_paths(self):
        poly = Path(self.poly_var.get().strip().strip('"')).expanduser()
        start = poly / "START-HERE.bat"
        if not poly.is_dir() or not start.is_file():
            raise ValueError("PolyStrata 目录无效：未找到 START-HERE.bat。")
        model = Path(self.model_var.get().strip().strip('"')).expanduser()
        if not model.exists():
            raise ValueError("本地 GGUF 文件或目录不存在。")
        if model.is_file() and model.suffix.lower() != ".gguf":
            raise ValueError("选择的文件不是 .gguf 文件。")
        return poly, start, model

    def _validate(self):
        poly, start, model = self._poly_paths()
        try:
            ctx = parse_context_tokens(self.context_var.get())
            port = int(self.port_var.get().strip())
            reserve_mib = int(self.reserve_var.get().strip())
        except ValueError as exc:
            raise ValueError(
                f"{exc}\n上下文示例：128K、512K、1M、1.5M 或 1048576 Tokens。"
            )
        if not (1 <= port <= 65535): raise ValueError("端口必须在 1–65535 之间。")
        if reserve_mib < 1: raise ValueError("显存预留必须大于 0 MB。")
        gpu = self.gpu_var.get().strip()
        return poly, start, model, ctx, port, reserve_mib, gpu

    def _save(self):
        save_settings({
            "poly_dir": self.poly_var.get().strip(),
            "model_path": self.model_var.get().strip(),
            "context_k": (
                self.context_var.get().strip().upper()
                if self.context_var.get().strip().upper().endswith(("K", "M", "TOKEN", "TOKENS"))
                else self.context_var.get().strip().upper() + "K"
            ),
            "reserve_mb": self.reserve_var.get().strip(),
            "gpu": self.gpu_var.get().strip(),
            "port": self.port_var.get().strip(),
            "open_browser": self.browser_var.get(),
            "configured_signature": self.configured_signature
        })


    def update_polystrata(self):
        if self.setup_running or self.server_running or self.update_running:
            messagebox.showwarning("无法更新", "请先停止模型服务并等待其他操作结束。")
            return
        current = Path(self.poly_var.get().strip().strip('"')).expanduser() if self.poly_var.get().strip() else None
        if not current or not current.is_dir() or current.is_symlink():
            messagebox.showerror("更新", "请先在路径设置中选择有效且非符号链接的 PolyStrata 安装目录。")
            return
        zip_name = filedialog.askopenfilename(
            title="选择 PolyStrata 源代码 ZIP（Release Source code 或 main 分支 ZIP）",
            filetypes=[("ZIP archives", "*.zip"), ("All files", "*.*")]
        )
        if not zip_name:
            return
        zip_path = Path(zip_name)
        online_choice = messagebox.askyesnocancel(
            "更新信息查询",
            "是否尝试从 GitHub 读取 Release / Commit 更新说明？\n\n选择“是”：联网查询，最长约数秒；\n选择“否”：完全跳过 GitHub 查询，直接进行离线检查；\n选择“取消”：退出更新。"
        )
        if online_choice is None:
            return
        self.update_running = True
        self.update_btn.configure(state="disabled")
        self.cancel_update_btn.configure(state="disabled")
        self.setup_btn.configure(state="disabled")
        self.load_btn.configure(state="disabled")
        self._set_status("正在检查更新 ZIP…", "warning")
        self._log(f"开始检查更新包：{zip_path}")
        threading.Thread(target=self._inspect_update_worker, args=(zip_path, current, online_choice), daemon=True).start()

    def _inspect_update_worker(self, zip_path, current, online_lookup):
        try:
            info = inspect_poly_zip(zip_path, current)
            online_notes = ""
            online_error = ""
            if online_lookup:
                try:
                    online_notes = fetch_github_notes(info)
                except Exception as exc:
                    online_error = str(exc)
            else:
                online_error = "已选择离线模式，未连接 GitHub。"
            self.events.put(("update_inspected", info, online_notes, online_error))
        except Exception as exc:
            self.events.put(("update_inspect_error", str(exc)))

    def _show_update_confirmation(self, info, online_notes, online_error):
        win = tk.Toplevel(self)
        win.title("更新前检查与确认")
        win.geometry("760x690")
        win.transient(self)
        win.grab_set()
        frame = ttk.Frame(win, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="PolyStrata 更新前检查", font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        current_v = info["current_version"]
        target_v = info["target_version"]
        ttk.Label(frame, text=f"当前版本：{current_v}    →    ZIP 目标版本：{target_v}").pack(anchor="w", pady=(8, 2))
        ttk.Label(frame, text=f"当前引擎：{info['engine_current']}    →    目标引擎：{info['engine_target']}").pack(anchor="w", pady=2)
        ttk.Label(frame, text=f"ZIP 顶层目录：{info['root_label']}    文件数：{info['entry_count']}    解压大小：{info['uncompressed_size'] / (1024**3):.2f} GiB").pack(anchor="w", pady=2)
        ttk.Label(frame, text=f"SHA-256：{info['sha256']}", wraplength=720).pack(anchor="w", pady=2)
        ttk.Label(frame, text="来源状态：未进行数字签名验证。联网获取 Release/Commit 信息不等于验证 ZIP 文件真实性。", foreground="#9a5b00", wraplength=720).pack(anchor="w", pady=(4, 8))
        downgrade = False
        old_key = _version_key(current_v) if current_v != "无法从本地安装识别" else None
        new_key = _version_key(target_v) if target_v != "无法从 ZIP 中识别" else None
        if old_key and new_key and new_key < old_key:
            downgrade = True
            ttk.Label(frame, text="警告：目标版本看起来低于当前版本，可能发生降级。", foreground="#b42318").pack(anchor="w", pady=4)
        notes_box = ttk.LabelFrame(frame, text="更新说明", padding=6)
        notes_box.pack(fill="both", expand=True, pady=6)
        notes_text = tk.Text(notes_box, wrap="word", height=16)
        notes_scroll = ttk.Scrollbar(notes_box, command=notes_text.yview)
        notes_text.configure(yscrollcommand=notes_scroll.set)
        notes_scroll.pack(side="right", fill="y")
        notes_text.pack(side="left", fill="both", expand=True)
        local_notes = "\n\n".join(f"--- {name} ---\n{text}" for name, text in info["notes"])
        combined = ""
        if online_notes:
            combined += "[GitHub 在线信息]\n" + online_notes + "\n\n"
        if local_notes:
            combined += "[ZIP 本地更新说明]\n" + local_notes
        if not combined:
            combined = "未读取到更新说明。\n"
        if online_error:
            status_label = "联网查询状态" if online_error.startswith("已选择离线模式") else "在线查询未成功"
            combined += "\n\n[" + status_label + "] " + online_error + "\n离线更新仍可继续；版本和更新说明以本地 ZIP 可读取内容为准。"
        notes_text.insert("1.0", combined[:MAX_NOTES_BYTES * 3])
        notes_text.configure(state="disabled")
        ttk.Label(frame, text="更新会解压到当前安装目录的同级新目录，再调用该目录中的 START-HERE.bat --update。旧目录不会被覆盖。", wraplength=720).pack(anchor="w", pady=(4, 3))
        ttk.Label(frame, text="离线能力：ZIP 检查、版本识别、解压和更新准备不依赖 GitHub；但 PolyStrata 官方更新程序仍可能下载引擎或 Python 依赖，完全断网时这部分可能失败。", foreground="#9a5b00", wraplength=720).pack(anchor="w", pady=(0, 6))
        trust_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(frame, text="我信任所选 ZIP 的来源；即使无法联网验证，也接受执行其中的官方更新脚本。", variable=trust_var).pack(anchor="w", pady=3)
        downgrade_var = tk.BooleanVar(value=False)
        if downgrade:
            ttk.Checkbutton(frame, text="我确认继续执行可能的版本降级。", variable=downgrade_var).pack(anchor="w", pady=3)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", pady=(8, 0))
        def cancel():
            win.grab_release()
            win.destroy()
            self._finish_update_ui("更新已取消；没有修改现有安装。", "secondary")
        def proceed():
            if not trust_var.get():
                messagebox.showwarning("需要确认", "请先确认你信任所选 ZIP 的来源。", parent=win)
                return
            if downgrade and not downgrade_var.get():
                messagebox.showwarning("需要确认", "检测到可能降级，请单独确认。", parent=win)
                return
            win.grab_release()
            win.destroy()
            self._begin_update(info)
        ttk.Button(buttons, text="取消", command=cancel).pack(side="right", padx=4)
        ttk.Button(buttons, text="确认并更新", command=proceed).pack(side="right", padx=4)
        win.protocol("WM_DELETE_WINDOW", cancel)

    def _begin_update(self, info):
        old_dir = Path(info["current_dir"]).resolve()
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        target_dir = old_dir.parent / f"PolyStrata_update_{stamp}"
        self.update_old_dir = old_dir
        self.update_target_dir = target_dir
        self.update_cancel_event = threading.Event()
        self.cancel_update_btn.configure(state="normal")
        self._set_status("正在解压新版本…", "warning")
        self._log(f"更新目标目录：{target_dir}")
        threading.Thread(target=self._update_worker, args=(info, old_dir, target_dir), daemon=True).start()

    def _update_worker(self, info, old_dir, target_dir):
        log_path = Path(os.environ.get("TEMP", str(Path.home()))) / "PolyStrataManager_update.log"
        try:
            checked = inspect_poly_zip(Path(info["zip_path"]), old_dir)
            if checked["sha256"] != info["sha256"]:
                raise ValueError("所选 ZIP 在检查后发生变化，已停止更新。请重新选择文件。")
            def report_extract(done, total):
                if done == total or done % 25 == 0:
                    self.events.put(("update_stage", f"正在解压文件：{done}/{total}"))
            safe_extract_poly_zip(Path(info["zip_path"]), target_dir, self.update_cancel_event, report_extract)
            if self.update_cancel_event is not None and self.update_cancel_event.is_set():
                raise InterruptedError("用户取消了更新。")
            self.events.put(("update_stage", "解压完成，正在调用 PolyStrata 官方更新程序…"))
            start = target_dir / "START-HERE.bat"
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            # No CALL and no parenthesized command block. /S /C receives one explicitly quoted command string.
            cmdline = f'"{comspec}" /d /s /c ""{start}" --update"'
            with open(log_path, "w", encoding="utf-8", errors="replace") as log:
                log.write(f"ZIP: {info['zip_path']}\nSHA256: {info['sha256']}\nTarget: {target_dir}\nCommand: {cmdline}\n\n")
                log.flush()
                proc = subprocess.Popen(cmdline, cwd=str(target_dir), stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=CREATE_NO_WINDOW, shell=False)
                self.update_proc = proc
                self.events.put(("update_proc_started",))
                start_time = time.monotonic()
                last_notice = 0
                while True:
                    rc = proc.poll()
                    if rc is not None:
                        break
                    elapsed = int(time.monotonic() - start_time)
                    if elapsed - last_notice >= 15:
                        self.events.put(("update_stage", f"官方更新程序仍在运行（已运行 {elapsed // 60} 分 {elapsed % 60} 秒）；网络下载或依赖安装可能暂时没有输出。"))
                        last_notice = elapsed
                    time.sleep(1)
            self.update_proc = None
            if self.update_cancel_event is not None and self.update_cancel_event.is_set():
                self.events.put(("update_cancelled", str(target_dir)))
                return
            tail = ""
            try:
                tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-4000:]
            except Exception:
                pass
            self.events.put(("update_done", rc, str(log_path), str(old_dir), str(target_dir), tail))
        except InterruptedError as exc:
            self.update_proc = None
            self.events.put(("update_cancelled", str(target_dir)))
        except Exception as exc:
            self.update_proc = None
            self.events.put(("update_failed", str(exc), str(log_path), str(target_dir)))

    def cancel_update(self):
        proc = self.update_proc
        cancel_event = self.update_cancel_event
        if not proc:
            if cancel_event is not None and self.update_running:
                if messagebox.askyesno("取消更新", "将停止 ZIP 解压或更新准备。已解压的新目录可能不完整，但旧安装不会被覆盖。继续？"):
                    cancel_event.set()
                    self._log("已请求取消解压/更新准备。")
                return
            messagebox.showinfo("更新", "更新进程尚未启动，或已结束。")
            return
        if not messagebox.askyesno("取消更新", "将强制结束新目录中的官方更新进程。新目录可能不完整，但旧安装不会被覆盖。继续？"):
            return
        if cancel_event is not None:
            cancel_event.set()
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=CREATE_NO_WINDOW, timeout=10)
            self._log("已请求结束更新进程树。旧安装目录保留。")
        except Exception as exc:
            self._log(f"结束更新进程失败：{exc}")

    def _finish_update_ui(self, message, state="secondary"):
        self.update_running = False
        self.update_proc = None
        self.update_cancel_event = None
        self.update_btn.configure(state="normal")
        self.cancel_update_btn.configure(state="disabled")
        self.setup_btn.configure(state="normal")
        self.load_btn.configure(state="normal")
        self._set_status(message, state)

    def _on_update_done(self, rc, log_path, old_dir, target_dir, tail):
        old_path, new_path = Path(old_dir), Path(target_dir)
        self._log(f"官方更新程序退出代码：{rc}；日志：{log_path}")
        if tail:
            self._log(tail)
        if rc != 0:
            self._finish_update_ui("更新失败；旧版本未更改。", "error")
            messagebox.showerror("更新失败", f"官方更新程序退出代码：{rc}。\n旧安装目录已保留。\n新目录保留用于检查：{new_path}\n日志：{log_path}")
            return
        if not (new_path / "START-HERE.bat").is_file() or not ((new_path / "terminal" / "setup.py").is_file() or (new_path / "setup.py").is_file()):
            self._finish_update_ui("更新后检查未通过；旧版本未更改。", "error")
            messagebox.showerror("更新检查失败", f"新目录缺少必要文件，未切换管理器路径。\n旧目录保留：{old_path}\n新目录：{new_path}")
            return
        self.poly_var.set(str(new_path))
        saved = load_settings()
        saved["poly_dir"] = str(new_path)
        save_settings(saved)
        self.configured_signature = None
        self._save()
        self._log(f"已切换管理器使用的新安装目录：{new_path}")
        self._finish_update_ui("PolyStrata 更新完成；旧目录仍保留。", "success")
        if messagebox.askyesno("更新完成", f"新版本已完成官方更新并通过基本文件检查。\n\n新目录：{new_path}\n\n是否删除旧安装目录？\n模型数据目录若位于旧目录内，将禁止删除。"):
            safe, reason = safe_to_delete_old_install(old_path, new_path)
            if not safe:
                messagebox.showwarning("为保护数据，未删除旧目录", reason + f"\n旧目录：{old_path}")
                return
            if messagebox.askyesno("最后确认", f"即将永久删除旧安装目录：\n{old_path}\n\n请确认该目录中没有需要保留的自定义文件。"):
                threading.Thread(target=self._delete_old_worker, args=(old_path,), daemon=True).start()

    def _delete_old_worker(self, old_path):
        try:
            shutil.rmtree(old_path)
            self.events.put(("update_delete_done", str(old_path), ""))
        except Exception as exc:
            self.events.put(("update_delete_done", str(old_path), str(exc)))

    def configure_model(self):
        if self.setup_running or self.server_running or self.update_running:
            messagebox.showwarning("无法配置", "请先等待当前操作结束，并在需要重新配置时先卸载模型。")
            return
        try:
            poly, start, model, ctx, port, reserve_mib, gpu = self._validate()
        except Exception as e:
            messagebox.showerror("设置错误", str(e)); return

        if not messagebox.askyesno("确认配置", 
            "将调用 PolyStrata 官方 setup 流程配置本地 GGUF。\n"
            "此过程可能安装/更新运行组件、检查模型，并可能下载该模型所需的辅助文件。\n"
            "继续吗？"):
            return

        self._start_setup(poly, start, model, ctx, port, reserve_mib, gpu, auto_load=False)

    def _config_signature(self, poly, model, ctx, port, reserve_mib, gpu):
        gpu_value = gpu if gpu.lower() != "自动" and gpu.isdigit() else "自动"
        return [
            str(poly.resolve()).lower(),
            str(model.resolve()).lower(),
            int(ctx),
            int(port),
            int(reserve_mib),
            gpu_value
        ]

    def _start_setup(self, poly, start, model, ctx, port, reserve_mib, gpu, auto_load):
        signature = self._config_signature(poly, model, ctx, port, reserve_mib, gpu)
        self.pending_auto_load = auto_load
        self._save()
        self.setup_running = True
        self.setup_btn.configure(state="disabled")
        self.load_btn.configure(state="disabled")
        self._set_status("正在更新 PolyStrata 模型配置…", "warning")
        self._log(f"开始执行 setup：上下文 {ctx:,} tokens，显存预留 {reserve_mib} MB。")
        args = ["--setup", "--custom-gguf", str(model), "--context", str(ctx),
                "--vram-reserve-mib", str(reserve_mib), "--port", str(port),
                "--no-start", "--yes"]
        if gpu.lower() != "自动" and gpu.isdigit():
            args += ["--gpu", gpu]
        threading.Thread(target=self._run_setup, args=(poly, start, args, signature), daemon=True).start()

    def _run_setup(self, poly, start, args, signature):
        log_path = Path(os.environ.get("TEMP", ".")) / "PolyStrataManager_setup.log"
        comspec = os.environ.get("COMSPEC", "cmd.exe")
        # Pass a single quoted command to cmd.exe; avoid CALL and batch parenthesized blocks.
        arg_text = subprocess.list2cmdline(args)
        cmdline = f'"{comspec}" /d /s /c ""{start}" {arg_text}"'
        try:
            with open(log_path, "w", encoding="utf-8", errors="replace") as f:
                p = subprocess.Popen(cmdline, cwd=str(poly), stdout=f, stderr=subprocess.STDOUT,
                                     creationflags=CREATE_NO_WINDOW, shell=False)
                rc = p.wait()
            self.events.put(("setup_done", rc, str(log_path), str(poly), signature))
        except Exception as e:
            self.events.put(("setup_error", str(e)))

    def _on_setup_done(self, rc, log_path, poly, signature):
        self.setup_running = False
        self.setup_btn.configure(state="normal")
        self.load_btn.configure(state="normal")
        self._log(f"配置流程结束，退出代码：{rc}。日志：{log_path}")
        try:
            tail = Path(log_path).read_text(encoding="utf-8", errors="replace")[-5000:]
            self._log(tail)
        except Exception:
            pass
        if rc == 0:
            self.configured_signature = signature
            self._save()
            self._set_status("模型配置已更新", "success")
            self._log("已记录本次成功配置；相同设置下后续加载不再重复执行 setup。")
            if self.pending_auto_load:
                self.pending_auto_load = False
                self.after(250, self.load_model)
            else:
                messagebox.showinfo("配置完成", "PolyStrata 配置流程已结束。\n现在可以点击“加载模型”。")
        else:
            self.pending_auto_load = False
            self._set_status("配置失败，请查看日志", "error")
            messagebox.showerror("配置失败", f"PolyStrata setup 退出代码：{rc}\n详细信息见管理器日志及：\n{log_path}")

    def load_model(self):
        if self.setup_running or self.server_running or self.update_running:
            return
        try:
            poly, start, model, ctx, port, reserve_mib, gpu = self._validate()
        except Exception as e:
            messagebox.showerror("设置错误", str(e)); return

        signature = self._config_signature(poly, model, ctx, port, reserve_mib, gpu)
        if self.configured_signature != signature:
            if not messagebox.askyesno(
                "检测到设置已更改",
                f"当前设置与上次成功配置不同。\n\n"
                f"上下文：{ctx:,} tokens\n"
                f"最低剩余显存：{reserve_mib} MB\n\n"
                "需要先自动重新执行 PolyStrata setup，更新启动脚本，然后加载模型。\n"
                "是否继续？"
            ):
                return
            self._log("检测到配置变化：先自动重新执行 setup，再启动模型。")
            self._start_setup(poly, start, model, ctx, port, reserve_mib, gpu, auto_load=True)
            return

        run_bats = list((poly / "terminal").glob("run-*.bat")) if (poly / "terminal").exists() else []
        if not run_bats:
            messagebox.showwarning("尚未配置模型", "未找到 terminal\\run-*.bat。\n请先点击“配置 / 更新模型设置”。")
            return
        run_bat = max(run_bats, key=lambda p: p.stat().st_mtime)
        self.server_run_bat = run_bat
        self.server_log = run_bat.parent / (run_bat.stem.replace("run-", "strata-") + ".log")
        self._save()
        self._log(f"启动模型：{run_bat.name}；预期上下文 {ctx:,} tokens；显存预留 {reserve_mib} MB。")
        self._set_status("模型启动中…", "warning")
        self.load_btn.configure(state="disabled")
        self.server_running = True
        threading.Thread(target=self._launch_server, args=(poly, run_bat, port), daemon=True).start()

    def _launch_server(self, poly, run_bat, port):
        try:
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            # Quoted /S /C invocation; no CALL and no batch command block.
            command = f'"{comspec}" /d /s /c ""{run_bat}""'
            proc = subprocess.Popen(command, cwd=str(run_bat.parent), creationflags=CREATE_NEW_CONSOLE, shell=False)
            self.events.put(("server_started", proc.pid, port, str(run_bat)))
            # Wait for server health. PolyStrata docs: GET /health returns status=ok when ready.
            deadline = time.time() + 60 * 30
            hwnd = None
            while time.time() < deadline:
                if proc.poll() is not None:
                    self.events.put(("server_exited", proc.returncode))
                    return
                if hwnd is None:
                    hwnd = win_console_hwnd(proc.pid)
                try:
                    req = urllib.request.Request(f"http://127.0.0.1:{port}/health", headers={"User-Agent":"PolyStrataManager"})
                    with urllib.request.urlopen(req, timeout=2) as resp:
                        body = resp.read(4096).decode("utf-8", "replace")
                    if resp.status == 200 and '"status"' in body and '"ok"' in body:
                        self.events.put(("server_ready", hwnd, port, body))
                        return
                except Exception:
                    pass
                time.sleep(2)
            self.events.put(("server_timeout", hwnd, port))
        except Exception as e:
            self.events.put(("server_error", str(e)))

    def _on_server_started(self, pid, port, run_bat):
        self.server_pid = pid
        self._log(f"PolyStrata 控制台已启动，PID={pid}；正在等待 http://127.0.0.1:{port}/health")
        self.detail_label.configure(text=f"API 地址：http://127.0.0.1:{port}  |  启动脚本：{Path(run_bat).name}")

    def _on_server_ready(self, hwnd, port, body):
        self.server_hwnd = hwnd
        self._set_status("模型已加载并就绪", "success")
        self._log("健康检查成功：" + body)
        self.unload_btn.configure(state="normal")
        self.show_btn.configure(state="normal" if self.server_running else "disabled")
        if hwnd:
            show_window(hwnd)
            self._log("PolyStrata 控制台保持显示；可通过“显示/隐藏运行窗口”按钮手动切换。")
        else:
            self._log("暂未获取到 PolyStrata 控制台窗口句柄；运行窗口切换按钮暂不可用。")
        if self.browser_var.get():
            webbrowser.open(f"http://127.0.0.1:{port}")
        self.load_btn.configure(state="disabled")

    def toggle_server_window(self):
        # 句柄可能在服务启动后才创建，点击时再尝试获取一次。
        if not self.server_hwnd and getattr(self, "server_pid", None):
            self.server_hwnd = win_console_hwnd(self.server_pid)

        hwnd = self.server_hwnd
        if not hwnd or not user32.IsWindow(hwnd):
            messagebox.showinfo("提示", "暂未找到可切换的 PolyStrata 控制台窗口。")
            return

        if user32.IsWindowVisible(hwnd):
            hide_window(hwnd)
            self._log("已隐藏 PolyStrata 控制台窗口，任务栏按钮同步消失；模型服务继续运行。")
        else:
            show_window(hwnd)
            self._log("已恢复 PolyStrata 控制台窗口及任务栏显示。")

    def unload_model(self):
        if not self.server_running:
            return
        if not messagebox.askyesno("确认卸载", "将向 PolyStrata 控制台发送正常关闭消息，以停止模型服务并释放资源。\n继续吗？"):
            return
        self.stop_requested = True
        self.unload_btn.configure(state="disabled")
        self._set_status("正在卸载模型…", "warning")
        self._log("正在请求正常关闭 PolyStrata 控制台…")
        hwnd = self.server_hwnd
        pid = getattr(self, "server_pid", None)
        threading.Thread(target=self._stop_server, args=(hwnd, pid), daemon=True).start()

    def _stop_server(self, hwnd, pid):
        try:
            if hwnd:
                send_close(hwnd)
                time.sleep(5)
            if pid:
                # 若窗口关闭后启动器仍存活，按启动器 PID 结束其进程树。
                try:
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=CREATE_NO_WINDOW, timeout=10)
                except Exception:
                    pass
            self.events.put(("server_stopped",))
        except Exception as e:
            self.events.put(("stop_error", str(e)))

    def _on_server_stopped(self):
        self.server_running = False
        self.server_proc = None
        self.server_hwnd = None
        self.server_pid = None
        self.unload_btn.configure(state="disabled")
        self.show_btn.configure(state="disabled")
        self.load_btn.configure(state="normal")
        self._set_status("模型已卸载", "secondary")
        self._log("卸载操作已完成。请注意：如果 PolyStrata 服务仍响应，请检查任务管理器和日志。")

    def open_log(self):
        p = self.server_log
        if not p or not p.exists():
            # 尝试从安装目录找最近日志
            try:
                poly = Path(self.poly_var.get())
                logs = list((poly / "terminal").glob("strata-*.log"))
                p = max(logs, key=lambda x: x.stat().st_mtime) if logs else None
            except Exception:
                p = None
        if p and p.exists():
            os.startfile(str(p))
        else:
            messagebox.showinfo("日志", "尚未找到模型日志。")

    def _drain_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "setup_done": self._on_setup_done(*ev[1:])
                elif kind == "update_inspected":
                    self._show_update_confirmation(*ev[1:])
                elif kind == "update_inspect_error":
                    self._finish_update_ui("更新包检查失败", "error")
                    messagebox.showerror("更新包检查失败", ev[1])
                elif kind == "update_proc_started":
                    self.cancel_update_btn.configure(state="normal")
                elif kind == "update_stage":
                    self._set_status(ev[1], "warning")
                    self._log(ev[1])
                elif kind == "update_done":
                    self._on_update_done(*ev[1:])
                elif kind == "update_cancelled":
                    self._log(f"更新已取消；旧安装目录保留。未完成的新目录：{ev[1]}")
                    self._finish_update_ui("更新已取消；旧版本未更改。", "secondary")
                elif kind == "update_failed":
                    self._log(f"更新准备或执行失败：{ev[1]}；日志：{ev[2]}")
                    self._finish_update_ui("更新失败；旧版本未更改。", "error")
                    messagebox.showerror("更新失败", f"{ev[1]}\n旧安装目录未更改。\n新目录（如已创建）：{ev[3]}\n日志：{ev[2]}")
                elif kind == "update_delete_done":
                    if ev[2]:
                        self._log(f"删除旧目录失败：{ev[2]}")
                        messagebox.showwarning("旧目录未删除", f"{ev[1]}\n{ev[2]}")
                    else:
                        self._log(f"已删除旧安装目录：{ev[1]}")
                elif kind == "setup_error":
                    self.setup_running = False
                    self.setup_btn.configure(state="normal"); self.load_btn.configure(state="normal")
                    self._set_status("配置失败", "error"); self._log(ev[1])
                    messagebox.showerror("错误", ev[1])
                elif kind == "server_started": self._on_server_started(*ev[1:])
                elif kind == "server_ready": self._on_server_ready(*ev[1:])
                elif kind == "server_exited":
                    self.server_running = False
                    self.load_btn.configure(state="normal")
                    self.unload_btn.configure(state="disabled"); self.show_btn.configure(state="disabled")
                    self._set_status("启动进程已退出", "error")
                    self._log(f"PolyStrata 启动进程退出，代码：{ev[1]}。请检查模型日志。")
                elif kind == "server_timeout":
                    self.server_hwnd = ev[1]
                    self._set_status("等待服务就绪超时", "error")
                    self._log("30 分钟内未检测到 /health 就绪。控制台仍可能在运行；请显示窗口检查错误。")
                    self.show_btn.configure(state="normal")
                    self.unload_btn.configure(state="normal")
                elif kind == "server_error":
                    self.server_running = False; self.load_btn.configure(state="normal")
                    self._set_status("启动失败", "error"); self._log(ev[1])
                    messagebox.showerror("启动失败", ev[1])
                elif kind == "server_stopped": self._on_server_stopped()
                elif kind == "stop_error":
                    self._log("卸载错误：" + ev[1]); self._set_status("卸载可能未完成", "error")
        except queue.Empty:
            pass
        self.after(150, self._drain_events)

    def _set_status(self, text, state):
        self.status_label.configure(text=text)
        colors = {"success":"#16803c", "warning":"#9a6700", "error":"#b42318", "secondary":"#555"}
        self.status_label.configure(foreground=colors.get(state, "#555"))

    def _log(self, text):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", str(text).rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def on_close(self):
        if self.server_running:
            if not messagebox.askyesno("模型仍在运行", "模型服务仍在运行。\n\n选择“是”：返回管理器，先卸载模型。\n选择“否”：退出管理器，但不停止模型服务。"):
                self.destroy()
            return
        if self.update_running:
            messagebox.showwarning("更新仍在运行", "为避免更新完成后管理器未能切换到新目录，请等待更新结束，或先取消更新，再退出管理器。")
            return
        if self.setup_running:
            if not messagebox.askyesno("配置仍在运行", "配置流程仍在运行。退出管理器不会主动终止 PolyStrata setup。\n确定退出？"):
                return
        self.destroy()

if __name__ == "__main__":
    app = Manager()
    app.mainloop()
