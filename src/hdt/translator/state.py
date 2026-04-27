# -*- coding: utf-8 -*-
"""翻译状态文件 (.translator-state.yaml) 读写。"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml


def _hash(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()[:8]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# 状态常量
PENDING = "pending"
TRANSLATED = "translated"
REVIEW = "review"
APPROVED = "approved"


class TranslatorState:
    """管理 .translator-state.yaml。"""

    def __init__(self, path: str | Path = ".translator-state.yaml"):
        self.path = Path(path)
        self.data: Dict[str, Any] = {}

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> Dict[str, Any]:
        if self.path.exists():
            self.data = yaml.safe_load(
                self.path.read_text(encoding="utf-8")
            ) or {}
        return self.data

    def save(self):
        self.data["updated"] = _now()
        self.path.write_text(
            yaml.dump(self.data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def init(self, source: str, output: str,
             source_lang: str, target_lang: str,
             segments: Dict[int, Dict], *,
             glossary: str = None, style: str = None,
             journal: str = None, threshold: int = 800) -> None:
        """从分段结果初始化状态文件。"""
        self.data = {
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

    def get_segment(self, seg_id: int) -> Dict:
        return self.data.get("segments", {}).get(seg_id, {})

    def set_segment_status(self, seg_id: int, status: str):
        segs = self.data.setdefault("segments", {})
        if seg_id in segs:
            segs[seg_id]["status"] = status
            segs[seg_id]["version"] = segs[seg_id].get("version", 0) + 1

    def record_batch(self, batch_id: int, seg_ids: List[int],
                     service: str):
        batches = self.data.setdefault("batches", {})
        batches[batch_id] = {
            "segments": seg_ids,
            "service": service,
            "timestamp": _now(),
        }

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
