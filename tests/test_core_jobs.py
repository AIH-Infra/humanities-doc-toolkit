# -*- coding: utf-8 -*-
# SPDX-License-Identifier: AGPL-3.0-only
# Humanities Doc Toolkit (HDT) - Baireinhold / AIH-Infra
# See NOTICE for section 7 terms on AIH-Infra contributions and LICENSE-MIT for earlier MIT material.
"""共用内核：版本约束、任务入口、事件、运行清单、用量上限、服务版 worker。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from hdt.core import JobSpec, ListSink, PERSONAL, run_job, service_edition
from hdt.core import worker

from .fake_llm import FakeLLM
from .test_translator_robustness import DOC, prompt_of, reply_for


def write_configs(root: Path, llm: FakeLLM, *, threshold: int = 2048):
    g = {"ai_services": {"active_service": "fake", "services": {"fake": llm.service_cfg()}}}
    t = {"translator": {"threshold": threshold, "source_lang": "zh", "target_lang": "en"}}
    gp, tp = root / "global.yaml", root / "translator.yaml"
    gp.write_text(yaml.safe_dump(g, allow_unicode=True), encoding="utf-8")
    tp.write_text(yaml.safe_dump(t, allow_unicode=True), encoding="utf-8")
    return str(gp), str(tp)


def setup_ws(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "paper.md").write_text(DOC, encoding="utf-8")
    return ws


def test_service_rejects_paths_outside_workspace(tmp_path):
    ws = setup_ws(tmp_path)
    (tmp_path / "secret.md").write_text("x", encoding="utf-8")
    jd = tmp_path / "job"
    with FakeLLM(lambda req, i: "") as llm:
        g, t = write_configs(tmp_path, llm)
        for bad in ("../secret.md", str(tmp_path / "secret.md")):
            res = run_job(JobSpec("translator", "init", {"input": bad}),
                          edition=service_edition(ws), global_config=g, tool_config=t, job_dir=jd)
            assert res["status"] == "rejected" and "工作区" in res["errors"][0]["error"]
        assert not llm.requests
    assert not list(tmp_path.glob(".secret.md.*"))
    assert json.loads((jd / "result.json").read_text(encoding="utf-8"))["status"] == "rejected"


def test_service_rejects_forbidden_params_tools_and_services(tmp_path):
    ws = setup_ws(tmp_path)
    ed = service_edition(ws, allowed_services=["aih_gateway"])
    with FakeLLM(lambda req, i: "") as llm:
        g, t = write_configs(tmp_path, llm)
        r1 = run_job(JobSpec("translator", "translate", {"input": "paper.md", "base_url": "http://evil"}),
                     edition=ed, global_config=g, tool_config=t)
        r2 = run_job(JobSpec("classifier", "run", {}), edition=ed, global_config=g, tool_config=t)
        run_job(JobSpec("translator", "init", {"input": "paper.md"}), edition=ed, global_config=g, tool_config=t)
        r3 = run_job(JobSpec("translator", "translate", {"input": "paper.md"}),  # 默认服务 fake 不在白名单
                     edition=ed, global_config=g, tool_config=t)
        assert not llm.requests
    assert r1["status"] == "rejected" and "base_url" in r1["errors"][0]["error"]
    assert r2["status"] == "rejected"
    assert r3["status"] == "rejected" and "fake" in r3["errors"][0]["error"]


def test_translator_job_writes_events_and_manifest_without_secrets(tmp_path):
    ws = setup_ws(tmp_path)
    jd = tmp_path / "job"
    ed = service_edition(ws)
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        g, t = write_configs(tmp_path, llm)
        assert run_job(JobSpec("translator", "init", {"input": "paper.md"}), edition=ed,
                       global_config=g, tool_config=t)["status"] == "ok"
        sink = ListSink()
        res = run_job(JobSpec("translator", "translate", {"input": "paper.md"}, job_id="j1"),
                      edition=ed, global_config=g, tool_config=t, events=sink, job_dir=jd)
    assert res["status"] == "ok" and res["job_id"] == "j1"
    types = [e["type"] for e in sink.events]
    assert types[0] == "job.started" and types[-1] == "job.finished" and types.count("batch.done") == 2
    assert all(e["job"] == "j1" for e in sink.events)

    raw = (jd / "run_manifest.json").read_text(encoding="utf-8")
    assert "sk-test-1" not in raw
    m = json.loads(raw)
    assert m["model"] == "fake-model" and m["edition"] == "service" and m["status"] == "ok"
    assert m["usage"]["total_tokens"] == 30
    assert set(m["prompt_fingerprints"]) == {"translate.body", "translate.footnote", "polish"}
    assert m["inputs"][0]["sha256"] and m["inputs"][0]["path"].endswith("paper.md")


def test_job_token_budget_stops_early_and_keeps_rest_pending(tmp_path):
    ws = setup_ws(tmp_path)
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        g, t = write_configs(tmp_path, llm, threshold=12)  # 每段一批
        ed = service_edition(ws, max_job_tokens=10)
        run_job(JobSpec("translator", "init", {"input": "paper.md"}), edition=ed, global_config=g, tool_config=t)
        res = run_job(JobSpec("translator", "translate", {"input": "paper.md"}),
                      edition=ed, global_config=g, tool_config=t)
        calls = len(llm.requests)
    assert res["status"] == "partial" and res["summary"]["budget_exhausted"]["limit"] == 10
    assert calls == 1
    st = run_job(JobSpec("translator", "status", {"input": "paper.md"}), edition=ed, global_config=g, tool_config=t)
    assert st["summary"]["translated"] == 1 and st["summary"]["pending"] == 4


def test_personal_edition_allows_any_path_and_writes_no_manifest(tmp_path, monkeypatch):
    doc = tmp_path / "elsewhere" / "paper.md"
    doc.parent.mkdir()
    doc.write_text(DOC, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        g, t = write_configs(tmp_path, llm)
        res = run_job(JobSpec("translator", "init", {"input": str(doc)}), edition=PERSONAL,
                      global_config=g, tool_config=t)
    assert res["status"] == "ok" and "manifest" not in res
    assert not (tmp_path / "run_manifest.json").exists()


def test_renamer_undo_rejects_journal_pointing_outside_workspace(tmp_path):
    ws = setup_ws(tmp_path)
    journal = ws / "j.jsonl"
    journal.write_text(json.dumps({"op": "move", "state": "done", "src": str(tmp_path / "outside.pdf"),
                                   "dst": str(ws / "a.pdf")}) + "\n", encoding="utf-8")
    res = run_job(JobSpec("renamer", "undo", {"journal": "j.jsonl"}), edition=service_edition(ws))
    assert res["status"] == "rejected" and "工作区" in res["errors"][0]["error"]


def test_worker_cli_end_to_end(tmp_path, capsys):
    ws = setup_ws(tmp_path)
    jd = tmp_path / "job"
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        g, t = write_configs(tmp_path, llm)
        for action, code in (("init", 0), ("translate", 0)):
            job = tmp_path / f"{action}.json"
            job.write_text(json.dumps({"tool": "translator", "action": action, "params": {"input": "paper.md"}}),
                           encoding="utf-8")
            rc = worker.main(["--job", str(job), "--job-dir", str(jd / action), "--workspace", str(ws),
                              "--global-config", g, "--tool-config", t])
            assert rc == code
    last = capsys.readouterr().out.strip().splitlines()[-1]
    out = json.loads(last)
    assert out["status"] == "ok" and out["summary"]["translated"] == 5
    events = [json.loads(x) for x in (jd / "translate" / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert events[-1]["type"] == "job.finished"
    assert (jd / "translate" / "run_manifest.json").exists() and (jd / "translate" / "result.json").exists()

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"tool": "translator", "action": "init", "params": {"input": "paper.md"},
                               "global_config": "x"}), encoding="utf-8")
    assert worker.main(["--job", str(bad), "--job-dir", str(jd / "bad"), "--workspace", str(ws),
                        "--global-config", g]) == 2


def test_worker_without_tool_config_uses_defaults(tmp_path, monkeypatch, capsys):
    """实测发现：不给 --tool-config 时 worker 去当前目录找 translator.yaml 而失败。"""
    ws = setup_ws(tmp_path)
    cfg_dir = tmp_path / "deploy"
    cfg_dir.mkdir()
    monkeypatch.chdir(ws)  # 当前目录里没有任何配置
    with FakeLLM(lambda req, i: reply_for(prompt_of(req))) as llm:
        g, _ = write_configs(cfg_dir, llm)
        (cfg_dir / "translator.yaml").unlink()  # 同目录也没有 translator.yaml：用内置默认
        for action in ("init", "translate"):
            job = tmp_path / f"{action}.json"
            job.write_text(json.dumps({"tool": "translator", "action": action,
                                       "params": {"input": "paper.md", "source_lang": "zh", "target_lang": "en"}
                                       if action == "init" else {"input": "paper.md"}}), encoding="utf-8")
            assert worker.main(["--job", str(job), "--job-dir", str(tmp_path / "jobs" / action),
                                "--workspace", str(ws), "--global-config", g]) == 0
    rn = run_job(JobSpec("renamer", "run", {"input_dir": ".", "output_dir": "out"}),
                 edition=service_edition(ws), global_config=g)
    assert rn["status"] == "rejected" and "renamer" in rn["errors"][0]["error"]
