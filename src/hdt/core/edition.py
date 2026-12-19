# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""两个版本共用一套引擎，差别只在"运行约束"：

个人版（personal）
  - 本机一个人用：读本机 configs/global.yaml 里的密钥，状态文件放在文档旁边；
  - 允许交互菜单；路径不限；没有用量上限（自己的额度自己管）。

服务版（service）
  - AIH-Infra 上多人共用：由调度器（文献处理服务网关）派发任务，不交互；
  - 所有输入输出路径必须在该任务的工作区内，越界直接拒绝；
  - 模型只能走部署方配置的服务（通常是学院 New API 网关），任务参数不能指定别的端点或密钥；
  - 每个任务有 token 上限与并发上限；必须写运行清单和事件流。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, FrozenSet, Optional


class PolicyError(ValueError):
    """任务违反版本约束（路径越界、工具未开放、参数不允许等）。"""


@dataclass(frozen=True)
class Edition:
    name: str
    workspace: Optional[Path] = None
    interactive: bool = True
    allowed_tools: Optional[FrozenSet[str]] = None      # None = 不限
    allowed_services: Optional[FrozenSet[str]] = None   # None = 不限
    max_job_tokens: int = 0                              # 0 = 不限
    max_workers: int = 0                                 # 0 = 用配置
    require_manifest: bool = False
    forbidden_params: FrozenSet[str] = field(default_factory=frozenset)

    @property
    def is_service(self) -> bool:
        return self.name == "service"

    def check_tool(self, tool: str) -> None:
        if self.allowed_tools is not None and tool not in self.allowed_tools:
            raise PolicyError(f"本版本未开放工具: {tool}")

    def check_service(self, service: Optional[str]) -> None:
        if service and self.allowed_services is not None and service not in self.allowed_services:
            raise PolicyError(f"不允许使用的 AI 服务: {service}")

    def check_params(self, params: Dict) -> None:
        bad = sorted(k for k in params if k in self.forbidden_params)
        if bad:
            raise PolicyError("参数不允许在本版本中指定: " + ", ".join(bad))

    def resolve_path(self, value: str | Path, *, must_exist: bool = False) -> Path:
        """个人版：展开为绝对路径；服务版：相对路径以工作区为根，且结果必须落在工作区内。"""
        p = Path(value).expanduser()
        if self.workspace is not None:
            root = self.workspace.resolve()
            p = (root / p).resolve() if not p.is_absolute() else p.resolve()
            if p != root and root not in p.parents:
                raise PolicyError(f"路径不在任务工作区内: {value}")
        else:
            p = p.resolve()
        if must_exist and not p.exists():
            raise PolicyError(f"路径不存在: {value}")
        return p


PERSONAL = Edition(name="personal")

_SERVICE_TOOLS = frozenset({"translator", "renamer"})  # 已接入 run_job 的工具
_SERVICE_FORBIDDEN = frozenset({"global_config", "tool_config", "state_path", "api_key", "base_url"})


def service_edition(workspace: str | Path, *, allowed_services=None, max_job_tokens: int = 2_000_000,
                    max_workers: int = 4, allowed_tools=None) -> Edition:
    return Edition(
        name="service",
        workspace=Path(workspace).resolve(),
        interactive=False,
        allowed_tools=frozenset(allowed_tools) if allowed_tools else _SERVICE_TOOLS,
        allowed_services=frozenset(allowed_services) if allowed_services else None,
        max_job_tokens=int(max_job_tokens),
        max_workers=int(max_workers),
        require_manifest=True,
        forbidden_params=_SERVICE_FORBIDDEN,
    )
