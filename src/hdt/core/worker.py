# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""服务版入口：``hdt-worker``。由 AIH-Infra 文献处理服务网关在任务工作区里拉起，一次跑一个任务。

    hdt-worker --job job.json --job-dir <任务目录> --workspace <任务工作区> \
               --global-config <部署方 global.yaml> [--tool-config ...] \
               [--allowed-services aih_gateway] [--max-job-tokens 2000000] [--max-workers 4]

产物（都在 --job-dir 下）：
    events.jsonl        事件流（逐行刷盘，调度器可 tail）
    run_manifest.json   运行清单
    result.json         结果
    worker.log          引擎的屏幕输出
退出码：0 ok，3 partial，1 error，2 rejected。标准输出最后一行是结果 JSON。
"""
from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

from .edition import service_edition
from .events import JsonlSink
from .jobs import JobSpec, run_job
from .edition import PolicyError

EXIT = {"ok": 0, "partial": 3, "error": 1, "rejected": 2}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hdt-worker", description="HDT 服务版任务执行器")
    p.add_argument("--job", required=True, help="任务描述 JSON：{tool, action, params, job_id}")
    p.add_argument("--job-dir", required=True, help="本任务的元数据目录（事件、清单、结果）")
    p.add_argument("--workspace", required=True, help="任务工作区：所有输入输出路径必须在其中")
    p.add_argument("--global-config", required=True)
    p.add_argument("--tool-config")
    p.add_argument("--allowed-services", default="", help="逗号分隔；留空不限")
    p.add_argument("--max-job-tokens", type=int, default=2_000_000)
    p.add_argument("--max-workers", type=int, default=4)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    job_dir = Path(args.job_dir).resolve()
    job_dir.mkdir(parents=True, exist_ok=True)
    try:
        spec = JobSpec.load(args.job)
    except (PolicyError, ValueError, OSError) as exc:
        result = {"status": "rejected", "errors": [{"error": f"任务描述无效: {exc}"}]}
        print(json.dumps(result, ensure_ascii=False))
        return EXIT["rejected"]

    edition = service_edition(
        args.workspace,
        allowed_services=[s for s in args.allowed_services.split(",") if s.strip()] or None,
        max_job_tokens=args.max_job_tokens,
        max_workers=args.max_workers,
    )
    sink = JsonlSink(job_dir / "events.jsonl", spec.job_id)
    real_stdout = sys.stdout
    try:
        with open(job_dir / "worker.log", "a", encoding="utf-8") as log, \
                contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            result = run_job(spec, edition=edition, global_config=args.global_config,
                             tool_config=args.tool_config, events=sink, job_dir=job_dir)
    finally:
        sink.close()
    print(json.dumps({k: result.get(k) for k in ("job_id", "status", "summary", "manifest")},
                     ensure_ascii=False, default=str), file=real_stdout)
    return EXIT.get(result.get("status"), 1)


if __name__ == "__main__":
    raise SystemExit(main())
