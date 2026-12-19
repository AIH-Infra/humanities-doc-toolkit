# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
from __future__ import annotations

"""
Renamer Engine (Humanities Doc Toolkit)

迁移与增强说明：
- 核心流程来自你稳定的 DocumentRenamerEnhanced：扫描PDF -> 抽取文本 -> AI提取元信息(JSON) -> 按模板生成文件名 -> 分类移动/原地重命名 [3]。
- 保留中文交互与美化输出（colorama）、多线程+多key轮询（APIKeyManager队列）[3]。
- 扩展AI提供商兼容：Claude / OpenAI / Gemini / DeepSeek / Kimi / GLM。
- 仍支持"分类模式(category)"与"原地重命名(rename_only)"两种模式，并创建 处理成功/处理失败/问题文件 子目录 [3]。
"""

import os
import sys
import re
import csv
import json
import time
import yaml
import gc
import shutil
import queue
import logging
import threading
from pathlib import Path
from datetime import datetime
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from tqdm import tqdm
try:
    import pymupdf as fitz  # PyMuPDF >= 1.24.3; avoids the deprecated 'fitz' alias warning
except ImportError:
    import fitz  # older PyMuPDF
from colorama import init, Fore, Style

from ..common.ai_client import AIClient
import psutil

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

init(autoreset=True)


# ---------------------------
# 纯函数：字段规范化与文件名清洗（便于单测）
# ---------------------------
_UNKNOWN_VALUES = {
    "未知", "不详", "不明", "无", "暂无", "unknown", "n/a", "na", "none", "null", "nil",
    "-", "—", "--", "?", "？", "anonymous", "anon",
}

# Windows 与 POSIX 文件名中都不允许或会出问题的字符；配置里的 character_replacements
# 只能改变它们被替换成什么，不能让它们原样留下。
_MANDATORY_REPLACEMENTS = {
    ":": "-", "：": "-", "<": "《", ">": "》", '"': "'", "|": "_",
    "?": "", "*": "", "/": "_", "\\": "_",
}
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}
# 单个路径分量的字节上限（ext4/NAS 为 255 字节）；留出 "_NN" 去重后缀和 ".pdf" 的余量
_MAX_NAME_BYTES = 240

# extract_text_from_pdf 的哨兵返回值：文件打不开（损坏/加密）。与"无文字层需 OCR"区分开。
EXTRACT_ERROR = "__HDT_EXTRACT_ERROR__"


def _is_unknown_value(s: str) -> bool:
    return str(s or "").strip().strip("\"'“”‘’()（）[]【】.。").lower() in _UNKNOWN_VALUES


def _normalize_year(value: Any) -> str:
    s = str(value or "").strip()
    if not s or _is_unknown_value(s):
        return ""
    latest = datetime.now().year + 1
    for m in re.finditer(r"(?<!\d)(1[4-9]\d{2}|20\d{2})(?!\d)", s):
        y = int(m.group(1))
        if 1400 <= y <= latest:
            return m.group(1)
    return ""


def _title_case_word(w: str) -> str:
    # 只处理全小写的词；McDowell、DNA、iPhone、eBay 这类已有大小写信息的词原样保留
    if w and w.islower():
        return w[0].upper() + w[1:]
    return w


def _truncate_utf8(s: str, max_bytes: int) -> str:
    b = s.encode("utf-8")
    if len(b) <= max_bytes:
        return s
    return b[:max_bytes].decode("utf-8", errors="ignore")


def sanitize_filename_part(name: str, replacements: Optional[Dict[str, str]] = None,
                           max_length: int = 200, normalize_spaces: bool = True,
                           trim_whitespace: bool = True) -> str:
    """把任意字符串变成在 Windows / Linux / NAS 上都合法的文件名主干（不含扩展名）。"""
    mapping = dict(_MANDATORY_REPLACEMENTS)
    for k, v in (replacements or {}).items():
        if isinstance(k, str) and k:
            mapping[k] = "" if v is None else str(v)
    for old, new in mapping.items():
        name = name.replace(old, new)
    # 替换值里若又带回非法字符，再兜底删一次
    for ch in _MANDATORY_REPLACEMENTS:
        if ch not in ("：",):
            name = name.replace(ch, "")
    name = _CONTROL_CHARS_RE.sub(" ", name)
    if normalize_spaces:
        name = re.sub(r"\s+", " ", name)
    if trim_whitespace:
        name = name.strip()
    name = re.sub(r"_+", "_", name)
    name = re.sub(r"^_|_$", "", name)
    if max_length and len(name) > max_length:
        name = name[:max_length]
    name = _truncate_utf8(name, _MAX_NAME_BYTES)
    # Windows 不允许以点或空格结尾
    name = name.rstrip(" .")
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        name = f"_{name}"
    return name


# ---------------------------
# API Key Manager (稳定路径)
# ---------------------------
class APIKeyManager:
    """API密钥管理器 - 支持多线程轮询（队列取用/归还）[3]"""

    def __init__(self, service_config: Dict[str, Any]):
        self.service_config = service_config
        self.available_keys = [k for k in service_config.get("api_keys", []) if k.get("enabled", False)]
        self.key_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._rr_lock = threading.Lock()
        self._rr_index = 0
        self.key_stats = defaultdict(lambda: {"calls": 0, "errors": 0, "last_used": None})
        self.token_stats = defaultdict(lambda: {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0})
        for k in self.available_keys:
            self.key_queue.put(k)

    def get_key(self, timeout: float = 60.0) -> Optional[Dict[str, Any]]:
        if not self.available_keys:
            return None
        with self._rr_lock:
            key = self.available_keys[self._rr_index % len(self.available_keys)]
            self._rr_index += 1
            return key

    def return_key(self, key_config: Dict[str, Any], success: bool = True):
        key_name = key_config.get("name", "unknown")
        self.key_stats[key_name]["calls"] += 1
        self.key_stats[key_name]["last_used"] = datetime.now()
        if not success:
            self.key_stats[key_name]["errors"] += 1

    def record_token_usage(self, key_name: str, input_tokens: int, output_tokens: int, total_tokens: int):
        self.token_stats[key_name]["input_tokens"] += input_tokens or 0
        self.token_stats[key_name]["output_tokens"] += output_tokens or 0
        self.token_stats[key_name]["total_tokens"] += total_tokens or 0

    def get_stats(self) -> Dict[str, Any]:
        return dict(self.key_stats)

    def get_token_stats(self) -> Dict[str, Any]:
        return dict(self.token_stats)


