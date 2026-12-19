# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""PDF OCR Quality Checker Engine."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Any
import shutil

try:
    try:
        import pymupdf as fitz  # PyMuPDF >= 1.24.3; avoids the deprecated 'fitz' alias warning
    except ImportError:
        import fitz  # older PyMuPDF
    HAS_FITZ = True
except ImportError:
    HAS_FITZ = False


class PDFQualityEngine:
    """检查 PDF OCR 质量和人工阅读痕迹。"""

    def __init__(self):
        if not HAS_FITZ:
            raise ImportError("需要安装 PyMuPDF: pip install PyMuPDF")

    def check_pdf(self, pdf_path: Path) -> Dict[str, Any]:
        """检查单个 PDF 文件的质量。"""
        result = {
            "file": str(pdf_path),
            "has_text": False,
            "text_density": 0.0,
            "has_annotations": False,
            "annotation_count": 0,
            "quality_issues": [],
            "quality_score": 0.0,
            "should_move": False
        }

        try:
            doc = fitz.open(pdf_path)
            total_chars = 0
            total_pages = len(doc)
            annot_count = 0
            digit_issues = 0

            # 检查前10页或全部页面
            check_pages = min(10, total_pages)

            for page_num in range(check_pages):
                page = doc[page_num]
                text = page.get_text()
                total_chars += len(text.strip())

                # 检查注释
                annots = page.annots()
                if annots:
                    for annot in annots:
                        annot_count += 1

                # 检查脚注和数字识别问题
                if text:
                    # 检查脚注标记识别（上标数字）
                    footnote_markers = re.findall(r'\d+', text)
                    # 检查是否缺少常见的脚注数字序列
                    if len(footnote_markers) < 5:  # 学术文献通常有较多脚注
                        digit_issues += 0.5

                    # 检查数字识别错误：连续的O或l可能是数字1或0
                    if re.search(r'[Ol]{3,}', text):
                        digit_issues += 1

                    # 检查脚注格式问题：缺少典型的脚注模式
                    if not re.search(r'[\[\(]?\d+[\]\)]?', text):
                        digit_issues += 0.5

            doc.close()

            # 计算文本密度
            result["has_text"] = total_chars > 100
            result["text_density"] = total_chars / check_pages if check_pages > 0 else 0
            result["has_annotations"] = annot_count > 0
            result["annotation_count"] = annot_count

            # 质量评估
            if not result["has_text"]:
                result["quality_issues"].append("无OCR文本层")

            if result["text_density"] < 200:
                result["quality_issues"].append("文本密度过低")

            if result["has_annotations"]:
                result["quality_issues"].append(f"包含{annot_count}个注释/高亮")

            if digit_issues > 0:
                result["quality_issues"].append("可能存在数字识别问题")

            # 计算质量分数 (0-100)
            score = 100.0
            if not result["has_text"]:
                score -= 50
            if result["text_density"] < 200:
                score -= 20
            if result["has_annotations"]:
                score -= 15
            if digit_issues > 0:
                score -= 15

            result["quality_score"] = max(0, score)
            result["should_move"] = score < 90  # 阈值90分

        except Exception as e:
            result["quality_issues"].append(f"检查失败: {str(e)}")
            result["should_move"] = True

        return result

    def scan_directory(self, input_dir: Path, output_dir: Path = None,
                       move_files: bool = False) -> Dict[str, Any]:
        """扫描目录中的所有 PDF 文件。"""
        input_path = Path(input_dir)
        if not input_path.exists():
            return {"status": "error", "message": "输入目录不存在"}

        pdf_files = list(input_path.rglob("*.pdf"))
        results = []
        problem_files = []

        for pdf_file in pdf_files:
            result = self.check_pdf(pdf_file)
            results.append(result)

            if result["should_move"]:
                problem_files.append(pdf_file)

        # 按分数分批移动问题文件
        moved_count = 0
        moved_85 = 0
        moved_below_85 = 0

        if move_files and output_dir:
            # 分类问题文件
            files_85 = [(r, pdf_files[i]) for i, r in enumerate(results)
                        if r["should_move"] and r["quality_score"] == 85]
            files_below_85 = [(r, pdf_files[i]) for i, r in enumerate(results)
                              if r["should_move"] and r["quality_score"] < 85]

            # 移动85分文件
            if files_85:
                dir_85 = Path(output_dir) / "轻微问题_85分"
                dir_85.mkdir(parents=True, exist_ok=True)
                for result, pdf_file in files_85:
                    try:
                        dest = dir_85 / pdf_file.name
                        counter = 1
                        while dest.exists():
                            dest = dir_85 / f"{pdf_file.stem}_{counter}{pdf_file.suffix}"
                            counter += 1
                        shutil.move(str(pdf_file), str(dest))
                        moved_85 += 1
                    except Exception as e:
                        print(f"移动失败 {pdf_file}: {e}")

            # 移动85分以下文件
            if files_below_85:
                dir_below = Path(output_dir) / "严重问题_70分以下"
                dir_below.mkdir(parents=True, exist_ok=True)
                for result, pdf_file in files_below_85:
                    try:
                        dest = dir_below / pdf_file.name
                        counter = 1
                        while dest.exists():
                            dest = dir_below / f"{pdf_file.stem}_{counter}{pdf_file.suffix}"
                            counter += 1
                        shutil.move(str(pdf_file), str(dest))
                        moved_below_85 += 1
                    except Exception as e:
                        print(f"移动失败 {pdf_file}: {e}")

            moved_count = moved_85 + moved_below_85

        return {
            "status": "success",
            "total_files": len(pdf_files),
            "problem_files": len(problem_files),
            "moved_files": moved_count,
            "moved_85": moved_85,
            "moved_below_85": moved_below_85,
            "results": results
        }
