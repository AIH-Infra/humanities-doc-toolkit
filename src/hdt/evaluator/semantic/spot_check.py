# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""LLM-based semantic spot-checking for evaluation quality."""
from __future__ import annotations

import random
from typing import Any, Dict, List

from ...common.ai_client import AIClient


SYSTEM_PROMPT = (
    "你是一位人文学科文献数字化质量评估专家。"
    "请根据提供的原文和OCR/提取结果，评估语义保真度。"
    "回答必须是JSON格式: {\"score\": 0.0-1.0, \"issues\": [\"...\"], \"summary\": \"...\"}"
)


def spot_check_regions(
    ai_client: AIClient,
    regions: List[Dict[str, Any]],
    sample_rate: float = 0.1,
    max_samples: int = 10,
) -> List[Dict[str, Any]]:
    """Semantic spot-check on a list of text regions (gt vs sample pairs)."""
    if not regions:
        return []

    n = max(1, min(max_samples, int(len(regions) * sample_rate)))
    selected = random.sample(regions, min(n, len(regions)))

    results = []
    for region in selected:
        r = _check_one(ai_client, region.get("gt", ""), region.get("sample", ""), region)
        results.append(r)
    return results


def spot_check_no_gt(
    ai_client: AIClient,
    paragraphs: List[str],
    sample_rate: float = 0.1,
    max_samples: int = 10,
) -> List[Dict[str, Any]]:
    """Spot-check without ground truth — evaluate readability/coherence."""
    if not paragraphs:
        return []

    n = max(1, min(max_samples, int(len(paragraphs) * sample_rate)))
    selected = random.sample(paragraphs, min(n, len(paragraphs)))

    results = []
    for para in selected:
        r = _check_readability(ai_client, para)
        results.append(r)
    return results


def spot_check_compare(
    ai_client: AIClient,
    diffs: List[Dict[str, Any]],
    sample_rate: float = 0.1,
    max_samples: int = 10,
) -> List[Dict[str, Any]]:
    """Compare mode: evaluate which output is more faithful where they differ."""
    if not diffs:
        return []

    n = max(1, min(max_samples, int(len(diffs) * sample_rate)))
    selected = random.sample(diffs, min(n, len(diffs)))

    results = []
    for diff in selected:
        r = _check_compare(ai_client, diff)
        results.append(r)
    return results


def _check_one(
    ai_client: AIClient, gt: str, sample: str, meta: Dict[str, Any],
) -> Dict[str, Any]:
    """Check semantic fidelity of one region against ground truth."""
    prompt = (
        f"## 原文（底本）\n{gt[:2000]}\n\n"
        f"## OCR/提取结果\n{sample[:2000]}\n\n"
        "请评估提取结果的语义保真度，关注：\n"
        "1. 关键术语/专有名词是否正确\n"
        "2. 语义是否完整保留\n"
        "3. 是否有严重的意义扭曲\n"
    )
    result = _call_llm(ai_client, prompt)
    result["region_meta"] = {k: v for k, v in meta.items() if k not in ("gt", "sample")}
    return result


def _check_readability(ai_client: AIClient, text: str) -> Dict[str, Any]:
    """Check readability/coherence without ground truth."""
    prompt = (
        f"## 待检文本\n{text[:2000]}\n\n"
        "请评估此段文本的可读性和连贯性：\n"
        "1. 是否存在明显的OCR乱码\n"
        "2. 语句是否通顺连贯\n"
        "3. 是否有缺字漏字导致语义不完整\n"
    )
    return _call_llm(ai_client, prompt)


def _check_compare(ai_client: AIClient, diff: Dict[str, Any]) -> Dict[str, Any]:
    """Compare two outputs against ground truth at a divergence point."""
    gt = diff.get("gt", "")
    parts = []
    if gt:
        parts.append(f"## 原文（底本）\n{gt[:1500]}")
    for i, output in enumerate(diff.get("outputs", [])):
        parts.append(f"## 输出 {i+1}\n{output[:1500]}")
    parts.append(
        "请比较各输出的语义保真度，指出哪份更准确，并说明原因。"
    )
    result = _call_llm(ai_client, "\n\n".join(parts))
    result["diff_meta"] = {k: v for k, v in diff.items() if k not in ("gt", "outputs")}
    return result


def _call_llm(ai_client: AIClient, prompt: str) -> Dict[str, Any]:
    """Call LLM and parse JSON response, with fallback."""
    import json
    raw = ai_client.chat(prompt, system=SYSTEM_PROMPT)
    if not raw:
        return {"score": 0.0, "issues": ["LLM调用失败"], "summary": "无法获取评估结果", "raw": None}
    try:
        parsed = json.loads(raw)
        return {
            "score": float(parsed.get("score", 0.0)),
            "issues": parsed.get("issues", []),
            "summary": parsed.get("summary", ""),
            "raw": raw,
        }
    except (json.JSONDecodeError, ValueError):
        return {"score": 0.5, "issues": [], "summary": raw[:500], "raw": raw}
