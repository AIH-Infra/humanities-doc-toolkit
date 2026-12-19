# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""EvaluatorEngine — main dispatcher for OCR / structure / semantic evaluation."""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from ..common.ai_client import AIClient
from ..config.loader import load_merged_config
from .loaders.loader import load_text, load_contexture_meta
from .alignment import align_by_pages
from .ocr.engine import OCREvalEngine
from .structure.engine import StructureEvalEngine
from .semantic.spot_check import spot_check_regions, spot_check_no_gt, spot_check_compare
from .report.json_report import generate_json_report
from .report.html_report import generate_html_report

log = logging.getLogger(__name__)


class EvaluatorEngine:
    """Unified evaluation engine supporting ground-truth, spot-check, and compare modes."""

    def __init__(self, global_cfg: str = "global.yaml", tool_cfg: str = "evaluator.yaml"):
        self.config = load_merged_config(global_cfg, tool_cfg)
        self._ai: Optional[AIClient] = None

    @property
    def ai_client(self) -> AIClient:
        if self._ai is None:
            svc_name = self.config.get("ai_services", {}).get("active_service", "")
            svc_cfg = self.config.get("ai_services", {}).get("services", {}).get(svc_name, {})
            self._ai = AIClient(svc_cfg, rate_limit_rpm=int(svc_cfg.get("rate_limit_rpm", 30)))
        return self._ai

    # ── Public API ──

    def evaluate(
        self,
        ground_truth: str,
        samples: List[str],
        modules: Optional[List[str]] = None,
        pages: Optional[Tuple[int, int]] = None,
        equiv_tables: Optional[List[str]] = None,
        semantic_sample_rate: Optional[float] = None,
        report_format: str = "both",
        report_dir: str = "./eval_reports",
    ) -> Dict[str, Any]:
        """Ground-truth mode: evaluate sample(s) against a ground truth file."""
        if len(samples) > 1:
            return self.compare(ground_truth, samples, modules, pages,
                                equiv_tables, semantic_sample_rate, report_format, report_dir)

        modules = modules or ["ocr", "structure"]
        gt_text, gt_meta = load_text(ground_truth)
        sa_text, sa_meta = load_text(samples[0])

        result: Dict[str, Any] = {"mode": "ground-truth", "gt_meta": gt_meta, "sample_meta": sa_meta}
        ctx_meta = load_contexture_meta(sa_text)
        if ctx_meta:
            result["contexture_meta"] = ctx_meta

        aligned = align_by_pages(gt_text, sa_text)

        if "ocr" in modules:
            cfg = dict(self.config)
            if equiv_tables:
                cfg.setdefault("equiv_tables", {})["enabled"] = equiv_tables
            ocr_engine = OCREvalEngine(cfg)
            result["ocr"] = ocr_engine.evaluate_pages(aligned)

        if "structure" in modules:
            struct_engine = StructureEvalEngine(self.config)
            result["structure"] = struct_engine.evaluate(sa_text, gt_text)

        # Semantic spot-check on high-error regions
        rate = semantic_sample_rate or self.config.get("semantic", {}).get("sample_rate", 0.1)
        threshold = self.config.get("semantic", {}).get("error_threshold", 0.15)
        if result.get("ocr"):
            high_err = [
                p for p in result["ocr"].get("pages", [])
                if p.get("status") == "evaluated" and p.get("cer", 0) > threshold
            ]
            if high_err:
                regions = [{"gt": a["gt"], "sample": a["sample"], **a}
                           for a in aligned if a.get("matched")]
                self._run_semantic(result, spot_check_regions, regions, rate)

        result["overall_score"], result["grade"] = self._compute_overall(result)
        self._generate_reports(result, report_format, report_dir)
        return result

    def spot_check(
        self,
        sample: str,
        semantic_sample_rate: Optional[float] = None,
        report_format: str = "both",
        report_dir: str = "./eval_reports",
    ) -> Dict[str, Any]:
        """Spot-check mode: no ground truth, format + structure + LLM readability."""
        sa_text, sa_meta = load_text(sample)
        result: Dict[str, Any] = {"mode": "spot-check", "sample_meta": sa_meta}

        struct_engine = StructureEvalEngine(self.config)
        result["structure"] = struct_engine.evaluate(sa_text)

        rate = semantic_sample_rate or self.config.get("semantic", {}).get("sample_rate", 0.1)
        paragraphs = [p.strip() for p in sa_text.split("\n\n") if p.strip()]
        if paragraphs:
            self._run_semantic(result, spot_check_no_gt, paragraphs, rate)

        result["overall_score"], result["grade"] = self._compute_overall(result)
        self._generate_reports(result, report_format, report_dir)
        return result

    def compare(
        self,
        ground_truth: str,
        samples: List[str],
        modules: Optional[List[str]] = None,
        pages: Optional[Tuple[int, int]] = None,
        equiv_tables: Optional[List[str]] = None,
        semantic_sample_rate: Optional[float] = None,
        report_format: str = "both",
        report_dir: str = "./eval_reports",
    ) -> Dict[str, Any]:
        """Compare mode: N samples vs ground truth + pairwise."""
        modules = modules or ["ocr", "structure"]
        gt_text, gt_meta = load_text(ground_truth)

        result: Dict[str, Any] = {"mode": "compare", "gt_meta": gt_meta, "compare": []}

        cfg = dict(self.config)
        if equiv_tables:
            cfg.setdefault("equiv_tables", {})["enabled"] = equiv_tables

        # Evaluate each sample against ground truth
        for path in samples:
            sa_text, sa_meta = load_text(path)
            entry: Dict[str, Any] = {"name": path, "sample_meta": sa_meta}
            aligned = align_by_pages(gt_text, sa_text)

            if "ocr" in modules:
                entry["ocr"] = OCREvalEngine(cfg).evaluate_pages(aligned)
            if "structure" in modules:
                entry["structure"] = StructureEvalEngine(cfg).evaluate(sa_text, gt_text)

            result["compare"].append(entry)

        # Pairwise diff + semantic spot-check on large divergences
        rate = semantic_sample_rate or self.config.get("semantic", {}).get("sample_rate", 0.1)
        diff_threshold = self.config.get("semantic", {}).get("diff_threshold", 0.20)
        diffs = self._find_pairwise_diffs(gt_text, samples, diff_threshold)
        if diffs:
            self._run_semantic(result, spot_check_compare, diffs, rate)

        result["overall_score"], result["grade"] = self._compute_overall(result)
        self._generate_reports(result, report_format, report_dir)
        return result

    # ── Internal helpers ──

    def _run_semantic(self, result: Dict[str, Any], check_fn, items, rate) -> None:
        """Run an LLM spot-check; without a usable AI service skip it instead of aborting the evaluation."""
        try:
            result["semantic"] = check_fn(self.ai_client, items, rate)
        except Exception as exc:  # no API key, network failure, ...
            result["semantic_skipped"] = f"{type(exc).__name__}: {exc}"

    def _compute_overall(self, result: Dict[str, Any]) -> Tuple[float, str]:
        weights = self.config.get("scoring", {}).get("overall_weights", {
            "ocr_score": 0.50, "structure_score": 0.40, "semantic_fidelity": 0.10,
        })
        grades_cfg = self.config.get("scoring", {}).get("grades", {
            "A": 0.95, "B": 0.85, "C": 0.70, "D": 0.50, "F": 0.0,
        })

        parts, total_w = [], 0.0
        if result.get("ocr"):
            w = weights.get("ocr_score", 0.5)
            parts.append(w * result["ocr"]["score"])
            total_w += w
        if result.get("structure"):
            w = weights.get("structure_score", 0.4)
            parts.append(w * result["structure"]["score"])
            total_w += w
        if result.get("semantic") and isinstance(result["semantic"], list):
            w = weights.get("semantic_fidelity", 0.1)
            avg = sum(c.get("score", 0) for c in result["semantic"]) / len(result["semantic"])
            parts.append(w * avg)
            total_w += w

        # For compare mode, average across samples
        if result.get("compare"):
            scores = []
            for entry in result["compare"]:
                s_parts, s_w = [], 0.0
                if entry.get("ocr"):
                    s_parts.append(0.6 * entry["ocr"]["score"]); s_w += 0.6
                if entry.get("structure"):
                    s_parts.append(0.4 * entry["structure"]["score"]); s_w += 0.4
                scores.append(sum(s_parts) / s_w if s_w else 0.0)
            if scores:
                overall = sum(scores) / len(scores)
                grade = self._score_to_grade(overall, grades_cfg)
                return round(overall, 4), grade

        overall = sum(parts) / total_w if total_w else 0.0
        grade = self._score_to_grade(overall, grades_cfg)
        return round(overall, 4), grade

    @staticmethod
    def _score_to_grade(score: float, grades: Dict[str, float]) -> str:
        for g in ("A", "B", "C", "D"):
            if score >= grades.get(g, 0):
                return g
        return "F"

    def _find_pairwise_diffs(
        self, gt_text: str, sample_paths: List[str], threshold: float,
    ) -> List[Dict[str, Any]]:
        """Find regions where samples diverge significantly from each other."""
        from .ocr.char_metrics import cer
        if len(sample_paths) < 2:
            return []

        texts = []
        for p in sample_paths:
            t, _ = load_text(p)
            texts.append(t)

        diffs = []
        # Compare consecutive pairs at paragraph level
        paras_list = [[p.strip() for p in t.split("\n\n") if p.strip()] for t in texts]
        max_len = max(len(pl) for pl in paras_list) if paras_list else 0

        for idx in range(min(max_len, 100)):
            outputs = [pl[idx] if idx < len(pl) else "" for pl in paras_list]
            # Check if any pair diverges above threshold
            divergent = False
            for i in range(len(outputs)):
                for j in range(i + 1, len(outputs)):
                    if outputs[i] and outputs[j] and cer(outputs[i], outputs[j]) > threshold:
                        divergent = True
                        break
                if divergent:
                    break
            if divergent:
                gt_paras = [p.strip() for p in gt_text.split("\n\n") if p.strip()]
                gt_para = gt_paras[idx] if idx < len(gt_paras) else ""
                diffs.append({"gt": gt_para, "outputs": outputs, "para_index": idx})

        return diffs[:20]

    def _generate_reports(self, result: Dict[str, Any], fmt: str, output_dir: str):
        if fmt in ("json", "both"):
            p = generate_json_report(result, output_dir)
            log.info("JSON report: %s", p)
        if fmt in ("html", "both"):
            p = generate_html_report(result, output_dir)
            log.info("HTML report: %s", p)

    # ── CLI-compatible interface ──

    def run(self, **kwargs) -> dict:
        """Unified run interface for CLI dispatch."""
        mode = kwargs.pop("mode", "ground-truth")
        if mode == "spot-check":
            return self.spot_check(**kwargs)
        elif mode == "compare":
            return self.compare(**kwargs)
        else:
            return self.evaluate(**kwargs)

    def run_interactive(self) -> int:
        """Interactive mode for CLI."""
        print("HDT Evaluator — 交互模式")
        print("1) Ground Truth 评估")
        print("2) Spot-Check 抽检")
        print("3) Multi-Compare 对比")
        choice = input("选择模式 (1-3): ").strip()

        if choice == "1":
            gt = input("底本文件路径: ").strip().strip('"')
            sample = input("样本文件路径: ").strip().strip('"')
            mods = input("评估模块 (ocr,structure): ").strip() or "ocr,structure"
            result = self.evaluate(gt, [sample], modules=mods.split(","))
        elif choice == "2":
            sample = input("样本文件路径: ").strip().strip('"')
            result = self.spot_check(sample)
        elif choice == "3":
            gt = input("底本文件路径: ").strip().strip('"')
            samples_str = input("样本文件路径 (空格分隔): ").strip()
            samples = [s.strip().strip('"') for s in samples_str.split() if s.strip()]
            mods = input("评估模块 (ocr,structure): ").strip() or "ocr,structure"
            result = self.compare(gt, samples, modules=mods.split(","))
        else:
            print("无效选择")
            return 1

        print(f"\n总分: {result.get('overall_score', 0)*100:.1f}%  等级: {result.get('grade', '?')}")
        return 0
