# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""HDT 共用内核：版本约束（个人版 / 服务版）、任务入口、事件、运行清单。"""
from .edition import PERSONAL, Edition, PolicyError, service_edition
from .events import EventSink, JsonlSink, ListSink, NullSink
from .jobs import JobSpec, run_job
from .manifest import RunManifest, redact

__all__ = [
    "PERSONAL", "Edition", "PolicyError", "service_edition",
    "EventSink", "JsonlSink", "ListSink", "NullSink",
    "JobSpec", "run_job", "RunManifest", "redact",
]
