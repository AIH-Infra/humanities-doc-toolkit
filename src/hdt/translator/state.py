# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""翻译状态文件 (.translator-state.yaml) 读写。

- 保存是原子的（先写临时文件再替换），翻译过程中每完成一批就保存一次；
- 段落按内容哈希定位：原文改动、行号漂移后用 ``resync`` 重新对应，
  未变的段落保留译文，变了的段落回到待译，找不到去处的旧译文进 ``orphans``，不会丢。
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

import yaml


def _hash(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# 状态常量
PENDING = "pending"
TRANSLATED = "translated"
REVIEW = "review"        # 已有译文，但自动质检发现问题，需人工看
POLISHED = "polished"    # 已经过润色（旧译文在 drafts 中）
APPROVED = "approved"    # 人工确认
FAILED = "failed"        # 多次重试仍无法得到可用译文

_PER_SEGMENT_MAPS = ("translations", "drafts", "qa", "errors")


class TranslatorState:
    """管理 .translator-state.yaml。"""

    def __init__(self, path: str | Path = ".translator-state.yaml"):
        self.path = Path(path)
        self.data: Dict[str, Any] = {}

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> Dict[str, Any]:
        if self.path.exists():
            self.data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        return self.data

    def save(self):
        self.data["updated"] = _now()
        text = yaml.dump(self.data, allow_unicode=True, sort_keys=False)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".translator-state.", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def init(self, source: str, output: str,
             source_lang: str, target_lang: str,
             segments: Dict[int, Dict], *,
             glossary: str = None, style: str = None,
             journal: str = None, threshold: int = 800) -> None:
        """从分段结果初始化状态文件。"""
        self.data = {
            "schema": 2,
            "source": source,
            "output": output,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "glossary": glossary,
            "style": style,
            "journal": journal,
            "threshold": threshold,
            "created": _now(),
            "updated": _now(),
            "segments": segments,
            "batches": {},
        }
        self.save()

    # ── 段落访问 ──

    def get_segment(self, seg_id: int) -> Dict:
        return self.data.get("segments", {}).get(seg_id, {})

    def set_segment_status(self, seg_id: int, status: str):
        segs = self.data.setdefault("segments", {})
        if seg_id in segs:
            segs[seg_id]["status"] = status
            segs[seg_id]["version"] = segs[seg_id].get("version", 0) + 1

    def set_translation(self, seg_id: int, text: str, *, status: str = TRANSLATED, qa: List[str] = None):
        self.data.setdefault("translations", {})[seg_id] = text
        if qa:
            self.data.setdefault("qa", {})[seg_id] = list(qa)
            status = REVIEW
        else:
            self.data.setdefault("qa", {}).pop(seg_id, None)
        self.data.setdefault("errors", {}).pop(seg_id, None)
        self.set_segment_status(seg_id, status)

    def set_error(self, seg_id: int, message: str, *, failed: bool = False):
        self.data.setdefault("errors", {})[seg_id] = message
        if failed:
            self.set_segment_status(seg_id, FAILED)

    def record_batch(self, batch_id: int, seg_ids: List[int], service: str, **extra):
        batches = self.data.setdefault("batches", {})
        batches[batch_id] = {"segments": seg_ids, "service": service, "timestamp": _now(), **extra}

    # ── 原文与状态对齐 ──

    def resync(self, units: Iterable[Tuple[Any, int]]) -> Dict[str, int]:
        """按当前原文重建段落表。``units`` 为 (ClassifiedLine, batch_id) 序列，顺序即段落顺序。

        同哈希的旧段落按出现顺序一一对应，保留状态与译文；新出现或改动过的段落置为待译；
        旧译文找不到对应段落的放进 ``orphans``。返回统计。
        """
        old_segs: Dict[int, Dict] = self.data.get("segments", {}) or {}
        old_maps = {name: dict(self.data.get(name, {}) or {}) for name in _PER_SEGMENT_MAPS}
        by_hash: Dict[str, List[int]] = {}
        for sid in sorted(old_segs):
            by_hash.setdefault(old_segs[sid].get("source_hash", ""), []).append(sid)

        new_segs: Dict[int, Dict] = {}
        new_maps: Dict[str, Dict[int, Any]] = {name: {} for name in _PER_SEGMENT_MAPS}
        used = set()
        kept = added = 0
        for new_sid, (cl, batch_id) in enumerate(units, 1):
            h = _hash(cl.text)
            candidates = by_hash.get(h) or []
            old_sid = candidates.pop(0) if candidates else None
            if old_sid is not None:
                used.add(old_sid)
                seg = dict(old_segs[old_sid])
                seg.update({"batch": batch_id, "line": cl.index, "type": cl.kind, "source_hash": h})
                for name in _PER_SEGMENT_MAPS:
                    if old_sid in old_maps[name]:
                        new_maps[name][new_sid] = old_maps[name][old_sid]
                kept += 1
            else:
                seg = {"status": PENDING, "batch": batch_id, "type": cl.kind,
                       "source_hash": h, "version": 0, "line": cl.index}
                added += 1
            new_segs[new_sid] = seg

        orphans = list(self.data.get("orphans", []) or [])
        dropped = 0
        for sid, seg in old_segs.items():
            if sid in used:
                continue
            dropped += 1
            if sid in old_maps["translations"]:
                orphans.append({"source_hash": seg.get("source_hash", ""),
                                "translation": old_maps["translations"][sid], "removed": _now()})

        self.data["segments"] = new_segs
        for name in _PER_SEGMENT_MAPS:
            self.data[name] = new_maps[name]
        if orphans:
            self.data["orphans"] = orphans
        self.data["schema"] = 2
        return {"kept": kept, "added": added, "dropped": dropped}

    def check_source_changes(self, seg_id: int, text: str) -> bool:
        """检查原文是否变化，若变化则降级状态。返回 True 表示有变化。"""
        seg = self.get_segment(seg_id)
        if not seg:
            return False
        new_hash = _hash(text)
        if seg.get("source_hash") != new_hash:
            if seg.get("status") == APPROVED:
                seg["status"] = TRANSLATED
            seg["source_hash"] = new_hash
            return True
        return False

    def summary(self) -> Dict[str, int]:
        """统计各状态段落数。"""
        counts: Dict[str, int] = {}
        for seg in self.data.get("segments", {}).values():
            s = seg.get("status", PENDING)
            counts[s] = counts.get(s, 0) + 1
        return counts