# ---------------------------
# Renamer Engine
# ---------------------------
class DocumentRenamerEnhanced:
    """智能PDF重命名工具（迁移增强版）[3]"""

    def __init__(self, global_config_path: str = "global.yaml", renamer_config_path: str = "renamer.yaml"):
        self.version = "0.1"
        self.author = "Baireinhold"
        self.global_config_path = global_config_path
        self.renamer_config_path = renamer_config_path

        self.config = self.load_and_merge_config()
        self.logger = self.setup_logging()

        self.stats = {
            "processed": 0,
            "successful": 0,
            "failed": 0,
            "skipped": 0,
            "problem_docs": 0,
            "start_time": None,
            "api_calls": 0,
            "thread_stats": defaultdict(int),
        }

        self.duplicate_tracker = defaultdict(int)
        self._stats_lock = threading.Lock()
        self._abort = threading.Event()
        self._reserved_targets: set = set()
        self._ai_clients: Dict[str, AIClient] = {}
        self._journal_fh = None
        self.journal_path: Optional[str] = None
        self.output_folders: Optional[Dict[str, str]] = None
        # 每处理完一个文件回调一次（服务版用它发事件）；参数为结果字典
        self.progress: Optional[Callable[[Dict[str, Any]], None]] = None
        self.api_managers: Dict[str, APIKeyManager] = {}
        self.processing_log: List[Dict[str, Any]] = []
        self.freeze_index_by_path: Dict[str, Dict[str, Any]] = {}

        self.session = self._build_requests_session()

        self.ensure_directories()
        self.show_banner()
        self.show_config_info()

    # ---------------------------
    # Config & Logging
    # ---------------------------
    def load_yaml(self, path: str) -> Dict[str, Any]:
        if not os.path.exists(path):
            raise FileNotFoundError(f"配置文件不存在: {path}")
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            raise ValueError(f"配置文件格式必须为dict: {path}")
        return data

    def deep_merge(self, base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(base)
        for k, v in override.items():
            if k in out and isinstance(out[k], dict) and isinstance(v, dict):
                out[k] = self.deep_merge(out[k], v)
            else:
                out[k] = v
        return out

    def load_and_merge_config(self) -> Dict[str, Any]:
        g = self.load_yaml(self.global_config_path)
        r = self.load_yaml(self.renamer_config_path)
        merged = self.deep_merge(g, r)

        # 最小字段校验：ai_services.services 必须存在 [2]
        ai_services = merged.get("ai_services", {})
        if not isinstance(ai_services, dict) or not isinstance(ai_services.get("services", {}), dict):
            raise ValueError("global.yaml 缺少 ai_services.services 配置")

        return merged

    def setup_logging(self) -> logging.Logger:
        log_level = "INFO"
        logger = logging.getLogger("hdt-renamer")
        logger.setLevel(getattr(logging, log_level, logging.INFO))
        logger.handlers.clear()
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
        logger.addHandler(handler)
        return logger

    def _build_requests_session(self) -> requests.Session:
        s = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=1.0,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=None,  # None = 所有方法（含 POST）都可重试
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
        s.mount("http://", adapter)
        s.mount("https://", adapter)
        return s

    # ---------------------------
    # UI / Banner
    # ---------------------------
    def show_banner(self):
        from ..__about__ import __title__, __version__, __author__, __email__, __github__
        banner = f"""
    {Fore.CYAN}{'='*72}
    {Fore.YELLOW}📚 {__title__} - Renamer v{__version__}
    {Fore.GREEN}🤖 AI辅助 PDF 重命名/标准化 (人文学科友好命名规范)
    {Fore.BLUE}👨‍💻 作者: {__author__} | {__email__}
    {Fore.MAGENTA}🔗 {__github__}
    {Fore.WHITE}提示:
    - 默认会读取 configs/global.yaml + configs/renamer.yaml (共享 ai_services; 工具差异配置)
    - 请勿提交真实 API Key；仅提交 example 配置
    {'='*72}{Style.RESET_ALL}
    """
        print(banner)

    def show_config_info(self):
        try:
            perf = self.config.get("processing", {}).get("performance", {})
            max_workers = perf.get("max_workers", 8)
            print("🔧 配置信息:")
            print(f"📋 最大工作线程: {max_workers}")

            active_service = self.config.get("ai_services", {}).get("active_service", "deepseek")
            services = self.config.get("ai_services", {}).get("services", {})
            if active_service in services:
                api_keys = services[active_service].get("api_keys", [])
                enabled_count = len([k for k in api_keys if k.get("enabled", False)])
                print(f"🤖 当前AI服务: {active_service}")
                print(f"🔑 可用API密钥: {enabled_count}/{len(api_keys)}")
            print("✅ 配置加载完成")
        except Exception as e:
            print(f"⚠️ 配置信息显示失败: {e}")

    # ---------------------------
    # Directories
    # ---------------------------
    def ensure_directories(self):
        # Renamer 本身只需要 logs/output/backup；你在旧版 config.yaml 中有 directories.paths [2]
        paths = self.config.get("directories", {}).get("paths", {})
        for _, p in paths.items():
            try:
                if p:
                    Path(p).mkdir(parents=True, exist_ok=True)
            except Exception:
                pass

    # ---------------------------
    # Interactive choices (中文)
    # ---------------------------
    def select_ai_service(self) -> str:
        services = self.config["ai_services"]["services"]
        available = []

        print(f"\n{Fore.CYAN}🤖 可用AI服务:")
        for i, (name, cfg) in enumerate(services.items(), 1):
            api_keys = cfg.get("api_keys", [])
            enabled_keys = [k for k in api_keys if k.get("enabled", False)]
            enabled_count = len(enabled_keys)

            if cfg.get("enabled", False) and enabled_count > 0:
                status = f"{Fore.GREEN}✅ 可用"
                available.append(name)
                self.api_managers[name] = APIKeyManager(cfg)  # 使用稳定的队列轮询 [3]
            else:
                status = f"{Fore.RED}❌ 不可用"

            emoji = {
                "deepseek": "🔍",
                "openai": "🧠",
                "gemini": "🎯",
                "claude": "💡",
                "kimi": "🌙",
                "glm": "🧬",
            }.get(name, "🤖")

            print(f"  {i}. {emoji} {name} - {status} ({enabled_count}个密钥)")

        if not available:
            print(f"{Fore.RED}❌ 没有可用AI服务，请检查 configs/global.yaml 的 ai_services.services 配置")
            sys.exit(1)

        # 默认使用 active_service
        default_service = self.config.get("ai_services", {}).get("active_service", available[0])
        if default_service in available:
            default_idx = list(services.keys()).index(default_service) + 1
        else:
            default_idx = 1

        while True:
            choice = input(f"\n{Fore.YELLOW}🎯 请选择AI服务 (1-{len(services)}) [默认{default_idx}]: {Style.RESET_ALL}").strip()
            if not choice:
                picked = list(services.keys())[default_idx - 1]
                if picked in available:
                    print(f"{Fore.GREEN}✅ 已选择: {picked}{Style.RESET_ALL}")
                    return picked
                picked = available[0]
                print(f"{Fore.GREEN}✅ 已选择: {picked}{Style.RESET_ALL}")
                return picked
            try:
                idx = int(choice) - 1
                picked = list(services.keys())[idx]
                if picked in available:
                    print(f"{Fore.GREEN}✅ 已选择: {picked}{Style.RESET_ALL}")
                    return picked
                print(f"{Fore.RED}❌ 该服务不可用，请重新选择。{Style.RESET_ALL}")
            except Exception:
                print(f"{Fore.RED}❌ 无效输入，请输入数字。{Style.RESET_ALL}")

    def get_processing_pages(self) -> Tuple[int, int]:
        extraction = self.config.get("processing", {}).get("extraction", {})
        default_start = int(extraction.get("start_page", 1))
        default_end = int(extraction.get("end_page", 10))

        print(f"\n{Fore.CYAN}📄 页面范围设置:")
        print(f"📋 默认范围: {default_start}-{default_end} 页")
        s = input(f"{Fore.YELLOW}📝 输入起始页(回车默认{default_start}): {Style.RESET_ALL}").strip()
        e = input(f"{Fore.YELLOW}📝 输入结束页(回车默认{default_end}): {Style.RESET_ALL}").strip()
        try:
            start_page = int(s) if s else default_start
            end_page = int(e) if e else default_end
            if start_page < 1:
                start_page = 1
            if end_page < start_page:
                end_page = start_page
            return start_page, end_page
        except Exception:
            print(f"{Fore.YELLOW}⚠️ 输入无效，使用默认范围。{Style.RESET_ALL}")
            return default_start, default_end

    def get_output_directory(self) -> str:
        default_output = self.config.get("directories", {}).get("paths", {}).get("output", "output")
        print(f"\n{Fore.CYAN}📂 输出目录配置:")
        print(f"📁 默认输出目录: {default_output}")
        user = input(f"{Fore.YELLOW}🎯 输入输出目录(回车默认): {Style.RESET_ALL}").strip()
        out = user or default_output
        Path(out).mkdir(parents=True, exist_ok=True)
        return str(Path(out).absolute())

    def get_processing_mode(self) -> str:
        print(f"\n{Fore.CYAN}🔧 处理模式:")
        print("  1. 📂 分类模式：创建子文件夹（处理成功/处理失败/问题文件）")
        print("  2. 🔄 原地重命名：保持原位置直接重命名")
        while True:
            c = input(f"{Fore.YELLOW}请选择 (1/2) [默认1]: {Style.RESET_ALL}").strip() or "1"
            if c == "1":
                return "category"
            if c == "2":
                return "rename_only"
            print(f"{Fore.RED}❌ 请输入 1 或 2{Style.RESET_ALL}")

    # ---------------------------
    # Output folders
    # ---------------------------
    def setup_output_folders(self, output_dir: str) -> Dict[str, str]:
        subfolder_names = self.config.get("output_management", {}).get("subfolder_names", {
            "success": "处理成功",
            "failed": "处理失败",
            "problem": "问题文件"
        })
        folders = {
            "success": os.path.join(output_dir, subfolder_names["success"]),
            "failed": os.path.join(output_dir, subfolder_names["failed"]),
            "problem": os.path.join(output_dir, subfolder_names["problem"]),
        }
        for k, p in folders.items():
            try:
                Path(p).mkdir(parents=True, exist_ok=True)
            except Exception as e:
                self.logger.error(f"创建文件夹失败 {k}: {p} - {e}")
                folders[k] = output_dir
        return folders

    def move_file_to_category(self, source_path: str, target_folder: str, final_filename: str) -> str:
        target_path = os.path.join(target_folder, final_filename)
        counter = 1
        while os.path.exists(target_path):
            stem, ext = os.path.splitext(final_filename)
            target_path = os.path.join(target_folder, f"{stem}_{counter}{ext}")
            counter += 1

        # 同目录 rename，不同目录 move
        src_dir = os.path.dirname(source_path)
        dst_dir = os.path.dirname(target_path)
        if os.path.abspath(src_dir) == os.path.abspath(dst_dir):
            os.rename(source_path, target_path)
        else:
            shutil.move(source_path, target_path)
        return target_path

    def _norm_path_key(self, path: str) -> str:
        return os.path.normcase(os.path.abspath(os.path.normpath(str(path))))

    def load_freeze_index(self, index_path: Optional[str]):
        self.freeze_index_by_path = {}
        if not index_path:
            return
        with open(index_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                path = row.get("current_path") or row.get("path") or row.get("final_path") or row.get("v2_assessment_path")
                if path:
                    self.freeze_index_by_path[self._norm_path_key(path)] = row

    def lookup_freeze_record(self, file_path: str) -> Dict[str, Any]:
        return self.freeze_index_by_path.get(self._norm_path_key(file_path), {})

    def load_input_list(self, input_list_path: Optional[str]) -> Optional[List[str]]:
        if not input_list_path:
            return None
        paths: List[str] = []
        with open(input_list_path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                path = row.get("current_path") or row.get("path") or row.get("final_path") or row.get("v2_assessment_path")
                if path and str(path).lower().endswith(".pdf") and os.path.exists(path):
                    paths.append(path)
        return paths

    def write_manifest(self, manifest_path: Optional[str]):
        if not manifest_path:
            return
        fields = [
            "stable_id",
            "success",
            "category",
            "old_path",
            "final_path",
            "old_filename",
            "new_filename",
            "ocr_decision_v4",
            "current_bucket",
            "dry_run",
            "needs_ocr",
            "problem_reason",
            "error",
            "timestamp",
            "ai_title",
            "ai_author",
            "ai_year",
            "ai_publisher",
            "ai_journal",
            "ai_type",
        ]
        out = Path(manifest_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in self.processing_log:
                ai = row.get("ai_info") or {}
                writer.writerow({
                    "stable_id": row.get("stable_id", ""),
                    "success": row.get("success", ""),
                    "category": row.get("category", ""),
                    "old_path": row.get("file_path", ""),
                    "final_path": row.get("final_path", ""),
                    "old_filename": os.path.basename(row.get("file_path", "")),
                    "new_filename": row.get("new_filename", ""),
                    "ocr_decision_v4": row.get("ocr_decision_v4", ""),
                    "current_bucket": row.get("current_bucket", ""),
                    "dry_run": row.get("dry_run", ""),
                    "needs_ocr": row.get("needs_ocr", ""),
                    "problem_reason": row.get("problem_reason", ""),
                    "error": row.get("error", ""),
                    "timestamp": row.get("timestamp", ""),
                    "ai_title": ai.get("title", ""),
                    "ai_author": ai.get("author", ""),
                    "ai_year": ai.get("year", ""),
                    "ai_publisher": ai.get("publisher", ""),
                    "ai_journal": ai.get("journal", ""),
                    "ai_type": ai.get("type", ""),
                })

    # ---------------------------
    # File scanning & PDF extract
    # ---------------------------
    def find_pdf_files(self, directory: str) -> List[str]:
        allowed_ext = self.config.get("directories", {}).get("file_filtering", {}).get("allowed_extensions", [".pdf"])
        pdfs = []
        seen = set()
        for root, _, files in os.walk(directory):
            for fn in files:
                fn_low = fn.lower()
                if any(fn_low.endswith(ext.lower()) for ext in allowed_ext):
                    p = os.path.join(root, fn)
                    key = os.path.normpath(p).lower()
                    if key not in seen:
                        seen.add(key)
                        pdfs.append(p)
        print(f"{Fore.GREEN}✅ 发现 {len(pdfs)} 个PDF文件{Style.RESET_ALL}")
        return pdfs

    def extract_text_from_pdf(self, file_path: str, start_page: int, end_page: int) -> str:
        try:
            doc = fitz.open(file_path)
            parts = []
            # 馆方声明/数字化说明页（Google Books 说明、HAB 使用条款等）不送 AI；
            # 跳过的页不计入页数窗口，窗口顺延，最多再看 extra_pages_for_skipped 页
            ext = self.config.get("processing", {}).get("extraction", {})
            markers = [m for m in (ext.get("skip_page_markers") or []) if m]
            # strip_patterns：逐页删除的噪声正则（馆藏章、网址、色卡乱码等）
            # min_page_chars：删噪后不足此字数的页照常收录但不计入页数窗口（窗口顺延）
            strip_res = [re.compile(p) for p in (ext.get("strip_patterns") or []) if p]
            min_chars = int(ext.get("min_page_chars", 0) or 0)
            enabled = bool(markers or strip_res or min_chars)
            extra = int(ext.get("extra_pages_for_skipped", 6)) if enabled else 0
            want = max(0, end_page - start_page + 1)
            page_num = start_page - 1
            hard_end = min(doc.page_count, end_page + extra)
            used = 0
            while page_num < hard_end and used < want:
                text = doc[page_num].get_text()
                page_num += 1
                if markers and text and any(m in text for m in markers):
                    continue
                for rx in strip_res:
                    text = rx.sub(" ", text)
                text = re.sub(r"[ \t]{2,}", " ", text).strip() if strip_res else (text or "").strip()
                if not min_chars or len(text) >= min_chars:
                    used += 1
                if text:
                    parts.append(text)
            doc.close()
            extracted = "\n".join(parts)

            if not extracted or len(extracted.strip()) < 10:
                return "NEEDS_OCR_PROCESSING"

            max_len = int(self.config.get("processing", {}).get("extraction", {}).get("max_text_length", 10000))
            if len(extracted) > max_len:
                extracted = extracted[:max_len] + "..."
            return extracted
        except Exception as e:
            self.logger.error(f"PDF提取失败: {file_path}: {e}")
            return EXTRACT_ERROR

    # ---------------------------
    # AI calling: multi-provider
    # ---------------------------
    def _parse_usage_tokens(self, response_json: Dict[str, Any]) -> Tuple[int, int, int]:
        usage = response_json.get("usage") if isinstance(response_json, dict) else None
        if not usage or not isinstance(usage, dict):
            return 0, 0, 0
        in_t = usage.get("prompt_tokens", 0) or usage.get("input_tokens", 0) or 0
        out_t = usage.get("completion_tokens", 0) or usage.get("output_tokens", 0) or 0
        total = usage.get("total_tokens", 0) or (in_t + out_t)
        return int(in_t), int(out_t), int(total)

    def call_ai_service(self, text: str, service_name: str, hint: str = "") -> Optional[Dict[str, Any]]:
        """带应用层重试：HTTP 层重试之外，模型返回非 JSON、超时等也换一把 key 再试。"""
        perf = self.config.get("processing", {}).get("performance", {})
        attempts = max(1, int(perf.get("ai_attempts", 2)))
        for i in range(attempts):
            if self._abort.is_set():
                return None
            result = self._call_ai_once(text, service_name, hint)
            if result:
                return result
            if i + 1 < attempts:
                time.sleep(min(2 ** i, 8))
        return None

    def _ai_client(self, service_name: str) -> AIClient:
        """每个服务一个统一客户端（线程安全，内部做密钥轮询、重试与截断检测）。"""
        with self._stats_lock:
            client = self._ai_clients.get(service_name)
            if client is None:
                service_cfg = self.config["ai_services"]["services"][service_name]
                timeout = self.config.get("ai_services", {}).get("api_request_timeout", 30)
                client = AIClient(service_cfg, rate_limit_rpm=int(service_cfg.get("rate_limit_rpm", 600)),
                                  name=service_name, timeout=float(timeout))
                self._ai_clients[service_name] = client
            return client

    def _call_ai_once(self, text: str, service_name: str, hint: str = "") -> Optional[Dict[str, Any]]:
        api_manager = self.api_managers.get(service_name)
        if not api_manager:
            self.logger.error(f"未找到 {service_name} 的API管理器")
            return None

        # ---------- 语言策略(来自 renamer.yaml 的 ai_text_policy.language) ----------
        lang_cfg = self.config.get("ai_text_policy", {}).get("language", {}) if isinstance(self.config.get("ai_text_policy", {}), dict) else {}
        mode = str(lang_cfg.get("mode", "keep_original")).strip().lower()  # keep_original | translate
        target = str(lang_cfg.get("target", "")).strip()  # zh/en/ja...
        fields = lang_cfg.get("fields", ["title", "publisher", "journal"])
        if not isinstance(fields, list) or not fields:
            fields = ["title", "publisher", "journal"]

        allowed_fields = {"title", "publisher", "journal"}
        fields = [f for f in fields if isinstance(f, str) and f.strip().lower() in allowed_fields]
        fields = [f.strip().lower() for f in fields] or ["title", "publisher", "journal"]

        if mode not in {"keep_original", "translate"}:
            mode = "keep_original"
        if mode == "translate" and not target:
            # translate 但未提供 target，回退为保持原文
            mode = "keep_original"

        if mode == "keep_original":
            lang_instruction = (
                "语言要求：请保持以下字段的原始语言，不要翻译："
                f"{', '.join(fields)}。"
                "author 字段永远不要翻译，保持原样。"
            )
        else:
            # translate
            lang_instruction = (
                f"语言要求：请将以下字段翻译为 {target} 语言：{', '.join(fields)}。"
                "author 字段永远不要翻译，保持原样。"
                "如果原字段已经是目标语言，可保持不变。"
            )

        # 输入截断（字符数，不是 token 上限）；输出 token 上限来自 global.yaml max_tokens [2]
        max_chars = int(self.config.get("processing", {}).get("extraction", {}).get("prompt_text_max_chars", 2000))
        preview = (text or "")[:max_chars]

        # ---------- 可选：配置追加规则 / 外部参考题录 ----------
        extra_rules = self.config.get("processing", {}).get("prompt_extra_rules") or []
        extra_rules_block = ""
        if extra_rules:
            extra_rules_block = "\n补充要求：\n" + "\n".join(f"- {r}" for r in extra_rules if r) + "\n"
        hint_block = ""
        if hint:
            hint_block = ("\n参考题录（来自采集索引，仅供核对：可能有误，或指向合订本中的另一篇；"
                          "只有与正文一致时才可借用其拼写，一律以正文为准）：" + hint[:400] + "\n")

        # ---------- Prompt（保持严格 JSON 与类型约束） ----------
        prompt = f"""
请分析以下PDF文档内容，提取关键信息。请严格按照JSON格式回复，包含字段：
- title: 文档标题（不要包含下划线_，可用破折号-）
- author: 作者姓名（不确定则空字符串；注意：author 不要翻译）
- year: 出版年份（4位数字；如果是年份范围如1877-1885，取第一个年份1877；不确定则空字符串）
- type: 文档类型，必须是 book / paper / others / unknown
- journal: 期刊名（paper需要，其他为空字符串）
- publisher: 出版社（book需要，其他为空字符串）

重要要求：
1) type 必须四选一，默认倾向 others
2) 不要输出除JSON之外的任何文字
2a) 不要思考，不要输出推理过程，不要解释
3) 无法确定字段用 ""（空字符串），不要写"未知/不详"
4) 对于历史文献，注意识别19世纪的年份（1800-1899）
5) 只提取文档内容中直接出现或高度明确的信息；不要根据常识、题名联想、系列名或外部知识补全作者、出版社、期刊、年份
6) 如果标题页/首页没有明确作者，author 必须为空字符串
7) 如果没有明确出版社/期刊名，publisher/journal 必须为空字符串
8) 如果多个年份并存且无法确定出版年，year 必须为空字符串
9) {lang_instruction}
{extra_rules_block}{hint_block}
文档内容：
{preview}
""".strip()

        client = self._ai_client(service_name)
        # OpenAI 兼容端额外关闭推理输出（与旧版 renamer 发送的参数一致）
        extra = {"enable_thinking": False, "reasoning": {"effort": "none"}} if client._protocol() == "openai" else None
        res = client.complete(prompt, extra_body=extra)
        key_name = res.key_name or "unknown"
        api_manager.record_token_usage(key_name, res.usage.get("input_tokens", 0), res.usage.get("output_tokens", 0),
                                       res.usage.get("input_tokens", 0) + res.usage.get("output_tokens", 0))
        if not res.ok:
            api_manager.return_key({"name": key_name}, False)
            self.logger.error(f"AI调用失败({service_name}, {res.error_kind}): {res.error[:200]}")
            return None
        if res.truncated:
            self.logger.warning(f"AI 输出被截断({service_name})，可调大 max_tokens")

        result = self._safe_json_from_model_text(res.text or "")
        success = bool(result)
        if result:
            result = self._normalize_ai_result(result)
            with self._stats_lock:
                self.stats["api_calls"] += 1
        api_manager.return_key({"name": key_name}, success)
        return result

    def _safe_json_from_model_text(self, content: str) -> Optional[Dict[str, Any]]:
        if not content:
            return None
        c = content.strip()
        # 去掉 ```json 包裹 [3]
        if c.startswith("```"):
            c = re.sub(r"^```[a-zA-Z]*\n", "", c).strip()
            c = c.rstrip("`").strip()
        # 提取 JSON
        if not (c.startswith("{") and c.endswith("}")):
            m = re.search(r"\{.*\}", c, re.DOTALL)
            if m:
                c = m.group(0)
        try:
            obj = json.loads(c)
            return obj if isinstance(obj, dict) else None
        except Exception:
            self.logger.warning(f"AI返回非JSON: {content[:120]}")
            return None

    def _normalize_ai_result(self, result: Dict[str, Any]) -> Dict[str, Any]:
        # year: 提取 1400–(今年+1) 之间的4位年份，否则置空。
        # 人文文献大量是 1900 年以前的出版物，不能只认 19xx/20xx。
        result["year"] = _normalize_year(result.get("year", ""))

        # author/title/journal/publisher：整值为"未知"类占位词才置空（不能按子串，
        # 否则 "The Unknown Kant" 这类标题会被清空）；title 若空视为问题文档
        def clean_text(v: Any) -> str:
            s = str(v or "").strip().replace("_", "-")
            if _is_unknown_value(s):
                return ""
            return s

        result["author"] = clean_text(result.get("author", ""))
        result["journal"] = clean_text(result.get("journal", ""))
        result["publisher"] = clean_text(result.get("publisher", ""))
        result["volume"] = clean_text(result.get("volume", ""))

        title = clean_text(result.get("title", ""))
        if not title:
            result["title"] = ""
            result["is_problem_doc"] = True
        else:
            result["title"] = title
            result["is_problem_doc"] = False

        # type 限定
        t = str(result.get("type", "others")).strip().lower()
        if t not in {"book", "paper", "others", "unknown"}:
            t = "others"
        result["type"] = t
        return result

    # ---------------------------
    # Naming rules (保留你核心命名能力) [2][3]
    # ---------------------------
    def apply_case_rule(self, text: str) -> str:
        if not text:
            return text
        case_style = self.config.get("file_naming", {}).get("filename_rules", {}).get("case_style", "title")
        if case_style == "title":
            return " ".join(_title_case_word(w) for w in text.split())
        if case_style == "upper":
            return text.upper()
        if case_style == "lower":
            return text.lower()
        return text

    def generate_filename(self, info: Dict[str, Any], doc_type: str, original_stem: Optional[str] = None) -> str:
        # 问题文档：直接保留原文件名并加前缀 [3]
        if info.get("is_problem_doc") and original_stem:
            return f"[待处理]{original_stem}"

        patterns = self.config.get("file_naming", {}).get("naming_patterns", {})
        pattern = patterns.get(doc_type, patterns.get("others", "{title}_{year}"))  # 你配置中默认others [2]

        defaults = self.config.get("file_naming", {}).get("default_values", {
            "title": "",
            "author": "",
            "year": "",
            "publisher": "",
            "journal": "",
            "timestamp": "{datetime}",
        })

        processed = dict(info)
        for k, dv in defaults.items():
            if not processed.get(k):
                if k == "timestamp":
                    processed[k] = datetime.now().strftime("%Y%m%d_%H%M%S")
                else:
                    processed[k] = ""

        # year 兜底：保持空字符串，不自动填充当前年份
        # 如果 AI 无法提取年份，保持为空，避免误用当前年份
        if not processed.get("year"):
            processed["year"] = ""

        for k in ["title", "author", "journal", "publisher"]:
            if processed.get(k):
                processed[k] = self.apply_case_rule(processed[k])

        # 标题过长时在词边界截断，保证作者/出版社/年份不被 max_length 截掉
        tmax = int(self.config.get("file_naming", {}).get("filename_rules", {}).get("title_max_chars", 0) or 0)
        t = processed.get("title") or ""
        if tmax and len(t) > tmax:
            cut = t[:tmax]
            sp = cut.rfind(" ")
            if sp > tmax * 0.6:
                cut = cut[:sp]
            processed["title"] = cut.rstrip(" ,;:.-") + "…"

        for fld in re.findall(r"\{(\w+)\}", pattern):
            processed.setdefault(fld, "")
        try:
            filename = pattern.format(**processed)
        except Exception as e:
            self.logger.warning(f"模板格式错误，使用安全格式: {e}")
            filename = f"{processed.get('author','')}_{processed.get('title','文档')}_{processed.get('year','')}".strip("_")

        filename = self.clean_filename(filename)
        if not filename or filename.strip() in {"", "_", "-"}:
            filename = f"文档_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        # 重名在落盘阶段（主线程、串行）按磁盘实际情况和本次已预留的目标统一处理
        return filename

    def clean_filename(self, filename: str) -> str:
        rules = self.config.get("file_naming", {}).get("filename_rules", {})
        max_length = int(rules.get("max_length", 200))

        prefix = "[待处理]"
        has_problem = filename.startswith(prefix)
        clean_part = filename[len(prefix):] if has_problem else filename

        replacements = rules.get("character_replacements")
        clean_part = sanitize_filename_part(
            clean_part,
            replacements if isinstance(replacements, dict) else None,
            max_length=max_length - (len(prefix) if has_problem else 0),
            normalize_spaces=rules.get("normalize_spaces", True),
            trim_whitespace=rules.get("trim_whitespace", True),
        )
        return f"{prefix}{clean_part}" if has_problem else clean_part

    def handle_duplicate_filename(self, filename: str) -> str:
        base_name = filename[:-4] if filename.lower().endswith(".pdf") else filename
        counter = self.duplicate_tracker[base_name.lower()]
        if counter > 0:
            suffix_t = self.config.get("file_naming", {}).get("special_handling", {}).get("duplicate_suffix", "_{counter}")
            filename = f"{base_name}{suffix_t.format(counter=counter)}"
        self.duplicate_tracker[base_name.lower()] += 1
        return filename

    # ---------------------------
    # Single-file processing
    # ---------------------------
    # 工作线程只做"抽文本 + 调 AI + 生成目标文件名"，不碰磁盘上的文件；
    # 所有移动/改名都由主线程在 _apply_plan 里串行完成，并逐条写入 journal。
    # 这样既消除了多线程同时判断重名、同时改名的竞态，也保证失败时原文件不动。
    def process_single_file(
        self,
        file_path: str,
        service_name: str,
        start_page: int,
        end_page: int,
        output_dir: str,
        processing_mode: str,
        index_record: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        thread_name = threading.current_thread().name
        with self._stats_lock:
            self.stats["thread_stats"][thread_name] += 1

        result = {
            "file_path": file_path,
            "success": False,
            "new_filename": None,
            "error": None,
            "thread": thread_name,
            "timestamp": datetime.now(),
            "ai_info": None,
            "category": "unknown",
            "final_path": None,
            "stable_id": (index_record or {}).get("stable_id", ""),
            "ocr_decision_v4": (index_record or {}).get("ocr_decision_v4", ""),
            "current_bucket": (index_record or {}).get("current_bucket", ""),
            "dry_run": dry_run,
            "needs_ocr": False,
            "problem_reason": "",
            # 计划：由主线程落盘
            "plan_folder": None,
            "plan_filename": None,
            "ai_failed": False,
        }

        try:
            if self._abort.is_set():
                result["error"] = "已熔断：连续 AI 调用失败过多，本文件未处理，原文件未改动"
                result["ai_failed"] = True
                return result

            text = self.extract_text_from_pdf(file_path, start_page, end_page)

            if text == EXTRACT_ERROR:
                result["error"] = "PDF 无法打开或读取（可能损坏或加密），原文件未改动"
                return result

            # 无文字层：标记为需要 OCR
            if text == "NEEDS_OCR_PROCESSING":
                ocr_prefix = self.config.get("file_naming", {}).get("special_handling", {}).get("ocr_prefix", "[需要OCR]")
                original = os.path.basename(file_path)
                new_name = original if original.startswith(ocr_prefix) else f"{ocr_prefix}{original}"
                result["plan_folder"] = self.output_folders["problem"] if processing_mode == "category" else os.path.dirname(file_path)
                result["plan_filename"] = new_name
                result["success"] = True
                result["new_filename"] = new_name
                result["category"] = "problem"
                result["ai_info"] = {"type": "needs_ocr", "title": "OCR处理"}
                result["needs_ocr"] = True
                result["problem_reason"] = "needs_ocr_no_text_extracted"
                return result

            hint = str((index_record or {}).get("hint_title", "") or "")
            info = self.call_ai_service(text, service_name, hint)
            if not info:
                result["error"] = "AI分析失败，原文件未改动"
                result["ai_failed"] = True
                return result

            result["ai_info"] = info
            if info.get("is_problem_doc"):
                with self._stats_lock:
                    self.stats["problem_docs"] += 1
                result["problem_reason"] = "ai_missing_required_title"

            doc_type = info.get("type", "others")
            original_stem = os.path.splitext(os.path.basename(file_path))[0]
            new_stem = self.generate_filename(info, doc_type, original_stem)
            result["new_filename"] = new_stem

            if info.get("is_problem_doc"):
                base = os.path.basename(file_path)
                final_filename = base if base.startswith("[待处理]") else f"[待处理]{base}"
                result["category"] = "problem"
            else:
                final_filename = f"{new_stem}.pdf"
                result["category"] = "success"

            if processing_mode == "category":
                result["plan_folder"] = self.output_folders["problem" if info.get("is_problem_doc") else "success"]
            else:
                result["plan_folder"] = os.path.dirname(file_path)
            result["plan_filename"] = final_filename
            result["success"] = True
            return result

        except Exception as e:
            result["success"] = False
            result["error"] = str(e)
            return result

    # ---------------------------
    # Apply (main thread only)
    # ---------------------------
    def _reserve_target(self, source_path: str, folder: str, filename: str) -> str:
        """在 folder 中为 filename 找一个不与磁盘现有文件、也不与本次已预留目标冲突的路径。"""
        src_key = self._norm_path_key(source_path)
        stem, ext = os.path.splitext(filename)
        suffix_t = self.config.get("file_naming", {}).get("special_handling", {}).get("duplicate_suffix", "_{counter}")
        candidate = os.path.join(folder, filename)
        counter = 1
        while True:
            key = self._norm_path_key(candidate)
            if key == src_key:
                break  # 目标就是自己：无需改名
            if key not in self._reserved_targets and not os.path.exists(candidate):
                break
            candidate = os.path.join(folder, f"{stem}{suffix_t.format(counter=counter)}{ext}")
            counter += 1
        self._reserved_targets.add(self._norm_path_key(candidate))
        return candidate

    def _journal_write(self, record: Dict[str, Any]):
        if not self._journal_fh:
            return
        record = dict(record)
        record["time"] = datetime.now().isoformat(timespec="seconds")
        self._journal_fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._journal_fh.flush()
        try:
            os.fsync(self._journal_fh.fileno())
        except OSError:
            pass

    def _move_no_overwrite(self, src: str, dst: str):
        if self._norm_path_key(src) == self._norm_path_key(dst):
            return
        if os.path.exists(dst):
            # 只有在大小写不同的同一文件（Windows 不区分大小写）时才允许
            if not (os.path.normcase(os.path.abspath(src)) == os.path.normcase(os.path.abspath(dst))):
                raise FileExistsError(f"目标已存在，拒绝覆盖: {dst}")
        os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
        if os.path.dirname(os.path.abspath(src)) == os.path.dirname(os.path.abspath(dst)):
            os.rename(src, dst)
        else:
            shutil.move(src, dst)

    def _apply_plan(self, r: Dict[str, Any], dry_run: bool):
        """主线程串行执行：预留目标 → 写 intent → 移动 → 写 done。"""
        if not r.get("success") or not r.get("plan_folder") or not r.get("plan_filename"):
            return
        src = r["file_path"]
        dst = self._reserve_target(src, r["plan_folder"], r["plan_filename"])
        r["final_path"] = dst
        if dry_run or self._norm_path_key(src) == self._norm_path_key(dst):
            return
        self._journal_write({"op": "move", "state": "intent", "src": src, "dst": dst})
        try:
            self._move_no_overwrite(src, dst)
        except Exception as e:
            r["success"] = False
            r["error"] = f"移动失败，原文件未改动: {e}"
            r["final_path"] = None
            self._journal_write({"op": "move", "state": "failed", "src": src, "dst": dst, "error": str(e)})
            return
        self._journal_write({"op": "move", "state": "done", "src": src, "dst": dst})

    # ---------------------------
    # Batch processing
    # ---------------------------
    def process_files(
        self,
        input_dir: str,
        service_name: str,
        start_page: int,
        end_page: int,
        output_dir: str,
        processing_mode: str = "category",
        index_path: Optional[str] = None,
        manifest_path: Optional[str] = None,
        dry_run: bool = False,
        max_workers_override: Optional[int] = None,
        input_list_path: Optional[str] = None,
        journal_path: Optional[str] = None,
    ):
        self.stats["start_time"] = time.time()
        self.load_freeze_index(index_path)
        self._reserved_targets = set()
        self._abort.clear()

        if processing_mode == "category":
            print(f"{Fore.CYAN}📁 正在设置输出文件夹结构...{Style.RESET_ALL}")
            if dry_run:
                names = self.config.get("output_management", {}).get("subfolder_names", {})
                self.output_folders = {
                    "success": os.path.join(output_dir, names.get("success", "处理成功")),
                    "failed": os.path.join(output_dir, names.get("failed", "处理失败")),
                    "problem": os.path.join(output_dir, names.get("problem", "问题文件")),
                }
            else:
                self.output_folders = self.setup_output_folders(output_dir)
        else:
            print(f"{Fore.CYAN}🔄 原地重命名模式：保持文件原位置{Style.RESET_ALL}")
            self.output_folders = None

        listed_files = self.load_input_list(input_list_path)
        pdf_files = listed_files if listed_files is not None else self.find_pdf_files(input_dir)
        if not pdf_files:
            print(f"{Fore.YELLOW}📂 未找到PDF文件: {input_list_path or input_dir}{Style.RESET_ALL}")
            return

        perf = self.config.get("processing", {}).get("performance", {})
        configured_workers = int(perf.get("max_workers", 8))
        if max_workers_override is not None:
            configured_workers = int(max_workers_override)
        available_keys = len(self.api_managers[service_name].available_keys)
        max_workers = max(1, configured_workers)
        breaker = int(perf.get("max_consecutive_ai_failures", 5))

        if not dry_run:
            if not journal_path:
                Path(output_dir).mkdir(parents=True, exist_ok=True)
                journal_path = os.path.join(output_dir, f"renamer_journal_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl")
            Path(journal_path).parent.mkdir(parents=True, exist_ok=True)
            self._journal_fh = open(journal_path, "a", encoding="utf-8")
            self.journal_path = journal_path
        else:
            self._journal_fh = None
            self.journal_path = None

        print(f"\n{Fore.BLUE}{'='*60}{Style.RESET_ALL}")
        print(f"{Fore.BLUE}🚀 开始批量处理{Style.RESET_ALL}")
        print(f"📁 输入目录: {input_dir}")
        if input_list_path:
            print(f"📋 输入清单: {input_list_path}")
        print(f"📂 输出目录: {output_dir}")
        print(f"📄 文件数量: {len(pdf_files)}")
        print(f"📋 页面范围: {start_page}-{end_page}")
        print(f"🤖 AI服务: {service_name}")
        print(f"🧵 线程数: {max_workers} (配置:{configured_workers}, 密钥:{available_keys}; key轮询共享)")
        if index_path:
            print(f"🧾 冻结索引: {index_path} ({len(self.freeze_index_by_path)} 条路径)")
        if manifest_path:
            print(f"🧾 Manifest: {manifest_path}")
        if self.journal_path:
            print(f"🧾 Journal(可撤销): {self.journal_path}")
        if dry_run:
            print(f"{Fore.YELLOW}🧪 Dry-run: 只生成计划，不移动/重命名文件{Style.RESET_ALL}")
        print(f"{Fore.BLUE}{'='*60}{Style.RESET_ALL}")

        consecutive_ai_failures = 0
        try:
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="PDFWorker") as executor:
                futures = {
                    executor.submit(
                        self.process_single_file,
                        fp,
                        service_name,
                        start_page,
                        end_page,
                        output_dir,
                        processing_mode,
                        self.lookup_freeze_record(fp),
                        dry_run,
                    ): fp
                    for fp in pdf_files
                }

                bar = tqdm(
                    total=len(pdf_files),
                    desc="🔄 处理进度",
                    leave=True,
                    bar_format="{desc}: {percentage:3.0f}%|{bar}| {n_fmt}/{total_fmt} [{elapsed}<{remaining}]"
                )

                for future in as_completed(futures):
                    fp = futures[future]
                    self.stats["processed"] += 1
                    try:
                        r = future.result()
                    except Exception as e:
                        r = {"file_path": fp, "success": False, "error": str(e), "timestamp": datetime.now()}

                    # 失败（包括 AI 失败）一律不移动原文件
                    if r.get("success"):
                        self._apply_plan(r, dry_run)

                    if r.get("ai_failed"):
                        consecutive_ai_failures += 1
                        if breaker > 0 and consecutive_ai_failures >= breaker and not self._abort.is_set():
                            self._abort.set()
                            print(f"\n{Fore.RED}⛔ 连续 {consecutive_ai_failures} 次 AI 调用失败，已熔断：其余文件不再处理，原文件保持不动。"
                                  f"请检查网络、密钥或服务状态后重跑。{Style.RESET_ALL}")
                    elif r.get("success"):
                        consecutive_ai_failures = 0

                    self.processing_log.append(r)
                    if r.get("success"):
                        self.stats["successful"] += 1
                    else:
                        self.stats["failed"] += 1
                    if self.progress:
                        try:
                            self.progress(r)
                        except Exception:
                            pass  # 回调出错不影响处理
                    bar.update(1)

                bar.close()
        finally:
            if self._journal_fh:
                self._journal_fh.close()
                self._journal_fh = None

        gc.collect()
        self.write_manifest(manifest_path)
        self.show_statistics()

    def show_statistics(self):
        duration = time.time() - self.stats["start_time"] if self.stats["start_time"] else 0
        print(f"\n{Fore.CYAN}{'='*60}{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}📊 处理完成统计{Style.RESET_ALL}")
        print(f"{Fore.CYAN}{'='*60}{Style.RESET_ALL}")
        print(f"📄 处理文件: {self.stats['processed']}")
        print(f"{Fore.GREEN}✅ 成功: {self.stats['successful']}{Style.RESET_ALL}")
        print(f"{Fore.RED}❌ 失败: {self.stats['failed']}{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}⚠️ 问题文档: {self.stats['problem_docs']}{Style.RESET_ALL}")
        print(f"{Fore.MAGENTA}⏱️ 用时: {duration:.2f} 秒{Style.RESET_ALL}")
        print(f"{Fore.MAGENTA}🔄 API调用: {self.stats['api_calls']}{Style.RESET_ALL}")

        # 线程统计与资源
        if self.stats["thread_stats"]:
            print(f"{Fore.CYAN}🧵 线程分布:{Style.RESET_ALL}")
            for t, c in self.stats["thread_stats"].items():
                print(f"  {t}: {c} 个文件")

        mem = psutil.Process().memory_info().rss / 1024 / 1024
        cpu = psutil.cpu_percent()
        print(f"{Fore.YELLOW}💾 内存使用: {mem:.1f} MB{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}💻 CPU使用: {cpu:.1f}%{Style.RESET_ALL}")

        # API key/token统计（保留你原本的"key级统计"）[3]
        for svc, mgr in self.api_managers.items():
            ks = mgr.get_stats()
            ts = mgr.get_token_stats()
            if ks:
                print(f"{Fore.CYAN}🔑 {svc} 密钥调用统计:{Style.RESET_ALL}")
                for k, st in ks.items():
                    print(f"  {k}: {st['calls']} 次调用, {st['errors']} 次错误")
            if ts:
                total_tokens = sum(v["total_tokens"] for v in ts.values())
                if total_tokens:
                    print(f"{Fore.CYAN}💰 {svc} Token统计: {total_tokens:,} tokens{Style.RESET_ALL}")

        print(f"{Fore.CYAN}{'='*60}{Style.RESET_ALL}")

    # ---------------------------
    # Main interactive run
    # ---------------------------
    def run(self, input_dir: Optional[str] = None, output_dir: Optional[str] = None):
        try:
            if not input_dir:
                input_dir = input(f"{Fore.YELLOW}📁 请输入PDF文件目录路径: {Style.RESET_ALL}").strip().strip('"')
            if not input_dir or not os.path.exists(input_dir):
                print(f"{Fore.RED}❌ 目录不存在: {input_dir}{Style.RESET_ALL}")
                return 1

            service_name = self.select_ai_service()
            start_page, end_page = self.get_processing_pages()

            out_dir = output_dir or self.get_output_directory()
            mode = self.get_processing_mode()

            self.process_files(input_dir, service_name, start_page, end_page, out_dir, mode)

            print(f"\n{Fore.CYAN}🎯 处理完成!{Style.RESET_ALL}")
            return 0
        except KeyboardInterrupt:
            print(f"\n{Fore.YELLOW}⚠️ 用户中断{Style.RESET_ALL}")
            return 1
        except Exception as e:
            print(f"{Fore.RED}❌ 程序异常: {e}{Style.RESET_ALL}")
            return 1


class RenamerEngine:
    """对外引擎封装（供 hdt-renamer CLI 和 Agent 调用）"""

    def __init__(self, global_config: str, tool_config: str):
        self.app = DocumentRenamerEnhanced(global_config, tool_config)

    def run_interactive(self, input_dir: Optional[str] = None, output_dir: Optional[str] = None) -> int:
        return self.app.run(input_dir=input_dir, output_dir=output_dir)

    def _init_service(self, service_name: str):
        """Initialize APIKeyManager for a service without interactive prompts."""
        services = self.app.config["ai_services"]["services"]
        if service_name not in services:
            raise ValueError(f"Unknown service: {service_name}")
        cfg = services[service_name]
        if not cfg.get("enabled", False):
            raise ValueError(f"Service not enabled: {service_name}")
        self.app.api_managers[service_name] = APIKeyManager(cfg)

    def run(
        self,
        input_dir: str,
        output_dir: str,
        service: str,
        start_page: Optional[int] = None,
        end_page: Optional[int] = None,
        mode: str = "category",
        index_path: Optional[str] = None,
        input_list_path: Optional[str] = None,
        manifest_path: Optional[str] = None,
        dry_run: bool = False,
        max_workers: Optional[int] = None,
        journal_path: Optional[str] = None,
    ) -> dict:
        """Non-interactive batch run. Returns result dict."""
        import time as _time

        if not os.path.isdir(input_dir):
            return {"status": "error", "summary": {}, "data": {}, "errors": [{"file": input_dir, "error": "目录不存在"}]}

        self._init_service(service)

        extraction = self.app.config.get("processing", {}).get("extraction", {})
        sp = start_page if start_page is not None else int(extraction.get("start_page", 1))
        ep = end_page if end_page is not None else int(extraction.get("end_page", 10))

        if not dry_run:
            Path(output_dir).mkdir(parents=True, exist_ok=True)
        t0 = _time.time()
        self.app.process_files(
            input_dir,
            service,
            sp,
            ep,
            output_dir,
            mode,
            index_path=index_path,
            input_list_path=input_list_path,
            manifest_path=manifest_path,
            dry_run=dry_run,
            max_workers_override=max_workers,
            journal_path=journal_path,
        )
        duration = round(_time.time() - t0, 2)

        stats = self.app.stats
        status = "success" if stats["failed"] == 0 else ("partial" if stats["successful"] > 0 else "error")
        return {
            "status": status,
            "summary": {
                "total": stats["processed"],
                "successful": stats["successful"],
                "failed": stats["failed"],
                "skipped": stats["skipped"],
                "duration_seconds": duration,
                "dry_run": dry_run,
                "manifest": manifest_path or "",
                "index": index_path or "",
                "journal": self.app.journal_path or "",
                "aborted_by_circuit_breaker": self.app._abort.is_set(),
            },
            "data": {"log": self.app.processing_log},
            "errors": [
                {"file": r.get("file_path", ""), "error": r.get("error", "")}
                for r in self.app.processing_log if not r.get("success")
            ],
        }


def undo_from_journal(journal_path: str, dry_run: bool = False) -> dict:
    """按 journal 倒序撤销已完成的移动/改名：只在"新位置存在、旧位置空着"时才挪回，绝不覆盖。"""
    entries: List[Dict[str, Any]] = []
    with open(journal_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("op") == "move" and rec.get("state") == "done":
                entries.append(rec)

    restored, skipped, errors = [], [], []
    for rec in reversed(entries):
        src, dst = rec.get("src"), rec.get("dst")
        if not src or not dst:
            continue
        if not os.path.exists(dst):
            skipped.append({"file": dst, "reason": "新位置已不存在"})
            continue
        if os.path.exists(src):
            skipped.append({"file": src, "reason": "原位置已有文件，拒绝覆盖"})
            continue
        if dry_run:
            restored.append({"from": dst, "to": src})
            continue
        try:
            os.makedirs(os.path.dirname(src) or ".", exist_ok=True)
            shutil.move(dst, src)
            restored.append({"from": dst, "to": src})
        except Exception as e:
            errors.append({"file": dst, "error": str(e)})

    status = "error" if errors and not restored else ("partial" if errors or skipped else "success")
    return {
        "status": status,
        "summary": {"journal": journal_path, "restored": len(restored), "skipped": len(skipped),
                    "failed": len(errors), "dry_run": dry_run},
        "data": {"restored": restored, "skipped": skipped},
        "errors": errors,
    }
