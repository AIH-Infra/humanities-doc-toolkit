# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""统一任务入口：``run_job(spec, edition=..., ...)``。

个人版的命令行和服务版的 worker 最终都落到同一组引擎上；这里负责：
- 按版本约束检查工具、参数、路径、服务；
- 把版本的用量上限、并发上限注入引擎配置；
- 发事件（job.started / batch.done / file.done / job.finished）；
- 写运行清单 ``run_manifest.json``（服务版必写，个人版给了 job_dir 才写）。

目前接入的工具：translator（init/translate/polish/status/check/export）、renamer（run/undo）。
"""
from __future__ import annotations

import json
import traceback
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .edition import PERSONAL, Edition, PolicyError
from .events import EventSink, NullSink
from .manifest import RunManifest, write_json_atomic


@dataclass
class JobSpec:
    tool: str
    action: str
    params: Dict[str, Any] = field(default_factory=dict)
    job_id: str = ""

    def __post_init__(self):
        if not self.job_id:
            self.job_id = uuid.uuid4().hex[:12]

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "JobSpec":
        unknown = set(d) - {"tool", "action", "params", "job_id"}
        if unknown:
            raise PolicyError("任务描述含未知字段: " + ", ".join(sorted(unknown)))
        if not d.get("tool") or not d.get("action"):
            raise PolicyError("任务描述缺少 tool 或 action")
        return cls(tool=str(d["tool"]), action=str(d["action"]),
                   params=dict(d.get("params") or {}), job_id=str(d.get("job_id") or ""))

    @classmethod
    def load(cls, path: str | Path) -> "JobSpec":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def _tool_config(global_config: str, tool_config: Optional[str], name: str) -> Optional[str]:
    """工具配置：显式给出的优先；否则找 global.yaml 同目录的 <name>.yaml；都没有返回 None（用内置默认）。

    不能用相对当前目录的 "translator.yaml"：worker 在任务目录里启动，那里没有配置。
    """
    if tool_config:
        return tool_config
    candidate = Path(global_config).expanduser().resolve().parent / f"{name}.yaml"
    return str(candidate) if candidate.is_file() else None


# ── translator ──

_TR_ACTIONS = {"init", "translate", "polish", "status", "qa", "check", "export"}
_TR_PATHS = {"input": True, "output": False, "glossary": True, "style": True, "journal": False}
_TR_PLAIN = {"service", "batch", "segments", "mode", "format", "force", "workers",
             "source_lang", "target_lang", "threshold"}


def _run_translator(spec: JobSpec, edition: Edition, global_config: str, tool_config: Optional[str],
                    events: EventSink, manifest_cb: Callable[[RunManifest], None]) -> Dict[str, Any]:
    from ..translator.engine import TranslatorEngine
    from ..translator import polish as _polish, prompt_builder as _pb

    if spec.action not in _TR_ACTIONS:
        raise PolicyError(f"translator 不支持的动作: {spec.action}")
    p = dict(spec.params)
    unknown = set(p) - set(_TR_PATHS) - _TR_PLAIN
    if unknown:
        raise PolicyError("translator 未知参数: " + ", ".join(sorted(unknown)))
    if "input" not in p:
        raise PolicyError("translator 需要 input")
    kw: Dict[str, Any] = {}
    for key, must_exist in _TR_PATHS.items():
        if p.get(key):
            kw[key] = str(edition.resolve_path(p[key], must_exist=must_exist))
    for key in _TR_PLAIN:
        if p.get(key) is not None:
            kw[key] = p[key]
    if edition.max_workers and kw.get("workers"):
        kw["workers"] = min(int(kw["workers"]), edition.max_workers)

    engine = TranslatorEngine(global_config, _tool_config(global_config, tool_config, "translator"))
    tr = engine.config.setdefault("translator", {})
    if edition.max_job_tokens:
        cur = int(tr.get("max_job_tokens") or 0)
        tr["max_job_tokens"] = min(cur, edition.max_job_tokens) if cur else edition.max_job_tokens
    if edition.max_workers:
        tr["max_workers"] = min(int(tr.get("max_workers") or edition.max_workers), edition.max_workers)
    service = kw.get("service") or engine.config.get("ai_services", {}).get("active_service", "")
    edition.check_service(service)

    m = RunManifest(job_id=spec.job_id, tool=spec.tool, action=spec.action, edition=edition.name,
                    params=spec.params, config=engine.config,
                    service=service if spec.action in ("translate", "polish") else "")
    m.add_prompts({"translate.body": _pb._BODY_TEMPLATE, "translate.footnote": _pb._FOOTNOTE_TEMPLATE,
                   "polish": _polish._POLISH_TEMPLATE})
    m.add_inputs([kw["input"]] + [kw[k] for k in ("glossary", "style") if kw.get(k)])
    manifest_cb(m)

    kw["input_path"] = kw.pop("input")
    if "output" in kw:
        kw["output_path"] = kw.pop("output")
    kw["progress"] = lambda info: events.emit("batch.done", **info)
    return engine.run(action=spec.action, **kw)


# ── renamer ──

_RN_PATHS = {"input_dir": True, "output_dir": False, "index_path": True, "input_list_path": True,
             "manifest_path": False, "journal_path": False, "journal": True}
_RN_PLAIN = {"service", "mode", "start_page", "end_page", "dry_run", "max_workers"}


def _check_journal_paths(journal: Path, edition: Edition) -> None:
    """服务版撤销前核对 journal 里的每条路径都在工作区内，防止伪造 journal 把文件挪出去。"""
    with open(journal, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            for key in ("src", "dst"):
                if rec.get(key):
                    edition.resolve_path(rec[key])


def _run_renamer(spec: JobSpec, edition: Edition, global_config: str, tool_config: Optional[str],
                 events: EventSink, manifest_cb: Callable[[RunManifest], None],
                 job_dir: Optional[Path]) -> Dict[str, Any]:
    from ..renamer.engine import RenamerEngine, undo_from_journal

    p = dict(spec.params)
    unknown = set(p) - set(_RN_PATHS) - _RN_PLAIN
    if unknown:
        raise PolicyError("renamer 未知参数: " + ", ".join(sorted(unknown)))
    kw: Dict[str, Any] = {}
    for key, must_exist in _RN_PATHS.items():
        if p.get(key):
            kw[key] = str(edition.resolve_path(p[key], must_exist=must_exist))
    for key in _RN_PLAIN:
        if p.get(key) is not None:
            kw[key] = p[key]

    if spec.action == "undo":
        if "journal" not in kw:
            raise PolicyError("renamer undo 需要 journal")
        if edition.workspace is not None:
            _check_journal_paths(Path(kw["journal"]), edition)
        m = RunManifest(job_id=spec.job_id, tool=spec.tool, action=spec.action, edition=edition.name,
                        params=spec.params, config={})
        m.add_inputs([kw["journal"]])
        manifest_cb(m)
        return undo_from_journal(kw["journal"], dry_run=bool(kw.get("dry_run")))

    if spec.action != "run":
        raise PolicyError(f"renamer 不支持的动作: {spec.action}")
    for need in ("input_dir", "output_dir"):
        if need not in kw:
            raise PolicyError(f"renamer run 需要 {need}")
    if job_dir is not None and "journal_path" not in kw and not kw.get("dry_run"):
        kw["journal_path"] = str(job_dir / "renamer_journal.jsonl")
    if edition.max_workers:
        kw["max_workers"] = min(int(kw.get("max_workers") or edition.max_workers), edition.max_workers)

    rn_cfg = _tool_config(global_config, tool_config, "renamer")
    if rn_cfg is None:
        raise PolicyError("缺少 renamer 工具配置：请用 --tool-config 指定，或放在 global.yaml 同目录的 renamer.yaml")
    engine = RenamerEngine(global_config, rn_cfg)
    service = kw.get("service") or engine.app.config.get("ai_services", {}).get("active_service", "")
    if not service:
        raise PolicyError("renamer run 需要 service（或在配置中设置 active_service）")
    edition.check_service(service)
    kw["service"] = service

    m = RunManifest(job_id=spec.job_id, tool=spec.tool, action=spec.action, edition=edition.name,
                    params=spec.params, config=engine.app.config, service=service)
    m.add_inputs([kw["input_dir"]])
    manifest_cb(m)

    engine.app.progress = lambda r: events.emit(
        "file.done", file=r.get("file_path", ""), ok=bool(r.get("success")),
        final=r.get("final_path") or "", error=r.get("error", ""))
    result = engine.run(**kw)
    if result.get("status") == "success":
        result["status"] = "ok"
    result.get("summary", {}).pop("manifest", None)
    return result


# ── 入口 ──

def run_job(spec: JobSpec, *, edition: Edition = PERSONAL, global_config: str = "global.yaml",
            tool_config: Optional[str] = None, events: Optional[EventSink] = None,
            job_dir: Optional[str | Path] = None) -> Dict[str, Any]:
    """执行一个任务，返回结果字典（含 ``job_id``；写了清单时含 ``manifest``）。

    状态：ok / partial / error / rejected（违反版本约束，什么都没做）。
    """
    events = events or NullSink(spec.job_id)
    events.job_id = events.job_id or spec.job_id
    jd = Path(job_dir).resolve() if job_dir else None
    holder: Dict[str, RunManifest] = {}
    events.emit("job.started", tool=spec.tool, action=spec.action, edition=edition.name)

    try:
        edition.check_tool(spec.tool)
        edition.check_params(spec.params)
        if spec.tool == "translator":
            result = _run_translator(spec, edition, global_config, tool_config, events,
                                     lambda m: holder.setdefault("m", m))
        elif spec.tool == "renamer":
            result = _run_renamer(spec, edition, global_config, tool_config, events,
                                  lambda m: holder.setdefault("m", m), jd)
        else:
            raise PolicyError(f"尚未接入任务入口的工具: {spec.tool}")
    except PolicyError as exc:
        result = {"status": "rejected", "summary": {}, "errors": [{"error": str(exc)}]}
    except Exception as exc:  # 引擎意外错误：记录完整堆栈，任务标为 error
        result = {"status": "error", "summary": {},
                  "errors": [{"error": f"{type(exc).__name__}: {exc}", "traceback": traceback.format_exc()}]}

    result["job_id"] = spec.job_id
    m = holder.get("m")
    if m is not None:
        m.finish(result)
        summary = result.get("summary", {}) or {}
        m.add_outputs([summary.get(k) for k in ("output", "journal", "state") if summary.get(k)])
        if jd is not None:
            target = jd / "run_manifest.json"
            m.write(target)
            result["manifest"] = str(target)
        elif edition.require_manifest:  # 服务版没给任务目录：清单随结果返回，不往当前目录乱写
            result["manifest_data"] = m.data
    events.emit("job.finished" if result["status"] in ("ok", "partial") else "job.failed",
                status=result["status"], summary=result.get("summary", {}),
                errors=[e.get("error") for e in result.get("errors", [])][:5])
    if jd is not None:
        write_json_atomic(jd / "result.json", result)
    return result
