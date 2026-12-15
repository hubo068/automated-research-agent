from __future__ import annotations

import argparse
import base64
import binascii
import copy
import errno
import hashlib
import json
import math
import os
import posixpath
import re
import shutil
import socket
import sqlite3
import stat
import tempfile
import threading
import time
import webbrowser
from datetime import datetime, timedelta, timezone
from html import escape
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from auth import SESSION_SECONDS, AuthError, PlatformAuth
from baseline_reproduction import reproduce_baseline, validate_baseline_code, validate_experiment_baseline
from connections import ConnectionMonitor, check_ai
from evaluation import evaluate, literature_rows, metric_specs
from experiment_plan import STAGES, preflight_execution_plan, suggest_execution_mode, validate_execution_plan
import experiment_repair as repair
import experiment_protocol as protocol
import experiment_dependencies as dependencies
import model_recommendations
import guided_research
from github_client import GitHubClient
from github_datasets import discover_datasets, is_github_explanatory_media_source, is_github_non_dataset_source
from gpu_resources import GPU_WAITING, list_remote_gpus, normalize_gpu_uuid
from guided_research import (DECISION_CHAT_HISTORY_LIMIT, DECISION_CHAT_MESSAGE_LIMIT, MAX_RELATED_PAPERS, _decision_search_root,
                             _experiment_attempt_logs, _usable_analysis, analyse_paper,
                             analyze_experiment_results, collect_paper, decision_file_search_roots,
                             decision_media_search_roots, discover_related_papers, discuss_research_task,
                             experiment_assessment, experiment_decision_context, experiment_result, generate_experiment,
                             plan_experiment_resources, prepare_papers, propose_directions, research_conversation_context)
from model_assets import model_requirements, repo_id
from model_transfer import mirror_url
from guided_runner import (prepare_guided_models, ASSET_PREPARATION_PHASE, DATASET_PREPARATION_PHASE, DatasetPreparationError,
                           ExecutionPlanError, GuidedRunError, prepare_guided_datasets, prepare_guided_resources,
                           delete_guided_project, execution_resource_inputs, prepare_route_media,
                           probe_conda_environments, probe_disk_space,
                           probe_environment, run_generated,
                           search_remote_files, validate_datasets, validate_design)
from integration_control import IntegrationControl, WorkspaceInUse, workspace_lease
from journal import lookup_journal
import paper_reproduction as reproduction
from reproduction_evidence import analyse_materials, collect_materials
from reproduction_execution import execute_trials, prepare_inputs, repository_paths, validate_adapter
from research import ModelDeadlineError, ModelRequestError, generate_draft, generate_plan, summarize_task, uses_high_reasoning
from research_logs import RECENT_LOGS, ResearchLogs
from resource_discovery import (RESOURCE_PHASE, blocked_resource_kinds, discover_catalog, is_pinned_ovo_media,
                                resolve_requirements, resolve_route_media)
from resource_requirements import RESOURCE_BLOCKER_LIMIT, parse_resource_blocker
from researchers import AUTHOR_PROFILE_FIELDS, author_profile, author_selection, new_researcher
from runner import STOPPED, run_experiment
from submission import build_submission
from windows_credentials import CredentialStore, CredentialStoreError


ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
DEFAULT_PORT = 8791
DEFAULT_DATA_PREPARATION_HOURS = 6
MAX_DATA_PREPARATION_HOURS = 168
DEFAULTS = {
    "aiBaseUrl": "", "aiModel": "", "remoteHost": "", "remotePort": 22,
    "remoteUser": "", "codeDir": "", "assetRoot": "", "remotePython": "", "maxParallel": 2, "allowedGpuUuids": [],
    "dataPreparationBudgetHours": DEFAULT_DATA_PREPARATION_HOURS,
    "modelAutoDownload": True, "modelMirror": "",
}
SECRETS = ("apiKey", "remotePassword", "githubToken")
AI_FIELDS = ("aiBaseUrl", "aiModel")
LEGACY_AI_SERVICE_ID = "0" * 32
AI_SERVICE_LIMIT = 12
REMOTE_TARGET_FIELDS = ("remoteHost", "remotePort", "remoteUser", "codeDir")
GPU_TARGET_FIELDS = ("remoteHost", "remotePort", "remoteUser")
GPU_RECHECK_SECONDS = 8
ACTIVE = {"planning", "running"}
FINISHED = {"completed", "failed", "stopped"}
GUIDED_RECOVERABLE = {"literature_error": "literature", "design_error": "design"}
PRE_DEPLOYMENT_STAGES = {"literature", "data", "baseline", "baseline_review", "design", "protocol_review", "candidate_review", "choose"}
WORKFLOW_PREPARED_FIELDS = ("preparedDatasets", "preparedResources", "preparedModels", "preparedModelRevisions",
                            "datasetPreparationSeconds", "workflowDataScope")
WORKFLOW_EXECUTION_RESOURCES = {"baseline", "code", "model", "generator", "scorer"}
AUTO_RETRY_LIMIT = 15
DATASET_LOOKUP_LIMIT = 3
DATASET_REFRESH_INTERVAL = 20
PAPER_PUBLIC_FIELDS = ("id", "title", "url", "filename", "status", "message")
TASK_REQUEST_LIMIT = 24 * 1024 * 1024
TASK_ID = re.compile(r"[a-f0-9]{32}\Z")
CONDA_INVENTORY_FIELDS = ("condaEnvironments", "condaInventoryPartial", "condaCheckedAt")
LEGACY_BLOCKER_PREFIX = "Experiment blocked:"
EXECUTION_STEP_LABELS = {"freeze": "冻结评测清单", "run": "运行生成实验", "report": "生成评测报告"}
EXECUTION_STEP_STATES = {"running": "运行中", "completed": "已完成", "reused": "已复用", "failed": "失败"}
RESEARCH_CHAT_COMMANDS = {
    "查看进度": "status", "当前进度": "status", "现在进度": "status",
    "停止任务": "stop", "停止实验": "stop", "停止当前任务": "stop", "停止当前操作": "stop",
    "继续当前步骤": "resume", "继续任务": "resume",
    "运行实验": "run_experiment", "开始实验": "run_experiment", "开始运行实验": "run_experiment",
    "开始文献方法重现": "start_baseline", "重试文献方法重现": "start_baseline",
    "直接实现新方法": "skip_baseline", "跳过文献重现": "skip_baseline",
    "重新生成新方法代码": "regenerate_candidate", "自动准备并继续": "prepare_resources",
    "重新规划依赖并继续": "prepare_resources",
}
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
}


def _load_app_version():
    try:
        version = (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        return "开发版"
    return version if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?:（[1-9][0-9]*）)?", version) else "开发版"


APP_VERSION = _load_app_version()


def _release_notes_html():
    try:
        releases = json.loads((ROOT / "CHANGELOG.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        releases = []
    sections = []
    for release in releases if isinstance(releases, list) else []:
        if not isinstance(release, dict) or not isinstance(version := release.get("version"), str):
            continue
        changes = release.get("changes")
        if not isinstance(changes, list):
            continue
        items = "".join(f"<li>{escape(change)}</li>" for change in changes if isinstance(change, str) and change.strip())
        if items:
            current = '<span class="release-current">当前版本</span>' if version == APP_VERSION else ""
            sections.append(f'<section class="release-entry"><h3>{escape(version)}{current}</h3><ul>{items}</ul></section>')
    return "".join(sections) or '<p class="short-info">暂未提供更新记录。</p>'


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class InputError(ValueError):
    pass


def string_field(body, key, limit, required=False):
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        raise InputError(f"{key} 必须是长度不超过 {limit} 的文本。")
    value = value.strip()
    if required and not value:
        raise InputError(f"请填写 {key}。")
    return value


def _asset_root(value):
    path = _decision_search_root(value)
    if not path:
        return ""
    try:
        path.encode("utf-8")
    except UnicodeError:
        return ""
    return path


def connection_secret(body, key, clear, previous):
    if body.get(clear) is True:
        return ""
    value = body.get(key, "")
    if not isinstance(value, str) or len(value) > 4096 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise InputError("密钥或口令格式无效。")
    return (value.strip() if key == "apiKey" else value) or previous


def github_token(body, previous):
    clear = body.get("clearGithubToken", False)
    if type(clear) is not bool or (clear and body.get("githubToken")):
        raise InputError("请在更换与清除 GitHub Token 中选择一项。")
    if clear:
        return ""
    token = connection_secret(body, "githubToken", "clearGithubToken", "").strip()
    if token and not re.fullmatch(r"[a-zA-Z0-9_.-]{8,4096}", token):
        raise InputError("GitHub Token 格式无效，请只填写令牌，不含 Bearer 前缀或空格。")
    return token or previous


def ai_endpoint(value):
    if not value:
        return None
    try:
        url = urlsplit(value)
        if (url.scheme in {"https", "http"} and url.hostname and url.port != 0
                and "@" not in url.netloc and not url.query and not url.fragment
                and "\\" not in value and not any(char.isspace() or ord(char) < 32 for char in value)):
            return url.scheme, url.hostname, url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        pass
    raise InputError("AI 服务地址应填写 HTTP(S) API 地址，密钥填写到独立字段。")


def number_field(value, label, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (float, int)) or abs(value) > 1e30 or not math.isfinite(value):
        raise InputError(f"{label} 必须是数字。")
    if not minimum <= value <= maximum:
        raise InputError(f"{label} 应在 {minimum} 至 {maximum} 之间。")
    return value


PROFILE_FIELDS = {
    "baseline": 8000, "dataset": 8000, "protocol": 8000, "hypotheses": 8000, "constraints": 8000,
    "authors": 2000, "affiliations": 3000, "correspondingEmail": 320, "availability": 8000,
    "ethics": 4000, "funding": 4000, "conflicts": 4000, "figureNotes": 8000, "titleEnglish": 350,
}


def research_profile(body):
    if not isinstance(body, dict):
        raise InputError("研究资料格式无效。")
    return {key: string_field(body, key, limit) for key, limit in PROFILE_FIELDS.items() if key in body}


def new_journal(body):
    if isinstance(body, str):
        body = {"name": body}
    if not isinstance(body, dict):
        raise InputError("目标期刊格式无效。")
    return {
        "name": string_field(body, "name", 240), "officialUrl": string_field(body, "officialUrl", 2000),
        "articleType": string_field(body, "articleType", 160), "status": "unlooked", "title": "",
        "sourceUrl": "", "templateUrls": [], "checkedAt": "", "requirements": [], "message": "",
    }


def stale_journal(journal):
    if journal.get("status") != "verified":
        return False
    try:
        checked = datetime.fromisoformat(journal.get("checkedAt", "").replace("Z", "+00:00"))
        return checked.tzinfo is None or datetime.now(timezone.utc) - checked > timedelta(days=1)
    except (AttributeError, ValueError):
        return True


def cleaned_rows(validator, rows):
    try:
        return validator(rows)
    except ValueError as error:
        raise InputError(str(error)) from error


def task_evaluation(body, default_specs=None):
    mode = body.get("evaluationMode", "open" if body.get("guided") is True else "metrics")
    if mode not in ("metrics", "open", "literature"):
        raise InputError("评估方式无效。")
    specs = cleaned_rows(metric_specs, body.get("metricSpecs", default_specs or [])) if mode == "metrics" else []
    if mode == "metrics" and not specs:
        mode = "open"
    first = specs[0] if specs else {}
    return {
        "evaluationMode": mode, "metricSpecs": specs,
        "metric": first.get("name", ""), "metricDirection": first.get("direction", "max"), "target": first.get("target"),
        "literatureBenchmarks": cleaned_rows(literature_rows, body.get("literatureBenchmarks", [])),
    }


def new_task(body):
    guided = body.get("guided") is True
    mode = body.get("mode", "demo")
    direction = body.get("metricDirection", "max")
    if mode not in ("demo", "local", "ssh") or direction not in ("max", "min"):
        raise InputError("研究模式或指标方向无效。")
    target = body.get("target")
    if target not in (None, ""):
        target = number_field(target, "目标值", -1e15, 1e15)
    else:
        target = None
    metric_name = string_field(body, "metric", 100) or "score"
    evaluation = task_evaluation(body, [{"name": metric_name, "direction": direction, "target": target}])
    now = timestamp()
    return {
        "id": uuid4().hex,
        "title": string_field(body, "title", 180, True),
        "goal": string_field(body, "goal", 12000, True),
        "references": string_field(body, "references", 16000),
        "context": string_field(body, "context", 40000),
        **evaluation,
        "journal": new_journal(body.get("journal", {})), "profile": research_profile(body.get("profile", {})), "package": None,
        "authors": [], "correspondingResearcherId": "",
        "budgetMinutes": number_field(body.get("budgetMinutes", 15), "分钟预算", 0.1, 10080),
        "mode": mode, "command": string_field(body, "command", 10000,
                                                mode != "demo" and not guided and body.get("workflow") != "reproduction"),
        "template": string_field(body, "template", 40000),
        "status": "queued", "phase": "等待执行", "progress": 0, "summary": "任务已进入实验队列。",
        "logs": [], "metrics": [], "plan": [], "decision": None, "draft": "",
        "createdAt": now, "updatedAt": now, "archivedAt": "", "attempt": 0, "bestMetric": None, "attemptBestMetric": None,
        "activeSeconds": 0, "nextVariant": "primary",
    }


def log(task, message, level="info"):
    remember_log(task, {"time": timestamp(), "level": level, "message": str(message)})


def remember_log(task, entry):
    task["logs"].append(dict(entry, message=entry["message"][:3000]))
    del task["logs"][:-RECENT_LOGS]


def guided_resume_stage(task):
    guided = task.get("guided") or {}
    stage = guided.get("stage")
    if task["status"] == "guided_error":
        return GUIDED_RECOVERABLE.get(stage)
    if task["status"] != "stopped" or stage != "finished":
        return None
    if guided.get("resumeStage") in PRE_DEPLOYMENT_STAGES:
        return guided["resumeStage"]
    # Older versions marked every stopped task as finished, including stops before any deployment.
    if not guided.get("selectedDirectionId") and guided.get("papers"):
        return "choose" if guided.get("directions") else "literature"
    if guided.get("selectedDirectionId") and guided.get("target") and not guided.get("design") and not guided.get("remotePath"):
        return "design"
    return None


def gpu_uuid(value):
    uuid = normalize_gpu_uuid(value)
    if uuid is None:
        raise InputError("请选择服务器清单中的 GPU。")
    return uuid


def gpu_request(body, allowed):
    value = body.get("gpuRequest", {})
    if not isinstance(value, dict) or value.get("mode", "auto") not in ("auto", "specific", "cpu"):
        raise InputError("请选择自动使用一张 GPU、指定 GPU 或仅用 CPU。")
    mode = value.get("mode", "auto")
    selected = gpu_uuid(value.get("uuid")) if mode == "specific" else ""
    if selected and selected not in allowed:
        raise InputError("指定的 GPU 不在此服务器允许使用的列表中。")
    return {"mode": mode, "uuid": selected}


def guided_model_environment(environment, request=None, allowed=()):
    private = {"pythonExecutable", "pythonPrefix", "diskSpace", "diskCheckedAt", *CONDA_INVENTORY_FIELDS}
    result = {key: value for key, value in environment.items() if key not in private}
    interpreter = environment.get("pythonExecutable")
    installed = next((item.get("packages") for item in environment.get("condaEnvironments", [])
                      if interpreter and item.get("pythonExecutable") == interpreter), None)
    if installed:
        result["installedPackages"] = installed
    if request:
        result["executionDevice"] = "cpu" if request["mode"] == "cpu" else "single-gpu"
        candidates = (request["uuid"],) if request["mode"] == "specific" else allowed
        result["gpus"] = [
            card for card in environment.get("gpus", [])
            if request["mode"] != "cpu" and normalize_gpu_uuid(card.get("uuid")) in candidates
        ]
    return result


def _conda_absolute_path(value):
    return (isinstance(value, str) and 1 < len(value) <= 2400 and value.startswith("/")
            and not value.startswith("//") and "\\" not in value and posixpath.normpath(value) == value
            and not any(ord(char) < 32 or char == "\x7f" for char in value))


def _conda_interpreter_in_prefix(interpreter, prefix):
    return (_conda_absolute_path(prefix) and _conda_absolute_path(interpreter)
            and posixpath.dirname(interpreter) == posixpath.join(prefix, "bin")
            and bool(re.fullmatch(r"python(?:\d(?:\.\d+)?)?", posixpath.basename(interpreter))))


def _conda_inventory(result):
    fields = {key: result[key] for key in CONDA_INVENTORY_FIELDS}
    rows = []
    for row in fields["condaEnvironments"]:
        version = re.match(r"^([0-9]{1,3})\.([0-9]{1,3})(?:\.|$)", row.get("pythonVersion") or "")
        compatible = bool(row.get("compatible") is not False and version and tuple(map(int, version.groups())) >= (3, 8)
                          and _conda_interpreter_in_prefix(row.get("pythonExecutable"), row.get("prefix")))
        rows.append(dict(row, compatible=compatible))
    fields["condaEnvironments"] = rows
    return fields


def _task_remote_python(task, default):
    guided = (task or {}).get("guided") or {}
    prefix = guided.get("selectedCondaPrefix")
    if not prefix:
        return default
    interpreter = guided.get("selectedCondaPython")
    if not _conda_interpreter_in_prefix(interpreter, prefix):
        raise InputError("任务已选 Conda 环境的解释器记录无效。请重新选择 Conda 环境或改用默认解释器。")
    return interpreter


def pause_active_papers(guided):
    for paper in guided.get("papers", []):
        if paper["status"] in {"reading", "analysing", "retrying"}:
            paper.update(status="paused", message="本次分析未完成，可从此处继续。")
    discovery = guided.get("literatureDiscovery") or {}
    if discovery.get("status") == "searching":
        discovery.update(status="paused", message="相关论文检索已暂停，可随文献分析继续。")


def guided_paper_preview(paper):
    return {**{key: paper.get(key, "") for key in PAPER_PUBLIC_FIELDS},
            "origin": paper.get("origin", "submitted"),
            **{key: paper[key] for key in ("discovery", "authors", "year", "abstract") if key in paper}}


def chosen_datasets(guided, direction_id, body):
    manual = cleaned_rows(validate_datasets, body.get("datasets", guided["datasets"]))
    requested = body.get("suggestionIds", [])
    if (not isinstance(requested, list) or len(requested) > 16
            or any(not isinstance(value, str) or not 1 <= len(value) <= 100 for value in requested)):
        raise InputError("请选择有效的 GitHub 数据文件。")
    if not requested:
        return manual, []
    discovery = guided.get("datasetDiscovery", {}).get(direction_id, {})
    available = {file["id"]: (file, repo) for repo in discovery.get("candidates", []) for file in repo["files"]
                 if not is_github_non_dataset_source(file["source"])}
    rows = list(manual)
    provenance = []
    names = {row["name"].casefold() for row in rows}
    sources = {row["source"] for row in rows}
    for asset_id in dict.fromkeys(requested):
        if asset_id not in available:
            raise InputError("部分 GitHub 推荐项已变更，请刷新后重新选择数据文件。")
        file, repo = available[asset_id]
        if file["source"] in sources:
            continue
        alias = file["name"]
        stem, suffix = os.path.splitext(alias)
        for index in range(2, 18):
            if alias.casefold() not in names:
                break
            postfix = f"-{index}{suffix}"
            alias = stem[:64 - len(postfix)] + postfix
        rows.append({"name": alias, "source": file["source"]})
        provenance.append({"id": asset_id, "name": alias, "source": file["source"],
                           "repository": repo["repository"], "repositoryUrl": repo["repositoryUrl"]})
        names.add(alias.casefold())
        sources.add(file["source"])
    return cleaned_rows(validate_datasets, rows), provenance


def demo_examples():
    definitions = [
        ("小目标检测与跨尺度特征", "比较基线与跨尺度方案，检查小目标召回和 mAP。", "mAP", .63, [.526, .557, .574, .592, .598, .607], False),
        ("低照度图像恢复", "验证噪声建模是否提升低照度图像的 PSNR。", "PSNR", 28.4, [25.2, 26.1, 27.06, 27.72, 28.31, 28.56], True),
        ("复杂背景下的边界分割", "评估跨尺度边界约束对分割 Dice 的影响。", "Dice", .84, [.76, .783, .815, .827, .842], True),
    ]
    tasks = []
    for title, goal, metric, target, values, complete in definitions:
        task = new_task({"title": title, "goal": goal, "metric": metric, "target": target})
        task.update({
            "status": "completed" if complete else "decision", "phase": "实验收敛" if complete else "等待研究决策",
            "progress": 100, "bestMetric": max(values), "attemptBestMetric": max(values), "attempt": 1,
            "plan": [
                {"title": "复现基线", "hypothesis": "在固定评测协议下检查可重复的主要误差。", "experiment": "使用相同数据切分，记录主指标和失败样本。"},
                {"title": "验证改进机制", "hypothesis": "面向失败样本的单因素改动能够带来可测量增益。", "experiment": "比较相同预算下的基线和候选，并保留消融对照。"},
            ],
        })
        log(task, "演示数据 · 用于体验自动化科研平台。")
        log(task, "已记录基线并生成候选假设。")
        for step, value in enumerate(values, 1):
            task["metrics"].append({"time": timestamp(), "name": metric, "value": value, "step": step})
            log(task, f"第 {step} 次采样 · {metric} = {value:g}")
        log(task, "达到演示目标，结果已收敛。" if complete else "本轮未达到演示目标，已生成后续决策。", "info" if complete else "warning")
        if not complete:
            task["decision"] = decision_for(task, "本轮指标尚未达到目标。")
        task["summary"] = summarize_task(task)
        tasks.append(task)
    return tasks


def _current_execution_blocker(task):
    blocker = (task.get("guided") or {}).get("executionBlocker")
    return blocker if isinstance(blocker, dict) and blocker.get("attempt") == task["attempt"] else None


def _execution_blocker_reason(blocker, exit_code):
    code = f"（退出码 {exit_code}）" if type(exit_code) is int else ""
    detail = blocker["message"] if not blocker["message"].lstrip().startswith("{") else "缺项已列在实验资源面板。"
    return f"实验输入前置检查未通过{code}。{detail}"


def _capture_input_requirements(guided, detail, step=""):
    parsed = parse_resource_blocker(detail)
    if not parsed["requirements"]:
        guided.pop("inputRequirements", None)
        return
    routes = parsed["routes"]
    selected = guided.get("evaluationRoute") or {}
    if routes and selected.get("id") not in {row["id"] for row in routes}:
        guided.pop("evaluationRoute", None)
        if len(routes) == 1:
            guided["evaluationRoute"] = routes[0].copy()
    if any(r["role"] == "protocol" for r in parsed["requirements"]):
        # A protocol-only failure is not a replacement inventory. Keep the earlier
        # media/scorer contracts so their authorization can be rechecked.
        old = guided.get("inputRequirements") or {}
        keys = {r.get("alias") or r["id"] for r in parsed["requirements"]}
        parsed["requirements"].extend(r for r in old.get("requirements", [])
                                      if r["role"] not in {"unknown", "protocol"}
                                      and (r.get("alias") or r["id"]) not in keys
                                      and (not r.get("routeId") or r["routeId"] == selected.get("id")))
    guided["inputRequirements"] = {**parsed, "failedStep": step}
    protocol.classify(guided)


def _active_input_requirements(guided, *, include_comparison=False):
    blocked = guided.get("inputRequirements") or {}
    route_id = (guided.get("evaluationRoute") or {}).get("id", "")
    skipped = not include_comparison and (guided.get("baselineReproduction") or {}).get("status") == "skipped"
    return [row for row in blocked.get("requirements", []) if (not row["routeId"] or row["routeId"] == route_id)
            and row["role"] != "protocol" and (not skipped or row["role"] != "baseline")]


def _missing_media(intent, detail, *, status="视频待核验"):
    return {"kind": "video", "label": intent["label"], "evidence": detail, "requirementId": intent["id"],
            "routeId": intent.get("routeId", ""), "status": status}


def _verified_annotation_inputs(guided, intents, contract):
    """Reuse only exact, selected aliases that contributed to a complete timing inventory."""
    if not contract or not contract.get("complete"):
        return {}
    verified = set(contract.get("parsed_sources", ())) if contract.get("inventory_digest") else set()
    if contract.get("trusted_inventory"):
        verified.update(contract.get("trusted_sources", ()))
    verified.intersection_update(r["name"] for r in _experiment_datasets(guided))
    # The first preview persisted "annotation" as "unknown". Require the original
    # structured report as evidence before interpreting such a stored requirement.
    report = guided.get("inputRepairReason") or (guided.get("executionBlocker") or {}).get("message", "")
    keys = ("alias", "label", "detail", "stage", "routeId")
    annotations = [r for r in parse_resource_blocker(report)["requirements"] if r.get("annotation")]
    return {r["id"]: r["alias"] for r in intents if r.get("alias") in verified and (
        r.get("annotation") or (r["role"] == "unknown" and any(
            all(r.get(k) == a.get(k) for k in keys) for a in annotations)))}


def _media_end_scope(task, intent):
    guided = task["guided"]
    return _workflow_design_identity([task["id"], guided.get("selectedDirectionId"), guided.get("target"),
                                      _experiment_datasets(guided), guided.get("evaluationRoute"), intent["id"],
                                      (task.get("profile") or {}).get("protocol"), guided.get("notes")])


def _media_end_option(task):
    """Offer an explicit, scoped choice on a failed pinned source. Never authorize from a diagnostic alone."""
    g = task.get("guided") or {}
    if (task["status"] != "decision" or task.get("archivedAt") or g.get("stage") != "data_error"
            or g.get("workflowVersion") != 1 or g.get("evaluationRoute") or (g.get("inputRequirements") or {}).get("routes")):
        return None
    videos = [r for r in _active_input_requirements(g) if r["role"] == "video"]
    if len(videos) != 1:
        return None
    intent = videos[0]
    checks = [r for r in g.get("mediaVerification", []) if r.get("requirementId") == intent["id"]]
    sources = [r for r in (g.get("resourcePlan") or {}).get("manifest", []) if r.get("requirementId") == intent["id"]]
    if len(checks) != 1:
        return None
    check = checks[0]
    # Older preview probes did not return an input fingerprint. In that case only
    # the original pinned release can be identified and re-verified separately.
    if not check.get("timingReviewKey") and (
            len(sources) != 1 or not is_pinned_ovo_media(sources[0])
            or any(r["name"].casefold() == intent.get("alias", "").casefold() for r in _experiment_datasets(g))):
        return None
    n = check.get("timeMismatchVideos", 0)
    if (check.get("status") != "mismatch" or check.get("unreadableVideos") != 0 or check.get("uncoveredStarts")
            or type(n) is not int or n <= 0 or check.get("matchedPaths") != check.get("total")
            or type(check.get("matched")) is not int or check["matched"] + n != check.get("total")
            or check.get("timePolicy") == "clip-at-video-end"):
        return None
    scope = _media_end_scope(task, intent)
    token = _workflow_design_identity([scope, task["attempt"], check, [r.get("revision") for r in sources]])
    return {"id": "media-end-" + token[:20], "label": "按实际片尾复核并送审",
            "description": f"本任务有 {n} 项时间不符。仅对截止时间超过片尾的条目取较早时间。"
                           "保留原标注和全部样本，基线和候选使用相同截止时间。复核后更新代码，确认后才运行。"}


def _local_media_binding(intent, check, contract, failed_step):
    alias = intent.get("alias") or intent["id"]
    revision = hashlib.sha256(json.dumps(contract["references"], sort_keys=True).encode()).hexdigest()
    stage = intent.get("stage", "")
    if stage in STAGES and failed_step in STAGES:
        stage = STAGES[min(STAGES.index(stage), STAGES.index(failed_step))]
    resource = {"id": alias, "kind": "video", "label": intent["label"], "source": check["path"],
                "revision": revision, "entry": "", "requirementId": intent["id"],
                "stage": stage, "aliasFromContract": bool(intent.get("alias"))}
    binding = {"id": alias, "kind": "video", "path": check["path"], "shape": check.get("shape", "directory"),
               "requirementId": intent["id"], "stage": stage, "reusedFiles": check["matched"],
               "downloadedFiles": 0, "mediaCheck": check}
    return resource, binding


def _resources_used_by_design(resources):
    return [{key: row[key] for key in ("id", "revision", "entry", "timePolicy") if key in row}
            for row in resources if row.get("state") == "ready"]


def _workflow_design_identity(design):
    return hashlib.sha256(json.dumps(design, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()


def _workflow_needs_baseline(guided, settings):
    return (guided.get("workflowVersion") == 1 and settings.get("preparedDatasets") is not None
            and (guided.get("baselineReproduction") or {}).get("status") in {"pending", "running", "stopped"})


def _baseline_paper(guided, paper_id):
    paper = next((row for row in guided.get("papers", []) if row["id"] == paper_id), None)
    if paper is None or not any(row["paperId"] == paper_id for row in guided.get("analyses", [])):
        raise InputError("请选择本任务中已分析的论文作为复现对象。")
    return paper


def _baseline_review_phase(receipt):
    return {
        "optional": "选择是否重现文献方法",
        "needs_confirmation": "等待确认文献方法配置",
    }.get(receipt.get("status"), "文献方法重现待处理")


def _workflow_execution_approved(guided, settings):
    if guided.get("workflowVersion") != 1:
        return True
    return bool(guided.get("design") and settings.get("workflowApprovedDesign") == _workflow_design_identity(guided["design"]))


def _workflow_baseline_scope(guided, resources, inspection):
    inputs = [(row["id"], row.get("revision"), row.get("entry")) for row in resources
              if row.get("kind") in {"baseline", "code"}]
    context = [guided.get("selectedDirectionId"), guided.get("datasets"), inspection, guided.get("evaluationRoute"), inputs]
    if "baselineSelection" in guided:
        context.append(guided["baselineSelection"])
    return hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()


def _baseline_confirmation_values(receipt, submitted):
    requested = {row["id"]: row for row in receipt.get("assumptions", [])}
    if not requested or not isinstance(submitted, list) or len(submitted) != len(requested):
        raise InputError("请逐项填写所有待确认的文献方法配置。")
    normalized = {}
    for row in submitted:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or key not in requested or key in normalized:
            raise InputError("确认项目与当前待确认配置不一致，请刷新任务详情。")
        request = requested[key]
        value = row.get("value")
        if request["kind"] == "threshold":
            if type(value) not in {str, int, float} or (isinstance(value, str) and len(value) > 100):
                raise InputError(f"{request['label']}须填写有限数字。")
            try:
                value = float(value)
            except (ValueError, OverflowError):
                raise InputError(f"{request['label']}须填写有限数字。") from None
            if not math.isfinite(value):
                raise InputError(f"{request['label']}须填写有限数字。")
        else:
            value = string_field(row, "value", 500, required=True)
            if any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
                raise InputError(f"{request['label']}须填写单行文本。")
        normalized[key] = {"id": key, "label": request["label"], "kind": request["kind"], "value": value}
        option = next((option for option in request.get("options", []) if option.get("value") == value), None)
        if option:
            normalized[key]["option"] = {field: option[field] for field in
                                         ("label", "detail", "source", "revision", "availability") if field in option}
    confirmed = {row["id"]: row for row in receipt.get("confirmedSettings", [])}
    confirmed.update({key: normalized[key] for key in requested})
    for key, request in requested.items():
        if other_key := request.get("greaterThan"):
            other = confirmed.get(other_key, {})
            if request["kind"] != "threshold" or other.get("kind") != "threshold":
                raise InputError("待确认阈值之间的关系缺少有效的参考项。")
            if not confirmed[key]["value"] > other["value"]:
                raise InputError(f"{request['label']}须大于{other['label']}。")
    return list(confirmed.values())


def _workflow_data_scope(guided, settings):
    return [_experiment_datasets(guided), guided.get("evaluationRoute"), guided.get("target"), settings.get("assetRoot") or ""]


def _awaiting_evaluation_route(guided):
    routes = (guided.get("inputRequirements") or {}).get("routes", [])
    return bool(routes) and (guided.get("evaluationRoute") or {}).get("id") not in {route["id"] for route in routes}


def _failed_execution_step(guided):
    return next((row["step"] for row in guided.get("executionSteps", []) if row.get("state") == "failed"), "run")


def _experiment_datasets(guided):
    return [row for row in guided.get("datasets", []) if not is_github_explanatory_media_source(row["source"])]


def decision_for(task, reason):
    attempt_value = task["attemptBestMetric"]
    assessment = evaluate(task)
    recorded = any(row["value"] is not None for row in assessment["metrics"])
    evidence = f"本轮主指标最优值为 {attempt_value:g}。" if attempt_value is not None else ""
    if assessment["mode"] == "literature":
        evidence = assessment["reason"] if assessment["reason"] not in reason else ""
    retry = f"启动新的验证轮次，实验运行预算为 {task['budgetMinutes']:g} 分钟。"
    guided = task.get("guided")
    data_failed = guided and guided.get("stage") == "data_error"
    staged = guided and (guided.get("executionPlan") or {}).get("mode") == "staged"
    blocked = _current_execution_blocker(task)
    repair = guided and guided.get("inputRequirements")
    if repair:
        evidence = ""
        retry = f"先准备所选评测路线的资源，再按 {task['budgetMinutes']:g} 分钟的实验运行预算继续验证。"
    elif blocked:
        evidence = ""
        retry += "请先核对预检消息中列出的实验输入。"
    elif data_failed:
        retry = "按运行设置中的数据准备时限继续，复用实验服务器上已校验的文件。"
    elif staged:
        retry += "按实验运行计划继续，匹配的已完成步骤可复用。"
    elif guided:
        retry += "沿用已生成的代码，并在服务器创建新的运行目录。"
    elif task["mode"] != "demo":
        retry += "可指定新命令，或按原命令传入下一轮标记。"
    options = [
        {"id": "revise", "label": "自动准备并继续" if repair else "重试数据准备" if data_failed else "继续实验计划" if staged else "继续验证",
         "description": retry},
        {"id": "stop", "label": "结束并保留证据", "description": "保存本轮计划、日志和已报告指标。"},
    ]
    if recorded and not blocked and not (repair and guided.get("missingResources")):
        options.insert(1, {"id": "conclude", "label": "以当前结果收敛", "description": "记录人工收敛决定及目标达成状态，可据此整理草稿。"})
    return {"question": f"{reason}{evidence} 请选择后续动作。", "options": options}


class Workspace:
    def __init__(self, data_dir, seed_demo=True, remember_secrets=False):
        self.lock = threading.RLock()
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.auth = PlatformAuth(self.data_dir / "admin.json")
        self.path = self.data_dir / "workspace.json"
        self.ai_services_path = self.data_dir / "ai-services.json"
        self.credential_store = CredentialStore(self.data_dir / "credentials.dpapi") if remember_secrets else None
        self.credentials_unavailable = False
        self.history = ResearchLogs(self.data_dir / "research-logs.sqlite3")
        self.workers = {}
        self.run_configs = {}
        self.workflow_inputs = {}
        self.gpu_inventory = []
        self.gpu_retry_at = {}
        self.gpu_retry_timer = None
        self.drafting = set()
        self.packaging = set()
        self.journal_jobs = set()
        self.dataset_jobs = {}
        self.related_literature_jobs = {}
        self.direction_regeneration_jobs = {}
        self.decision_chat_jobs = {}
        self.environment_jobs = {}
        self.project_deletions = {}
        self.journal_slots = threading.BoundedSemaphore(2)
        self.connections = ConnectionMonitor()
        self.settings = dict(DEFAULTS, apiKey="", remotePassword="", githubToken="")
        if self.credential_store:
            try:
                self.settings.update(self.credential_store.load())
            except CredentialStoreError:
                self.credentials_unavailable = True
        self.github = GitHubClient(self.settings["githubToken"])
        self.tasks = {}
        self.pending_task_deletions = set()
        self.researchers = {}
        self.last_save = 0.0
        self.closed = False
        self.active_posts = 0
        existing_workspace = self.path.exists()
        if existing_workspace:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            self.settings.update({key: value for key, value in payload["settings"].items() if key in DEFAULTS})
            self.settings["assetRoot"] = _asset_root(self.settings["assetRoot"])
            hours = self.settings["dataPreparationBudgetHours"]
            if type(hours) is not int or not 1 <= hours <= MAX_DATA_PREPARATION_HOURS:
                self.settings["dataPreparationBudgetHours"] = DEFAULT_DATA_PREPARATION_HOURS
            self.tasks = {task["id"]: task for task in payload["tasks"]}
            pending = payload.get("pendingTaskDeletions", [])
            if isinstance(pending, list):
                self.pending_task_deletions = {key for key in pending if isinstance(key, str)
                                               and TASK_ID.fullmatch(key) and key not in self.tasks}
            self.researchers = {row["id"]: row for row in payload.get("researchers", [])}
        elif seed_demo:
            self.tasks = {task["id"]: task for task in demo_examples()}
        self._load_ai_services()
        for task in self.tasks.values():
            task.setdefault("aiServiceId", self.default_ai_service_id)
            if task["mode"] == "ssh":
                task.setdefault("gpuRequest", {"mode": "auto", "uuid": ""})
            recent = self.history.restore(task["id"], task["logs"])
            task["logs"] = []
            for entry in recent:
                remember_log(task, entry)
            if existing_workspace and task["status"] in ACTIVE | {"queued"}:
                self._recover_interrupted(task)
            if existing_workspace:
                self._recover_execution_blocker(task)
                guided = task.get("guided") or {}
                if guided.get("workflowVersion") == 1 and task["status"] in ("decision", "guided_error"):
                    self._recover_protocol(task)
                    protocol.recover_contracts(task)
                repairs = guided.get("experimentRepair") or {}
                if repairs.get("status") in {"diagnosing", "collecting", "rediagnosing", "checking", "running", "queued"}:
                    repairs.update(status="paused", message="工作台已重启，自动修复暂停。请核对上次记录后继续。")
                discovery = guided.get("literatureDiscovery") or {}
                if discovery.get("status") == "searching":
                    discovery.update(status="paused", message="上次检索随工作台重启而暂停，可重新检索。")
                regeneration = guided.get("directionRegeneration") or {}
                if regeneration.get("status") == "running":
                    regeneration.update(status="paused", checkedAt=timestamp(),
                                        message="上次生成随工作台重启而暂停，已保留原研究点，可重新生成。")
                    task.pop("activity", None)
                    guided.pop("retry", None)
            if task.get("journal", {}).get("status") == "searching":
                task["journal"].update(status="unlooked", message="上次查询已随服务重启而中断，请重新查询。")
                self._record(task, task["journal"]["message"], "warning")
            for lookup in (task.get("guided") or {}).get("datasetDiscovery", {}).values():
                for repo in lookup.get("candidates", []):
                    repo["files"] = [file for file in repo["files"] if not is_github_non_dataset_source(file["source"])]
                if lookup["status"] == "searching":
                    lookup.update(status="error", checkedAt=timestamp(),
                                  message="上次 GitHub 查找已中断，可以重新查找。")
        for task_id in tuple(self.pending_task_deletions):
            if self._try_task_cleanup(task_id):
                self.pending_task_deletions.remove(task_id)
        self._save()

    def _load_ai_services(self):
        self.ai_services = {}
        self.default_ai_service_id = ""
        self.protected_ai_keys = ""
        self.ai_credentials_unavailable = False
        if not self.ai_services_path.exists():
            if any(self.settings[key] for key in (*AI_FIELDS, "apiKey")):
                service_id = LEGACY_AI_SERVICE_ID
                self.ai_services[service_id] = dict(id=service_id, name="原有 AI 服务",
                                                    **{key: self.settings[key] for key in (*AI_FIELDS, "apiKey")})
                self.default_ai_service_id = service_id
            return

        payload = json.loads(self.ai_services_path.read_text(encoding="utf-8"))
        self.protected_ai_keys = payload.get("protectedKeys", "")
        keys = {}
        if self.protected_ai_keys and self.credential_store:
            try:
                protected = base64.b64decode(self.protected_ai_keys, validate=True)
                keys = CredentialStore.decode(protected).get("aiServiceKeys", {})
            except (CredentialStoreError, binascii.Error, TypeError, ValueError):
                self.ai_credentials_unavailable = True
        self.ai_services = {row["id"]: dict(row, apiKey=keys.get(row["id"], "")) for row in payload["services"]}
        self.default_ai_service_id = payload["defaultAiServiceId"]

    @staticmethod
    def _ai_metadata(service):
        return {key: service[key] for key in ("id", "name", *AI_FIELDS)}

    def _store_ai_services(self, services, default_id):
        keys = {service_id: row["apiKey"] for service_id, row in services.items() if row["apiKey"]}
        previous = {service_id: row["apiKey"] for service_id, row in self.ai_services.items() if row["apiKey"]}
        protected = self.protected_ai_keys
        if self.credential_store and (keys != previous or (keys and not protected)):
            if self.ai_credentials_unavailable:
                raise CredentialStoreError("请使用保存密钥时的 Windows 账号，再修改服务密钥。")
            protected = base64.b64encode(CredentialStore.encode({"aiServiceKeys": keys})).decode("ascii") if keys else ""
        payload = {"defaultAiServiceId": default_id, "protectedKeys": protected,
                   "services": [self._ai_metadata(row) for row in services.values()]}
        self._write_json(self.ai_services_path, payload)
        self.ai_services = services
        self.default_ai_service_id = default_id
        self.protected_ai_keys = protected

    def _ai_service(self, service_id):
        service = self.ai_services.get(service_id)
        if service is None:
            raise InputError("找不到此 AI 服务。请在运行设置中确认服务，或重新选择。")
        return service

    def _task_settings(self, task=None):
        service_id = (task or {}).get("aiServiceId") or self.default_ai_service_id
        service = self._ai_service(service_id) if service_id else {}
        result = self.settings.copy()
        result.pop("githubToken", None)
        result["remotePython"] = _task_remote_python(task, result["remotePython"])
        result.update({key: service.get(key, "") for key in (*AI_FIELDS, "apiKey")})
        result["aiServiceName"] = service.get("name", "")
        return result

    @staticmethod
    def _write_json(path, payload):
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        for attempt in range(4):
            try:
                os.replace(temp, path)
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32, 33) or attempt == 3:
                    raise
                # Windows readers may briefly hold a handle without delete sharing.
                time.sleep(0.025 * (attempt + 1))

    def _recover_interrupted(self, task):
        guided = task.get("guided")
        stage = guided.get("stage") if guided else None
        if guided:
            guided.pop("retry", None)
        if task.get("reproduction"):
            message = "平台重启中断了论文复现操作，已保留完成的阶段和运行记录。"
            task["reproduction"]["error"] = message
            task.update(status="stopped", phase="论文复现待继续", updatedAt=timestamp())
        elif stage == "data":
            message = "平台重启已中断本轮准备。继续后将重新核对已就绪的数据。"
            guided.update(stage="finished", resumeStage="data", error="")
            guided.setdefault("dataPreparation", {}).update(status="stopped", finishedAt=timestamp(), message=message)
            task.update(status="stopped", phase="数据准备待继续", updatedAt=timestamp())
        elif stage == "baseline":
            message = "平台重启中断了文献方法重现检查，可复用已准备的数据继续。"
            guided.setdefault("baselineReproduction", {}).update(status="stopped", message=message)
            guided.update(stage="finished", resumeStage="baseline", error="")
            task.update(status="stopped", phase="文献方法重现待继续", updatedAt=timestamp())
        elif stage == "candidate_review":
            message = "代码审核状态已保留，确认后可继续实验。"
            task.update(status="decision", phase="等待审核新方法代码", updatedAt=timestamp(), decision=None)
        elif stage in {"literature", "design"}:
            message = "平台已重启。已保存研究进度，可在补齐运行设置后继续。"
            if stage == "literature":
                pause_active_papers(guided)
            elif guided.get("workflowVersion") == 1:
                guided.setdefault("candidateImplementation", {}).update(status="stopped", message=message)
            guided.update(stage=stage + "_error", error=message)
            task.update(status="guided_error", phase="服务重启 · 等待继续", updatedAt=timestamp())
        else:
            message = "平台已重启。已保存上次进展，请核查远程作业后再启动新的任务。"
            if guided:
                guided["stage"] = "finished"
            task.update(status="stopped", phase="服务重启 · 已记录", updatedAt=timestamp())
        task.pop("activity", None)
        self._record(task, message, "warning")
        task["summary"] = summarize_task(task)

    def _recover_execution_blocker(self, task):
        guided = task.get("guided")
        if not guided or task["status"] != "decision" or task.get("lastRunExitCode") != 69:
            return
        if blocker := _current_execution_blocker(task):
            if not guided.get("inputRequirements"):
                _capture_input_requirements(guided, blocker["message"], blocker.get("step") or _failed_execution_step(guided))
                task["decision"] = decision_for(task, _execution_blocker_reason(blocker, task["lastRunExitCode"]))
            return
        recorded, logs = _experiment_attempt_logs(task)
        for row in reversed(logs):
            line = (row.get("message") or "").strip()
            if row.get("source") != "runner" or not line.startswith(LEGACY_BLOCKER_PREFIX):
                continue
            detail = line[len(LEGACY_BLOCKER_PREFIX):].strip()
            if not detail:
                continue
            blocker = {"attempt": task["attempt"], "message": self._nonsecret_text(detail)[:RESOURCE_BLOCKER_LIMIT],
                       "at": row.get("time") or timestamp()}
            reason = _execution_blocker_reason(blocker, task["lastRunExitCode"])
            guided["executionBlocker"] = blocker
            _capture_input_requirements(guided, blocker["message"], _failed_execution_step(guided))
            guided["lastExperiment"] = dict(recorded, attempt=task["attempt"], inputRequirementsBlocked=True, outcomeReason=reason)
            task["phase"] = "实验输入待核对"
            task["decision"] = decision_for(task, reason)
            task["summary"] = summarize_task(task)
            return

    def _record(self, task, message, level="info", source="system", settings=None):
        entry = {"time": timestamp(), "level": level, "source": source,
                 "message": self._nonsecret_text(str(message), settings=settings)}
        remember_log(task, self.history.append(task["id"], entry))

    def log_page(self, task_id, before, limit):
        with self.lock:
            self._task(task_id)
        return self.history.page(task_id, before, limit)

    def write_log_export(self, task_id, output):
        with self.lock:
            self._task(task_id)
        output.write(b"\xef\xbb\xbf")
        labels = {"researcher": "研究者", "ai": "AI", "system": "平台", "runner": "实验", "recorded": "已有记录"}
        for entry in self.history.iter_entries(task_id):
            message = entry["message"].replace("\n", "\n    ")
            line = f"[{entry['time']}] [{labels.get(entry['source'], entry['source'])}] [{entry['level']}] {message}\n"
            output.write(line.encode("utf-8", errors="replace"))

    def _save(self, force=True):
        now = time.monotonic()
        if not force and now - self.last_save < 0.8:
            return
        payload = {
            "settings": {key: self.settings[key] for key in DEFAULTS},
            "tasks": list(self.tasks.values()),
            "researchers": list(self.researchers.values()),
        }
        if self.pending_task_deletions:
            payload["pendingTaskDeletions"] = sorted(self.pending_task_deletions)
        self._write_json(self.path, payload)
        self.last_save = now

    def _task(self, task_id, *, writable=False):
        task = self.tasks.get(task_id)
        if task is None:
            raise InputError("找不到研究任务。")
        if writable and task_id in self.project_deletions:
            raise InputError("正在删除服务器项目目录，请等待操作完成。")
        if writable and task.get("archivedAt"):
            raise InputError("研究任务已归档，请先恢复后再修改或继续研究。")
        return task

    def _task_is_idle(self, task):
        task_id = task["id"]
        return (not self.closed and task["status"] not in ACTIVE | {"queued"}
                and all(task_id not in jobs for jobs in (self.workers, self.run_configs, self.drafting, self.packaging,
                                                         self.journal_jobs, self.decision_chat_jobs, self.related_literature_jobs,
                                                         self.direction_regeneration_jobs, self.project_deletions))
                and not any(key[0] == task_id for key in self.dataset_jobs))

    def _can_manage_task_lifecycle(self, task):
        task_id = task["id"]
        return bool(TASK_ID.fullmatch(task_id)) and task_id not in self.environment_jobs and self._task_is_idle(task)

    def _task_for_lifecycle(self, task_id):
        task = self._task(task_id)
        if not self._can_manage_task_lifecycle(task):
            raise InputError("请在任务和相关操作结束后管理研究任务。")
        return task

    def _set_task_archived(self, task_id, archived):
        with self.lock:
            task = self._task_for_lifecycle(task_id)
            previous = task.get("archivedAt", "")
            if bool(previous) == archived:
                return {"ok": True, "archivedAt": previous}
            now = timestamp()
            archived_at = now if archived else ""
            updated = dict(task, archivedAt=archived_at, updatedAt=now, logs=list(task["logs"]))
            self.tasks[task_id] = updated
            try:
                self._save()
            except (OSError, ValueError):
                self.tasks[task_id] = task
                raise
            try:
                self._record(updated, "已归档研究任务。" if archived else "已恢复研究任务。", source="researcher")
            except (OSError, sqlite3.Error):
                pass  # The lifecycle change was saved before writing its audit entry.
            return {"ok": True, "archivedAt": archived_at}

    def archive_task(self, task_id):
        return self._set_task_archived(task_id, True)

    def restore_task(self, task_id):
        return self._set_task_archived(task_id, False)

    @staticmethod
    def _plain_task_storage(path, kind):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        if reparse or not kind(info.st_mode) or path.resolve(strict=True) != path:
            raise OSError("研究任务存储路径的类型或位置异常。")
        return True

    def _cleanup_deleted_task(self, task_id):
        if not TASK_ID.fullmatch(task_id) or task_id in self.tasks or task_id not in self.pending_task_deletions:
            raise ValueError("没有匹配的待清理研究任务。")
        root = self.data_dir.resolve(strict=True)
        self.history.delete_task(task_id)
        guided_root = root / "guided"
        if self._plain_task_storage(guided_root, stat.S_ISDIR):
            task_directory = guided_root / task_id
            if self._plain_task_storage(task_directory, stat.S_ISDIR):
                shutil.rmtree(task_directory)
        submissions = root / "submissions"
        if self._plain_task_storage(submissions, stat.S_ISDIR):
            pattern = re.compile(rf"{task_id}(?:-[a-f0-9]{{32}})?\.zip\Z")
            for path in submissions.iterdir():
                if pattern.fullmatch(path.name) and self._plain_task_storage(path, stat.S_ISREG):
                    path.unlink(missing_ok=True)

    def _try_task_cleanup(self, task_id):
        try:
            self._cleanup_deleted_task(task_id)
        except (OSError, ValueError, sqlite3.Error):
            return False
        return True

    @staticmethod
    def _recorded_project(task):
        guided = task.get("guided") or {}
        if task["mode"] != "ssh":
            return ""
        if path := guided.get("remoteProjectPath"):
            return path
        # Older versions recorded just the run. Never infer a deletion target from log text.
        run = (guided.get("remotePath") or guided.get("deploymentPath") or
               (guided.get("deployment") or {}).get("path") or guided.get("remoteDirectory"))
        if isinstance(run, str) and re.fullmatch(r"attempt-\d+-[0-9a-f]+", posixpath.basename(run)):
            return posixpath.dirname(run)
        return ""

    def delete_task(self, task_id, body):
        if body.get("confirm") is not True:
            raise InputError("请明确确认永久删除这项研究任务。")
        remove = body.get("deleteRemoteProject")
        if "deleteRemoteProject" in body and type(remove) is not bool:
            raise InputError("请选择是否同时删除服务器项目目录。")
        with self.lock:
            if self.closed:
                raise InputError("工作台正在关闭，请稍后再试。")
            if task_id in self.pending_task_deletions:
                return self._delete_local_task(task_id)
            task = self._task_for_lifecycle(task_id)
            path = self._recorded_project(task)
            if (path and remove is None) or body.get("expectedProjectPath", path) != path:
                raise InputError("请刷新任务，核对服务器项目目录后重新确认删除。")
            if not remove:
                return self._delete_local_task(task_id, "kept" if path else "")
            if not path:
                raise InputError("未记录可删除的服务器项目目录，请刷新任务后重试。")
            guided = task["guided"]
            if not self._remote_configured() or not self._guided_target_matches(guided):
                raise InputError("当前服务器、SSH 账号或代码目录与任务记录不一致。请恢复原设置，或取消勾选以保留服务器目录。")
            settings = {key: self.settings[key] for key in (*REMOTE_TARGET_FIELDS, "remotePassword", "remotePython", "assetRoot")}
            settings["taskId"] = task_id
            roots = {settings["assetRoot"], *guided.get("projectAssetRoots", []),
                     *(row.get("assetRoot") for row in guided.get("modelAssets", []))}
            asset_roots = sorted(root for root in roots if root)
            self._save()
            stop = self.project_deletions[task_id] = threading.Event()

        # Do not block other tasks on SSH. Keep this task locked and recoverable until the server replies.
        try:
            outcome = delete_guided_project(settings, path, asset_roots, stop)
            with self.lock:
                if self.closed or self.tasks.get(task_id) is not task:
                    raise InputError("服务器项目目录已清理，工作台状态发生变化，请刷新后重试删除本地任务。")
                try:
                    return self._delete_local_task(task_id, outcome)
                except (OSError, ValueError):
                    raise InputError("服务器项目目录已清理，本地任务保存失败。请检查磁盘并重试删除。") from None
        except (GuidedRunError, TimeoutError) as error:
            raise InputError(f"{error} 本地任务已保留。可重试，或取消勾选后仅删除本地任务。") from None
        finally:
            with self.lock:
                self.project_deletions.pop(task_id, None)

    def _delete_local_task(self, task_id, remote_status=""):
        with self.lock:
            if task_id not in self.pending_task_deletions:
                previous = self.tasks
                self.tasks = {key: task for key, task in previous.items() if key != task_id}
                self.pending_task_deletions.add(task_id)
                try:
                    self._save()
                except (OSError, ValueError):
                    self.tasks = previous
                    self.pending_task_deletions.remove(task_id)
                    raise
                self.gpu_retry_at.pop(task_id, None)
                self.workflow_inputs.pop(task_id, None)
            cleanup_pending = not self._try_task_cleanup(task_id)
            if not cleanup_pending:
                self.pending_task_deletions.remove(task_id)
                try:
                    self._save()
                except (OSError, ValueError):
                    self.pending_task_deletions.add(task_id)
                    cleanup_pending = True
            return {"ok": True, "cleanupPending": cleanup_pending, "remoteProject": remote_status}

    def begin_post(self):
        with self.lock:
            if self.closed:
                return False
            self.active_posts += 1
            return True

    def end_post(self):
        with self.lock:
            self.active_posts -= 1

    def reserve_update(self):
        with self.lock:
            active = any(not task.get("archivedAt") and task["status"] in ACTIVE | {"queued"} for task in self.tasks.values())
            if (self.closed or active or self.active_posts or self.workers or self.drafting or self.packaging
                    or self.journal_jobs or self.dataset_jobs or self.decision_chat_jobs or self.environment_jobs
                    or self.related_literature_jobs or self.direction_regeneration_jobs or self.project_deletions):
                return False, "仍有研究、查询或保存操作正在进行，完成后可再次运行更新。"
            self.closed = True
            return True, "正在保存工作区并关闭联调版。"

    def cancel_update(self):
        with self.lock:
            self.closed = False

    def state(self, selected=""):
        with self.lock:
            default = self._task_settings()
            settings = {key: default[key] for key in DEFAULTS}
            settings["gpus"] = list(self.gpu_inventory)
            settings.update(hasApiKey=bool(default["apiKey"]), hasRemotePassword=bool(default["remotePassword"]),
                            hasGithubToken=self.github.configured, github=self.github.snapshot(),
                            remembersSecrets=bool(self.credential_store),
                            credentialsUnavailable=self.credentials_unavailable or self.ai_credentials_unavailable,
                            defaultAiServiceId=self.default_ai_service_id,
                            aiServices=[dict(self._ai_metadata(row), hasApiKey=bool(row["apiKey"]))
                                        for row in self.ai_services.values()])
            tasks = list(self.tasks.values())
            selected = selected or next((task["id"] for task in tasks if not task.get("archivedAt")), "")
            heavy = {"logs", "metrics", "plan", "draft", "context", "references", "template", "command",
                     "profile", "literatureBenchmarks", "journal", "package", "authors", "correspondingResearcherId",
                     "guided", "reproduction"}
            visible = []
            for task in tasks:
                service_id = task.get("aiServiceId") or self.default_ai_service_id
                service = self.ai_services.get(service_id)
                ai_selection = {"aiServiceId": service_id, "aiServiceName": service["name"] if service else ""}
                lifecycle = {"archivedAt": task.get("archivedAt", ""),
                             "canManageLifecycle": self._can_manage_task_lifecycle(task)}
                if task["id"] != selected:
                    visible.append(dict({key: value for key, value in task.items() if key not in heavy},
                                        **ai_selection, **lifecycle))
                    continue
                assessment = experiment_assessment(task) if task.get("guided") else evaluate(task)
                task_detail = dict(task, evaluation=assessment, **ai_selection, **lifecycle)
                if task_detail.get("guided"):
                    task_detail["guided"] = {key: value for key, value in task["guided"].items()
                                             if key not in {"codeGeneration", "lastExperiment", "resourcePlan",
                                                            "repairOriginal", "repairPending"}}
                detail = copy.deepcopy(task_detail)
                if detail.get("reproduction"):
                    detail["reproduction"]["papers"] = [{key: paper.get(key, "") for key in PAPER_PUBLIC_FIELDS}
                                                         for paper in detail["reproduction"]["papers"]]
                if detail.get("guided"):
                    detail["deletionProjectPath"] = self._recorded_project(task)
                    detail["guided"]["papers"] = [guided_paper_preview(paper) for paper in detail["guided"]["papers"]]
                    discovery = detail["guided"].get("literatureDiscovery")
                    if discovery:
                        discovery.pop("analysisSources", None)
                    detail["guided"]["canRefreshRelatedLiterature"] = self._can_refresh_related_literature(task)
                    detail["guided"]["canRegenerateDirections"] = self._can_regenerate_directions(task)
                    detail["guided"]["resumeStage"] = None if lifecycle["archivedAt"] else guided_resume_stage(task)
                    detail["guided"]["canEditDatasetSources"] = self._can_edit_dataset_sources(task)
                    detail["guided"]["repairActions"] = self._repair_actions(task)
                    guided = task["guided"]
                    if guided.get("protocolEnabled"):
                        detail["guided"]["protocolPending"] = bool(protocol.needs_review(task) and
                            (protocol.pending_decision(guided) or guided.get("experimentProtocol")))
                        detail["guided"]["protocolCurrent"] = (guided.get("experimentProtocol") or {}).get("scope") == protocol.scope(task)
                        detail["guided"]["canManageProtocol"] = self._can_manage_protocol(task)
                    if detail.get("decision") and (choice := _media_end_option(task)):
                        detail["decision"]["question"] = ("视频路径均已匹配，但有标注时间超出视频可用范围。"
                                                          "请根据研究协议选择截止规则，平台会重新核实标注和视频。")
                        for option in detail["decision"]["options"]:
                            if option["id"] == "revise":
                                option.update(label="按原时间严格重试", description="要求视频完整覆盖标注时间。可先更换数据来源。")
                        detail["decision"]["options"].insert(0, choice)
                    detail["guided"]["ignoredDatasetAliases"] = [row["name"] for row in task["guided"].get("datasets", [])
                                                                if is_github_explanatory_media_source(row["source"])]
                    detail["guided"]["canRefreshDiskSpace"] = self._can_refresh_disk_space(task)
                    detail["guided"]["canManageCondaEnvironment"] = self._can_manage_conda_environment(task)
                    detail["guided"]["condaInventoryMatchesTarget"] = bool(
                        self._remote_configured() and task["guided"].get("condaEnvironmentTarget") == self._remote_target())
                    detail["guided"]["selectedCondaMatchesTarget"] = bool(
                        self._remote_configured() and task["guided"].get("selectedCondaTarget") == self._remote_target())
                    detail["guided"].setdefault("selectedCondaPrefix", "")
                    detail["guided"].setdefault("selectedCondaPython", "")
                    can_edit_plan = self._can_edit_execution_plan(task)
                    detail["guided"]["canEditExecutionPlan"] = can_edit_plan
                    detail["guided"]["canManageBaseline"] = self._can_manage_workflow_stage(task, "baseline_review")
                    detail["guided"]["canPrepareModels"] = self._can_prepare_models(task)
                    detail["guided"]["canReviewCandidate"] = self._can_manage_workflow_stage(task, "candidate_review")
                    if can_edit_plan and not detail["guided"].get("executionPlan"):
                        detail["guided"]["executionPlanHint"] = suggest_execution_mode(detail["guided"]["design"])
                    detail["guided"]["canDiscussDecision"] = self._can_discuss_decision(task)
                    detail["guided"]["decisionChatActions"] = (list(self._research_chat_actions(task))
                                                              if detail["guided"]["canDiscussDecision"] else [])
                    detail["guided"]["decisionChatPending"] = task["id"] in self.decision_chat_jobs
                    can_analyze = self._can_analyze_experiment(task)
                    detail["guided"]["canAnalyzeExperiment"] = can_analyze
                    archived_result = (lifecycle["archivedAt"] and task["mode"] == "ssh"
                                       and task["status"] in {"decision", "completed"} and task.get("attempt", 0) > 0)
                    if can_analyze or archived_result:
                        detail["guided"]["experimentResult"] = experiment_result(task, detail["evaluation"])
                visible.append(detail)
            return {
                "settings": settings, "activeCount": len(self.workers),
                "connections": self.connections.snapshot(default),
                "tasks": visible,
            }

    def update_settings(self, body):
        with self.lock:
            result = self.settings.copy()
            for key, limit in {"remoteHost": 340, "remoteUser": 240, "codeDir": 2400}.items():
                if key in body:
                    result[key] = string_field(body, key, limit)
            if "assetRoot" in body:
                path = string_field(body, "assetRoot", 1200)
                result["assetRoot"] = _asset_root(path)
                if path and not result["assetRoot"]:
                    raise InputError("资产目录须是实验服务器上不含路径跳转的 Linux 绝对目录。")
            if "modelAutoDownload" in body:
                if type(body["modelAutoDownload"]) is not bool:
                    raise InputError("自动下载策略无效。")
                result["modelAutoDownload"] = body["modelAutoDownload"]
            if "modelMirror" in body:
                try:
                    result["modelMirror"] = mirror_url(string_field(body, "modelMirror", 300))
                except ValueError as exc:
                    raise InputError(str(exc)) from None
                self._reject_secrets(result["modelMirror"], result)
            if "remotePython" in body:
                path = string_field(body, "remotePython", 2400)
                if path and (not path.startswith("/") or any(ord(char) < 32 or ord(char) == 127 for char in path)):
                    raise InputError("远程 Python 路径须填写实验服务器上的绝对路径。")
                result["remotePython"] = path
            for key, label, maximum in (("remotePort", "SSH 端口", 65535), ("maxParallel", "并行上限", 12),
                                        ("dataPreparationBudgetHours", "数据准备时限", MAX_DATA_PREPARATION_HOURS)):
                if key in body:
                    value = number_field(body[key], label, 1, maximum)
                    if int(value) != value:
                        raise InputError(f"{label}须为整数。")
                    result[key] = int(value)
            gpu_target_changed = self._gpu_target(result) != self._gpu_target(self.settings)
            if gpu_target_changed:
                result["allowedGpuUuids"] = []
            elif "allowedGpuUuids" in body:
                devices = body["allowedGpuUuids"]
                if not isinstance(devices, list) or len(devices) > 128:
                    raise InputError("允许使用的 GPU 列表无效。")
                result["allowedGpuUuids"] = list(dict.fromkeys(gpu_uuid(value) for value in devices))
            result["remotePassword"] = connection_secret(body, "remotePassword", "clearRemotePassword", result["remotePassword"])
            result["githubToken"] = github_token(body, result["githubToken"])
            if self.credentials_unavailable and any(body.get(key) for key in
                                                     ("githubToken", "clearGithubToken", "remotePassword", "clearRemotePassword")):
                raise CredentialStoreError("请用原 Windows 账号读取已有凭据后，再修改 GitHub Token 或 SSH 口令。")
            if result["githubToken"] and any(result["githubToken"] in result[k] for k in DEFAULTS
                                             if isinstance(result[k], str)):
                raise InputError("请仅在 GitHub Token 专用输入框中填写令牌。")
            if "assetRoot" in body:
                self._reject_secrets(result["assetRoot"], result)
            legacy_ai = any(key in body for key in (*AI_FIELDS, "apiKey", "clearApiKey"))
            if legacy_ai:
                services, default_id, _ = self._edit_ai_service(body, self.default_ai_service_id, legacy=True)
            previous = self.settings
            before = {key: previous[key] for key in SECRETS}
            after = {key: result[key] for key in SECRETS}
            updates_secrets = self.credential_store and before != after
            if updates_secrets:
                self.credential_store.save(after)
            self.settings = result
            settings_saved = False
            try:
                self._save()
                settings_saved = True
                if legacy_ai:
                    self._store_ai_services(services, default_id)
            except (OSError, CredentialStoreError):
                self.settings = previous
                if updates_secrets and not self.credentials_unavailable:
                    self.credential_store.save(before)
                if settings_saved:
                    self._save()
                raise
            if updates_secrets:
                self.credentials_unavailable = False
            if previous["githubToken"] != result["githubToken"]:
                self.github.retire()
                self.github = GitHubClient(result["githubToken"])
            if gpu_target_changed:
                self.gpu_inventory = []
            if gpu_target_changed or "allowedGpuUuids" in body:
                self.gpu_retry_at.clear()
            self._dispatch()

    @staticmethod
    def _gpu_target(settings):
        return tuple(settings[key] for key in GPU_TARGET_FIELDS)

    @staticmethod
    def _gpu_permission_wait(request, allowed):
        if request["mode"] == "auto" and not allowed:
            return "等待设置允许使用的 GPU"
        if request["mode"] == "specific" and request["uuid"] not in allowed:
            return "等待指定 GPU 加入允许列表"
        return ""

    def code_directory_space(self):
        """Read the saved execution target without requiring or updating a research task."""
        with self.lock:
            settings = {key: self.settings[key] for key in (*REMOTE_TARGET_FIELDS, "remotePassword", "remotePython")}
        directory = settings["codeDir"]
        if not directory:
            raise InputError("请先保存代码目录。")
        remote = bool(settings["remoteHost"] or settings["remoteUser"])
        if remote:
            if not (settings["remoteHost"] and settings["remoteUser"]):
                raise InputError("请补全并保存服务器地址和 SSH 用户。")
            try:
                facts = probe_disk_space(settings, lambda _: None, threading.Event())
            except (GuidedRunError, TimeoutError) as error:
                raise InputError(self._nonsecret_text(str(error), settings=settings)[:300]
                                 or "无法读取实验服务器磁盘空间。") from None
            code = next((row for row in facts.get("diskSpace", []) if row["kind"] == "code"), None)
            if not code:
                raise InputError("无法读取服务器代码目录，请检查路径和访问权限。")
            free, checked = code["freeBytes"], facts["diskCheckedAt"]
        else:
            try:
                path = Path(directory).expanduser().resolve(strict=True)
                if not path.is_dir():
                    raise NotADirectoryError()
                free, checked = shutil.disk_usage(path).free, timestamp()
            except (OSError, RuntimeError, ValueError):
                raise InputError("无法读取本机代码目录，请检查路径和访问权限。") from None
        with self.lock:
            if any(self.settings[key] != value for key, value in settings.items()):
                raise InputError("服务器或代码目录已更改，请重新刷新。")
        return {"freeBytes": free, "diskCheckedAt": checked, "remote": remote}

    def refresh_gpu_inventory(self):
        with self.lock:
            settings = self.settings.copy()
            settings.pop("githubToken", None)
        if not all(settings[key] for key in ("remoteHost", "remoteUser")):
            raise InputError("请先保存实验服务器地址和 SSH 用户。")
        try:
            cards = list_remote_gpus(settings)
            self._reject_secrets(cards, settings)
        except (RuntimeError, OSError) as error:
            raise InputError(self._nonsecret_text(str(error), settings=settings)[:300]
                             or "无法读取实验服务器的 GPU 清单。") from None
        with self.lock:
            if self._gpu_target(settings) != self._gpu_target(self.settings):
                raise InputError("SSH 目标已变更，请重新读取 GPU 清单。")
            self.gpu_inventory = cards
            return cards

    def check_github(self, body):
        with self.lock:
            saved = self.settings["githubToken"]
            token = github_token(body, saved)
            client = self.github if token == saved else GitHubClient(token)
        # Never persist a token just because the researcher tested it.
        return client.check()

    def check_connections(self):
        with self.lock:
            return self.connections.snapshot(self._task_settings(), force=True)

    def _edit_ai_service(self, body, service_id, *, legacy=False):
        if service_id:
            previous = self._ai_service(service_id)
        else:
            if len(self.ai_services) >= AI_SERVICE_LIMIT:
                raise InputError(f"最多可配置 {AI_SERVICE_LIMIT} 个 AI 服务。")
            service_id = LEGACY_AI_SERVICE_ID if legacy and not self.ai_services_path.exists() else uuid4().hex
            previous = dict(id=service_id, name="默认 AI 服务" if legacy else "", aiBaseUrl="", aiModel="", apiKey="")
        service = previous.copy()
        for field, limit in (("name", 100), ("aiBaseUrl", 2400), ("aiModel", 240)):
            if field in body and (not legacy or field != "name"):
                service[field] = string_field(body, field, limit)
            if not service[field] and not legacy:
                label = {"name": "服务名称", "aiBaseUrl": "接口地址", "aiModel": "模型名称"}[field]
                raise InputError(f"请填写{label}。")
        origin = ai_endpoint(service["aiBaseUrl"])
        service["apiKey"] = connection_secret(body, "apiKey", "clearApiKey", previous["apiKey"])
        if (previous["apiKey"] and service["apiKey"] and not body.get("apiKey")
                and service["aiBaseUrl"] != previous["aiBaseUrl"]):
            try:
                previous_origin = ai_endpoint(previous["aiBaseUrl"])
            except InputError:
                previous_origin = None
            if origin != previous_origin:
                raise InputError("接口的域名、端口或协议已变更。请重新输入该服务的密钥，或清除旧密钥。")
        if service_id in self.ai_services and self.protected_ai_keys and (
            not self.credential_store or self.ai_credentials_unavailable
        ) and (service["aiBaseUrl"] != previous["aiBaseUrl"] or body.get("apiKey") or body.get("clearApiKey")):
            raise CredentialStoreError("请用原 Windows 账号和加密保存模式打开工作台，再修改接口地址或密钥。")
        public = self._ai_metadata(service)
        for field in ("name", *AI_FIELDS):
            self._nonsecret_text(service[field], reject=True, settings=service)
        services = {**self.ai_services, service_id: service}
        default_id = service_id if body.get("makeDefault") is True else self.default_ai_service_id or service_id
        return services, default_id, dict(public, hasApiKey=bool(service["apiKey"]))

    def save_ai_service(self, body, service_id=""):
        with self.lock:
            services, default_id, public = self._edit_ai_service(body, service_id)
            self._store_ai_services(services, default_id)
            return public

    def delete_ai_service(self, service_id):
        with self.lock:
            self._ai_service(service_id)
            if any(task.get("aiServiceId") == service_id for task in self.tasks.values()):
                raise InputError("此 AI 服务已关联研究任务。请先为这些任务更换服务。")
            if self.protected_ai_keys and (not self.credential_store or self.ai_credentials_unavailable):
                raise CredentialStoreError("请用原 Windows 账号和加密保存模式打开工作台，再删除服务。")
            services = {key: row for key, row in self.ai_services.items() if key != service_id}
            default_id = self.default_ai_service_id
            if service_id == default_id:
                default_id = next(iter(services), "")
            self._store_ai_services(services, default_id)

    def check_ai_service(self, service_id):
        with self.lock:
            config = self._ai_service(service_id).copy()
        if not all(config[key] for key in (*AI_FIELDS, "apiKey")):
            return {"status": "unconfigured", "message": "请补齐接口地址、模型名称和 API 密钥。", "checkedAt": ""}
        status, message = check_ai(config)
        return {"status": status, "message": message, "checkedAt": timestamp()}

    def _select_ai_service_id(self, body):
        service_id = string_field(body, "aiServiceId", 32) or self.default_ai_service_id
        if service_id:
            self._ai_service(service_id)
        return service_id

    def update_task_ai_service(self, task_id, body):
        with self.lock:
            task = self._task(task_id, writable=True)
            if (task["status"] in ACTIVE | {"queued"} or task_id in self.drafting or task_id in self.packaging
                    or task_id in self.direction_regeneration_jobs):
                raise InputError("任务正在运行、排队或生成稿件，请在本次操作结束后更换 AI 服务。")
            service_id = self._select_ai_service_id(body)
            if not service_id:
                raise InputError("请在运行设置中添加 AI 服务。")
            if task.get("aiServiceId") == service_id:
                return
            updated = dict(task, aiServiceId=service_id, updatedAt=timestamp())
            self.tasks[task_id] = updated
            try:
                self._save()
            except OSError:
                self.tasks[task_id] = task
                raise
            self._record(updated, f"选择 AI 服务「{self.ai_services[service_id]['name']}」。", source="researcher")

    def create(self, body):
        is_reproduction = body.get("workflow") == "reproduction"
        if is_reproduction:
            spec = body.get("reproduction")
            if not isinstance(spec, dict):
                raise InputError("请填写论文复现目标和入口。")
            direction = spec.get("direction", "max")
            if not isinstance(direction, str):
                raise InputError("请选择有效的指标方向。")
            body = dict(body, guided=False, mode="local", command="",
                        title=body.get("title") or body.get("name") or "论文复现",
                        goal=string_field(spec, "target", 1000, True), metric=spec.get("metric", ""),
                        metricDirection={"lower": "min", "higher": "max"}.get(direction, direction))
        guided = body.get("guided") is True
        if guided:
            title = string_field(body, "title", 180) or "文献驱动的新研究"
            goal = string_field(body, "goal", 12000) or "基于参考文献与现有实验条件，提出并验证可行的研究改进。"
            context = string_field(body, "ideas", 40000) or string_field(body, "context", 40000)
            body = dict(body, title=title, goal=goal, context=context, mode="ssh", command="")
        task = new_task(body)
        with self.lock:
            task["aiServiceId"] = self._select_ai_service_id(body)
            if task["mode"] == "ssh" and not guided and not self._remote_configured():
                raise InputError("请先设置 SSH 地址、用户和远程代码目录。")
            if task["mode"] == "ssh":
                task["gpuRequest"] = gpu_request(body, self.settings["allowedGpuUuids"])
            task["command"] = self._nonsecret_text(task["command"], reject=True)
            for key in ("title", "goal", "references", "context", "template", "command", "profile", "journal",
                        "metricSpecs", "literatureBenchmarks"):
                self._reject_secrets(task[key])
            if guided:
                self._prepare_guided(task, body)
            if is_reproduction:
                state = self._prepare_reproduction(task, body)
                task.update(workflow="reproduction", reproduction=state, status="decision", phase="准备复现材料",
                            progress=None, summary="等待查证材料、准备适配器和登记实验计划。")
            kind = ("论文复现" if is_reproduction else "文献驱动研究" if guided
                    else {"demo": "演示研究", "local": "本机实验", "ssh": "SSH 实验"}[task["mode"]])
            self.tasks = {task["id"]: task, **self.tasks}
            config = self._task_settings(task)
            if not is_reproduction:
                self.run_configs[task["id"]] = config
            self._record(task, f"提交{kind}，每轮实验预算 {task['budgetMinutes']:g} 分钟。", source="researcher")
            if config["aiServiceName"] and task["mode"] != "demo":
                self._record(task, f"选择 AI 服务「{config['aiServiceName']}」。", source="researcher")
            if guided:
                count = len(task["guided"]["papers"])
                self._record(task, f"已登记 {count} 篇研究者提交的论文。分析后将主动检索相关论文。")
            self._save()
            self._dispatch()
            if task["journal"]["name"]:
                self._start_journal(task, task["journal"])
        return task["id"]

    def update_task_gpu(self, task_id, body):
        with self.lock:
            task = self._task(task_id, writable=True)
            if (task["mode"] != "ssh" or task_id in self.workers
                    or task_id in self.direction_regeneration_jobs
                    or task["status"] not in {"queued", "direction", "stopped", "guided_error", "decision"}):
                raise InputError("请在 SSH 实验未运行时修改 GPU 设置。")
            if "gpuRequest" not in body:
                raise InputError("请选择实验使用的 GPU 模式。")
            request = gpu_request(body, self.settings["allowedGpuUuids"])
            if request == task.get("gpuRequest"):
                return
            task.update(gpuRequest=request, updatedAt=timestamp())
            self.gpu_retry_at.pop(task_id, None)
            modes = {"auto": "自动选择一张 GPU", "specific": f"指定 {request['uuid']}", "cpu": "仅 CPU"}
            guided = task.get("guided")
            if guided:
                guided.pop("codeGeneration", None)
            regenerate = guided and guided.get("design")
            if regenerate:
                guided["regenerateForGpu"] = True
            note = "本轮将按新设备重新生成实验代码。" if regenerate else ""
            self._record(task, f"实验资源设置为{modes[request['mode']]}。{note}", source="researcher")
            self._save()
            self._dispatch()

    def _remote_configured(self):
        return all(self.settings[key] for key in ("remoteHost", "remoteUser", "codeDir"))

    def _remote_target(self):
        return {key: self.settings[key] for key in REMOTE_TARGET_FIELDS}

    def _experiment_asset_root(self, settings):
        explicit = _asset_root(settings.get("assetRoot"))
        return explicit if self._nonsecret_text(explicit, settings=settings) == explicit else ""

    def _guided_target_matches(self, guided, settings=None):
        target = self._remote_target()
        return target == guided.get("target") and (
            settings is None or target == {key: settings.get(key) for key in REMOTE_TARGET_FIELDS})

    def _check_guided_target(self, guided):
        if not self._guided_target_matches(guided):
            raise InputError("运行设置中的服务器目标已变更。请恢复此任务确认的服务器与代码目录，或发起新的研究。")

    def _disk_space_target_ready(self, task):
        guided = task.get("guided") or {}
        return (task["mode"] == "ssh" and not task.get("archivedAt")
                and (guided.get("environment") or {}).get("verified") is True
                and self._remote_configured() and self._guided_target_matches(guided))

    def _can_refresh_disk_space(self, task):
        return (task["id"] not in self.environment_jobs and self._task_is_idle(task)
                and self._disk_space_target_ready(task))

    def _conda_environment_target_ready(self, task):
        guided = task.get("guided") or {}
        pending_direction = task["status"] == "direction" and guided.get("stage") == "choose" and not guided.get("target")
        return (task["mode"] == "ssh" and not task.get("archivedAt") and self._remote_configured()
                and (pending_direction or self._guided_target_matches(guided)))

    def _can_manage_conda_environment(self, task):
        return (task["id"] not in self.environment_jobs and self._task_is_idle(task)
                and self._conda_environment_target_ready(task))

    def _environment_probe_settings(self, task, conda):
        keys = (*REMOTE_TARGET_FIELDS, "remotePassword")
        settings = {key: self.settings[key] for key in keys}
        if not conda:
            settings["remotePython"] = _task_remote_python(task, self.settings["remotePython"])
            settings["assetRoot"] = self._experiment_asset_root(dict(settings, assetRoot=self.settings["assetRoot"]))
        return settings

    def refresh_disk_space(self, task_id):
        return self._refresh_environment_inventory(task_id, conda=False)

    def refresh_conda_environments(self, task_id):
        return self._refresh_environment_inventory(task_id, conda=True)

    def _refresh_environment_inventory(self, task_id, *, conda):
        can_refresh = self._can_manage_conda_environment if conda else self._can_refresh_disk_space
        target_ready = self._conda_environment_target_ready if conda else self._disk_space_target_ready
        probe = probe_conda_environments if conda else probe_disk_space
        label = "Conda 环境清单" if conda else "磁盘空间"
        with self.lock:
            task = self._task(task_id, writable=True)
            if not can_refresh(task):
                raise InputError(f"请在任务空闲且实验服务器设置有效时刷新{label}。")
            settings = self._environment_probe_settings(task, conda)
            environment = task["guided"]["environment"]
            previous_update = task["updatedAt"]
            attempt = task["attempt"]
            stop = threading.Event()
            self.environment_jobs[task_id] = stop
        try:
            try:
                result = probe(settings, lambda _event: None, stop)
            except (GuidedRunError, TimeoutError) as error:
                message = self._nonsecret_text(str(error), settings=settings)[:350]
                raise InputError(message or f"无法刷新实验服务器{label}。") from None
            with self.lock:
                if self.closed or stop.is_set() or not result:
                    raise InputError(f"{label}检查已停止，请稍后重试。")
                current = self._task(task_id, writable=True)
                if (current is not task or current["updatedAt"] != previous_update or current["attempt"] != attempt
                        or current["guided"]["environment"] is not environment or not self._task_is_idle(current)
                        or not target_ready(current) or self._environment_probe_settings(current, conda) != settings):
                    raise InputError(f"任务或服务器设置已更新，请重新刷新{label}。")
                facts = _conda_inventory(result) if conda else {key: result[key] for key in ("diskSpace", "diskCheckedAt")}
                self._reject_secrets(facts, settings)
                guided = dict(current["guided"], environment=dict(environment, **facts))
                if conda:
                    guided["condaEnvironmentTarget"] = self._remote_target()
                found = bool(facts["condaEnvironments" if conda else "diskSpace"])
                message = f"已刷新实验服务器{label}。" if found or conda else "本次未能读取实验目录的磁盘空间。"
                self._save_environment_update(current, guided, message, "info" if found or conda else "warning")
                return copy.deepcopy(facts)
        finally:
            with self.lock:
                self.environment_jobs.pop(task_id, None)

    def _save_environment_update(self, task, guided, message, level="info"):
        task_id = task["id"]
        updated = dict(task, guided=guided, logs=list(task["logs"]), updatedAt=timestamp())
        self.tasks[task_id] = updated
        try:
            self._save()
        except (OSError, ValueError):
            self.tasks[task_id] = task
            raise
        try:
            self._record(updated, message, level, "researcher")
        except (OSError, sqlite3.Error):
            pass  # The environment settings have already been saved.

    def select_conda_environment(self, task_id, body):
        prefix = body.get("prefix")
        if not isinstance(prefix, str) or (prefix and not _conda_absolute_path(prefix)):
            raise InputError("请选择已扫描的 Conda 环境，或重置为默认解释器。")
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_manage_conda_environment(task):
                raise InputError("请在任务空闲且实验服务器设置有效时修改 Conda 环境。")
            guided = task["guided"]
            target = self._remote_target()
            interpreter = ""
            name = ""
            if prefix:
                if guided.get("condaEnvironmentTarget") != target:
                    raise InputError("请先刷新当前实验服务器的 Conda 环境清单。")
                inventory = _conda_inventory(guided["environment"])["condaEnvironments"]
                row = next((item for item in inventory if item.get("prefix") == prefix), None)
                if row is None or not row["compatible"]:
                    raise InputError("请从当前扫描结果选择包含 Python 3.8 或更新版本的 Conda 环境。")
                interpreter, name = row["pythonExecutable"], row["name"]
            fields = {"selectedCondaPrefix": prefix, "selectedCondaPython": interpreter}
            selected = dict(fields, selectedCondaTarget=target if prefix else None)
            self._reject_secrets(selected)
            if any(guided.get(key) != value for key, value in selected.items()):
                message = f"已选择 Conda 环境「{name}」用于下一次执行。" if prefix else "任务已改用默认远程 Python 解释器。"
                self._save_environment_update(task, dict(guided, **selected), message)
            return fields

    def _store_guided_environment(self, guided, facts, settings):
        target = {key: (settings or self.settings).get(key) for key in REMOTE_TARGET_FIELDS}
        result = dict(facts)
        if all(key in result for key in CONDA_INVENTORY_FIELDS):
            result.update(_conda_inventory(result))
            guided["condaEnvironmentTarget"] = target
        elif guided.get("condaEnvironmentTarget") == target:
            previous = guided.get("environment") or {}
            result.update({key: previous[key] for key in CONDA_INVENTORY_FIELDS if key in previous})
        else:
            guided.pop("condaEnvironmentTarget", None)
        guided["environment"] = result
        return result

    def _paper_dir(self, task_id):
        return self.data_dir / "guided" / task_id / "papers"

    def _prepare_reproduction(self, task, body):
        rows = body.get("papers")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    self._reject_secrets({key: row.get(key) for key in ("title", "url", "excerpt", "filename")})
        try:
            state = reproduction.new_task_fields(body["reproduction"])
            papers = prepare_papers(rows, self._paper_dir(task["id"]))
        except (TypeError, ValueError) as error:
            raise InputError(str(error)) from None
        state.update(source=papers[0]["url"] or papers[0]["filename"] or papers[0]["title"], papers=papers,
                     materials=None, validationReport=None, inputBinding=None, error="", runs=[], formalExposures={})
        self._reject_secrets(state)
        return state

    def update_reproduction(self, task_id, body):
        action = body.get("action")
        with self.lock:
            task = self._task(task_id, writable=True)
            state = task.get("reproduction")
            if not state or not self._task_is_idle(task):
                raise InputError("请在论文复现任务空闲时执行该操作。")
            self._reject_secrets(body)
            try:
                if action == "analyse":
                    paths = repository_paths(body.get("repoFiles", (state.get("adapter") or {}).get("repoFiles", [])),
                                             state["mode"])
                    return self._queue_reproduction(task, {"action": action, "repoFiles": paths}, "查证参数与资料")
                if action == "run":
                    phase = body.get("phase")
                    if phase not in ("validation", "formal") or not state.get("adapter") or not state.get("plan"):
                        raise ValueError("请先保存已审阅的适配器并登记试验计划。")
                    if phase == "formal" and (not state.get("frozen") or state.get("formalResults")):
                        raise ValueError("正式评估需要已冻结且尚未完成评估的方案。")
                    if phase == "validation" and (state.get("frozen") or state.get("validationResults")):
                        raise ValueError("此计划已完成验证。如需改变条件请登记新的试验计划。")
                    label = "运行敏感性验证" if phase == "validation" else "运行冻结后的正式评估"
                    return self._queue_reproduction(task, {"action": action, "phase": phase}, label)
                if action == "adapter":
                    updated = reproduction.bind_adapter(state, validate_adapter(state, body))
                elif action == "freeze":
                    if not state.get("inputBinding"):
                        raise ValueError("须先完成验证阶段，才能固定实际输入。")
                    updated = reproduction.update_state(state, {"action": action, "binding": state["inputBinding"],
                                                               "reviewReason": body.get("reviewReason")})
                else:
                    updated = reproduction.update_state(state, body)
            except (TypeError, ValueError) as error:
                raise InputError(self._nonsecret_text(str(error))) from None
            notes = {"evidence": "已保存参数证据。", "decide": "已记录参数裁决及理由。", "adapter": "已保存研究者审阅的适配器。",
                     "plan": "已登记配对试验计划，等待验证。", "freeze": "已冻结正式评估方案和输入指纹。"}
            if updated is not state:
                if not updated["validationResults"]:
                    updated = dict(updated, inputBinding=None, validationReport=None)
                label = "方案已冻结，等待正式评估" if updated.get("frozen") else "准备论文本轮复现"
                updated_task = dict(task, reproduction=dict(updated, error=""), status="decision", phase=label,
                                    progress=None, updatedAt=timestamp(), summary=notes[action])
                self._save_workflow_task(updated_task, notes[action])
            return {"status": self.tasks[task_id]["status"]}

    def _queue_reproduction(self, task, job, label):
        task_id = task["id"]
        settings = self._task_settings(task)
        state = dict(task["reproduction"], error="")
        queued = dict(task, reproduction=state, status="queued", phase=f"等待{label}", progress=None,
                      decision=None, updatedAt=timestamp(), summary=f"{label}已进入实验队列。")
        self._save_workflow_task(queued, f"请求{label}。")
        self.run_configs[task_id] = dict(settings, reproductionJob=dict(job, label=label))
        self._dispatch()
        return {"status": self.tasks[task_id]["status"]}

    def _dispatch_reproduction(self, task):
        task_id = task["id"]
        settings = self.run_configs.pop(task_id)
        job = settings["reproductionJob"]
        stop = threading.Event()
        self.workers[task_id] = stop
        task.update(status="planning", phase=job["label"], progress=None, updatedAt=timestamp())
        if job["action"] == "run":
            task["attempt"] += 1
            task["attemptBestMetric"] = None
        self._start_activity(task, job["label"], "prepare")
        task["summary"] = summarize_task(task)
        self._save()
        threading.Thread(target=self._work_reproduction, args=(task_id, stop, settings), daemon=True).start()

    def _work_reproduction(self, task_id, stop, settings):
        started = time.monotonic()
        job = settings["reproductionJob"]
        with self.lock:
            snapshot = copy.deepcopy(self._task(task_id))
        state = snapshot["reproduction"]
        deadline = started + snapshot["budgetMinutes"] * 60
        messages = {"decision": "复现材料已就绪", "completed": "正式评估已完成", "failed": "论文复现待处理",
                    "stopped": "论文复现已停止"}
        status, error, updates = "decision", "", {}
        run = None

        def emit(event):
            with self.lock:
                active = self._task(task_id)
                if event["kind"] == "log":
                    self._record(active, event["message"], event.get("level", "info"), source="runner", settings=settings)
                elif event["kind"] == "progress":
                    active["progress"] = event["value"]
                elif event["kind"] == "metric":
                    active["metrics"].append({"time": timestamp(), "name": event["name"], "value": event["value"],
                                              "step": event.get("step"), "attempt": active["attempt"]})
                    del active["metrics"][:-400]
                active["updatedAt"] = timestamp()
                self._save(force=False)

        try:
            if job["action"] == "analyse":
                sources, warnings = collect_materials(state["papers"], self._paper_dir(task_id), state,
                                                      job["repoFiles"], stop, min(deadline, started + 120))
                updates["materials"] = {"sources": [{k: v for k, v in row.items() if k != "content"} for row in sources],
                                        "warnings": warnings, "repoFiles": job["repoFiles"]}
                if not stop.is_set() and sources:
                    if all(settings[key] for key in ("aiBaseUrl", "aiModel", "apiKey")):
                        updates.update(analyse_materials(snapshot, settings, sources, stop, deadline))
                        updates["materials"]["sources"].extend(updates.pop("additionalSources"))
                        warnings.extend(updates.pop("additionalWarnings"))
                        if not state["parameters"] and updates["suggestedParameters"]:
                            checked = reproduction.update_state(state, {"action": "evidence",
                                                                         "parameters": updates["suggestedParameters"]})
                            updates["parameters"] = checked["parameters"]
                    else:
                        warnings.append("已收集材料。配置本任务的 AI 服务可生成参数与实现建议，也可手动登记。")
                elif not stop.is_set():
                    warnings.append("未读取到可查证的内容，请提供可访问的论文、附件或方法摘录。")
            else:
                phase = job["phase"]
                root = self._paper_dir(task_id).parent / "reproduction"
                run_id = uuid4().hex
                run = {"id": run_id, "phase": phase, "planSha256": state["plan"]["sha256"],
                       "attempt": snapshot["attempt"], "startedAt": timestamp()}
                cache, binding = prepare_inputs(state, root, emit, stop, deadline)
                if phase == "formal":
                    if binding != state["frozen"]["binding"] or state["plan"]["sha256"] != state["frozen"]["planSha256"]:
                        raise ValueError("实际输入或计划与冻结清单不一致。")
                    self._register_formal_use(task_id, state, binding)
                with self.lock:
                    task = self._task(task_id)
                    task.update(status="running", phase=job["label"], progress=0, updatedAt=timestamp())
                    self._start_activity(task, job["label"], "run")
                    self._save()
                rows = execute_trials(state, phase, state["plan"]["trials"], cache, binding,
                                      root / "runs" / run_id, emit, stop, deadline)
                if rows is not None:
                    result = reproduction.record_results(state, phase, rows)
                    if phase == "validation":
                        updates.update(validationResults=result["validationResults"], inputBinding=binding,
                                       validationReport=reproduction.make_report(result, result["validationResults"]))
                        messages["decision"] = "敏感性验证完成，等待冻结方案"
                    else:
                        updates.update(formalResults=result["formalResults"], report=result["report"])
                        status = "completed"
        except (OSError, ValueError, RuntimeError) as exc:
            status, error = "failed", self._nonsecret_text(str(exc), settings=settings)[:1500]
        except Exception as exc:
            status, error = "failed", f"论文复现操作异常（{type(exc).__name__}）。"
        finally:
            with self.lock:
                task = self._task(task_id)
                if stop.is_set():
                    status, error = "stopped", "操作已停止，可重试未完成的阶段。"
                    updates = {"materials": updates["materials"]} if "materials" in updates else {}
                current = task["reproduction"]
                current.update(self._nonsecret_value(updates, settings), error=error)
                if run:
                    run.update(status=status if status != "decision" else "completed", finishedAt=timestamp(), error=error)
                    current["runs"] = [run, *current["runs"]][:20]
                task.update(status=status, phase=messages[status], updatedAt=timestamp(),
                            progress=100 if status == "completed" else None)
                task["activeSeconds"] += round(time.monotonic() - started, 1)
                task.pop("activity", None)
                task["summary"] = summarize_task(task)
                self.workers.pop(task_id, None)
                self._record(task, error or messages[status], "warning" if error else "info", settings=settings)
                self._save()
                self._dispatch()

    def _register_formal_use(self, task_id, state, binding):
        formal_files = [row["sha256"] for row in binding["files"] if row["phase"] == "formal"]
        shared_assets = [row["sha256"] for row in binding["files"]
                         if row["phase"] == "shared" and row["path"].startswith("assets/")]
        exposed = sorted(set(formal_files or shared_assets))
        if not exposed:
            exposed = ["adapter-generated-formal-input"]
        frozen_id = state["frozen"]["sha256"]
        with self.lock:
            current = self._task(task_id)["reproduction"]
            uses = current["formalExposures"]
            if any(digest in uses and uses[digest] != frozen_id for digest in exposed):
                raise ValueError("这份正式数据已用于另一份方案。请绑定独立的正式数据后再评估。")
            uses.update({digest: frozen_id for digest in exposed})
            self._save()

    def _prepare_guided(self, task, body):
        rows = body.get("papers")
        notes = string_field(body, "environmentNotes", 8000)
        datasets = cleaned_rows(validate_datasets, body.get("datasets", []))
        self._reject_secrets(datasets)
        self._reject_secrets(notes)
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    self._reject_secrets({key: row.get(key) for key in ("title", "url", "excerpt", "filename")})
        papers = cleaned_rows(lambda value: prepare_papers(value, self._paper_dir(task["id"])), rows)
        for paper in papers:
            paper["origin"] = "submitted"
        task["guided"] = {"stage": "literature", "workflowVersion": 1, "papers": papers, "analyses": [], "directions": [],
                          "selectedDirectionId": "", "notes": "", "environmentNotes": notes,
                          "environment": {}, "datasets": datasets, "design": None, "error": "",
                          "literatureDiscovery": {"status": "pending", "count": 0, "queries": [], "warnings": [],
                                                  "message": "等待分析研究者提交的论文。"}}
        entries = [" · ".join(dict.fromkeys(filter(None, (paper["title"], paper["url"], paper["filename"]))))
                   for paper in papers]
        task.update(references="\n".join(entries)[:16000], phase="等待文献分析")

    def _reject_secrets(self, value, settings=None):
        if isinstance(value, str):
            self._nonsecret_text(value, reject=True, settings=settings)
        elif isinstance(value, (list, dict)):
            for entry in value.values() if isinstance(value, dict) else value:
                self._reject_secrets(entry, settings=settings)

    def _nonsecret_text(self, text, reject=False, settings=None):
        secrets = {row["apiKey"] for row in self.ai_services.values()}
        secrets.update(config.get(key, "") for config in (self.settings, settings or {}) for key in SECRETS)
        for value in sorted(secrets, key=len, reverse=True):
            if not value or value not in text:
                continue
            pattern = re.escape(value) if len(value) >= 4 else rf"(?<!\w){re.escape(value)}(?!\w)"
            if reject and re.search(pattern, text):
                raise InputError("任务内容包含已配置的密钥或口令。请在连接设置中单独管理凭据。")
            text = re.sub(pattern, "[已隐藏]", text)
        return text

    def _nonsecret_value(self, value, settings):
        if isinstance(value, str):
            return self._nonsecret_text(value, settings=settings)
        if isinstance(value, list):
            return [self._nonsecret_value(item, settings) for item in value]
        if isinstance(value, dict):
            return {key: self._nonsecret_value(item, settings) for key, item in value.items()}
        return value

    def _dispatch(self):
        if self.closed:
            return
        now = time.monotonic()
        next_gpu_check = None
        for task in reversed(self.tasks.values()):
            if len(self.workers) >= self.settings["maxParallel"]:
                break
            task_id = task["id"]
            if task.get("archivedAt") or task["status"] != "queued" or task_id in self.workers:
                continue
            retry_at = self.gpu_retry_at.get(task_id, 0)
            if retry_at > now:
                next_gpu_check = min(next_gpu_check, retry_at) if next_gpu_check is not None else retry_at
                continue
            self.gpu_retry_at.pop(task_id, None)
            if task.get("reproduction"):
                self._dispatch_reproduction(task)
                continue
            guided = task.get("guided")
            literature = guided and guided["stage"] == "literature"
            settings = self.run_configs[task_id]
            preparing_datasets = bool(guided and not literature and settings.get("preparedDatasets") is None)
            preparing_baseline = bool(guided and _workflow_needs_baseline(guided, settings))
            needs_design = guided and (not guided.get("design") or guided.get("regenerateForGpu")
                                       or guided.get("regenerateForInputs"))
            reviewing_candidate = bool(guided and guided.get("workflowVersion") == 1
                                       and (needs_design or not _workflow_execution_approved(guided, settings)))
            if preparing_datasets:
                settings["dataPreparationBudgetHours"] = self.settings["dataPreparationBudgetHours"]
            if guided:
                settings.update(modelAutoDownload=self.settings["modelAutoDownload"], modelMirror=self.settings["modelMirror"])
            if task["mode"] == "ssh" and not literature:
                if guided and not self._guided_target_matches(guided, settings):
                    self._mark_gpu_wait(task, "等待恢复实验服务器的 SSH 设置")
                    continue
                if guided and guided.get("selectedCondaPrefix") and guided.get("selectedCondaTarget") != guided.get("target"):
                    self._mark_gpu_wait(task, "等待重新确认任务的 Conda 环境")
                    continue
                request = task["gpuRequest"]
                same_target = self._gpu_target(settings) == self._gpu_target(self.settings)
                allowed = self.settings["allowedGpuUuids"] if same_target else []
                if request["mode"] != "cpu" and not same_target:
                    self._mark_gpu_wait(task, "等待恢复实验服务器的 SSH 设置")
                    continue
                needs_preflight = guided and guided.get("workflowVersion") == 1 and (
                    guided.get("modelAssets") or model_requirements(guided))
                if not (preparing_datasets or preparing_baseline or reviewing_candidate or needs_preflight):
                    unavailable = self._gpu_permission_wait(request, allowed)
                    if unavailable:
                        self._mark_gpu_wait(task, unavailable)
                        continue
                if same_target:
                    settings.update(remotePassword=self.settings["remotePassword"],
                                    remotePython=_task_remote_python(task, self.settings["remotePython"]))
                    if guided and settings.get("codeDir") == self.settings["codeDir"]:
                        settings["assetRoot"] = self.settings["assetRoot"]
                settings.update(gpuRequest=request.copy(), allowedGpuUuids=list(allowed))
            stop = threading.Event()
            self.workers[task_id] = stop
            self.run_configs.pop(task_id)
            if literature:
                task.update(status="planning", phase="整理参考文献", progress=0, updatedAt=timestamp())
                self._start_activity(task, "整理参考文献", "prepare")
                self._record(task, "任务已出队，开始文献分析。")
                task["summary"] = summarize_task(task)
                self._save()
                threading.Thread(target=self._work_literature, args=(task_id, stop, settings), daemon=True).start()
                continue
            waiting_for_gpu = task.get("gpuWaiting", False)
            resuming = (waiting_for_gpu or settings.get("preparedDatasets") is not None
                        or settings.get("resourceRecovery") or settings.get("workflowResume"))
            if preparing_datasets or preparing_baseline or not waiting_for_gpu or needs_design:
                task.update(status="planning", phase="整理研究方向", progress=0, updatedAt=timestamp(), decision=None)
                if guided:
                    guided["stage"] = ("data" if preparing_datasets else "baseline" if preparing_baseline
                                       else "design" if needs_design or reviewing_candidate else "deploy")
                    task["phase"] = (DATASET_PREPARATION_PHASE if preparing_datasets
                                     else "重现文献方法代码" if preparing_baseline
                                     else "设计实验与生成代码" if needs_design else "准备部署")
                    guided.pop("remotePath", None)
                    guided.pop("remoteOutputPath", None)
                    self._start_activity(task, task["phase"], "prepare")
                task.pop("gpuAllocation", None)
                if not resuming:
                    task["attempt"] += 1
                    task["attemptBestMetric"] = None
                    task["lastRunExitCode"] = None
                    if guided:
                        guided.pop("executionSteps", None)
                        guided.pop("executionBlocker", None)
                        guided.pop("repairPending", None)
                    self._record(task, f"任务已出队，开始第 {task['attempt']} 轮研究。")
                if preparing_datasets:
                    guided["dataPreparation"] = {"status": "running", "total": len(_experiment_datasets(guided)),
                                                 "attempt": task["attempt"], "startedAt": timestamp(),
                                                 "budgetHours": settings["dataPreparationBudgetHours"]}
                if preparing_baseline:
                    receipt = guided.setdefault("baselineReproduction", {})
                    receipt.update(status="running", startedAt=timestamp(), attempt=task["attempt"], message="正在核对并生成文献方法代码。")
                self._save()
            worker = self._work_baseline if preparing_baseline and not preparing_datasets else self._work
            threading.Thread(target=worker, args=(task_id, stop, settings), daemon=True).start()
        if next_gpu_check is not None and self.gpu_retry_timer is None:
            self.gpu_retry_timer = threading.Timer(max(0, next_gpu_check - time.monotonic()), self._retry_gpu_queue)
            self.gpu_retry_timer.daemon = True
            self.gpu_retry_timer.start()

    def _retry_gpu_queue(self):
        with self.lock:
            self.gpu_retry_timer = None
            self._dispatch()

    def _mark_gpu_wait(self, task, reason):
        if task["status"] == "queued" and task["phase"] == reason:
            return
        task.update(status="queued", phase=reason, progress=None, updatedAt=timestamp())
        task.pop("activity", None)
        if task.get("gpuWaitReason") != reason:
            self._record(task, f"{reason}。")
        task["gpuWaitReason"] = reason
        task["summary"] = summarize_task(task)
        self._save()

    def _start_activity(self, task, label, kind):
        task["activity"] = {"label": label, "startedAt": timestamp(), "kind": kind}

    def _guided_progress(self, task_id, phase, message, progress=None, level="info", kind=None, source="system"):
        with self.lock:
            task = self._task(task_id)
            task.update(phase=phase, progress=progress, updatedAt=timestamp())
            if kind:
                self._start_activity(task, message, kind)
            else:
                task.pop("activity", None)
            self._record(task, message, level, source)
            task["summary"] = summarize_task(task)
            self._save()

    def _require_ai(self, settings):
        if not all(settings[key] for key in ("aiBaseUrl", "aiModel", "apiKey")):
            service = settings.get("aiServiceName")
            label = f"「{service}」" if service else "本任务的 AI 服务"
            raise InputError(f"请在「运行设置」补齐{label}的接口地址、模型名称和 API 密钥。")

    def _guided_model_call(self, task_id, settings, stop, operation, paper_id=None, *, retry_deadline=True):
        if stop.is_set():
            raise InterruptedError("已停止等待模型。")
        with self.lock:
            initial_label = self._task(task_id)["activity"]["label"]
        try:
            return operation(settings)
        except ModelRequestError as error:
            if stop.is_set():
                raise InterruptedError("已停止等待模型。") from error
            if (not error.retryable or (not retry_deadline and isinstance(error, ModelDeadlineError))
                    or (error.retry_after is not None and error.retry_after > AUTO_RETRY_LIMIT)):
                raise
            delay = max(1, error.retry_after or 2)
            reason = self._nonsecret_text(str(error), settings=settings)

        with self.lock:
            task = self._task(task_id)
            task["guided"]["retry"] = {
                "attempt": 2, "maxAttempts": 2, "reason": reason,
                "nextAt": (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat(timespec="milliseconds"),
            }
            if paper_id:
                self._update_guided_paper(task_id, paper_id, "retrying", "正在等待自动重试。")
            self._start_activity(task, "响应暂未完成，准备自动重试。", "retry")
            task["updatedAt"] = timestamp()
            self._record(task, f"{reason} {delay:g} 秒后自动重试一次。", "warning", "ai")
            self._save()

        try:
            if stop.wait(delay):
                raise InterruptedError("已停止等待模型。")
            with self.lock:
                task = self._task(task_id)
                task["guided"]["retry"]["nextAt"] = ""
                if paper_id:
                    self._update_guided_paper(task_id, paper_id, "analysing", "已发起第 2 次分析请求。")
                self._start_activity(task, initial_label, "model")
                task["updatedAt"] = timestamp()
                self._record(task, "已重新提交模型请求，继续等待响应。", source="ai")
                self._save()
            return operation(dict(settings, guidedRequestTimeoutScale=1.5))
        finally:
            with self.lock:
                self._task(task_id)["guided"].pop("retry", None)

    def _guided_environment(self, task_id, settings, notes, stop):
        result = {"notes": notes, "verified": False}
        if not all(settings[key] for key in ("remoteHost", "remoteUser", "codeDir")):
            result["message"] = "尚未配置实验服务器，方向的资源可行性需在部署前核对。"
            self._guided_progress(task_id, "实验环境待核实", result["message"], level="warning")
            return result
        self._guided_progress(task_id, "探测实验环境", "正在读取指定服务器的 Python、CPU、内存、磁盘空间与 GPU 配置。", kind="environment")
        try:
            facts = probe_environment(settings, lambda event: self._events(task_id, event, settings), stop)
            self._reject_secrets(facts)
            return {**facts, **result, "verified": True}
        except (RuntimeError, ValueError, OSError) as error:
            result["message"] = "服务器环境未核实。" + self._nonsecret_text(str(error), settings=settings)[:280]
            self._guided_progress(task_id, "实验环境待核实", result["message"], level="warning")
            return result

    def _work_literature(self, task_id, stop, settings):
        error = ""
        directions = []
        started = time.monotonic()
        try:
            self._require_ai(settings)
            with self.lock:
                snapshot = copy.deepcopy(self._task(task_id))
            if not self._analyse_guided_papers(task_id, snapshot, settings, stop, "submitted", 0, 36):
                return
            self._discover_guided_papers(task_id, settings, stop)
            if stop.is_set():
                return
            with self.lock:
                snapshot = copy.deepcopy(self._task(task_id))
            if not self._analyse_guided_papers(task_id, snapshot, settings, stop, "discovered", 52, 80):
                return
            with self.lock:
                snapshot = copy.deepcopy(self._task(task_id))
            guided = snapshot["guided"]
            if not guided["analyses"]:
                raise InputError("未读到可用于分析的文献。请用可访问的论文链接、可提取文本的附件或粘贴带实验细节的摘录发起分析。")
            environment = self._guided_environment(task_id, settings, guided["environmentNotes"], stop)
            if stop.is_set():
                return
            with self.lock:
                environment = self._store_guided_environment(self._task(task_id)["guided"], environment, settings)
            self._guided_progress(task_id, "综合文献并拟定研究点", "AI 正在综合已提交及检索所得论文，比较研究缺口和实验条件。", 85,
                                  kind="model", source="ai")
            model_environment = guided_model_environment(
                environment, snapshot.get("gpuRequest"), settings["allowedGpuUuids"],
            )
            directions = self._guided_model_call(
                task_id, settings, stop, lambda config: propose_directions(snapshot, config, guided["analyses"], model_environment),
            )
            self._reject_secrets(directions, settings)
        except (ValueError, RuntimeError, OSError) as failure:
            error = self._nonsecret_text(str(failure), settings=settings)[:500] or "文献分析暂未完成。"
        except Exception:
            error = "文献分析遇到内部错误。请检查运行设置后重试。"
        finally:
            with self.lock:
                task = self._task(task_id)
                guided = task["guided"]
                guided.pop("retry", None)
                if stop.is_set():
                    pause_active_papers(guided)
                    guided.update(stage="finished", error="", resumeStage="literature")
                    task.update(status="stopped", phase="研究已停止")
                    message, level = "已停止文献分析并保留已提取的资料。", "info"
                elif error:
                    pause_active_papers(guided)
                    guided.update(stage="literature_error", error=error)
                    task.update(status="guided_error", phase="文献分析待继续")
                    message, level = error, "warning"
                else:
                    guided.update(stage="choose", directions=directions, error="")
                    task.update(status="direction", phase="等待选择研究方向", progress=100)
                    message, level = f"已提出 {len(directions)} 个研究方向，等待研究者选择一项。", "info"
                task["updatedAt"] = timestamp()
                task.pop("activity", None)
                self.workers.pop(task_id, None)
                self._record(task, f"{message} 本阶段用时 {time.monotonic() - started:.1f} 秒。", level)
                task["summary"] = summarize_task(task)
                self._save()
                self._dispatch()

    def _analyse_guided_papers(self, task_id, snapshot, settings, stop, origin, start, finish):
        guided = snapshot["guided"]
        previous = {item["paperId"] for item in guided["analyses"]}
        papers = [paper for paper in guided["papers"] if paper.get("origin", "submitted") == origin]
        category = "已提交论文" if origin == "submitted" else "相关论文"
        for index, paper in enumerate(papers, 1):
            if stop.is_set():
                return False
            if paper["id"] in previous:
                continue
            label = paper["title"] or paper["filename"] or f"文献 {index}"
            phase = f"{category} {index}/{len(papers)}"
            unit = (finish - start) / len(papers)
            self._update_guided_paper(task_id, paper["id"], "reading", "正在提取可访问的资料。")
            self._guided_progress(task_id, f"读取{phase}", f"正在读取「{label}」。", round(start + unit * (index - 1)), kind="read")
            try:
                evidence = self._read_guided_paper(task_id, paper, settings)
            except (ValueError, OSError) as failure:
                message = self._nonsecret_text(str(failure))[:350] if isinstance(failure, ValueError) else "无法读取资料。"
                self._update_guided_paper(task_id, paper["id"], "unavailable", message)
                self._guided_progress(task_id, f"读取{phase}", f"「{label}」未获得可用资料。{message}",
                                      round(start + unit * index), "warning")
                continue
            if stop.is_set():
                return False
            metadata_only = evidence.get("type") == "doi_metadata" or evidence.get("type", "").endswith("_metadata")
            source = "system" if metadata_only else "ai"
            detail = "正在整理书目信息。" if metadata_only else "AI 正在提取方法、数据集和评测信息。"
            self._update_guided_paper(task_id, paper["id"], "analysing", detail)
            self._guided_progress(task_id, f"分析{phase}", f"「{label}」{detail}", round(start + unit * (index - 0.5)),
                                  kind="read" if metadata_only else "model", source=source)
            try:
                analysis = self._guided_model_call(
                    task_id, settings, stop, lambda config: analyse_paper(snapshot, config, paper, evidence), paper["id"],
                )
                self._reject_secrets(analysis, settings)
            except (ValueError, InterruptedError):
                self._update_guided_paper(task_id, paper["id"], "paused", "本次分析未完成，可从此处继续。")
                raise
            if stop.is_set():
                return False
            self._update_guided_paper(task_id, paper["id"], "done", "已提取当前资料可核实的信息。", analysis)
            self._guided_progress(task_id, f"完成{phase}", f"已整理「{label}」的可用资料。", round(start + unit * index), source=source)
        return not stop.is_set()

    def _read_guided_paper(self, task_id, paper, settings):
        evidence = collect_paper(paper, self._paper_dir(task_id))
        if isinstance(evidence.get("text"), str):
            evidence["text"] = self._nonsecret_text(evidence["text"], settings=settings)
        return evidence

    def _discover_guided_papers(self, task_id, settings, stop):
        with self.lock:
            task = self._task(task_id)
            guided = task["guided"]
            discovery = guided.setdefault("literatureDiscovery", {})
            if discovery.get("status") in {"ready", "partial", "empty"}:
                return
            discovery.update(status="searching", message="正在根据已提交论文检索相关研究。")
            snapshot = copy.deepcopy(task)
        self._guided_progress(task_id, "检索相关论文", "正在用论文主题、方法和数据集检索相关研究。", 42, kind="read")
        found = self._find_related_literature(snapshot, settings, stop)
        if stop.is_set():
            return
        with self.lock:
            guided = self._task(task_id)["guided"]
            existing = {paper["id"] for paper in guided["papers"]}
            guided["papers"].extend(paper for paper in found["papers"] if paper["id"] not in existing)
            discovery = self._related_literature_receipt(found)
            guided["literatureDiscovery"].update(discovery)
            self._guided_progress(task_id, "相关论文检索完成", discovery["message"], 51,
                                  "warning" if found["warnings"] else "info")

    def _find_related_literature(self, snapshot, settings, stop):
        try:
            found = discover_related_papers(snapshot, stop, limit=MAX_RELATED_PAPERS)
            return self._nonsecret_value(found, settings)
        except (ValueError, RuntimeError, OSError) as error:
            detail = self._nonsecret_text(str(error), settings=settings)[:350]
            return {"papers": [], "queries": [], "warnings": [detail or "相关论文检索未完成。"]}
        except Exception:
            return {"papers": [], "queries": [], "warnings": ["相关论文检索未完成，可重新检索。"]}

    @staticmethod
    def _related_literature_receipt(found):
        count = len(found["papers"])
        if count:
            status = "partial" if found["warnings"] else "ready"
            message = f"找到 {count} 篇符合主题的相关论文。"
        elif found["warnings"]:
            status, message = "unavailable", "检索来源暂未返回符合主题的论文。可稍后重新检索。"
        else:
            status, message = "empty", "本轮没有找到符合主题的额外论文。"
        return {"status": status, "count": count, "eligibleCount": found.get("eligibleCount", count), "message": message,
                "queries": found["queries"], "warnings": found["warnings"], "checkedAt": timestamp()}

    def _can_refresh_related_literature(self, task):
        guided = task.get("guided") or {}
        return bool(guided.get("directions") and guided.get("papers")
                    and not task.get("archivedAt") and self._task_is_idle(task))

    def refresh_related_literature(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task_id in self.related_literature_jobs:
                return {"status": "searching"}
            if not self._can_refresh_related_literature(task):
                raise InputError("请在文献分析完成且任务空闲后重新检索相关论文。")
            if len(self.related_literature_jobs) >= self.settings["maxParallel"]:
                raise InputError("当前相关论文检索正忙，请稍后重试。")
            guided = task["guided"]
            previous = guided.get("literatureDiscovery") or {}
            papers = [guided_paper_preview(paper) for paper in guided["papers"] if paper.get("origin") == "discovered"]
            results = previous.get("results", papers[:MAX_RELATED_PAPERS])
            pending = dict(previous, status="searching", message="正在重新检索相关论文。", results=results)
            updated = dict(task, guided=dict(guided, literatureDiscovery=pending), updatedAt=timestamp())
            self._save_workflow_task(updated, "重新检索相关论文。")
            stop = threading.Event()
            self.related_literature_jobs[task_id] = stop
            settings = self._task_settings(task)
            snapshot = copy.deepcopy(task)
            threading.Thread(target=self._refresh_related_literature,
                             args=(task_id, snapshot, settings, stop), daemon=True).start()
            return {"status": "searching"}

    def _refresh_related_literature(self, task_id, snapshot, settings, stop):
        found = self._find_related_literature(snapshot, settings, stop)
        with self.lock:
            self.related_literature_jobs.pop(task_id, None)
            if self.closed or stop.is_set():
                return
            task = self._task(task_id)
            discovery = task["guided"]["literatureDiscovery"]
            receipt = self._related_literature_receipt(found)
            previous = discovery["results"]
            if receipt["status"] == "unavailable" and previous:
                receipt.update(results=previous, count=len(previous),
                               eligibleCount=discovery.get("eligibleCount", len(previous)),
                               message="检索来源暂未返回结果，当前显示最近一次可用清单。")
            else:
                receipt["results"] = [guided_paper_preview(paper) for paper in found["papers"]]
                receipt["analysisSources"] = found["papers"]
            discovery.update(receipt)
            task["updatedAt"] = timestamp()
            self._record(task, receipt["message"], level="warning" if found["warnings"] else "info")
            self._save()

    def _can_regenerate_directions(self, task):
        guided = task.get("guided") or {}
        discovery = guided.get("literatureDiscovery") or {}
        return bool(task["status"] == "direction" and guided.get("stage") == "choose"
                    and guided.get("directions") and not guided.get("selectedDirectionId")
                    and not guided.get("design") and not task.get("attempt") and not task.get("archivedAt")
                    and discovery.get("status") in {"ready", "partial"} and discovery.get("results")
                    and task["id"] not in self.environment_jobs and self._task_is_idle(task))

    def regenerate_directions(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task_id in self.direction_regeneration_jobs:
                return {"status": "running"}
            if not self._can_regenerate_directions(task):
                raise InputError("请在任务空闲且尚未选定研究点时重新检索相关论文，再重新生成研究点。")
            if len(self.direction_regeneration_jobs) >= self.settings["maxParallel"]:
                raise InputError("当前有其他研究点正在生成，请稍后重试。")
            settings = self._task_settings(task)
            self._require_ai(settings)
            snapshot = copy.deepcopy(task)
            guided = task["guided"]
            discovery = guided["literatureDiscovery"]
            receipt = {"status": "running", "step": "queued", "startedAt": timestamp(),
                       "sourceCheckedAt": discovery.get("checkedAt", ""),
                       "message": "正在准备分析最新检索的论文，原研究点暂时保留。"}
            updated = dict(task, guided=dict(guided, directionRegeneration=receipt), updatedAt=timestamp())
            self._save_workflow_task(updated, "请求结合最新相关论文重新生成研究点。")
            stop = threading.Event()
            self.direction_regeneration_jobs[task_id] = stop
            try:
                threading.Thread(target=self._regenerate_directions, args=(task_id, snapshot, settings, stop),
                                 daemon=True).start()
            except RuntimeError as failure:
                self.direction_regeneration_jobs.pop(task_id, None)
                self._save_workflow_task(task, "")
                raise InputError("暂时无法启动研究点生成，可稍后重试。") from failure
            return {"status": "running"}

    def _direction_regeneration_progress(self, task_id, step, message, **counts):
        with self.lock:
            task = self._task(task_id)
            task["guided"]["directionRegeneration"].update(step=step, message=message, **counts)
            self._start_activity(task, message, "model" if step == "proposing" else "read")
            task["updatedAt"] = timestamp()
            self._record(task, message)
            self._save()

    def _analyse_regeneration_papers(self, task_id, snapshot, papers, settings, stop):
        previous = {analysis["paperId"]: analysis for analysis in snapshot["guided"].get("analyses", [])}
        analyses = []
        for index, paper in enumerate(papers):
            if stop.is_set():
                raise InterruptedError("已停止重新生成研究点。")
            if paper["id"] in previous:
                analyses.append(previous[paper["id"]])
                if paper.get("origin") == "discovered":
                    paper.update(status="done", message="沿用此前已提取并核实的文献依据。")
                continue
            label = paper.get("title") or paper.get("filename") or f"文献 {index + 1}"
            self._direction_regeneration_progress(task_id, "reading", f"正在提取「{label}」的文献依据。",
                                                  papersChecked=index, papersTotal=len(papers))
            try:
                evidence = self._read_guided_paper(task_id, paper, settings)
            except (ValueError, OSError) as failure:
                message = self._nonsecret_text(str(failure), settings=settings)[:350]
                paper.update(status="unavailable", message=message or "无法读取可用于分析的论文资料。")
                continue
            analysis = self._guided_model_call(
                task_id, settings, stop, lambda config: analyse_paper(snapshot, config, paper, evidence),
            )
            self._reject_secrets(analysis, settings)
            analyses.append(analysis)
            paper.update(status="done", message="已提取当前资料可核实的信息。")
        return analyses

    def _regenerate_directions(self, task_id, snapshot, settings, stop):
        guided = snapshot["guided"]
        discovery = guided["literatureDiscovery"]
        # Release 45 kept only previews. For those records, read the original public source again.
        latest = discovery.get("analysisSources", discovery["results"])[:MAX_RELATED_PAPERS]
        submitted = [paper for paper in guided["papers"] if paper.get("origin", "submitted") == "submitted"]
        papers = [*submitted, *latest]
        guided["papers"] = papers
        changes = {}
        try:
            analyses = self._analyse_regeneration_papers(task_id, snapshot, papers, settings, stop)
            latest_ids = {paper["id"] for paper in latest}
            usable = {row["paperId"] for row in analyses if _usable_analysis(row)}
            usable_related = usable & latest_ids
            usable_submitted = usable - latest_ids
            if not usable_related:
                raise InputError("最新检索的论文尚无可核实的方法或评测证据。已保留原研究点，请重新检索或补充论文材料。")
            self._direction_regeneration_progress(task_id, "proposing", "正在综合原始论文、最新相关论文和研究想法。",
                                                  papersChecked=len(papers), papersTotal=len(papers))
            environment = guided_model_environment(guided.get("environment") or {}, snapshot.get("gpuRequest"),
                                                   settings["allowedGpuUuids"])
            directions = self._guided_model_call(
                task_id, settings, stop, lambda config: propose_directions(snapshot, config, analyses, environment),
            )
            if len(directions) < 3:
                raise InputError("当前证据不足以支持三个新研究点。已保留原候选，请补充论文材料或重新检索。")
            used = {paper_id for row in directions for paper_id in row["referencePaperIds"]}
            if not used.intersection(usable_related):
                raise InputError("新推荐尚未引用最新检索论文的有效证据。已保留原研究点，请重试。")
            if usable_submitted and not used.intersection(usable_submitted):
                raise InputError("新推荐尚未结合原提交论文中的有效证据。已保留原研究点，请重试。")
            self._reject_secrets(directions, settings)
            changes = {"papers": papers, "analyses": analyses, "directions": directions}
            status, message = "ready", f"本次结合检索所得论文生成了 {len(directions)} 个候选研究点。"
        except (ValueError, RuntimeError, OSError) as failure:
            status = "error"
            message = self._nonsecret_text(str(failure), settings=settings)[:500] or "暂未生成新的研究点，可重试。"
        except Exception:
            status, message = "error", "重新生成研究点未完成，已保留原候选，可重试。"
        with self.lock:
            self.direction_regeneration_jobs.pop(task_id, None)
            if self.closed:
                return
            task = self._task(task_id)
            guided = task["guided"]
            if stop.is_set():
                status, message = "paused", "重新生成研究点已停止，已保留原候选。"
                changes = {}
            receipt = dict(guided["directionRegeneration"], status=status, message=message, checkedAt=timestamp())
            receipt.pop("step", None)
            if changes:
                receipt.update(count=len(changes["directions"]), relatedAnalysed=len(usable_related))
            updated_guided = dict(guided, **changes, directionRegeneration=receipt)
            if changes:
                updated_guided.pop("datasetDiscovery", None)
            updated_guided.pop("retry", None)
            updated = dict(task, guided=updated_guided, updatedAt=timestamp())
            updated.pop("activity", None)
            try:
                self._save_workflow_task(updated, "")
            except (OSError, ValueError):
                task.pop("activity", None)
                guided.pop("retry", None)
                guided["directionRegeneration"].update(status="error", checkedAt=timestamp(),
                                                       message="无法保存新研究点，已保留原候选，可重试。")
                return
            self._record(updated, message, "info" if status == "ready" else "warning", source="ai")

    def _update_guided_paper(self, task_id, paper_id, status, message, analysis=None):
        with self.lock:
            guided = self._task(task_id)["guided"]
            paper = next(row for row in guided["papers"] if row["id"] == paper_id)
            paper.update(status=status, message=message)
            if analysis is not None:
                guided["analyses"].append(analysis)
            self._save()

    def search_direction_datasets(self, task_id, body):
        direction_id = string_field(body, "directionId", 80, True)
        refresh = body.get("refresh", False)
        if type(refresh) is not bool:
            raise InputError("查找请求格式无效。")
        with self.lock:
            task = self._task(task_id, writable=True)
            guided = task.get("guided") or {}
            if task_id in self.direction_regeneration_jobs:
                raise InputError("研究点正在重新生成，请完成后再查找数据。")
            if task["status"] != "direction" or guided.get("stage") != "choose":
                raise InputError("请在确认研究方向前查找数据。")
            direction = next((row for row in guided["directions"] if row["id"] == direction_id), None)
            if direction is None:
                raise InputError("请选择当前研究中的一个方向。")
            lookups = guided.setdefault("datasetDiscovery", {})
            current = lookups.get(direction_id)
            if current and (current["status"] == "searching" or not refresh):
                return copy.deepcopy(current)
            if current and current.get("checkedAt"):
                last = datetime.fromisoformat(current["checkedAt"])
                if (datetime.now(timezone.utc) - last).total_seconds() < DATASET_REFRESH_INTERVAL:
                    return copy.deepcopy(current)
            if len(self.dataset_jobs) >= DATASET_LOOKUP_LIMIT:
                return {"status": "error", "queries": [], "candidates": [],
                        "message": "GitHub 查找暂忙，可以稍后再试或手动填写链接。", "checkedAt": ""}
            job = (task_id, direction_id)
            pending = {"status": "searching", "message": "正在 GitHub 查找相关公开数据。",
                       "queries": current.get("queries", []) if current else [],
                       "candidates": current.get("candidates", []) if current else [], "checkedAt": ""}
            lookups[direction_id] = pending
            self._record(task, f"正在为方向「{direction['title']}」查找 GitHub 数据来源。")
            task["updatedAt"] = timestamp()
            self._save()
            stop = threading.Event()
            self.dataset_jobs[job] = stop
            thread = threading.Thread(target=self._lookup_direction_datasets,
                                      args=(job, copy.deepcopy(direction), copy.deepcopy(guided.get("analyses", [])), stop),
                                      daemon=True)
            thread.start()
            return copy.deepcopy(pending)

    def _lookup_direction_datasets(self, job, direction, analyses, stop):
        github = self.github
        try:
            found = dict(discover_datasets(direction, analyses, stop=stop, github=github), status="ready")
            if found.get("warning") and not found.get("candidates"):
                # Keep the last usable choices if refreshing is blocked.
                found = {"status": "error", "message": found["warning"]}
        except (ValueError, OSError) as error:
            found = {"status": "error", "message": str(error)[:350] or "暂时无法查找 GitHub 数据来源。"}
        except Exception:
            found = {"status": "error", "message": "GitHub 查找暂未完成，可以重试或手动填写链接。"}
        with self.lock:
            self.dataset_jobs.pop(job, None)
            if self.closed:
                return
            task = self._task(job[0])
            lookup = task["guided"]["datasetDiscovery"][job[1]]
            if github is not self.github:
                found = {"status": "error", "message": "GitHub 凭据已更换，请重新搜索。"}
            try:
                self._reject_secrets(found)
            except InputError:
                found = {"status": "error", "message": "查找结果无法保存，请重新查找或手动填写链接。"}
            lookup.update(found, checkedAt=timestamp())
            task["updatedAt"] = timestamp()
            if lookup["status"] == "ready":
                files = sum(len(repo["files"]) for repo in lookup.get("candidates", []))
                self._record(task, f"GitHub 查找完成，找到 {len(lookup.get('candidates', []))} 个相关仓库和 {files} 个可选数据文件。"
                                   f"{github.usage()}。")
                if lookup.get("warning"):
                    self._record(task, lookup["warning"], "warning")
            else:
                self._record(task, lookup["message"], "warning")
            self._save()

    def select_direction(self, task_id, body):
        direction_id = string_field(body, "directionId", 80, True)
        notes = string_field(body, "notes", 12000)
        with self.lock:
            task = self._task(task_id, writable=True)
            guided = task.get("guided", {})
            if task_id in self.direction_regeneration_jobs:
                raise InputError("研究点正在重新生成，请完成后再确认研究方向。")
            if task["status"] != "direction" or guided.get("stage") != "choose":
                raise InputError("当前研究无法再选择方向，请刷新状态。")
            direction = next((item for item in guided["directions"] if item["id"] == direction_id), None)
            if direction is None:
                raise InputError("请选择当前研究中的一个方向。")
            baseline_choice = None
            baseline_paper = None
            if "baselinePaperId" in body:
                if not isinstance(body["baselinePaperId"], str):
                    raise InputError("请选择要复现的论文，或明确跳过复现。")
                baseline_id = string_field(body, "baselinePaperId", 80)
                baseline_paper = _baseline_paper(guided, baseline_id) if baseline_id else None
                baseline_choice = {"mode": "reproduce" if baseline_paper else "skip", "paperId": baseline_id}
            datasets, github_datasets = chosen_datasets(guided, direction_id, body)
            if not datasets:
                raise InputError("请选用至少一个 GitHub 推荐文件，或填写可下载的 HTTPS 链接或服务器数据路径。")
            self._require_ai(self._task_settings(task))
            if not self._remote_configured():
                raise InputError("请先在「运行设置」配置实验服务器、用户和代码目录。")
            target = self._remote_target()
            if guided.get("selectedCondaPrefix") and guided.get("selectedCondaTarget") != target:
                raise InputError("所选 Conda 环境来自之前的服务器设置。请重新扫描并选择，或改用默认解释器。")
            self._reject_secrets(notes)
            self._reject_secrets(datasets)
            guided.update(selectedDirectionId=direction_id, notes=notes, datasets=datasets, githubDatasets=github_datasets,
                          protocolEnabled=True,
                          stage="data", error="")
            if baseline_choice is not None:
                guided["baselineSelection"] = baseline_choice
                guided["baselineReproduction"] = (
                    {"status": "pending", "paperId": baseline_paper["id"], "paperTitle": baseline_paper["title"],
                     "message": "数据就绪后将核对所选论文的方法与代码。"}
                    if baseline_paper else
                    {"status": "skipped", "message": "研究者在选点时跳过了论文复现。",
                     "researcherNote": "选定研究点时确认直接准备新方法。", "finishedAt": timestamp()}
                )
            if not guided.get("design"):
                guided.setdefault("workflowVersion", 1)
            guided["target"] = target
            if task["title"] == "文献驱动的新研究":
                task["title"] = direction["paperTitle"][:180]
            task["plan"] = [{"title": direction["title"], "hypothesis": direction["novelty"], "experiment": direction["experiment"]}]
            supplement = "已补充研究想法。" if notes else ""
            self._record(task, f"确认方向「{direction['title']}」，并在指定服务器授权使用 {len(datasets)} 项数据。{supplement}",
                         source="researcher")
            if baseline_choice is not None:
                message = (f"已指定复现论文「{baseline_paper['title']}」。" if baseline_paper else "已选择跳过论文复现。")
                self._record(task, message, source="researcher")
            if github_datasets:
                self._record(task, f"确认使用 {len(github_datasets)} 个 GitHub 推荐的数据文件。", source="researcher")
            self._queue_guided(task, "等待准备数据与模型")

    def update_guided_evaluation(self, task_id, body):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task_id in self.direction_regeneration_jobs:
                raise InputError("研究点正在重新生成，请完成后再修改评估标准。")
            if task["status"] != "direction" or (task.get("guided") or {}).get("stage") != "choose":
                raise InputError("评估标准可在文献分析完成后、确认研究方向前修改。")
            fields = {key: task[key] for key in ("evaluationMode", "metricSpecs", "literatureBenchmarks")}
            updates = task_evaluation({**fields, **body})
            self._reject_secrets(updates)
            if all(task.get(key) == value for key, value in updates.items()):
                return evaluate(task)
            updated = dict(task, **updates, logs=list(task["logs"]), updatedAt=timestamp())
            self.tasks[task_id] = updated
            try:
                self._save()
            except OSError:
                self.tasks[task_id] = task
                raise
            mode = {"metrics": "按实验指标", "open": "开放式探索", "literature": "按文献结果比较"}[updated["evaluationMode"]]
            self._record(updated, f"将评估标准设为「{mode}」，包含 {len(updated['metricSpecs'])} 项指标和 "
                         f"{len(updated['literatureBenchmarks'])} 条文献对照。", source="researcher")
            return evaluate(updated)

    def _can_edit_dataset_sources(self, task):
        guided = task.get("guided") or {}
        return (not self.closed and not task.get("archivedAt") and task["mode"] == "ssh"
                and task["status"] == "decision" and task["id"] not in self.workers
                and bool(_current_execution_blocker(task) or (
                    guided.get("datasets") and (guided.get("design") or guided.get("stage") in {"data_error", "baseline_review"}))))

    def _can_edit_execution_plan(self, task):
        return (not self.closed and not task.get("archivedAt") and task["mode"] == "ssh"
                and task["status"] in {"decision", "stopped", "failed"}
                and task["id"] not in self.workers and bool((task.get("guided") or {}).get("design")))

    def _can_discuss_decision(self, task):
        return not self.closed and not task.get("archivedAt") and bool(task.get("guided"))

    def _can_analyze_experiment(self, task):
        return (self._can_discuss_decision(task) and task["mode"] == "ssh" and task["id"] not in self.workers
                and task["status"] in {"decision", "completed"} and task.get("attempt", 0) > 0
                and task["guided"].get("stage") not in {"baseline_review", "candidate_review"})

    def _research_chat_actions(self, task):
        guided = task["guided"]
        task_id = task["id"]
        actions = {}
        worker = self.workers.get(task_id)
        if (worker is not None and not worker.is_set()) or (worker is None and task["status"] == "queued"):
            actions["stop"] = {"label": "停止当前操作"}
        if guided_resume_stage(task) and self._task_is_idle(task):
            actions["resume"] = {"label": ("重新核验输入并补全实验依赖，无需指定评测路线"
                                             if guided.get("missingResources") and not _awaiting_evaluation_route(guided)
                                             else "继续当前步骤")}
        if self._can_manage_workflow_stage(task, "baseline_review"):
            baseline = guided.get("baselineReproduction") or {}
            label = "开始文献方法重现" if baseline.get("status") in {"optional", "skipped"} else "重试文献方法重现"
            actions["start_baseline"] = {"label": label}
            if baseline.get("status") in {"optional", "failed", "stopped", "needs_confirmation"}:
                actions["skip_baseline"] = {"label": "直接实现新方法"}
        if self._can_manage_workflow_stage(task, "candidate_review"):
            actions["run_experiment"] = {"label": "按当前已审核代码和运行计划运行实验"}
            actions["regenerate_candidate"] = {"label": "重新生成新方法代码",
                                               "parameters": "instruction 可填研究者希望在生成时采用的调整，最多 3000 字。"}
        if self._task_is_idle(task) and self._can_edit_execution_plan(task):
            actions["save_execution_plan"] = {
                "label": "保存调整后的实验运行计划",
                "parameters": "plan 必须给出调整后的完整计划，包含 mode、inputs 和所需阶段的 arguments。"
                              "仅使用本任务已确认的别名。若调整映射，每项包含 parameter、alias、pointer。",
            }
        if task["status"] == "decision" and self._task_is_idle(task) and any(
                item["id"] == "revise" for item in (task.get("decision") or {}).get("options", [])):
            actions["prepare_resources"] = {
                "label": "自动准备并继续验证",
                "parameters": ("请通过 evaluationRouteId 指定已列出的评测路线 ID。" if _awaiting_evaluation_route(guided)
                               else "不需要指定评测路线，使用空对象 {} 即可。"),
            }
        return actions

    def _research_chat_scope(self, task):
        guided = task["guided"]
        baseline = guided.get("baselineReproduction") or {}
        scope = [task["attempt"], task["status"], guided.get("stage"), guided_resume_stage(task),
                 task.get("aiServiceId"), task.get("gpuRequest"), guided.get("selectedDirectionId"),
                 guided.get("target"), guided.get("evaluationRoute"), guided.get("datasets"), guided.get("baselineSelection"),
                 guided.get("automaticResources"), guided.get("executionPlan"), guided.get("dependencyPlan"), task.get("decision"),
                 guided.get("notes"), guided.get("candidateSteering"), task.get("profile"),
                 baseline.get("status"), baseline.get("finishedAt"),
                 _workflow_design_identity(guided["design"]) if guided.get("design") else None,
                 self._remote_target(), self.settings.get("assetRoot"), self.settings.get("remotePython")]
        return hashlib.sha256(json.dumps(scope, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()

    def _research_chat_parameters(self, task, action, parameters, settings):
        if not isinstance(parameters, dict):
            raise InputError("研究对话的操作参数无效。")
        guided = task["guided"]
        if action == "regenerate_candidate" and not parameters.keys() - {"instruction"}:
            instruction = string_field(parameters, "instruction", 3000)
            result = {"instruction": instruction} if instruction else {}
        elif action == "prepare_resources" and not parameters.keys() - {"evaluationRouteId"}:
            route_id = string_field(parameters, "evaluationRouteId", 72)
            if _awaiting_evaluation_route(guided) and not route_id:
                raise InputError("请先指定本轮评测路线。")
            routes = (guided.get("inputRequirements") or {}).get("routes", [])
            if route_id and not any(row["id"] == route_id for row in routes):
                raise InputError("该评测路线当前不可用。")
            result = {"evaluationRouteId": route_id} if route_id else {}
        elif action == "save_execution_plan" and parameters.keys() == {"plan"}:
            result = {"plan": self._checked_execution_plan(guided, parameters["plan"], settings)}
        elif not parameters and action not in {"regenerate_candidate", "prepare_resources", "save_execution_plan"}:
            result = {}
        else:
            raise InputError("研究对话的操作参数与当前阶段不符。")
        self._reject_secrets(result, settings)
        return result

    def _perform_research_chat_action(self, task, action, parameters):
        task_id = task["id"]
        guided = task["guided"]
        if action == "stop":
            self.stop(task_id)
        elif action == "resume":
            self.retry_guided(task_id)
        elif action in {"start_baseline", "skip_baseline"}:
            status = guided["baselineReproduction"]["status"]
            step = "skip" if action == "skip_baseline" else "start" if status in {"optional", "skipped"} else "retry"
            self.update_baseline_reproduction(task_id, {"action": step})
        elif action in {"run_experiment", "regenerate_candidate"}:
            step = "run" if action == "run_experiment" else "regenerate"
            self.update_candidate_implementation(task_id, {"action": step, **parameters})
        elif action == "prepare_resources":
            self.decide(task_id, {"option": "revise", **parameters})
        elif action == "save_execution_plan":
            self.update_execution_plan(task_id, parameters)
        else:
            raise InputError("该操作当前无法由研究对话执行。")

    def _can_manage_workflow_stage(self, task, stage):
        guided = task.get("guided") or {}
        current = guided.get("stage")
        returning_to_baseline = (stage == "baseline_review" and current == "candidate_review"
                                 and (guided.get("baselineReproduction") or {}).get("status") in {"ready", "skipped"})
        editing_blocked_code = (stage == "candidate_review" and current == "data_error" and guided.get("design")
                                 and any(m.get("status") == "blocked" for m in guided.get("modelAssets", [])))
        return (guided.get("workflowVersion") == 1 and (current == stage or returning_to_baseline or editing_blocked_code)
                and task["status"] == "decision" and self._task_is_idle(task))

    def _remember_workflow_inputs(self, task_id, settings):
        self.workflow_inputs[task_id] = {key: settings[key] for key in WORKFLOW_PREPARED_FIELDS if key in settings}

    def _save_workflow_task(self, task, note):
        task_id = task["id"]
        previous = self.tasks[task_id]
        self.tasks[task_id] = task
        try:
            self._save()
        except (OSError, ValueError):
            self.tasks[task_id] = previous
            raise
        if note:
            try:
                self._record(task, note, source="researcher")
            except (OSError, sqlite3.Error):
                pass  # The action and its stage record have already been saved.

    def _queue_workflow_step(self, task, stage, settings, *, approve=False, recheck=False, note=""):
        task_id = task["id"]
        guided = task["guided"]
        previous = self.workflow_inputs.get(task_id) or {}
        if not recheck and previous.get("workflowDataScope") == _workflow_data_scope(guided, settings):
            settings.update(previous)
        if settings.get("preparedDatasets") is None and not settings.get("protocolRequest"):
            self._queue_data_preparation(guided)
        else:
            guided.update(stage=stage, error="")
        settings["workflowResume"] = True
        if approve:
            settings["workflowApprovedDesign"] = _workflow_design_identity(guided["design"])
        task.update(status="queued", phase="等待继续实验工作流", decision=None, progress=None, updatedAt=timestamp())
        task.pop("activity", None)
        task.pop("gpuWaiting", None)
        task.pop("gpuWaitReason", None)
        task["summary"] = summarize_task(task)
        self._save_workflow_task(task, note)
        self.workflow_inputs.pop(task_id, None)
        self.run_configs[task_id] = settings
        self._dispatch()

    def update_baseline_reproduction(self, task_id, body):
        action = body.get("action")
        if action not in ("start", "confirm", "retry", "skip", "save"):
            raise InputError("请选择重现文献方法、确认配置、提交实现或直接进入新方法。")
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_manage_workflow_stage(task, "baseline_review"):
                raise InputError("文献方法正在准备，或当前阶段已发生变化。")
            task = copy.deepcopy(task)
            guided = task["guided"]
            self._check_guided_target(guided)
            settings = self._task_settings(task)
            previous = guided["baselineReproduction"]
            recheck = False
            base = {"scope": previous["scope"], "attempt": task["attempt"]}
            base.update({key: previous[key] for key in ("paperId", "paperTitle", "materials", "materialWarnings", "publishedSettings",
                                                        "confirmedSettings", "failure") if key in previous})
            if action == "skip":
                if previous["status"] == "skipped":
                    raise InputError("本轮已选择直接实现新方法。可以发起文献重现或提交基线源码。")
                reason = string_field(body, "reason", 1500)
                self._reject_secrets(reason, settings)
                receipt = dict(base, status="skipped", message="本轮直接实现新方法，实验仅验证新方法及其消融。",
                               researcherNote=reason, failure=previous.get("failure") or (
                                   previous.get("message", "") if previous["status"] == "failed" else ""),
                               source=previous.get("source", ""), revision=previous.get("revision", ""), finishedAt=timestamp())
                if "baselineSelection" in guided:
                    guided["baselineSelection"] = {"mode": "skip", "paperId": ""}
                stage = "design"
                if guided.get("design"):
                    guided["regenerateForInputs"] = True
                note = "研究者已选择直接实现新方法。"
            elif action == "save":
                content = body.get("content")
                try:
                    file = validate_baseline_code(content)
                except (ValueError, TypeError) as error:
                    raise InputError(self._nonsecret_text(str(error), settings=settings)) from None
                self._reject_secrets(file, settings)
                receipt = dict(base, status="ready", message="已保存并静态检查研究者提交的文献方法代码。",
                               source="研究者提交的实现", revision=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                               files=[file], requirements=[], contract="run_baseline(data, seed)", finishedAt=timestamp())
                stage = "design"
                if guided.get("design"):
                    guided["regenerateForInputs"] = True
                note = "已提交文献方法代码，保留当前输入继续准备新方法。"
            elif action == "confirm":
                if (previous["status"] != "needs_confirmation"
                        or ("finishedAt" in body and body["finishedAt"] != previous.get("finishedAt"))):
                    raise InputError("待确认的文献方法配置已更新，请刷新任务详情。")
                confirmed = _baseline_confirmation_values(previous, body.get("values"))
                self._reject_secrets(confirmed, settings)
                receipt = dict(base, status="pending", message="已确认配置，等待继续重现文献方法。")
                receipt["confirmedSettings"] = confirmed
                stage = "baseline"
                note = "研究者已确认文献方法的待定阈值、模型或配置，继续准备代码。"
            else:
                if action == "start" and previous["status"] not in {"optional", "skipped"}:
                    raise InputError("文献方法重现状态已更新，请刷新任务详情。")
                if action == "start" and ("baselineSelection" in guided or "paperId" in body):
                    direction = next((row for row in guided["directions"] if row["id"] == guided.get("selectedDirectionId")), {})
                    paper_id = (string_field(body, "paperId", 80, True) if "paperId" in body else
                                previous.get("paperId") or direction.get("referencePaperId"))
                    paper = _baseline_paper(guided, paper_id)
                    recheck = (guided.get("baselineSelection") or {}).get("paperId") != paper_id
                    if previous.get("paperId") != paper_id:
                        base = {"scope": previous["scope"], "attempt": task["attempt"]}
                    base.update(paperId=paper_id, paperTitle=paper["title"])
                    guided["baselineSelection"] = {"mode": "reproduce", "paperId": paper_id}
                receipt = dict(base, status="pending", message="等待核对文献方法代码与资料。")
                stage = "baseline"
                note = ("研究者已选择重现文献方法。" if previous["status"] in {"optional", "skipped"}
                        else "已请求重新检查文献方法代码。")
            guided["baselineReproduction"] = receipt
            guided["candidateImplementation"] = {"status": "queued", "message": "等待按更新的文献方法状态准备新代码。"}
            self._queue_workflow_step(task, stage, settings, recheck=recheck, note=note)
            return {"status": task["status"], "stage": guided["stage"]}

    def _can_prepare_models(self, task):
        guided = task.get("guided") or {}
        return (guided.get("workflowVersion") == 1 and not task.get("archivedAt")
                and task["status"] == "decision" and guided.get("stage") in {"candidate_review", "baseline_review", "data_error"}
                and self._task_is_idle(task))

    def _recover_protocol(self, task):
        g = task["guided"]
        rows = (g.get("inputRequirements") or {}).get("requirements", [])
        recorded = self.history.latest_blocker(task["id"]) if any(r.get("role") == "unknown" for r in rows) else ""
        protocol.classify(g, recorded)

    def _can_manage_protocol(self, task):
        g = task.get("guided") or {}
        return bool(g.get("workflowVersion") == 1 and g.get("protocolEnabled") and not task.get("archivedAt")
                    and self._task_is_idle(task) and task["status"] in ("decision", "guided_error")
                    and g.get("stage") in {"data_error", "protocol_review", "candidate_review", "finished", "design_error"}
                    and not _awaiting_evaluation_route(g))

    def update_protocol(self, task_id, body):
        with self.lock:
            task = copy.deepcopy(self._task(task_id, writable=True))
            if not self._can_manage_protocol(task):
                raise InputError("任务状态已更新，请刷新后再核对协议。")
            g = task["guided"]
            settings = self._task_settings(task)
            self._check_guided_target(g)
            if body.get("action") == "recommend":
                draft = g.get("experimentProtocol") or {}
                if (draft.get("status") != "review" or draft.get("id") != body.get("id")
                        or draft.get("scope") != protocol.scope(task) or not draft.get("bindings")):
                    raise InputError("模型需求或协议已变化，请刷新任务后再试。")
                edits = body.get("values", {})
                self._reject_secrets(edits, settings)
                if (not isinstance(edits, dict) or not set(edits) <= {row["key"] for row in draft["rows"]}
                        or any(not isinstance(v, str) or len(v) > 2000 for v in edits.values())):
                    raise InputError("暂存的协议字段无效。")
                for row in draft["rows"]:
                    if row["key"] in edits:
                        row["draftValue"] = edits[row["key"]]
                settings.update(protocolRequest=True, recommendOnly=True)
                note = "仅更新模型推荐，保留待确认的实验参数。"
                recheck = False
            elif body.get("action") == "prepare":
                settings["protocolRequest"] = True
                note = "请求 Agent 汇总实验协议，保留原始任务与已确认的输入。"
                recheck = False
            elif body.get("action") == "confirm":
                self._reject_secrets(body, settings)
                try:
                    record = protocol.freeze(task, body, timestamp())
                except ValueError as error:
                    raise InputError(str(error)) from None
                note = f"确认实验协议 {record['hash'][:12]}，共 {len(record['parameters'])} 项参数、{len(record['models'])} 个模型映射。将更新代码并送审。"
                recheck = bool(record["models"] or g.get("missingResources") or _active_input_requirements(g))
            else:
                raise InputError("请选择补全或确认实验协议。")
            self._queue_workflow_step(task, "design", settings, recheck=recheck, note=note)
            return {"status": task["status"]}

    def _draft_protocol(self, task_id, snapshot, settings, stop):
        self._guided_progress(task_id, "核对实验协议", f"工作台 {APP_VERSION} 正在核对研究者要求、历史配置、文献证据和模型别名。", kind="model")
        only_models = settings.pop("recommendOnly", False)
        payload = protocol.request(snapshot)
        prompt = protocol.RULES
        context = None
        if protocol.bindings(snapshot["guided"])[0]:
            self._guided_progress(task_id, "查找模型", "正在只读核对本任务历史记录、共享模型目录、论文和实验源码。", kind="prepare")
            context = model_recommendations.gather(snapshot, self.history.model_evidence(task_id), settings, stop)
            payload["modelSelection"] = context["prompt"]
            prompt = ("仅为当前任务的模型别名推荐候选，返回 JSON 对象。不得改变研究参数。" if only_models else prompt)
            prompt += model_recommendations.RULES
        payload = self._nonsecret_value(payload, settings)
        warning = ""
        response = {}
        try:
            self._require_ai(settings)
            response = guided_research._ask(snapshot, settings, prompt, payload, stop=stop,
                                             timeout=100, read_timeout=75)
            self._reject_secrets(response, settings)
        except (ValueError, ModelRequestError, ModelDeadlineError):
            response = {}
            warning = "Agent 未能完成建议。可重新补全，或依据原始材料填写全部取值。"
        if stop.is_set():
            raise InterruptedError()
        draft = protocol.draft(snapshot, payload, response, settings.get("aiModel", ""), timestamp(), warning)
        if only_models:
            original = snapshot["guided"]["experimentProtocol"]
            draft["rows"] = original["rows"]
            draft["warning"] = original.get("warning", "")
        if context:
            self._guided_progress(task_id, "核实模型候选", "核对固定版本、权重清单和接口要求。当前不会下载权重或修改绑定。", kind="prepare")
            model_recommendations.recommend(draft, context, response, stop)
            if warning:
                draft["selectionWarning"] = "大模型建议不可用，已按可核验证据筛选。 " + draft["selectionWarning"]
            count = sum(len(r["recommendations"]) for r in draft["bindings"])
            self._guided_progress(task_id, "模型推荐", f"已找到 {count} 个候选。确认协议后才会准备模型并核验加载接口。", kind="model")
        if stop.is_set():
            raise InterruptedError()
        self._reject_secrets(draft, settings)
        return draft

    def update_models(self, task_id, body):
        with self.lock:
            task = copy.deepcopy(self._task(task_id, writable=True))
            if not self._can_prepare_models(task):
                raise InputError("任务正在运行或阶段已变化，暂时不能修改模型。")
            guided = task["guided"]
            self._check_guided_target(guided)
            settings = self._task_settings(task)
            action = body.get("action")
            if action not in ("lookup", "download", "verify", "bind"):
                raise InputError("请选择查找、下载、指定路径或重新核验。")
            self._recover_protocol(task)
            if protocol.pending_decision(guided) and protocol.needs_review(task) and not _awaiting_evaluation_route(guided):
                if action == "bind":
                    raise InputError("请先在实验协议内核对模型推荐与版本，再确认绑定。")
                settings["protocolRequest"] = True
                self._queue_workflow_step(task, "design", settings, note="检测到协议或模型授权待确认，先推荐候选，暂不下载。")
                return {"status": task["status"], "stage": guided["stage"]}
            settings["modelPolicy"] = action
            if action == "bind":
                key = string_field(body, "key", 20, required=True)
                row = next((m for m in guided.get("modelAssets", []) if m["key"] == key), None)
                if row is None:
                    raise InputError("模型清单已变化，请刷新任务。")
                path = string_field(body, "path", 500)
                repo = string_field(body, "repoId", 193)
                if repo:
                    if not row.get("canResolve") or not repo_id(repo) or path:
                        raise InputError("请仅指定一个标准模型仓库 ID 或服务器路径。")
                    self._reject_secrets(repo, settings)
                    guided.setdefault("modelRepositories", {})[row.get("repositoryAlias") or row["repoId"]] = repo
                elif row.get("repositoryAlias") and not path:
                    guided.get("modelRepositories", {}).pop(row["repositoryAlias"], None)
                if path and (_asset_root(path) != path or not path.startswith("/") or path == "/"):
                    raise InputError("请填写规范的服务器绝对路径。")
                self._reject_secrets(path, settings)
                overrides = guided.setdefault("modelOverrides", {})
                for alias in row.get("aliases", []):
                    overrides.pop(hashlib.sha256(alias.encode()).hexdigest()[:20], None)
                if path:
                    overrides[key] = path
                else:
                    overrides.pop(key, None)
                settings["modelPolicy"] = "auto" if repo else "lookup"
            self._queue_workflow_step(task, "data", settings, recheck=True, note="研究者请求重新核验数据与模型，保留已生成的代码。")
            return {"status": task["status"], "stage": guided["stage"]}

    def _check_models(self, task_id, guided, resources, settings, stop, deadline, *, policy):
        rows = model_requirements(guided, resources)
        # A binding is looked up by alias. Two repositories must never claim it.
        owners = {}
        for row in rows:
            for alias in row["resourceIds"]:
                if owners.setdefault(alias, row["repoId"]) != row["repoId"]:
                    raise DatasetPreparationError(
                        f"模型别名「{alias}」对应多个模型来源。请核对模型仓库和本地绑定，为不同模型使用不同别名。")
        previous = {r["key"]: r for r in guided.get("modelAssets", [])}
        for row in rows:
            old = previous.get(row["key"], {})
            if (policy != "lookup" and old.get("status") == "ready" and not old.get("manualPath") and not row.get("manualPath")
                    and old.get("serverPath") and old.get("assetRoot") == settings.get("assetRoot")
                    and (not row["requested"] or row["requested"] in (old.get("revision"), old.get("requested")))):
                if old.get("revision"):
                    row["pinned"] = old["revision"]
                row.update(priorPath=old["serverPath"], **{key: old[key] for key in
                           ("source", "catalogPath", "reusedFiles", "downloadedFiles", "freeBytes") if key in old})
            row.update(status="pending", assetRoot=settings.get("assetRoot"))

        def progress(values):
            self._reject_secrets(values, settings)
            with self.lock:
                current = self._task(task_id)["guided"]
                current["modelAssets"] = copy.deepcopy(values)
                current.setdefault("dataPreparation", {}).update(modelTotal=len(values),
                    modelReady=sum(row["status"] == "ready" for row in values))

        progress(rows)
        if rows:
            checked = prepare_guided_models(settings, rows, resources, lambda event: self._events(task_id, event, settings),
                                            stop, deadline, progress, policy=policy)
            if checked is None or stop.is_set():
                raise InterruptedError("已停止核验实验模型。")
            progress(checked)
            rows = checked
        guided["modelAssets"] = rows
        with self.lock:
            current = self.tasks[task_id]
            if changed := protocol.pin_verified(current, rows):
                state = current["guided"]["experimentProtocol"]
                guided["experimentProtocol"] = copy.deepcopy(state)
                self._record(current, f"已按离线核验结果锁定模型版本 {', '.join(changed)}，协议摘要 {state['hash'][:12]}。")
                self._save()
        settings["preparedModels"] = {name: m["serverPath"] for m in rows if m["status"] == "ready"
                                      for name in (m["repoId"], *m.get("aliases", []))}
        settings["preparedModelRevisions"] = {
            name: m["revision"] for m in rows if m["status"] == "ready" and re.fullmatch("[0-9a-f]{40}", m.get("revision") or "")
            for name in (m["repoId"], *m.get("aliases", []))}
        model_inputs = {(r["id"], r["kind"]) for r in resources}
        for m in rows:
            if m["status"] != "ready":
                continue
            for binding in settings.get("preparedResources") or []:
                if (binding["id"] in m.get("resourceIds", [])
                        and (binding["id"], binding.get("kind")) in model_inputs):
                    binding.update(path=m["serverPath"], revision=m.get("revision", ""))
        if settings.get("preparedResources"):
            execution_resource_inputs(settings.get("preparedDatasets") or [], settings["preparedResources"])
        return rows

    def update_candidate_implementation(self, task_id, body):
        action = body.get("action")
        if action not in ("run", "regenerate", "save"):
            raise InputError("请选择保存代码、重新生成或确认开始实验。")
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_manage_workflow_stage(task, "candidate_review"):
                raise InputError("新方法代码尚未进入审核，或阶段已发生变化。")
            task = copy.deepcopy(task)
            guided = task["guided"]
            settings = self._task_settings(task)
            if action == "save":
                requested = body.get("files")
                if not isinstance(requested, list) or not 1 <= len(requested) <= 16:
                    raise InputError("请选择 1 至 16 个已有的 Python 文件保存。")
                design = guided["design"]
                allowed = {row["path"] for row in design["files"]
                           if row["path"].endswith(".py") and row["path"].casefold() != "baseline.py"}
                replacements = {}
                for row in requested:
                    if not isinstance(row, dict) or not isinstance(path := row.get("path"), str) or path not in allowed or path in replacements:
                        raise InputError("仅可编辑现有实验 Python 文件。文献方法源码在文献方法阶段管理。")
                    replacements[path] = row.get("content")
                try:
                    modified = [dict(row, content=replacements[row["path"]]) if row["path"] in replacements else row
                                for row in design["files"]]
                    checked = validate_design(dict(design, files=modified))
                    validate_experiment_baseline(checked, guided["baselineReproduction"])
                    protocol.check_code(guided, checked)
                    plan = guided.get("executionPlan")
                    if plan is not None:
                        preflight_execution_plan(checked, plan)
                except ValueError as error:
                    raise InputError(self._nonsecret_text(str(error), settings=settings)) from None
                self._reject_secrets(checked, settings)
                guided["design"] = dict(design, **checked)
                model_inputs = [r for r in (guided.get("resourcePlan") or {}).get("manifest", [])
                                if r.get("kind") == "model" or r.get("repoKind") == "model"]
                if model_requirements(guided, model_inputs) or guided.get("modelAssets"):
                    guided.setdefault("candidateImplementation", {}).update(researcherEditedAt=timestamp(), status="ready")
                    self._check_guided_target(guided)
                    self._queue_workflow_step(task, "data", settings, recheck=True,
                                              note="已保存修改，正在重新核验代码中的模型依赖。")
                    return {"status": task["status"], "stage": guided["stage"]}
                guided.pop("executionSteps", None)
                guided.setdefault("candidateImplementation", {}).update(researcherEditedAt=timestamp(), message="已保存并静态检查人工修改，等待确认运行。")
                task["updatedAt"] = timestamp()
                self._save_workflow_task(task, "已保存研究者修改的新方法实验代码。")
            else:
                self._check_guided_target(guided)
                if action == "regenerate":
                    instruction = string_field(body, "instruction", 3000)
                    self._reject_secrets(instruction, settings)
                    if instruction:
                        guided["candidateSteering"] = instruction
                    guided["regenerateForInputs"] = True
                    guided.pop("codeGeneration", None)
                    guided["candidateImplementation"] = {"status": "queued", "message": "等待重新生成新方法代码。"}
                    note = "研究者已请求重新生成新方法代码。"
                else:
                    if guided["stage"] == "data_error":
                        raise InputError("请先补齐模型并通过离线核验。")
                    if protocol.needs_review(task):
                        raise InputError("请先核对实验协议并重新生成代码。")
                    try:
                        protocol.check_code(guided, guided["design"])
                    except ValueError as error:
                        raise InputError(str(error)) from None
                    self._checked_execution_plan(guided, guided.get("executionPlan"), settings)
                    note = "研究者已审核新方法代码并确认准备运行。"
                self._queue_workflow_step(task, "design" if action == "regenerate" else "deploy", settings,
                                          approve=action == "run",
                                          recheck=action == "run" and bool(self._workflow_run_blocker(guided)),
                                          note=note)
            return {"status": task["status"], "stage": guided["stage"]}

    def _repair_actions(self, task):
        guided = task.get("guided") or {}
        if (guided.get("workflowVersion") != 1 or not guided.get("design") or task["mode"] != "ssh"
                or task.get("archivedAt") or task["status"] not in ("decision", "stopped", "failed")
                or not self._task_is_idle(task)):
            return []
        state = guided.get("experimentRepair") or {}
        actions = []
        current = _workflow_design_identity(guided["design"])
        same_attempt = state.get("attempt") == task["attempt"]
        history = state.get("history") or []
        last = history[-1] if history else {}
        # A v51 no-patch review can finish its existing round exactly once.
        investigate = (same_attempt and state.get("status") == "review" and last.get("status") == "review"
                       and last.get("base") == current and last.get("diagnosis") and not last.get("diff")
                       and last.get("exitCode") == task.get("lastRunExitCode") and not last.get("evidenceRequested")
                       and not guided.get("repairPending") and len(history) <= repair.LIMIT)
        if same_attempt and (guided.get("repairPending") or {}).get("base") == current:
            actions.extend(["approve", "reject"])
        elif (task["status"] == "decision" and guided.get("stage") == "finished"
              and (task.get("lastRunExitCode") or 0) > 0 and not _awaiting_evaluation_route(guided)
              and not any(m.get("attempt") == task["attempt"] for m in task["metrics"])
              and (investigate or not same_attempt or (len(history) < repair.LIMIT
                                        and state.get("status") not in {"review", "rejected"}))
              and not guided.get("regenerateForInputs") and not guided.get("regenerateForGpu")):
            fault = self._last_repair_failure(task)
            aliases = {row.get("alias") for row in fault["requirements"] if row.get("alias")}
            if repair.can_diagnose(fault, aliases):
                actions.append("investigate" if investigate else "start")
        if (guided.get("repairOriginal") or {}).get("applied") == current:
            actions.append("rollback")
        if same_attempt and state.get("status") in {"review", "failed", "rejected"} and guided.get("stage") == "finished":
            actions.append("edit")
        return actions

    @staticmethod
    def _last_repair_failure(task):
        _, logs = _experiment_attempt_logs(task)
        return repair.failure(task, task["lastRunExitCode"], logs or task["logs"][-60:])

    def update_experiment_repair(self, task_id, body):
        action = body.get("action")
        with self.lock:
            original = self._task(task_id, writable=True)
            if action not in self._repair_actions(original):
                raise InputError("当前实验状态已变化或已达到修复上限，请刷新后核对。")
            task = copy.deepcopy(original)
            guided = task["guided"]
            state = guided.setdefault("experimentRepair", {})
            if body.get("repairId", "") != state.get("id", "") or body.get("attempt") != task["attempt"]:
                raise InputError("修复记录已更新，请刷新任务后重新核对。")
            if action in ("start", "investigate"):
                self._check_guided_target(guided)
                settings = self._task_settings(task)
                if not all(settings.get(k) for k in (*AI_FIELDS, "apiKey")):
                    raise InputError("请先为任务选择已配置密钥的大模型服务。")
                fault = self._last_repair_failure(task)
                if not fault["run"]:
                    fault["run"] = repair.deployment_name(task, self.history.last_deployment(task_id, task["attempt"]))
                if action == "investigate":
                    settings["resumeEvidence"] = True
                if state.get("attempt") != task["attempt"]:
                    state.clear()
                state.update(id=uuid4().hex, status="queued", attempt=task["attempt"],
                             message="正在复核原任务的输入和模型。通过验证的工程修复将自动继续实验。")
                settings["repairFailure"] = fault
                self._queue_workflow_step(task, "data", settings, recheck=True, approve=True, note=state["message"])
                return {"status": task["status"]}
            if action == "reject":
                guided.pop("repairPending", None)
                state.update(status="rejected", message="研究者拒绝补丁，保留当前代码。")
            else:
                if action == "approve":
                    proposed = guided.pop("repairPending")["design"]
                    note = "研究者同意将补丁送入代码审核，确认运行前会重新核验模型。"
                    guided.setdefault("repairOriginal", {"design": guided["design"]})["applied"] = _workflow_design_identity(proposed)
                elif action == "edit":
                    proposed = guided["design"]
                    guided.pop("repairPending", None)
                    note = "已保留原代码并转入人工审核，请检查故障位置和运行计划。"
                else:
                    proposed = guided.pop("repairOriginal")["design"]
                    guided.pop("repairPending", None)
                    note = "已恢复自动修复前的代码，请重新核对运行计划。"
                try:
                    checked = validate_design(proposed)
                    validate_experiment_baseline(checked, guided["baselineReproduction"])
                except ValueError as exc:
                    raise InputError(str(exc)) from None
                self._reject_secrets(checked)
                guided.update(design=proposed, stage="candidate_review", error="")
                guided.pop("executionBlocker", None)
                guided.pop("executionSteps", None)
                guided.setdefault("candidateImplementation", {}).update(status="ready", message=note)
                self.workflow_inputs.pop(task_id, None)
                state.update(status={"approve": "approved", "edit": "manual", "rollback": "rolled_back"}[action], message=note)
                task.update(status="decision", decision=None, phase="等待研究者核对代码", lastRunExitCode=None)
            state["id"] = uuid4().hex
            task.update(updatedAt=timestamp(), summary=summarize_task(task))
            self._save_workflow_task(task, state["message"])
            return {"status": task["status"]}

    def _repair_experiment(self, task_id, settings, stop, fault, deadline):
        """At most two diagnoses per round. Only verified platform actions may resume."""
        with self.lock:
            task = self._task(task_id)
            guided = task["guided"]
            design = guided["design"]
            state = guided.setdefault("experimentRepair", {})
            if state.get("attempt") != task["attempt"]:
                state.clear()
                guided.pop("repairPending", None)
            state.update(attempt=task["attempt"], id=uuid4().hex)
            history = state.setdefault("history", [])
            models = repair.ready_models(guided, settings)
            if history and history[-1].get("status") == "running":
                history[-1].update(status="retry_failed", finishedAt=timestamp(),
                                   result=f"续跑仍失败，退出码 {fault['exitCode']}。")
            if fault["exitCode"] == 69 and fault["requirements"] and not repair.can_diagnose(fault, models):
                message = "原任务要求的模型仍未全部核验，请核对资源绑定。未更改实验代码。"
                state.update(status="review", message=message)
                return None, message
            key = repair.fingerprint(fault, models, design)
            base = _workflow_design_identity(design)
            resume = settings.pop("resumeEvidence", False)
            if resume and (not history or history[-1].get("base") != base or history[-1].get("evidenceRequested")
                           or history[-1].get("diff") or history[-1].get("status") != "review"
                           or len(history) > repair.LIMIT):
                message = "上次诊断或代码已变化，已暂停取证。"
                state.update(status="review", message=message)
                return None, message
            if not resume and (len(history) >= repair.LIMIT or any(
                    h["key"] == key and h.get("status") not in ("failed", "paused") for h in history)):
                message = ("自动修复已达到 3 轮上限。" if len(history) >= repair.LIMIT else
                           "故障、代码和模型证据没有变化，停止重复尝试。") + "请研究者核对修复记录。"
                state.update(status="review", message=message)
                return None, message
            if resume:
                record = history[-1]
            else:
                record = {"key": key, "round": len(history)+1, "model": settings["aiModel"],
                          "step": fault["step"], "exitCode": fault["exitCode"], "startedAt": timestamp(),
                          "base": base, "requirements": [r.get("alias") or r["role"] for r in fault["requirements"]]}
                history.append(record)
            snapshot = {"mode": task["mode"], "guided": {"design": design}}

        def update(status, message, **fields):
            with self.lock:
                state.update(status=status, message=message)
                record.update(status=status, message=message, **fields)
                task["phase"] = "实验自动诊断与修复"
                self._record(task, f"[修复 {record['round']}/{repair.LIMIT}] {message}", source="runner", settings=settings)
                self._save()

        def send(event):
            self._events(task_id, event, settings)

        def check_current():
            if stop.is_set():
                raise InterruptedError()
            with self.lock:
                if (time.monotonic() + 1 >= deadline or self.tasks.get(task_id) is not task
                        or _workflow_design_identity(guided["design"]) != base
                        or not self._guided_target_matches(guided, settings)):
                    raise ValueError("任务目标、代码或预算已变化，已停止自动应用。")

        def diagnose(context, options):
            check_current()
            answer = repair.request_patch(snapshot, settings, context, models, options, history[:-1], stop,
                                          min(deadline-time.monotonic(), 240))
            check_current()
            self._reject_secrets(answer, settings)
            if (not isinstance(answer, dict) or not isinstance(answer.get("diagnosis"), str)
                    or not answer["diagnosis"].strip() or answer.get("decision") not in ("repair", "review", "unresolved")):
                raise ValueError("模型没有给出可核对的诊断依据。")
            return answer, answer["diagnosis"].strip()[:1200], str(answer.get("reason") or "").strip()[:900]

        try:
            check_current()
            update("diagnosing", f"正在使用 {settings['aiModel']} 核对报错、模型绑定与相关代码。")
            fixes = repair.candidates(design, fault, models)
            safe_fault = self._nonsecret_value(fault, settings)
            self._reject_secrets([design["files"], models], settings)
            aliases = sorted({r["alias"] for r in fault["requirements"] if r.get("alias") in models})
            guards = repair.containment_checks(design)
            managed = any("/.research-resource-cache/view-" in settings["preparedModels"][a] for a in aliases)
            if aliases and not resume and not (managed and guards):
                update("checking", "正在核对模型实际目录、配置和权重分片。")
                observed = repair.smoke_test(settings, design, aliases, send, stop, min(deadline, time.monotonic()+120))
                for name, count in observed.items():
                    models[name]["verifiedWeightFiles"] = count
                update("diagnosing", "实验服务器模型文件抽检通过，正在定位代码中的失败条件。", observed=observed)
            if resume:
                diagnosis, reason = record["diagnosis"], record.get("reason", "")
                for name, count in record.get("observed", {}).items():
                    if name in models:
                        models[name]["verifiedWeightFiles"] = count
            else:
                response, diagnosis, reason = diagnose(safe_fault, fixes)
                update("checking", "正在核对改动范围、文献基线和运行入口。", diagnosis=diagnosis, reason=reason)

            if (resume or response["decision"] == "unresolved" or
                    (not response.get("edits") and (not response.get("fixIds") or (managed and guards)))):
                update("collecting", "正在只读核对失败部署的源码、启动配置和模型文件归属。",
                       evidenceRequested=True, diagnosis=diagnosis, reason=reason)
                request = repair.probe_request(settings, design, fault, models, aliases)
                evidence = repair.remote_evidence(settings, request, send, stop, min(deadline, time.monotonic()+120))
                check_current()
                self._reject_secrets(evidence, settings)
                fixes = repair.evidence_options(evidence, request, guards, fixes)
                update("rediagnosing", f"只读取证完成，正在使用 {settings['aiModel']} 二次诊断。",
                       evidence=evidence, guardLines=guards, secondModel=settings["aiModel"])
                context = dict(safe_fault, evidence=evidence, guardLines=guards,
                               firstDiagnosis=repair._redact(diagnosis), firstReason=repair._redact(reason))
                response, diagnosis, reason = diagnose(context, fixes)
                update("checking", "正在核对二次诊断与服务器证据。", secondDiagnosis=diagnosis, secondReason=reason)
                if repair.select_cache_view(response, fixes):
                    check_current()
                    update("checking", "正在校验缓存清单与内容摘要，建立独立模型目录并执行 CPU 离线加载。")
                    staged, views = repair.verified_views(settings, guided, request, evidence, send, stop, deadline)
                    check_current()
                    repair.check_patch(guided, design, staged)
                    checks = repair.smoke_test(staged, design, aliases, send, stop, min(deadline, time.monotonic()+120))
                    with self.lock:
                        check_current()
                        settings["repairViews"] = staged["repairViews"]
                        guided.pop("executionBlocker", None)
                        task["lastRunExitCode"] = None
                        task.pop("gpuAllocation", None)
                        update("running", "无链接目录已通过内容、模型加载和入口检查，沿用原代码和固定版本续跑。",
                               checks=checks, checkedAt=timestamp(), cacheViews=views)
                    return design, ""
                if evidence.get("error") or any(v.get("finding") not in {"CACHE_LINK_OUTSIDE_MODEL_DIR", "NO_LAYOUT_CONFLICT"}
                                                for v in evidence.get("models", {}).values()):
                    message = "部署或模型证据未通过核验，未改变代码或输入。请查看取证结果。"
                    update("review", message)
                    return None, message
            candidate, automatic, diff = repair.make_patch(design, response, fixes)
            if not candidate:
                message = "二次诊断未得到可验证的修复方案。请查看取证结果与诊断依据。"
                update("review", message)
                return None, message
            self._reject_secrets(candidate, settings)
            candidate = repair.check_patch(guided, candidate, settings)
            protocol.check_code(guided, candidate)
            new_id = _workflow_design_identity(candidate)
            if any(h["base"] == new_id for h in history):
                raise ValueError("补丁会回到已失败的代码版本，停止循环修复。")
            update("checking", "语法、入口参数和基线检查通过。", diff=diff, candidate=new_id)
            if not automatic:
                message = "补丁可能影响研究方案或超出自动修复范围，请研究者查看差异并裁决。"
                with self.lock:
                    guided["repairPending"] = {"base": base, "design": candidate}
                    update("review", message)
                return None, message
            update("checking", "正在实验服务器用任务解释器检查代码和模型文件。")
            checks = repair.smoke_test(settings, candidate, aliases, lambda event: self._events(task_id, event, settings),
                                       stop, min(deadline, time.monotonic()+120))
            with self.lock:
                if stop.is_set():
                    raise InterruptedError()
                if (time.monotonic() >= deadline or self.tasks.get(task_id) is not task
                        or _workflow_design_identity(guided["design"]) != base
                        or not self._guided_target_matches(guided, settings)):
                    raise ValueError("任务目标、代码或预算已变化，未自动应用。")
                if (guided.get("repairOriginal") or {}).get("applied") != base:
                    guided["repairOriginal"] = {"design": design}
                guided["repairOriginal"]["applied"] = new_id
                guided["design"] = candidate
                guided.pop("executionBlocker", None)
                guided.pop("repairPending", None)
                settings["workflowApprovedDesign"] = new_id
                task["lastRunExitCode"] = None
                task.pop("gpuAllocation", None)
                update("running", "验证通过，已保存原版本并按原运行计划继续实验。", checks=checks, checkedAt=timestamp())
            return candidate, ""
        except InterruptedError:
            update("paused", "修复已停止，未执行待验证的补丁。")
            raise
        except (ValueError, RuntimeError, TimeoutError, OSError, RecursionError) as exc:
            message = self._nonsecret_text(str(exc), settings=settings)[:350] or "修复没有通过验证。"
            update("failed", message)
            return None, "自动修复未完成。" + message

    def _save_research_chat(self, task, turns, *, analysis=None):
        guided = task["guided"]
        history = guided.get("decisionChat", [])
        previous_analysis = guided.get("experimentAnalysis")
        messages = [*history, *turns][-DECISION_CHAT_HISTORY_LIMIT:]
        guided["decisionChat"] = messages
        if analysis is not None:
            guided["experimentAnalysis"] = analysis
        try:
            self._save()
        except (OSError, ValueError):
            guided["decisionChat"] = history
            if analysis is not None:
                if previous_analysis is None:
                    guided.pop("experimentAnalysis", None)
                else:
                    guided["experimentAnalysis"] = previous_analysis
            raise
        return copy.deepcopy(messages)

    def _research_chat_command(self, task, command, turn, *, parameters=None):
        if command == "status":
            phase = task.get("phase") or "等待研究输出"
            activity = (task.get("activity") or {}).get("label")
            parts = [f"当前阶段为「{phase}」。"]
            if isinstance(activity, str) and activity and activity != phase:
                parts.append(f"正在处理 {activity}。")
            if type(progress := task.get("progress")) in (float, int) and 0 < progress < 100:
                parts.append(f"已记录进度 {progress:g}%。")
            latest = next((row for row in reversed(task.get("logs", [])) if row.get("message")), None)
            if latest:
                parts.append(f"最近一条研究日志为「{latest['message'][:480]}」。")
            if reason := (_current_execution_blocker(task) or {}).get("message"):
                parts.append(f"当前实验入口缺项。{reason[:420]}")
            settings = self._task_settings(task)
            reply = {"role": "assistant", "text": self._nonsecret_text("\n".join(parts), settings=settings),
                     "taskAction": {"action": "status", "label": "查看进度"}, "time": timestamp()}
        else:
            actions = self._research_chat_actions(task)
            if command not in actions:
                raise InputError("该操作在当前阶段不可用，请查看实验工作台。")
            settings = self._task_settings(task)
            parameters = self._research_chat_parameters(task, command, parameters or {}, settings)
            label = actions[command]["label"]
            self._perform_research_chat_action(task, command, parameters)
            task = self._task(task["id"])
            reply = {"role": "assistant", "text": f"已提交「{label}」。当前阶段为「{task['phase']}」。",
                     "taskAction": {"action": command, "label": label}, "time": timestamp()}
        return self._save_research_chat(task, [turn, reply])

    def _research_chat_proposal(self, task, proposed, expected_scope, settings):
        if not isinstance(proposed, dict) or not isinstance(proposed.get("action"), str):
            return None
        action = proposed["action"]
        actions = self._research_chat_actions(task)
        if action not in actions or self._research_chat_scope(task) != expected_scope:
            return None
        try:
            parameters = self._research_chat_parameters(task, action, proposed.get("parameters", {}), settings)
        except InputError:
            return None
        detail = proposed.get("reason", "")
        detail = self._nonsecret_text(detail, settings=settings)[:650] if isinstance(detail, str) else ""
        if instruction := parameters.get("instruction"):
            detail = f"{detail}\n拟采用的调整意见\n{instruction}".strip()
        if route_id := parameters.get("evaluationRouteId"):
            routes = (task["guided"].get("inputRequirements") or {}).get("routes", [])
            label = next(row["label"] for row in routes if row["id"] == route_id)
            detail = f"{detail}\n拟使用评测路线「{label}」。".strip()
        if plan := parameters.get("plan"):
            detail = f"{detail}\n拟保存的运行计划\n{json.dumps(plan, ensure_ascii=False, indent=2)}".strip()
        return {"id": uuid4().hex, "action": action, "label": actions[action]["label"],
                "detail": detail, "status": "pending", "scope": expected_scope, "parameters": parameters}

    def _confirm_research_chat(self, task, action, body):
        proposal_id = string_field(body, "proposalId", 32, required=True)
        history = task["guided"].get("decisionChat", [])
        proposal = next((row["actionProposal"] for row in reversed(history)
                         if row.get("actionProposal", {}).get("status") == "pending"), None)
        if not proposal or proposal["id"] != proposal_id:
            raise InputError("该对话操作已经处理或不在本任务中。")
        if action == "dismiss":
            proposal["status"] = "dismissed"
            try:
                return self._save_research_chat(task, [])
            except (OSError, ValueError):
                proposal["status"] = "pending"
                raise
        command = proposal["action"]
        if command not in self._research_chat_actions(task) or proposal["scope"] != self._research_chat_scope(task):
            proposal["status"] = "stale"
            return self._save_research_chat(task, [
                {"role": "assistant", "text": "任务阶段或实验配置已更新，请按当前状态重新提出调整。", "time": timestamp()},
            ])
        proposal["status"] = "applied"
        turn = {"role": "user", "text": f"确认{proposal['label']}。", "time": timestamp()}
        try:
            return self._research_chat_command(task, command, turn, parameters=proposal["parameters"])
        except (OSError, ValueError, sqlite3.Error):
            if self._research_chat_scope(self._task(task["id"])) == proposal["scope"]:
                proposal["status"] = "pending"
            raise

    def discuss_decision(self, task_id, body):
        action = body.get("action", "")
        if action not in ("", "status", "apply", "dismiss"):
            raise InputError("不支持的研究对话操作。")
        if action:
            with self.lock:
                task = self._task(task_id, writable=True)
                if not self._can_discuss_decision(task):
                    raise InputError("当前任务无法使用研究对话。")
                if action == "status":
                    turn = {"role": "user", "text": "查看进度", "time": timestamp()}
                    return self._research_chat_command(task, "status", turn)
                return self._confirm_research_chat(task, action, body)
        mode = body.get("mode", "chat")
        if mode not in ("chat", "results"):
            raise InputError("不支持的实验对话方式。")
        analyze_results = mode == "results"
        message = string_field(body, "message", DECISION_CHAT_MESSAGE_LIMIT)
        if not message:
            raise InputError("请填写要与 AI 讨论的问题或补充信息。")
        try:
            message.encode("utf-8")
        except UnicodeError:
            raise InputError("对话消息包含无效字符。") from None
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_discuss_decision(task):
                raise InputError("当前任务无法使用研究对话。")
            if analyze_results and not self._can_analyze_experiment(task):
                raise InputError("还没有结束的实验轮次可以分析。")
            settings = self._task_settings(task)
            self._reject_secrets(message, settings)
            turn = {"role": "user", "text": message, "time": timestamp()}
            command = RESEARCH_CHAT_COMMANDS.get(re.sub(r"^(?:请帮我|帮我|请)\s*", "", message).rstrip("。！! "))
            if command and not analyze_results:
                return self._research_chat_command(task, command, turn)
            if task_id in self.decision_chat_jobs:
                raise InputError("AI 正在回复本任务的对话，请等待当前回复。")
            self._require_ai(settings)
            history = task["guided"].get("decisionChat", [])
            conversation = [*history[-(DECISION_CHAT_HISTORY_LIMIT - 2):], turn]
            roots = ()
            if not analyze_results and settings.get("remoteHost") and settings.get("remoteUser"):
                guided = task["guided"]
                media_roots = decision_media_search_roots(guided) if self._guided_target_matches(guided, settings) else ()
                configured = [*media_roots, settings.get("assetRoot"), settings.get("codeDir"),
                              *(row.get("source") for row in guided.get("datasets", []))]
                roots = tuple(root for root in decision_file_search_roots(conversation, configured)
                              if self._nonsecret_text(root, settings=settings) == root)
            conversation = self._nonsecret_value(conversation, settings)
            assessment = experiment_assessment(task)
            actions = [{"id": key, **value} for key, value in self._research_chat_actions(task).items()]
            context = (experiment_decision_context(task, assessment) if analyze_results else
                       research_conversation_context(task, assessment, actions=actions))
            context = self._nonsecret_value(context, settings)
            scope = self._research_chat_scope(task)
            previous_stage = (task["status"], task["phase"], task["guided"].get("stage"))
            attempt = task["attempt"]
            stop = threading.Event()
            self.decision_chat_jobs[task_id] = stop
        search_evidence = None

        def current_task():
            current = self._task(task_id)
            if not self._can_discuss_decision(current):
                raise InputError("任务已归档或工作台正在关闭，请刷新任务。")
            return current

        def lookup(root, targets, *, timeout):
            nonlocal search_evidence
            with self.lock:
                current = current_task()
                if (self._research_chat_scope(current) != scope
                        or self._task_settings(current)["remotePassword"] != settings["remotePassword"]):
                    return {"root": root, "status": "failed", "paths": [], "candidates": [], "inventory": [],
                            "message": "任务阶段或实验资源绑定已更新，请按当前任务状态重新查找。"}
            result = (search_remote_files(settings, root, targets, stop=stop, timeout=timeout) if timeout > 0
                      else {"root": root, "status": "failed", "paths": [], "message": "本次对话的等待时间已用完，搜索尚未开始。"})
            if stop.is_set():
                raise InterruptedError()
            with self.lock:
                current = current_task()
                if self._research_chat_scope(current) != scope:
                    return {"root": root, "status": "failed", "paths": [], "candidates": [], "inventory": [],
                            "message": "搜索期间任务配置已更新，请按当前任务状态重新查找。"}
                search_evidence = self._nonsecret_value(result, settings)
            hidden = False
            for key in ("paths", "candidates", "inventory"):
                rows = result.get(key, [])
                retained = [original for original, safe in zip(rows, search_evidence.get(key, [])) if original == safe]
                search_evidence[key] = retained
                hidden |= len(retained) < len(rows)
            if hidden:
                search_evidence.update(status="partial", message=search_evidence["message"] + "含敏感信息的条目已隐藏。")
            return search_evidence

        try:
            proposed = None
            if analyze_results:
                reply, analysis = analyze_experiment_results(settings, context, conversation, stop=stop)
                suggestions = []
            else:
                reply, suggestions, proposed = discuss_research_task(settings, context, conversation, stop=stop,
                                                                     search_roots=roots, search_files=lookup)
            with self.lock:
                current = current_task()
                if stop.is_set():
                    raise InterruptedError()
                if analyze_results and (current["attempt"] != attempt or not self._can_analyze_experiment(current)):
                    raise InputError("任务已进入后续阶段，请在当前研究状态下重新分析。")
                self.decision_chat_jobs.pop(task_id, None)
                self._reject_secrets(message, settings)
                reply = self._nonsecret_text(reply, settings=settings)
                current_stage = (current["status"], current["phase"], current["guided"].get("stage"))
                if not analyze_results and (current["attempt"] != attempt or current_stage != previous_stage):
                    reply += f"\n\n以上依据发问时的记录。任务当前阶段为「{current['phase']}」。"
                assistant = {"role": "assistant", "text": reply, "time": timestamp()}
                if proposal := self._research_chat_proposal(current, proposed, scope, settings):
                    assistant["actionProposal"] = proposal
                suggestions = ([row for row in suggestions if self._nonsecret_value(row, settings) == row]
                               if self._can_edit_dataset_sources(current) else [])
                if suggestions:
                    assistant["datasetSuggestions"] = suggestions
                if search_evidence is not None:
                    assistant["fileSearch"] = search_evidence
                    assistant["fileSearchTarget"] = self._nonsecret_value(
                        {key: settings[key] for key in REMOTE_TARGET_FIELDS}, settings)
                if analyze_results:
                    assistant["resultAnalysis"] = self._nonsecret_value(analysis, settings)
                messages = self._save_research_chat(current, [turn, assistant], analysis=assistant if analyze_results else None)
                try:
                    if analyze_results:
                        self._record(current, f"已保存第 {attempt} 轮实验的 AI 分析。", source="ai")
                    if search_evidence is not None:
                        self._record(current, "实验服务器文件搜索。" + search_evidence["message"], source="runner")
                except (OSError, sqlite3.Error):
                    # The transcript is already saved. An unavailable audit log must not cause the turn to be retried.
                    pass
                return messages
        except ModelRequestError as error:
            with self.lock:
                message = self._nonsecret_text(str(error), settings=settings)
            raise InputError(message) from None
        except InterruptedError:
            raise InputError("已停止等待 AI 回复，请刷新任务后重试。") from None
        finally:
            with self.lock:
                if self.decision_chat_jobs.get(task_id) is stop:
                    self.decision_chat_jobs.pop(task_id, None)

    def update_dataset_sources(self, task_id, body):
        retry = body.get("retry", False)
        regenerate = body.get("regenerate", False)
        if type(retry) is not bool or type(regenerate) is not bool:
            raise InputError("继续验证和重新生成代码的选项格式须为布尔值。")
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_edit_dataset_sources(task):
                raise InputError("请在实验等待研究决策时编辑数据来源。")
            requested = body.get("changes", [])
            changes = cleaned_rows(validate_datasets, requested)
            additions = cleaned_rows(validate_datasets, body.get("additions", []))
            removals = body.get("removals", [])
            if not isinstance(removals, list) or len(removals) > 16:
                raise InputError("待移除的数据来源须为最多 16 条记录。")
            blocker = _current_execution_blocker(task)
            if not changes and not additions and not removals and not (regenerate and blocker):
                raise InputError("请选择要补充、更换或移除的数据来源。")
            self._reject_secrets(changes + additions)
            guided = task["guided"]
            original = {row["name"]: row["source"] for row in guided.get("datasets", [])}
            removed = set()
            for row in removals:
                if not isinstance(row, dict) or not isinstance(name := row.get("name"), str) or name not in original:
                    raise InputError("待移除的数据来源已变化，请刷新任务后重试。")
                if row.get("currentSource") != original[name]:
                    raise InputError(f"数据「{name}」的来源已更新，请刷新任务后重试。")
                if name in removed:
                    raise InputError("请勿重复移除同一数据来源。")
                removed.add(name)
            replacements = {}
            for row, supplied in zip(changes, requested or []):
                name, source = row["name"], row["source"]
                if name not in original:
                    raise InputError("只能修改现有数据别名对应的来源。")
                if name in removed:
                    raise InputError("同一数据来源不能同时更换和移除。")
                if supplied.get("currentSource") != original[name]:
                    raise InputError(f"数据「{name}」的来源已更新，请刷新任务后重试。")
                if source != original[name]:
                    replacements[name] = source
            if not replacements and not additions and not removed and not regenerate and not retry:
                return
            datasets = [dict(row, source=replacements.get(row["name"], row["source"]))
                        for row in guided.get("datasets", []) if row["name"] not in removed]
            updated_guided = dict(guided, datasets=cleaned_rows(validate_datasets, datasets + additions))
            if removed and not _experiment_datasets(updated_guided):
                raise InputError("请至少保留一个有效的数据来源，或添加替代来源后保存。")
            inputs_changed = updated_guided["datasets"] != guided.get("datasets", [])
            if inputs_changed:
                for field in ("mediaVerification", "verifiedAnnotationInputs", "mediaEndScope", "mediaEndKey",
                              "datasetInspection", "resourcePlan", "executionSteps", "codeGeneration",
                              "derivedArtifacts", "dependencyPlan", "dependencyProgress", "resourceSuggestions"):
                    updated_guided.pop(field, None)
                updated_guided["dataPreparation"] = dict(status="pending", total=len(_experiment_datasets(updated_guided)),
                                                         message="数据来源已更新，等待重新核验。")
            # Removing and adding the same alias in one save is a replacement.
            unbound = removed - {row["name"] for row in additions}
            plan = guided.get("executionPlan")
            if unbound and plan:
                updated_guided["executionPlan"] = dict(plan, inputs=[
                    item for item in plan.get("inputs", []) if item["alias"] not in unbound])
                if plan.get("oasisConfig") in unbound:
                    updated_guided["executionPlan"]["oasisConfig"] = ""
            if regenerate:
                updated_guided["regenerateForInputs"] = True
                updated_guided.pop("codeGeneration", None)
                if blocker:
                    updated_guided["inputRepairReason"] = blocker["message"]
            updated = dict(task, guided=updated_guided, logs=list(task["logs"]), updatedAt=timestamp())
            if retry:
                self._check_guided_target(guided)
                config = self._task_settings(task)
                if guided.get("stage") != "data_error":
                    self._checked_execution_plan(updated_guided, updated_guided.get("executionPlan"), config)
                self._set_next_validation(updated)
                updated["summary"] = summarize_task(updated)
            self.tasks[task_id] = updated
            try:
                self._save()
            except (OSError, ValueError):
                self.tasks[task_id] = task
                raise
            if inputs_changed:
                self.workflow_inputs.pop(task_id, None)
            if retry:
                self.run_configs[task_id] = config
            try:
                if removed:
                    aliases = "、".join(name for name in original if name in removed)
                    self._record(updated, f"已从本任务移除数据来源（{aliases}），服务器文件和共享缓存已保留。",
                                 source="researcher")
                if replacements:
                    names = "、".join(replacements)
                    evidence = "和已生成的实验代码" if guided.get("design") and not updated_guided.get("regenerateForInputs") else ""
                    self._record(updated, f"已更换数据来源（{names}），沿用原数据别名{evidence}。",
                                 source="researcher")
                if additions:
                    aliases = "、".join(entry["name"] for entry in additions)
                    self._record(updated, f"已授权补充实验输入（{aliases}）。", source="researcher")
                if regenerate:
                    self._record(updated, "已确认根据实验输入重新生成代码，继续沿用已保存的运行计划。", source="researcher")
                if retry:
                    self._record(updated, "已安排继续验证，由平台先准备实验数据。", source="researcher")
            except (OSError, sqlite3.Error):
                # The source and queue state have already been saved.
                pass
            finally:
                if retry:
                    self._dispatch()

    def _checked_execution_plan(self, guided, supplied, settings=None):
        try:
            automatic = [{"name": row["id"], "source": row["source"]} for row in guided.get("automaticResources", [])
                         if row.get("state") == "ready"]
            declared = ([{"name": alias} for row in _active_input_requirements(guided) if (alias := row.get("alias"))]
                        if guided.get("workflowVersion") == 1 and guided.get("stage") == "candidate_review" else [])
            plan = validate_execution_plan(dependencies.execution_plan(guided.get("dependencyPlan"), supplied),
                                           _experiment_datasets(guided) + automatic + declared)
            protocol.check_arguments(guided, plan)
            self._reject_secrets(plan, settings)
            if guided.get("design") and not guided.get("regenerateForInputs"):
                preflight_execution_plan(guided["design"], plan)
        except ValueError as error:
            raise InputError(self._nonsecret_text(str(error), settings=settings)) from None
        return plan

    def update_execution_plan(self, task_id, body):
        retry, restart = body.get("retry", False), body.get("restart", False)
        if type(retry) is not bool or type(restart) is not bool or (restart and not retry):
            raise InputError("重新执行选项须与保存并运行一起使用。")
        if "plan" not in body:
            raise InputError("请提供实验运行计划。")
        with self.lock:
            task = self._task(task_id, writable=True)
            if not self._can_edit_execution_plan(task):
                raise InputError("请在已生成实验代码且任务未运行时配置实验运行计划。")
            guided = task["guided"]
            config = self._task_settings(task) if retry else None
            plan = self._checked_execution_plan(guided, body["plan"], config)
            if restart and plan["mode"] != "staged":
                raise InputError("从冻结步骤重新执行仅适用于三步实验计划。")
            changed = guided.get("executionPlan") != plan
            if not changed and not retry:
                return plan
            updated = dict(task, guided=dict(guided, executionPlan=plan), logs=list(task["logs"]), updatedAt=timestamp())
            if changed:
                updated["guided"].pop("executionSteps", None)
            if retry:
                self._check_guided_target(guided)
                config["restartExecutionPlan"] = restart
                self._set_next_validation(updated)
                updated["summary"] = summarize_task(updated)
            self.tasks[task_id] = updated
            try:
                self._save()
            except OSError:
                self.tasks[task_id] = task
                raise
            if retry:
                self.run_configs[task_id] = config
            try:
                if changed:
                    label = "冻结、运行和报告" if plan["mode"] == "staged" else "单步运行"
                    self._record(updated, f"已保存实验运行计划（{label}），配置了 {len(plan['inputs'])} 条输入映射。",
                                 source="researcher")
                if retry:
                    note = "已安排从冻结步骤重新执行。" if restart else "已安排按已保存的实验运行计划执行。"
                    self._record(updated, note, source="researcher")
            except (OSError, sqlite3.Error):
                # Preserve the committed plan and queue entry if history is transiently unavailable.
                pass
            finally:
                if retry:
                    self._dispatch()
            return plan

    def retry_guided(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            guided = task.get("guided") or {}
            stage = guided_resume_stage(task)
            if stage is not None:
                if stage in {"baseline", "baseline_review", "candidate_review"}:
                    settings = self._task_settings(task)
                    self._check_guided_target(guided)
                    task = copy.deepcopy(task)
                    guided = task["guided"]
                    guided.pop("resumeStage", None)
                    if stage == "baseline":
                        self._queue_workflow_step(task, stage, settings)
                    else:
                        guided.update(stage=stage, error="")
                        phase = (_baseline_review_phase(guided.get("baselineReproduction") or {})
                                 if stage == "baseline_review" else "等待确认实验运行")
                        task.update(status="decision", phase=phase, updatedAt=timestamp(), decision=None)
                        task["summary"] = summarize_task(task)
                        self._save_workflow_task(task, "")
                    return {"ok": True, "status": task["status"], "stage": guided["stage"]}
                if stage == "design" and guided.get("workflowVersion") == 1:
                    settings = self._task_settings(task)
                    self._require_ai(settings)
                    self._check_guided_target(guided)
                    task = copy.deepcopy(task)
                    guided = task["guided"]
                    guided.pop("resumeStage", None)
                    guided.pop("retry", None)
                    self._queue_workflow_step(task, "design", settings, note="继续准备新方法代码。")
                    return {"ok": True, "status": task["status"], "stage": guided["stage"]}
                if stage not in {"choose", "data"}:
                    self._require_ai(self._task_settings(task))
                if stage in {"data", "design"}:
                    self._check_guided_target(guided)
                    task.pop("gpuWaiting", None)
                    task.pop("gpuWaitReason", None)
                guided.update(stage=stage, error="")
                guided.pop("resumeStage", None)
                guided.pop("retry", None)
                if stage == "choose":
                    task.update(status="direction", phase="等待选择研究方向", progress=100, updatedAt=timestamp())
                    task["summary"] = summarize_task(task)
                    self._record(task, "继续选择已有的研究方向。", source="researcher")
                    self._save()
                else:
                    if stage == "literature":
                        self._record(task, f"继续文献分析，已完成的 {len(guided['analyses'])} 篇将保留。", source="researcher")
                    elif stage == "data":
                        self._record(task, "继续准备实验数据，复用实验服务器上已就绪的文件。", source="researcher")
                    else:
                        self._record(task, "继续准备实验设计。", source="researcher")
                    self._queue_guided(task, "等待继续研究")
            elif (task["status"] in {"queued", "planning"} and guided.get("stage") in {"literature", "data", "design"}):
                worker = self.workers.get(task_id)
                if worker and worker.is_set():
                    raise InputError("当前步骤正在停止。结束后即可继续，请刷新任务状态。")
            elif task["status"] != "direction" or guided.get("stage") != "choose":
                raise InputError("当前阶段无法继续文献分析、数据准备或实验设计，请刷新任务状态。")
            return {"ok": True, "status": task["status"], "stage": guided["stage"]}

    def _queue_data_preparation(self, guided):
        guided.pop("mediaVerification", None)
        guided.pop("verifiedAnnotationInputs", None)
        guided.update(stage="data", error="", dataPreparation={"status": "queued", "total": len(_experiment_datasets(guided))})

    def _queue_guided(self, task, phase):
        guided = task.get("guided")
        if guided and guided["stage"] in {"data", "design"}:
            self._queue_data_preparation(guided)
            phase = "等待准备数据与模型"
        task.update(status="queued", phase=phase, progress=0, updatedAt=timestamp())
        task["summary"] = summarize_task(task)
        self.run_configs[task["id"]] = self._task_settings(task)
        self._save()
        self._dispatch()

    def _events(self, task_id, event, settings=None):
        with self.lock:
            task = self.tasks[task_id]
            kind = event.get("kind")
            force_save = False
            if kind == "log":
                self._record(task, event.get("message", ""), event.get("level", "info"), "runner", settings)
            elif kind == "dependency":
                guided = task["guided"]
                name, status = event.get("alias"), event.get("status")
                allowed = {n["alias"] for n in (guided.get("dependencyPlan") or {}).get("nodes", [])}
                if (not isinstance(name, str) or name not in allowed | {"@pilot"}
                        or status not in ("running", "passed", "failed", "built", "reused", "initialized")):
                    return
                if name == "@pilot" and status == "running":
                    guided["dependencyProgress"] = {}
                guided.setdefault("dependencyProgress", {})[name] = dict(
                    status=status, attempt=task["attempt"], time=timestamp(),
                    stage=event.get("stage") if event.get("stage") in STAGES else "",
                    count=event["count"] if type(event.get("count")) is int else 0)
                force_save = True
            elif kind == "gpu_allocation":
                card = event.get("gpu")
                task["gpuAllocation"] = card
                message = "本轮实验使用 CPU。"
                if card is not None:
                    message = f"本轮实验分配到 GPU {card['index']} · {card['name']} · {card['uuid']}（进程内 cuda:0）。"
                self._record(task, message, source="runner", settings=settings)
            elif kind == "metric":
                value = event.get("value")
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    return
                name = self._nonsecret_text(str(event.get("name", "")), settings=settings)[:100]
                step = event.get("step")
                if not isinstance(step, (int, float)) or not math.isfinite(step):
                    step = len(task["metrics"]) + 1
                task["metrics"].append({"time": timestamp(), "name": name, "value": value, "step": step, "attempt": task["attempt"]})
                self._record(task, f"第 {step:g} 步上报指标 {name} = {value:.12g}。", source="runner")
                del task["metrics"][:-4000]
                if name.casefold() == task["metric"].casefold():
                    select = max if task["metricDirection"] == "max" else min
                    for key in ("bestMetric", "attemptBestMetric"):
                        task[key] = value if task[key] is None else select(value, task[key])
            elif kind == "progress":
                value = event.get("value")
                if type(value) in (int, float) and math.isfinite(value):
                    progress = min(100, max(0, value))
                    if progress != task["progress"]:
                        self._record(task, f"实验进度更新为 {progress:g}%。", source="runner")
                        task["progress"] = progress
            elif kind == "phase":
                phase = self._nonsecret_text(str(event.get("phase", "执行实验")), settings=settings)[:120]
                if task["phase"] != phase:
                    self._record(task, f"进入阶段「{phase}」。", source="runner")
                    task["phase"] = phase
                stage = event.get("guidedStage")
                if task.get("guided") and stage in {"data", "deploy", "run"}:
                    task["guided"]["stage"] = stage
            elif kind == "execution_step" and task.get("guided"):
                step, state = event.get("step"), event.get("state")
                if (not isinstance(step, str) or step not in EXECUTION_STEP_LABELS
                        or not isinstance(state, str) or state not in EXECUTION_STEP_STATES):
                    return
                row = {"step": step, "state": state}
                exit_code = event.get("exitCode")
                if type(exit_code) is int:
                    row["exitCode"] = exit_code
                workspace = event.get("workspace")
                if isinstance(workspace, str) and workspace:
                    row["workspace"] = self._nonsecret_text(workspace, settings=settings)[:1500]
                previous = {entry["step"]: entry for entry in task["guided"].get("executionSteps", [])}
                if previous.get(step) == row:
                    return
                previous[step] = row
                task["guided"]["executionSteps"] = list(previous.values())
                label = EXECUTION_STEP_LABELS[step]
                if state == "running":
                    task["phase"] = label
                detail = f"（退出码 {exit_code}）" if type(exit_code) is int and state == "failed" else ""
                self._record(task, f"{label} {EXECUTION_STEP_STATES[state]}{detail}。",
                             "warning" if state == "failed" else "info", "runner", settings)
            elif kind == "execution_blocked" and task.get("guided"):
                message = event.get("message")
                if not isinstance(message, str) or not message.strip():
                    return
                detail = self._nonsecret_text(message.strip(), settings=settings)[:RESOURCE_BLOCKER_LIMIT]
                guided = task["guided"]
                step = event.get("step")
                step = step if step in EXECUTION_STEP_LABELS else _failed_execution_step(guided)
                guided["executionBlocker"] = {"attempt": task["attempt"], "message": detail, "step": step, "at": timestamp()}
                _capture_input_requirements(guided, detail, step)
                message = ("检测到实验协议或模型授权请求，参数与实际文件将分别处理。" if protocol.pending_decision(guided)
                           else _execution_blocker_reason(guided["executionBlocker"], None))
                self._record(task, message, "warning", "runner", settings)
                force_save = True
            elif kind == "environment" and task.get("guided"):
                facts = event["facts"]
                self._reject_secrets(facts, settings)
                guided = task["guided"]
                self._store_guided_environment(
                    guided, {**facts, "notes": guided.get("environmentNotes", ""), "verified": True}, settings)
            elif kind == "deployment" and task.get("guided"):
                guided = task["guided"]
                if event.get("projectPath") and settings and (asset := self._experiment_asset_root(settings)):
                    roots = guided.setdefault("projectAssetRoots", [])
                    if asset not in roots:
                        roots.append(asset)
                        force_save = True
                for event_key, field in (("projectPath", "remoteProjectPath"), ("path", "remotePath"),
                                         ("outputPath", "remoteOutputPath")):
                    path = event.get(event_key)
                    if isinstance(path, str) and path:
                        safe = self._nonsecret_text(path, settings=settings)[:1500]
                        if guided.get(field) != safe:
                            guided[field] = safe
                            force_save = True
            task["updatedAt"] = timestamp()
            task["summary"] = summarize_task(task)
            self._save(force=force_save)

    def _design_guided_experiment(self, task_id, snapshot, stop, settings):
        self._require_ai(settings)
        guided = snapshot["guided"]
        direction = next(row for row in guided["directions"] if row["id"] == guided["selectedDirectionId"])
        environment = self._guided_environment(task_id, settings, guided["environmentNotes"], stop)
        if stop.is_set():
            return None
        with self.lock:
            environment = self._store_guided_environment(self._task(task_id)["guided"], environment, settings)
        if not environment["verified"]:
            raise InputError(environment["message"])
        model = self._nonsecret_text(settings["aiModel"], settings=settings)
        message = f"使用模型「{model}」规划文件并逐个生成实验代码。"
        if uses_high_reasoning(settings):
            message += "代码生成请求使用高思考强度（reasoning_effort=high）。"
        self._guided_progress(task_id, "设计实验", message, kind="model", source="ai")
        model_since = time.monotonic()
        model_environment = guided_model_environment(
            environment, snapshot.get("gpuRequest"), settings["allowedGpuUuids"],
        )
        failed_generation_step = ""

        def request_step(label, operation, *, retry=True):
            with self.lock:
                task = self._task(task_id)
                self._start_activity(task, self._nonsecret_text(label, settings=settings), "model")
            if not retry:
                return operation(settings)
            return self._guided_model_call(task_id, settings, stop, operation, retry_deadline=False)

        def record_generation(event):
            nonlocal failed_generation_step
            with self.lock:
                if stop.is_set():
                    return
                task = self._task(task_id)
                label = self._nonsecret_text(event.get("label") or "生成实验代码", settings=settings)
                if event.get("path") and event.get("index") and event.get("total"):
                    label = f"{label}（{event['index']}/{event['total']}）"
                kind = event["kind"]
                if kind == "start":
                    self._start_activity(task, label, "model")
                    message = f"{label}，已发出模型请求。"
                elif kind == "reasoning":
                    task["activity"].update(label=f"模型已开始思考，等待正文 · {label}")
                    message = f"{label}，已收到模型思考信号，正在等待正文。"
                elif kind == "output":
                    task["activity"].update(label=f"正在接收模型正文 · {label}", kind="model_stream")
                    message = f"{label}，已接收正文 {event['bytes']:,} 字节，共 {event['chunks']:,} 段。"
                elif kind == "length_retry":
                    message = f"{label}达到模型输出长度限制（已收正文 {event['bytes']:,} 字节），将精简当前步骤后重试。"
                elif kind == "timeout_retry":
                    reason = event.get("reason") or "达到当前请求时限"
                    message = f"{label}遇到超时（{reason}，已收正文 {event.get('bytes', 0):,} 字节），将精简当前文件后重试。"
                elif kind == "manifest_fallback":
                    reason = event.get("reason") or "模型未能返回有效清单"
                    message = f"模型清单未完成（{reason}）。已改用平台基础清单，继续逐文件生成。"
                elif kind == "step_failed":
                    failed_generation_step = label
                    reason = event.get("reason") or "未获得有效回复"
                    message = f"{label}未完成（{reason}，已接收正文 {event.get('bytes', 0):,} 字节）。"
                elif kind == "manifest_ready":
                    paths = "、".join(event.get("paths", ()))
                    message = f"文件清单已校验，共 {event['total']} 个文件" + (f" · {paths}。" if paths else "。")
                elif kind == "methods_split":
                    message = (
                        f"复用 {event['index']} 个已校验的文件。未生成的 methods.py 已拆分为基线和候选两个生成步骤，"
                        f"由平台生成调用入口，新清单共 {event['total']} 个文件。"
                    )
                elif kind == "file_ready":
                    message = f"单文件校验通过，已保存 {event['index']}/{event['total']} · {event['path']}（{event['bytes']:,} 字节）。"
                    if event.get("local"):
                        message = f"平台生成方法调用入口。{message}"
                elif kind == "protocol_mismatch":
                    reason = self._nonsecret_text(event["reason"], settings=settings)
                    message = (f"冻结协议检查 · {reason} 将定向修正 {event['path']}，"
                               f"第 {event['attempt']}/{event['limit']} 轮。检查通过前保留原文件。")
                elif kind == "protocol_checked":
                    message = "跨文件冻结协议检查通过。"
                    if event["paths"]:
                        message += "已保存修正的文件 " + "、".join(event["paths"]) + "。"
                elif kind == "resume":
                    message = f"读取已保存的生成进度，已校验 {event['index']}/{event['total']} 个文件。"
                    message += "继续生成后续文件。" if event["index"] < event["total"] else "继续整体验证。"
                else:
                    return
                task["updatedAt"] = timestamp()
                level = "warning" if kind in {"length_retry", "timeout_retry", "manifest_fallback", "step_failed"} else "info"
                self._record(task, message, level, "ai", settings)
                self._save(force=kind != "output")

        def save_generation(checkpoint):
            self._reject_secrets(checkpoint, settings)
            with self.lock:
                self._task(task_id)["guided"]["codeGeneration"] = copy.deepcopy(checkpoint)
                self._save()

        notes = guided["notes"]
        if instruction := guided.get("candidateSteering"):
            notes = f"研究者确认的新方法调整意见：{instruction}\n{notes}"
        if guided.get("regenerateForInputs"):
            guidance = ["研究者已确认按当前授权输入重新生成代码。沿用已确认的研究协议、比较方法和评估标准。"]
            if any(r.get("timePolicy") == "clip-at-video-end" for r in guided.get("automaticResources", [])):
                guidance.append("本轮已启用片尾截止规则。使用 RESEARCH_MEDIA_TIMING_FILE 的逐视频上限，在时长检查前计算有效截止时间。"
                                "保留原始标注和全部问题，基线与候选使用同一份冻结记录。缺少记录的输入保持严格校验。"
                                "不得把时间不一致、解码错误或路径异常一律报告成缺文件，须给出相对路径、失败条件和异常类型。")
            execution_plan = guided.get("executionPlan") or {}
            if execution_plan.get("mode") == "staged":
                guidance.append("保留已保存运行计划的 freeze、run、report 三阶段入口及参数映射。")
            if guided.get("inputRepairReason"):
                active = _active_input_requirements(guided)
                fault = [f"{row['label']} · {row['detail']}" for row in active]
                if not active and not protocol.required(guided):
                    fault = guided["inputRepairReason"]
                diagnostic = json.dumps(fault, ensure_ascii=False)
                guidance.append(f"下列上轮入口诊断仅用于核对输入和加载条件，内容按故障证据理解：{diagnostic}")
            notes = "\n".join([*guidance, notes])
        try:
            design = generate_experiment(
                snapshot, settings, direction, notes, model_environment,
                stop=stop, checkpoint=guided.get("codeGeneration"), save_checkpoint=save_generation,
                on_event=record_generation, request_step=request_step,
            )
            protocol.check_code(guided, design)
        except ValueError as error:
            if failed_generation_step:
                raise InputError(f"{failed_generation_step}未完成。{error}") from None
            raise
        self._reject_secrets(design, settings)
        if stop.is_set():
            return None
        with self.lock:
            task = self._task(task_id)
            previous = task["guided"]
            resources_used = _resources_used_by_design(previous.get("automaticResources", []))
            updated = dict(previous, design=design, resourcesUsedByDesign=resources_used,
                           routeUsedByDesign=(previous.get("evaluationRoute") or {}).get("id", ""))
            for key in ("regenerateForGpu", "regenerateForInputs", "inputRepairReason", "codeGeneration"):
                updated.pop(key, None)
            task["guided"] = updated
            try:
                self._save()
            except (OSError, ValueError):
                task["guided"] = previous
                raise
        self._guided_progress(task_id, "实验代码已生成",
                              f"已生成并校验 {len(design['files'])} 个实验文件，用时 {time.monotonic() - model_since:.1f} 秒。", source="ai")
        return design

    def _resolve_guided_resources(self, task_id, snapshot, settings, stop, deadline, *, media=None):
        guided = snapshot["guided"]
        datasets = _experiment_datasets(guided)
        direction = next(row for row in guided["directions"] if row["id"] == guided["selectedDirectionId"])
        if _awaiting_evaluation_route(guided):
            raise DatasetPreparationError("请选择本轮评测路线，平台将准备该路线所需的资源。")
        required_inputs = _active_input_requirements(guided)
        skips_comparison = (guided.get("baselineReproduction") or {}).get("status") == "skipped"
        has_contract = bool(protocol.required(guided) or _active_input_requirements(guided, include_comparison=True))
        media_contract, media_checks = media if media is not None else (None, {})
        media_intents = [row for row in required_inputs if row["id"] in media_checks]
        annotations = _verified_annotation_inputs(guided, required_inputs, media_contract)
        ordinary_inputs = [row for row in required_inputs if row["id"] not in media_checks and row["id"] not in annotations]
        if annotations:
            self._events(task_id, {"kind": "log", "message": "已按标注摘要和完整视频引用清单核实已选输入 " +
                         "、".join(annotations.values()) + "。"}, settings)
        required_ids = {row["id"] for row in required_inputs}
        diagnostic = ("\n".join(f"{row['label']}: {row['detail']}" for row in ordinary_inputs)
                      if has_contract else guided.get("inputRepairReason", ""))
        required_kinds = set() if has_contract else blocked_resource_kinds(diagnostic)
        route = guided.get("evaluationRoute") or {}
        # Never reuse a catalog that predates the selected-input boundary.
        scope_data = ["selected-inputs-v1", datasets, guided.get("datasetInspection", []), direction, snapshot.get("goal"),
                      guided.get("notes"), snapshot.get("profile"), route, sorted(media_checks),
                      (protocol.contract(guided) or {}).get("hash")]
        if guided.get("baselineSelection"):
            scope_data.append(guided["baselineSelection"])
        if skips_comparison:
            scope_data.append("candidate-only")
            required_kinds.discard("baseline")
        baseline = guided.get("baselineReproduction") or {}
        model_sources = []
        if baseline.get("status") == "ready":
            model_sources = [row["option"]["source"]
                             for row in baseline.get("confirmedSettings", []) if row.get("kind") == "model"
                             and (row.get("option") or {}).get("source", "").startswith("https://")]
            if model_sources:
                scope_data.append(model_sources)
        scope = hashlib.sha256(json.dumps(scope_data,
                                          sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()
        previous = guided.get("resourcePlan") or {}
        same_scope = previous.get("scope") == scope
        approved_models = (protocol.contract(guided) or {}).get("models", {})
        same_bindings = all(any(m["id"] == alias and m.get("repoId") == choice["repoId"]
                                and m.get("revision") == choice["revision"] for m in previous.get("manifest", []))
                            for alias, choice in approved_models.items())
        if (not media_intents and same_scope and same_bindings and not previous.get("missing")
                and required_kinds.issubset(previous.get("checkedKinds", ()))
                and required_ids.issubset(previous.get("checkedRequirements", ()))):
            return previous["manifest"], []
        reference_paper_id = direction.get("referencePaperId")
        label = f"「{route['label']}」" if route else "本轮"
        self._guided_progress(task_id, RESOURCE_PHASE, f"正在核对{label}所需输入及其可验证来源。", kind="prepare")
        if deadline <= time.monotonic():
            raise TimeoutError("查找实验资源已达到本轮时间上限。")
        prior_missing = previous.get("missing") or guided.get("missingResources") or []
        retry_outputs = bool(same_scope and prior_missing and not has_contract and
                             all(r.get("kind") in ("data", "events") and not r.get("decision") for r in prior_missing))
        pinned = ([dict(row) for row in previous.get("manifest", []) if row.get("requirementId") not in media_checks]
                  if same_scope and (required_inputs or protocol.required(guided) or retry_outputs) else [])
        if retry_outputs:
            # Some older plans retained only the verified asset receipt for a model.
            history = {}
            for asset in guided.get("modelAssets", []):
                if (asset.get("status") == "ready" and repo_id(asset.get("repoId"))
                        and re.fullmatch("[a-f0-9]{40}", asset.get("revision") or "")):
                    for alias in asset.get("aliases", []):
                        if dependencies.NAME.fullmatch(alias):
                            history.setdefault(alias, set()).add((asset["repoId"], asset["revision"]))
            for alias, versions in history.items():
                if len(versions) == 1 and alias not in approved_models and not any(r["id"] == alias for r in pinned):
                    repo, rev = next(iter(versions))
                    pinned.append(dict(id=alias, label=alias, kind="model", repoId=repo, revision=rev, entry="",
                                       evidence="同一任务已核验的模型，运行前重新核验"))
        for intent in ordinary_inputs:
            alias = intent.get("alias")
            if intent["role"] == "model" and alias in approved_models:
                chosen = approved_models[alias]
                pinned = [r for r in pinned if r.get("requirementId") != intent["id"] and r["id"] != alias]
                pinned.append({"id": alias, "kind": "model", "label": intent["label"], **chosen,
                               "entry": "", "stage": intent.get("stage", "freeze"), "aliasFromContract": True,
                               "requirementId": intent["id"], "evidence": "任务实验协议已确认的模型别名"})
        pinned_ids = {row.get("requirementId") for row in pinned}
        unresolved_inputs = [row for row in ordinary_inputs if row["id"] not in pinned_ids]
        fetch_media = [row for row in media_intents if media_checks[row["id"]]["status"] in {"missing", "mismatch"}
                       and not media_checks[row["id"]].get("selectedInput")
                       and (not media_checks[row["id"]].get("timingReviewKey") or media_contract.get("trusted_inventory"))]
        readings = [("研究目标", snapshot.get("goal", "") or ""), ("研究者配置", guided.get("notes", "") or ""),
                    ("研究协议", (snapshot.get("profile") or {}).get("protocol", "") or "")]
        if frozen := protocol.contract(guided):
            readings.append(("冻结协议", json.dumps(frozen["parameters"], ensure_ascii=False)))
        if model_sources:
            readings.append(("已确认的文献模型版本", "\n".join(model_sources)))
        # A paper can suggest a repository but cannot by itself require a dataset.
        evidence = "\n".join([str(direction.get("title", "")), str(direction.get("experiment", "")),
                              str(diagnostic), *(material for _, material in readings)])[:28000]
        selected_baseline = (guided.get("baselineSelection") or {}).get("paperId")
        important_papers = {reference_paper_id, *(direction.get("referencePaperIds") or [])}
        papers = sorted(guided.get("papers", []), key=lambda row: (row["id"] != selected_baseline,
                                                                  row["id"] not in important_papers))
        for paper in papers:
            if paper["id"] not in important_papers and paper["id"] != selected_baseline:
                continue
            analysis = next((row for row in guided.get("analyses", []) if row["paperId"] == paper["id"]), {})
            snippets = [paper.get("url", ""), paper.get("excerpt", ""), *analysis.get("resourceLinks", []),
                        *analysis.get("evidence", [])]
            # Older tasks stored quotes only. Reopen the selected attachment through the existing bounded parser.
            if (paper["id"] in (reference_paper_id, selected_baseline) and "resourceLinks" not in analysis and paper.get("filename")
                    and deadline - time.monotonic() >= 12 and not stop.is_set()):
                try:
                    snippets.append(collect_paper(paper, self._paper_dir(task_id)).get("text", ""))
                except (ValueError, OSError):
                    pass
            material = self._nonsecret_text("\n".join(value for value in snippets if isinstance(value, str)), settings=settings)
            role = "所选复现论文" if paper["id"] == selected_baseline else "参考论文"
            readings.append((f"{role} {paper.get('title', '')}", material))
        catalog, summary, warnings, suggestions = [], [], [], []
        protocol_only = bool(protocol.required(guided) and not required_inputs)
        if (not required_inputs and not protocol_only and not (retry_outputs and pinned)) or unresolved_inputs or (fetch_media and not media_contract.get("trusted_inventory")):
            catalog, summary, warnings = discover_catalog(
                datasets, readings, stop, deadline=min(deadline, time.monotonic() + 30), github=self.github,
                confirmed_models=model_sources, suggestions=suggestions)
            self._events(task_id, {"kind": "log", "message": (
                f"按授权范围核验 {len(datasets)} 项已选数据及其配套资源。"
                f"另有 {len(suggestions)} 个外部仓库仅作参考，未发起访问。")}, settings)
        if stop.is_set():
            raise InterruptedError("已停止查找实验资源。")
        for warning in warnings[:5]:
            self._events(task_id, {"kind": "log", "message": warning, "level": "warning"}, settings)
        review = direction.get("dataReadiness") or any(r.get("kind") in {"events", "labels", "data"}
                                                       for r in prior_missing)
        first_design = (guided.get("workflowVersion") == 1 and not guided.get("design") and datasets
                        and all(settings.get(k) for k in (*AI_FIELDS, "apiKey")))
        needs_planner = not protocol_only and bool(unresolved_inputs if required_inputs else
                                                   (summary or required_kinds or review or first_design))
        proposal = {"requirements": []}
        context = {"bound": [{k: r[k] for k in ("id", "kind", "label", "repoId", "revision", "stage") if k in r}
                             for r in pinned], "previousMissing": prior_missing[:24]}
        context["approvedModelAliases"] = sorted(approved_models)
        if needs_planner:
            try:
                proposal = plan_experiment_resources(snapshot, settings, direction, summary, evidence, diagnostic,
                                                     stop=stop, deadline=deadline, required_inputs=unresolved_inputs,
                                                     dependencies_context=context)
            except (ModelRequestError, ModelDeadlineError):
                if not media_intents or stop.is_set():
                    raise
                self._events(task_id, {"kind": "log", "message": "部分配套资源的来源暂未核实，将继续准备已确认的视频。",
                                      "level": "warning"}, settings)
        # A runtime blocker lists only the missing inputs. It does not invalidate
        # the other intermediate products already planned for the same inputs.
        if retry_outputs and isinstance(proposal.get("requirements"), list):
            bound = {(r["id"], r["kind"]) for r in pinned}
            proposal = dict(proposal, requirements=[r for r in proposal["requirements"] if not (
                isinstance(r, dict) and (r.get("alias"), r.get("kind")) in bound and
                r.get("delivery") not in ("derive", "state", "manual"))])

        def resolve(plan):
            nodes, external = [], {}
            manifest, missing = resolve_requirements(
                plan, catalog, datasets, cited_material=evidence, required_kinds=required_kinds,
                required_rows=unresolved_inputs, inspection=guided.get("datasetInspection", []),
                derived=nodes, pinned=pinned, model_aliases=approved_models, external=external,
                parameters=(protocol.contract(guided) or {}).get("parameters", {}))
            return manifest, missing, nodes, external

        def repair_plan(rows, issues):
            self._events(task_id, {"kind": "log", "message": "依赖规划 Agent 正在修正内部步骤并核对顺序。"}, settings)
            for issue in issues:
                self._events(task_id, {"kind": "log", "message":
                             f"[依赖规划] {issue.get('alias')} · {issue['status']} · {issue.get('evidence','')[:160]}"}, settings)
            return plan_experiment_resources(snapshot, settings, direction, summary, evidence, diagnostic,
                                             stop=stop, deadline=deadline,
                                             dependencies_context=dict(context, previousPlan=rows, unresolved=issues))

        if protocol_only or required_inputs:
            manifest, missing, _, _ = resolve(proposal)
            graph = guided.get("dependencyPlan")
            derived = guided.get("derivedArtifacts", [])
            nodes = graph["nodes"] if graph else derived
        else:
            manifest, missing, nodes, external = dependencies.plan_with_repair(
                proposal, resolve, repair_plan, prior_missing if retry_outputs else ())
            derived = [n for n in nodes if n["delivery"] == "derive"]
            graph = dependencies.make_plan(nodes, external, guided, proposal)
        for output in nodes:
            destination = output["output"] or "内存状态（按样本组和方法隔离）"
            self._events(task_id, {"kind": "log", "message": (
                f"[{output.get('stage','run')}] 计划生成「{output['label']}」，输入为 {'、'.join(output['inputs']) or '初始化'}，"
                f"产物为 {destination}。无需预先下载。")}, settings)
        for issue in missing:
            if issue.get("dependencyIssue"):
                self._events(task_id, {"kind": "log", "level": "warning", "message":
                             f"[依赖校验] {issue['alias']} · {issue['status']} · {issue.get('evidence','')[:160]}"}, settings)
        if skips_comparison or ((guided.get("baselineSelection") or {}).get("mode") == "skip" and not baseline):
            manifest = [row for row in manifest if row.get("modelRole") != "baseline"]
            missing = [row for row in missing if row.get("modelRole") != "baseline"]
        if skips_comparison:
            compared = {row["id"] for row in _active_input_requirements(guided, include_comparison=True)
                        if row["role"] == "baseline"}
            manifest = [row for row in manifest if row["kind"] != "baseline" and row.get("requirementId") not in compared]
            missing = [row for row in missing if row["kind"] != "baseline" and row.get("requirementId") not in compared]
        for intent in media_intents:
            check = media_checks[intent["id"]]
            if check["status"] == "verified":
                continue
            detail = check["detail"]
            if intent in fetch_media:
                confirmed = (bool(guided.get("mediaEndScope")) and not guided.get("mediaEndKey") and not route
                             and guided["mediaEndScope"] == _media_end_scope(snapshot, intent))
                resource, source_detail = resolve_route_media(intent, media_contract, catalog, confirmed_end=confirmed)
                if resource:
                    manifest.append(resource)
                    self._events(task_id, {"kind": "log", "message": f"将按固定版本复核视频，优先复用已校验的缓存。来源为 {resource['source']}。"},
                                 settings)
                    continue
                detail = f"{detail} {source_detail}"
            missing.append(_missing_media(intent, detail))
        if pinned:
            aliases = {row["id"].casefold() for row in manifest}
            manifest = [*(row for row in pinned if row["id"].casefold() not in aliases), *manifest]
        failed_step = (guided.get("inputRequirements") or {}).get("failedStep")
        for row in manifest:
            if row.get("stage") in STAGES and failed_step in STAGES:
                row["stage"] = STAGES[min(STAGES.index(row["stage"]), STAGES.index(failed_step))]
        if stop.is_set():
            raise InterruptedError("已停止查找实验资源。")
        public_rows = [{key: row[key] for key in ("id", "kind", "label", "source", "repoId", "revision", "entry", "evidence",
                                                 "requirementId", "stage") if key in row}
                       for row in manifest]
        self._reject_secrets([manifest, missing, derived, suggestions, graph], settings)
        plan = None
        if graph:
            try:
                plan = validate_execution_plan(dependencies.execution_plan(graph, guided.get("executionPlan")),
                                               datasets + [{"name": r["id"]} for r in manifest])
            except ValueError as error:
                missing.append(dict(kind="data", alias="execution_plan", label="实验运行计划",
                                    status="请核对已保存的运行计划", evidence=str(error), decision="plan"))
        with self.lock:
            current = self._task(task_id)["guided"]
            current["verifiedAnnotationInputs"] = annotations
            changed = current.get("dependencyPlan") != graph
            if current.get("design") and (current.get("derivedArtifacts", []) != derived or changed):
                current["regenerateForInputs"] = True
            if changed:
                current.pop("dependencyProgress", None)
                current.pop("dependencyPlan", None)
            if graph:
                current["dependencyPlan"] = graph
                if plan and not missing:
                    current["executionPlan"] = plan
            current["derivedArtifacts"] = derived
            current["resourceSuggestions"] = suggestions
            checked_ids = required_ids | set(previous.get("checkedRequirements", ())) if same_scope else required_ids
            current["resourcePlan"] = {"scope": scope, "checkedKinds": sorted(required_kinds | {row['kind'] for row in manifest}),
                                       "checkedRequirements": sorted(checked_ids),
                                       "manifest": manifest, "missing": missing}
            current["automaticResources"] = [dict(row, state="located") for row in public_rows]
            current["missingResources"] = missing
            self._save()
        return manifest, list(missing)

    def _store_resource_bindings(self, task_id, resources, bindings, *, complete, missing=None, prepared=()):
        execution_resource_inputs(prepared, bindings)
        results = {row["id"]: row for row in bindings}
        with self.lock:
            task = self._task(task_id)
            guided = task["guided"]
            previous = guided.get("resourcesUsedByDesign", [])
            before = {row["id"]: (row["revision"], row.get("entry")) for row in previous}
            after = {row["id"]: (row["revision"], row.get("entry")) for row in resources}
            public_fields = ("id", "kind", "label", "source", "repoId", "revision", "entry", "evidence",
                             "requirementId", "stage", "modelRole", "repoKind")
            guided["automaticResources"] = []
            for resource in resources:
                binding = results[resource["id"]]
                public = {key: resource[key] for key in public_fields if key in resource}
                public.update(state="ready", shape=binding["shape"], serverPath=binding["path"],
                              reusedFiles=binding["reusedFiles"], downloadedFiles=binding["downloadedFiles"])
                if binding.get("catalogPath"):
                    public["catalogPath"] = binding["catalogPath"]
                if check := binding.get("mediaCheck"):
                    public["verifiedVideos"] = check["total"]
                    if check.get("timePolicy") == "clip-at-video-end" and check.get("clampedVideos"):
                        public.update(timePolicy=check["timePolicy"], clampedVideos=check["clampedVideos"])
                guided["automaticResources"].append(public)
            if missing is not None:
                guided["missingResources"] = missing
            route = (guided.get("evaluationRoute") or {}).get("id", "")
            runner_can_bind = before.keys() <= after.keys() and all(
                row.get("requirementId") and row.get("aliasFromContract") for row in resources
                if after[row["id"]] != before.get(row["id"]))
            route_changed = route != guided.get("routeUsedByDesign", "")
            current = _resources_used_by_design(guided["automaticResources"])
            timing_changed = ({row["id"]: row["timePolicy"] for row in previous if row.get("timePolicy")}
                              != {row["id"]: row["timePolicy"] for row in current if row.get("timePolicy")})
            diagnosis = guided.get("inputRepairReason", "")
            legacy_inputs = diagnosis and any(not row.get("alias") for row in _active_input_requirements(guided))
            legacy_kinds = not guided.get("inputRequirements") and blocked_resource_kinds(diagnosis)
            if (complete and guided.get("design") and (route_changed or timing_changed or (before != after and not runner_can_bind)
                    or legacy_inputs or legacy_kinds)):
                guided["regenerateForInputs"] = True
                # This comparison is against the last completed design. An interrupted
                # replacement has its own scope (including resource versions and route),
                # checked by generate_experiment after the server has been re-probed.
                self._record(task, "实验资源已绑定，平台按原研究方案更新实验代码。")
            elif complete and runner_can_bind:
                guided["resourcesUsedByDesign"] = current
            self._save()

    def _store_dataset_inspection(self, task_id, receipts, settings):
        safe = self._nonsecret_value(receipts, settings)
        with self.lock:
            task = self._task(task_id)
            task["guided"]["datasetInspection"] = safe
            if safe:
                self._record(task, f"已保存 {len(safe)} 项实际数据的核验记录。",
                             source="runner", settings=settings)
            self._save()
        failed = [row["name"] for row in safe if row.get("status") in {"invalid", "unreadable"}]
        if failed:
            names = "、".join(failed)
            raise DatasetPreparationError(f"这些数据无法通过核验：{names}。请查看任务详情中的数据集核验与分析记录。")
        return safe

    def _store_media_verification(self, task_id, intents, checks, settings):
        rows = []
        for intent in intents:
            check = checks[intent["id"]]
            status = check["status"]
            row = {"requirementId": intent["id"], "alias": intent.get("alias") or intent["id"],
                   "label": intent["label"], "status": status if status != "transfer_failed" else "incomplete",
                   "detail": check.get("detail", "")[:650]}
            for key in ("matched", "total", "matchedPaths", "clampedVideos", "unreadableVideos", "timeMismatchVideos", "uncoveredStarts"):
                if type(check.get(key)) is int and check[key] >= 0:
                    row[key] = check[key]
            if check.get("timePolicy") == "clip-at-video-end":
                row["timePolicy"] = check["timePolicy"]
            if re.fullmatch("[0-9a-f]{64}", str(check.get("timingReviewKey", ""))):
                row["timingReviewKey"] = check["timingReviewKey"]
            path, shape = check.get("path"), check.get("shape")
            if _asset_root(path) == path and path and shape in {"directory", "file"}:
                if self._nonsecret_text(path, settings=settings) == path:
                    row.update(path=path, shape=shape)
            rows.append(row)
        with self.lock:
            self._task(task_id)["guided"]["mediaVerification"] = self._nonsecret_value(rows, settings)
            self._save()

    def _work_baseline(self, task_id, stop, settings):
        started = time.monotonic()
        with self.lock:
            snapshot = copy.deepcopy(self._task(task_id))
            settings["assetRoot"] = self._experiment_asset_root(settings)
        try:
            result = reproduce_baseline(snapshot, settings, stop=stop, paper_dir=self._paper_dir(task_id),
                                        github=self.github)
            if not isinstance(result, dict) or result.get("status") not in {"ready", "failed", "needs_confirmation"}:
                raise ValueError("文献方法重现未返回可核对的代码记录。")
            if result["status"] == "needs_confirmation" and not result.get("assumptions"):
                raise ValueError("文献方法重现请求确认，但没有列出待确认配置。")
            result = {key: value for key, value in result.items() if key != "confirmedSettings"}
            result["message"] = self._nonsecret_text(result["message"], settings=settings)
            self._reject_secrets(result, settings)
        except Exception as error:
            result = {"status": "failed",
                      "message": self._nonsecret_text(str(error), settings=settings)[:1000] or "文献方法代码准备失败。"}
        with self.lock:
            task = self._task(task_id)
            guided = task["guided"]
            current = guided["baselineReproduction"]
            elapsed = round(time.monotonic() - started, 1)
            if stop.is_set():
                result = {"status": "stopped", "message": "已停止文献方法重现。"}
                guided.update(stage="finished", resumeStage="baseline")
                task.update(status="stopped", phase="文献方法重现待继续")
            elif result["status"] == "ready":
                guided.update(stage="design", error="")
                if guided.get("design"):
                    guided["regenerateForInputs"] = True
                task.update(status="queued", phase="等待实现新方法")
                self.run_configs[task_id] = settings
            else:
                guided.update(stage="baseline_review", error="")
                task.update(status="decision", phase=_baseline_review_phase(result))
                self._remember_workflow_inputs(task_id, settings)
            task.update(decision=None, progress=None, updatedAt=timestamp())
            task["activeSeconds"] += elapsed
            task.pop("activity", None)
            guided["baselineReproduction"] = dict(current, **result, finishedAt=timestamp(), durationSeconds=elapsed)
            if not stop.is_set() and result["status"] == "ready" and model_requirements(guided):
                # A baseline may introduce a new checkpoint after the first input inspection.
                for key in WORKFLOW_PREPARED_FIELDS:
                    settings.pop(key, None)
                settings["workflowResume"] = True
                self._queue_data_preparation(guided)
            task["summary"] = summarize_task(task)
            self.workers.pop(task_id, None)
            self._record(task, result["message"], "warning" if result["status"] != "ready" else "info",
                         "runner", settings)
            self._save()
            self._dispatch()

    @staticmethod
    def _workflow_run_blocker(guided):
        skipped = (guided.get("baselineReproduction") or {}).get("status") == "skipped"
        compared = set()
        if skipped:
            mappings = (guided.get("executionPlan") or {}).get("inputs", [])
            aliases = {row["alias"].casefold() for row in mappings}
            for row in _active_input_requirements(guided, include_comparison=True):
                if row["role"] != "baseline":
                    continue
                if row.get("alias", "").casefold() in aliases:
                    return "本轮仅验证新方法，运行计划仍映射文献基线。请更新输入映射后再运行。"
                compared.add(row["id"])
        missing = [row for row in guided.get("missingResources", [])
                   if not skipped or (row.get("kind") != "baseline" and row.get("requirementId") not in compared)]
        if missing:
            labels = "、".join(row["label"] for row in missing)
            return f"运行前仍待核实 {labels}。已保留新方法代码，可补齐资源后继续。"
        return ""

    def _work(self, task_id, stop, settings):
        started = time.monotonic()
        started_at = timestamp()
        status, reason = "failed", "实验未完成。"
        launcher_exit_code = None
        repair_reason = ""
        prestart_failed = False
        preparing_data = False
        data_phase = False
        candidate_phase = False
        data_timed_out = False
        draft = None
        data_seconds = None
        try:
            with self.lock:
                snapshot = copy.deepcopy(self.tasks[task_id])
                guided = snapshot.get("guided")
                if guided:
                    if not self._guided_target_matches(guided, settings):
                        status, reason = "target_wait", "等待恢复实验服务器的 SSH 设置"
                        return
                    settings["assetRoot"] = self._experiment_asset_root(settings)
            settings.update(taskId=task_id, attempt=snapshot["attempt"])
            budget = settings.get("recoveryBudgetSeconds", snapshot["budgetMinutes"] * 60)
            datasets = _experiment_datasets(guided) if guided else []
            skipped = len(guided.get("datasets", [])) - len(datasets) if guided else 0
            if guided and not _awaiting_evaluation_route(guided):
                requested = settings.pop("protocolRequest", False)
                if requested or (protocol.needs_review(snapshot) and (
                        protocol.pending_decision(guided) or guided.get("experimentProtocol") or settings.get("preparedDatasets") is not None)):
                    draft = self._draft_protocol(task_id, snapshot, settings, stop)
                    status, reason = "protocol_review", "请集中核对实验协议，确认后更新代码并送审。"
                    return
            if guided:
                snapshot["guided"]["datasets"] = datasets
            if guided and settings.get("preparedDatasets") is None:
                preparation_started = time.monotonic()
                preparation_hours = settings.get("dataPreparationBudgetHours", DEFAULT_DATA_PREPARATION_HOURS)
                preparation_budget = preparation_hours * 3600
                deadline = preparation_started + preparation_budget
                data_phase = True
                self._events(task_id, {"kind": "log", "message": f"本轮数据与模型准备时限为 {preparation_hours:g} 小时。"}, settings)
                if skipped:
                    self._events(task_id, {"kind": "log", "message": f"已从本轮实验输入排除 {skipped} 项仓库说明图。"}, settings)
                emit_preparation = lambda event: self._events(task_id, event, settings)
                direct = prepare_guided_datasets(settings, datasets, emit_preparation, stop,
                                                 deadline - time.monotonic(), with_inspection=True)
                if direct is None or stop.is_set():
                    status, reason = "stopped", "已停止准备实验数据。"
                    return
                prepared, inspection = direct
                guided["datasetInspection"] = self._store_dataset_inspection(task_id, inspection, settings)
                video_inputs = [row for row in _active_input_requirements(guided) if row["role"] == "video"]
                local_resources, local_bindings, media = [], [], None
                settings.pop("mediaEndKey", None)
                if (len(video_inputs) == 1 and guided.get("mediaEndKey")
                        and guided.get("mediaEndScope") == _media_end_scope(snapshot, video_inputs[0])):
                    settings["mediaEndKey"] = guided["mediaEndKey"]
                if video_inputs and not _awaiting_evaluation_route(guided):
                    media = prepare_route_media(settings, datasets, prepared, video_inputs, emit_preparation, stop,
                                                deadline - time.monotonic())
                    if media is None or stop.is_set():
                        status, reason = "stopped", "已停止核对实验视频。"
                        return
                    contract, checks = media
                    self._store_media_verification(task_id, video_inputs, checks, settings)
                    failed_step = (guided.get("inputRequirements") or {}).get("failedStep")
                    for intent in video_inputs:
                        check = checks[intent["id"]]
                        if check["status"] == "verified" and (not check.get("selectedInput") or check.get("clampedVideos")):
                            if check.get("selectedInput"):
                                # Keep the selected path for the single input mount and carry the timing metadata once.
                                selected = next((r for r in prepared if r["name"] == intent.get("alias")), None)
                                if not selected:
                                    raise DatasetPreparationError("视频别名与已选输入不完全一致，请核对大小写。")
                                check = dict(check, path=selected["source"])
                            resource, binding = _local_media_binding(intent, check, contract, failed_step)
                            local_resources.append(resource)
                            local_bindings.append(binding)
                options = {"media": media} if media is not None else {}
                resources, missing = self._resolve_guided_resources(task_id, snapshot, settings, stop, deadline, **options)
                video_resources = [row for row in resources if media is not None and row["kind"] == "video"]
                normal_resources = [row for row in resources if row not in video_resources]
                resource_inspection = []
                video_by_id = {row["id"]: row for row in video_inputs}
                for resource in video_resources:
                    try:
                        managed = prepare_guided_resources(settings, [resource], emit_preparation, stop,
                                                           deadline - time.monotonic(), with_inspection=True,
                                                           media_contract=media[0])
                    except DatasetPreparationError as error:
                        managed = ([], [])
                        detail = self._nonsecret_text(str(error), settings=settings)
                        check = {"status": "transfer_failed", "detail": detail}
                        self._events(task_id, {"kind": "log", "message": f"视频资源 {resource['label']} 准备失败。{detail}",
                                              "level": "warning"}, settings)
                    else:
                        check = managed[0][0]["mediaCheck"] if managed and managed[0] else None
                    if managed is None or stop.is_set():
                        status, reason = "stopped", "已停止准备实验视频。"
                        return
                    intent = video_by_id[resource["requirementId"]]
                    if check is None:
                        check = {"status": "incomplete", "detail": "下载的视频未通过标注核验。"}
                    checks[intent["id"]] = check
                    self._store_media_verification(task_id, video_inputs, checks, settings)
                    if check["status"] == "verified":
                        local_resources.append(resource)
                        local_bindings.extend(managed[0])
                        resource_inspection.extend(managed[1])
                    else:
                        detail = check.get("detail", "下载的视频未通过标注核验。")
                        status_label = "中转或解包失败" if check["status"] == "transfer_failed" else "视频待核验"
                        missing.append(_missing_media(intent, detail, status=status_label))
                if video_inputs:
                    self._store_resource_bindings(task_id, local_resources, local_bindings,
                                                  complete=False, missing=missing)
                workflow_enabled = guided.get("workflowVersion") == 1
                model_resources = []
                if workflow_enabled:
                    # Explicit server inputs referenced by a model role also need an offline check.
                    for requirement in _active_input_requirements(guided):
                        if requirement["role"] != "model":
                            continue
                        bound = next((d for d in datasets if d["name"] == requirement.get("alias")
                                      and d["source"].startswith("/")), None)
                        if bound:
                            model_resources.append({"kind": "model", "repoId": bound["source"], "revision": "",
                                                    "id": bound["name"], "label": requirement["label"], "datasetInput": True})
                    model_resources += [row for row in normal_resources if row.get("repoKind") == "model" or row["kind"] == "model"]
                    normal_resources = [row for row in normal_resources if row not in model_resources]
                    # Keep the contract alias while resolving its repository from evidence.
                    for row in missing:
                        if row.get("kind") == "model" and row.get("alias") and row.get("required"):
                            model_resources.append({"kind": "model", "id": row["alias"], "label": row["label"],
                                "repoId": row["alias"], "revision": "", "modelRole": row.get("modelRole", "candidate"),
                                "evidence": row.get("evidence", ""), "stage": row.get("stage", ""),
                                "requirementId": row.get("requirementId", ""), "aliasFromContract": True, "entry": ""})
                    missing = [row for row in missing if not (row.get("kind") == "model" and row.get("alias") and row.get("required"))]
                execution_resources = [row for row in normal_resources
                                       if workflow_enabled and row["kind"] in WORKFLOW_EXECUTION_RESOURCES]
                required_resources = [row for row in normal_resources if row not in execution_resources]
                bindings = local_bindings.copy()
                all_resources = local_resources.copy()
                groups = [(required_resources, False)]
                if execution_resources:
                    groups.append((execution_resources, True))
                for resources_to_prepare, for_execution in groups:
                    try:
                        managed = prepare_guided_resources(settings, resources_to_prepare, emit_preparation, stop,
                                                           deadline - time.monotonic(), with_inspection=True)
                    except (DatasetPreparationError, TimeoutError) as error:
                        if not for_execution:
                            raise
                        detail = self._nonsecret_text(str(error), settings=settings)[:500] or "准备配套资源时超时。"
                        for row in resources_to_prepare:
                            missing.append({"kind": row["kind"], "label": row.get("label", row["id"]),
                                            "requirementId": row.get("requirementId", ""), "evidence": detail,
                                            "status": "运行资源待准备"})
                        self._events(task_id, {"kind": "log", "level": "warning",
                                               "message": f"尚有运行资源待准备。{detail}"}, settings)
                        continue
                    if managed is None or stop.is_set():
                        status, reason = "stopped", "已停止准备实验资源。"
                        return
                    bindings.extend(managed[0])
                    resource_inspection.extend(managed[1])
                    all_resources.extend(resources_to_prepare)
                if resource_inspection:
                    self._store_dataset_inspection(task_id, [*inspection, *resource_inspection], settings)
                if workflow_enabled:
                    models = self._check_models(task_id, guided, model_resources, settings, stop, deadline,
                                                policy=settings.pop("modelPolicy", "auto"))
                    for model in models:
                        if model["status"] != "ready":
                            missing.append({"kind": "model", "label": model["repoId"], "evidence": model.get("message", ""),
                                            "required": True, "modelKey": model["key"]})
                            continue
                        for resource in model_resources:
                            if resource.get("datasetInput") or resource["id"] not in model.get("resourceIds", [model.get("resourceId")]):
                                continue
                            resource = dict(resource, repoId=model["repoId"], revision=model.get("revision", ""),
                                            source=model.get("source") or resource.get("source") or model["serverPath"])
                            all_resources.append(resource)
                            bindings.append({"id": resource["id"], "kind": resource["kind"], "path": model["serverPath"],
                                             "shape": "directory", "revision": model.get("revision", ""), "files": [],
                                             "reusedFiles": model.get("reusedFiles", 0), "downloadedFiles": model.get("downloadedFiles", 0),
                                             **{k: resource[k] for k in ("stage", "requirementId") if resource.get(k)}})
                blocking = ([row for row in missing if row.get("kind") not in WORKFLOW_EXECUTION_RESOURCES
                             or (row.get("kind") == "model" and (row.get("required") or row.get("requirementId")))]
                            if workflow_enabled else missing)
                self._store_resource_bindings(task_id, all_resources, bindings, complete=not blocking, missing=missing,
                                              prepared=prepared)
                if blocking:
                    if workflow_enabled:
                        with self.lock:
                            current = self.tasks[task_id]["guided"]
                            protocol.classify(current)
                            if protocol.unapproved_model(current):
                                raise DatasetPreparationError("模型仓库或用途需要确认，请在实验协议中查看模型推荐。")
                    labels = "、".join(row["label"] for row in blocking)
                    if any(row.get("decision") == "annotation" for row in blocking):
                        raise DatasetPreparationError(
                            f"需要确认独立标注或人工记录的来源。{labels}。请在数据与模型准备中查看具体缺项，"
                            "补充标注或重新确认评测方案。重新下载已选数据无法解决此项。")
                    if all(row.get("dependencyIssue") for row in blocking):
                        roots = [row for row in blocking if row["dependencyIssue"] != "upstream"] or blocking
                        first = roots[0]
                        cause = first["status"]
                        if first["dependencyIssue"] in {"unresolved", "cycle", "boundary"}:
                            cause += " · " + first.get("evidence", "")
                        raise DatasetPreparationError(
                            f"实验依赖规划未通过。{first['alias']} · {cause}。共有 {len(blocking)} 个步骤待核对。"
                            "请查看自动准备的数据资源中的校验记录，内部产物由实验代码生成。")
                    raise DatasetPreparationError(f"实验资源尚未核实：{labels}。可在任务详情查看已绑定资源和待准备项。")
                if workflow_enabled:
                    scope = _workflow_baseline_scope(guided, all_resources, inspection)
                    with self.lock:
                        current = self._task(task_id)["guided"]
                        previous = current.get("baselineReproduction") or {}
                        if previous.get("scope") != scope:
                            if previous.get("status") == "skipped":
                                current["baselineReproduction"] = dict(previous, scope=scope)
                            else:
                                selection = current.get("baselineSelection") or {}
                                requested = (previous.get("status") in {"pending", "running", "stopped"}
                                             or selection.get("mode") == "reproduce")
                                current["baselineReproduction"] = {
                                    **{key: previous[key] for key in ("paperId", "paperTitle") if key in previous},
                                    "status": "pending" if requested else "optional",
                                    "scope": scope,
                                    "message": ("等待核对文献方法代码与资料。" if requested else
                                                "可选择重现文献方法，或直接实现新方法。"),
                                }
                            settings.pop("workflowApprovedDesign", None)
                    settings["workflowDataScope"] = _workflow_data_scope(guided, settings)
                data_seconds = time.monotonic() - preparation_started
                settings["preparedDatasets"] = prepared
                settings["preparedResources"] = bindings
                settings["datasetPreparationSeconds"] = data_seconds
                status, reason = "data_ready", "数据与模型已就绪。" if workflow_enabled else "实验数据已就绪。"
                return
            if guided and settings.get("preparedDatasets") is not None:
                started_at = (guided.get("dataPreparation") or {}).get("startedAt") or started_at
            design = guided.get("design") if guided else None
            regenerate = guided and (guided.get("regenerateForGpu") or guided.get("regenerateForInputs"))
            workflow_enabled = bool(guided and guided.get("workflowVersion") == 1)
            environment = None
            if settings.get("repairFailure") and (regenerate or not _workflow_execution_approved(guided, settings)):
                status, reason = "candidate_review", "实验输入或原代码已变化，暂停定向修复，请先重新审核。"
                with self.lock:
                    self.tasks[task_id]["guided"]["experimentRepair"].update(status="paused", message=reason)
                return
            if guided and (not design or regenerate):
                if workflow_enabled:
                    candidate_phase = True
                    with self.lock:
                        current = self._task(task_id)["guided"]
                        current["candidateImplementation"] = {"status": "running", "message": "正在生成并检查新方法代码。",
                                                              "startedAt": timestamp()}
                        self._save()
                design = self._design_guided_experiment(task_id, snapshot, stop, settings)
                if stop.is_set():
                    return
                with self.lock:
                    current = self.tasks[task_id]["guided"]
                    environment = current["environment"].copy()
                    if candidate_phase:
                        current["candidateImplementation"].update(status="ready", message="新方法代码已静态检查。",
                                                                  finishedAt=timestamp())
                        self._save()
            if workflow_enabled:
                with self.lock:
                    guided = copy.deepcopy(self.tasks[task_id]["guided"])
                resources = [r for r in (guided.get("resourcePlan") or {}).get("manifest", [])
                             if r.get("repoKind") == "model" or r.get("kind") == "model"]
                for req in _active_input_requirements(guided):
                    if req["role"] == "model":
                        resources.extend({"kind": "model", "id": d["name"], "repoId": d["source"], "label": req["label"]}
                                         for d in datasets if d["name"] == req.get("alias") and d["source"].startswith("/"))
                known = {r["id"] for r in resources}
                resources.extend(r for r in guided.get("automaticResources", [])
                                 if r.get("kind") == "model" and r["id"] not in known)
                required = model_requirements(guided, resources)
                if required and (candidate_phase or _workflow_execution_approved(guided, settings)
                                 or "preparedModels" not in settings):
                    preparation_started = time.monotonic()
                    preparation_hours = settings.get("dataPreparationBudgetHours", DEFAULT_DATA_PREPARATION_HOURS)
                    deadline = preparation_started + preparation_hours * 3600
                    data_phase = True
                    with self.lock:
                        current = self.tasks[task_id]
                        current["guided"]["stage"] = "data"
                        current["guided"].setdefault("dataPreparation", {}).update(status="running")
                        current["phase"] = "复核代码中的模型依赖"
                        self._save()
                    models = self._check_models(task_id, guided, resources, settings, stop, deadline, policy="auto")
                    failed = [m for m in models if m["status"] != "ready"]
                    if failed:
                        with self.lock:
                            current = self.tasks[task_id]["guided"]
                            current["missingResources"] = [r for r in current.get("missingResources", []) if not r.get("modelKey")] + [
                                {"kind": "model", "label": m["repoId"], "required": True, "modelKey": m["key"],
                                 "evidence": m.get("message", "")} for m in failed]
                            protocol.classify(current)
                        raise DatasetPreparationError(f"模型 {failed[0]['repoId']} 未就绪。{failed[0].get('message', '')} 已保留代码，可补齐后继续。")
                    with self.lock:
                        current = self.tasks[task_id]["guided"]
                        current["dataPreparation"].update(status="ready", message="已按当前代码复核数据与模型。")
                        current["stage"] = "design" if candidate_phase else "deploy"
                    data_phase = False
                elif not required:
                    settings["preparedModels"] = {}
                    settings["preparedModelRevisions"] = {}
                blocker = self._workflow_run_blocker(guided)
                if candidate_phase or not _workflow_execution_approved(guided, settings) or blocker:
                    status = "candidate_review"
                    reason = blocker or "新方法代码已就绪。请核对代码、输入映射和实验运行计划后确认运行。"
                    return
            plan = snapshot["plan"]
            if not plan:
                self._guided_progress(task_id, "整理研究方向", "开始整理基线和对照实验方案。", kind="prepare")
                plan = generate_plan(snapshot, settings)
                self._reject_secrets(plan, settings)
            if stop.is_set():
                return
            waiting_for_gpu = bool(snapshot.get("gpuWaiting")) and not regenerate
            with self.lock:
                task = self.tasks[task_id]
                if guided and not self._guided_target_matches(guided, settings):
                    status, reason = "target_wait", "等待恢复实验服务器的 SSH 设置"
                    return
                task["plan"] = plan
                phase = "部署实验代码" if guided else "运行实验"
                if not waiting_for_gpu:
                    task.update(status="running", phase=phase, progress=0 if task["mode"] == "demo" else None, updatedAt=timestamp())
                    task.pop("activity", None)
                    if guided:
                        task["guided"]["stage"] = "deploy"
                        self._record(task, "准备在远程项目目录中创建本轮实验子目录。")
                    else:
                        self._record(task, f"方向分析完成，保留 {len(plan)} 条可检验假设。")
                if task["mode"] == "ssh":
                    same_target = self._gpu_target(settings) == self._gpu_target(self.settings)
                    settings["allowedGpuUuids"] = self.settings["allowedGpuUuids"].copy() if same_target else []
                    if guided:
                        unavailable = self._gpu_permission_wait(settings["gpuRequest"], settings["allowedGpuUuids"])
                        if unavailable:
                            status, reason = "gpu_wait", unavailable
                            return
                task["summary"] = summarize_task(task)
                self._save()
            settings["taskMetric"] = snapshot["metric"]
            settings["metricDirection"] = snapshot["metricDirection"]
            settings["target"] = snapshot["target"]
            settings["taskMetricSpecs"] = snapshot.get("metricSpecs", [])
            if snapshot["mode"] == "demo" and snapshot.get("evaluationMode") == "literature":
                tracks = {}
                for row in snapshot.get("literatureBenchmarks", []):
                    if not row["comparable"]:
                        continue
                    track = tracks.setdefault(row["metric"].casefold(), {"name": row["metric"],
                                               "direction": row["direction"], "target": row["value"]})
                    select = min if row["direction"] == "min" else max
                    track["target"] = select(track["target"], row["value"])
                settings["taskMetricSpecs"] = list(tracks.values())
            pending_events = []
            cached_metrics_replayed = False

            def emit(event):
                nonlocal waiting_for_gpu, preparing_data, cached_metrics_replayed
                if event["kind"] == "phase":
                    preparing_data = event.get("phase") == ASSET_PREPARATION_PHASE
                elif event["kind"] == "execution_step":
                    preparing_data = False
                    cached_metrics_replayed = bool(settings.get("resourceRecovery") and event.get("step") == "run"
                                                   and event.get("state") == "reused")
                elif cached_metrics_replayed and event["kind"] == "metric":
                    return
                if event["kind"] == "execution_blocked":
                    self._events(task_id, event, settings)
                    return
                if waiting_for_gpu:
                    deployment_started = guided and event["kind"] == "phase" and event.get("guidedStage") == "deploy"
                    if not deployment_started and event["kind"] != "gpu_allocation":
                        if len(pending_events) < 32:
                            pending_events.append(event)
                        return
                    with self.lock:
                        task = self.tasks[task_id]
                        task.update(status="running", phase=phase, progress=None, updatedAt=timestamp())
                        if guided:
                            task["guided"]["stage"] = "deploy"
                    waiting_for_gpu = False
                    for pending in pending_events:
                        self._events(task_id, pending, settings)
                    pending_events.clear()
                self._events(task_id, event, settings)

            execution_started = time.monotonic()
            if guided:
                settings["variant"] = snapshot["nextVariant"]
                settings["evaluationRoute"] = (guided.get("evaluationRoute") or {}).get("id", "")
                deadline = execution_started + budget
                fault = settings.pop("repairFailure", None)
                while True:
                    if fault:
                        design, repair_reason = self._repair_experiment(task_id, settings, stop, fault, deadline)
                        if not design:
                            status, reason = "decision", repair_reason
                            return
                        with self.lock:
                            live = self.tasks[task_id]
                            live["guided"]["stage"] = "deploy"
                            live.update(phase="验证通过，继续部署实验", progress=0)
                            live["guided"].pop("remoteOutputPath", None)
                            live["guided"].pop("remotePath", None)
                    if stop.is_set():
                        status, reason = "stopped", "已停止实验。"
                        return
                    run_logs = []
                    def collect(event):
                        if event.get("kind") == "log":
                            run_logs.append({"source": "runner", "message": str(event.get("message", ""))[:4000]})
                            del run_logs[:-50]
                        emit(event)

                    run_settings = (repair.with_views(settings, settings["repairViews"])
                                    if settings.get("repairViews") else settings)
                    run_settings["derivedArtifacts"] = guided.get("derivedArtifacts", [])
                    run_settings["dependencyPlan"] = guided.get("dependencyPlan")
                    with self.lock:
                        protocol.verify_run(self.tasks[task_id], design, run_settings)
                    code = run_generated(run_settings, design, datasets, collect, stop,
                                         max(0, deadline-time.monotonic()) if fault else budget,
                                         environment=environment, execution_plan=guided.get("executionPlan"),
                                         resume=not settings.get("restartExecutionPlan"),
                                         prepared_datasets=run_settings.get("preparedDatasets"),
                                         prepared_resources=run_settings.get("preparedResources", ()))
                    if (code in (0, STOPPED, GPU_WAITING) or stop.is_set() or not workflow_enabled
                            or not _workflow_execution_approved(dict(guided, design=design), settings)
                            or not all(settings.get(k) for k in (*AI_FIELDS, "apiKey"))):
                        break
                    with self.lock:
                        live = self.tasks[task_id]
                        fault = repair.failure(live, code, run_logs)
                        available = repair.ready_models(live["guided"], settings)
                        if (protocol.pending_decision(live["guided"]) and _current_execution_blocker(live)
                                or not repair.can_diagnose(fault, available) or _awaiting_evaluation_route(live["guided"])
                                or any(m.get("attempt") == live["attempt"] for m in live["metrics"])):
                            break
                        live["lastRunExitCode"] = code
                        launcher_exit_code = code
                        live.pop("gpuAllocation", None)
            else:
                code = run_experiment(snapshot["mode"], settings, snapshot["command"], emit, stop, budget, snapshot["nextVariant"])
            if code == GPU_WAITING:
                request = settings["gpuRequest"]
                status = "gpu_wait"
                reason = "等待指定 GPU 空闲" if request["mode"] == "specific" else "等待空闲 GPU"
                return
            launcher_exit_code = code
            for pending in pending_events:
                self._events(task_id, pending, settings)
            with self.lock:
                task = self.tasks[task_id]
                blocker = _current_execution_blocker(task)
            if blocker:
                with self.lock:
                    task = self.tasks[task_id]
                    task["lastRunExitCode"] = code
                    pending = task.get("guided") or {}
                    repairable = any(row["role"] != "unknown" for row in _active_input_requirements(pending))
                    needs_protocol = bool(code == 69 and pending.get("workflowVersion") == 1
                                          and protocol.pending_decision(pending) and not _awaiting_evaluation_route(pending))
                    if needs_protocol and protocol.already_confirmed(task):
                        status, reason = "protocol_regenerate", "代码重复索取已冻结的协议。沿用确认值，修正代码后重新送审。"
                        return
                    protocol_snapshot = copy.deepcopy(task) if needs_protocol else None
                if needs_protocol:
                    draft = self._draft_protocol(task_id, protocol_snapshot, settings, stop)
                    status, reason = "protocol_review", "本轮前置检查需要确认实验协议。已暂停运行，保留原输入和代码。"
                    return
                status, reason = "decision", _execution_blocker_reason(blocker, code)
                remaining = budget - (time.monotonic() - execution_started)
                if (code == 69 and repairable and not _awaiting_evaluation_route(pending) and remaining > 0
                        and not settings.get("resourceRecovery") and not settings.get("restartExecutionPlan")):
                    status = "resource_recovery"
                    settings["recoveryBudgetSeconds"] = remaining
            elif code == 0:
                with self.lock:
                    task = self.tasks[task_id]
                    if guided:
                        for field in ("inputRequirements", "inputRepairReason", "missingResources"):
                            task["guided"].pop(field, None)
                    assessment = evaluate(task)
                    task["lastRunExitCode"] = code
                    has_output = any(row.get("attempt") == snapshot["attempt"] for row in task["metrics"])
                    self._record(task, "实验程序正常退出，开始评估本轮结果。")
                pass_without_target = (assessment["mode"] != "literature" and assessment["achieved"] is None
                                       and (not guided or has_output))
                if assessment["achieved"] is True or pass_without_target:
                    status = "completed"
                    reason = assessment["reason"]
                else:
                    status = "decision"
                    reason = "程序已正常退出，但本轮未上报可用于评估的数值指标。" if guided and not has_output else assessment["reason"]
            else:
                with self.lock:
                    task = self.tasks[task_id]
                    task["lastRunExitCode"] = code
                    steps = (task.get("guided") or {}).get("executionSteps", [])
                    failed_step = next((row["step"] for row in steps if row["state"] == "failed"), "")
                label = EXECUTION_STEP_LABELS.get(failed_step, "实验命令")
                status, reason = "decision", f"{label}退出，状态码 {code}。"
        except (DatasetPreparationError, ExecutionPlanError) as error:
            prestart_failed = True
            status, reason = "decision", self._nonsecret_text(str(error), settings=settings)[:500]
        except TimeoutError as error:
            prestart_failed = data_phase or preparing_data
            status = "decision"
            if data_phase:
                data_timed_out = time.monotonic() >= deadline
                reason = (f"已达到 {preparation_hours:g} 小时的数据准备时限。" if data_timed_out else
                          self._nonsecret_text(str(error), settings=settings)[:500] or "准备实验数据时操作超时。")
            else:
                reason = ("准备数据集与模型时已用完本轮时间预算。" if preparing_data else
                          "本轮已用完执行时间预算。")
        except Exception as error:
            prestart_failed = data_phase
            status, reason = "decision", self._nonsecret_text(str(error), settings=settings)[:500] or "实验执行失败。"
        finally:
            with self.lock:
                task = self.tasks[task_id]
                guided = task.get("guided")
                stopped = stop.is_set() or status == "stopped"
                data_failed = data_phase and data_seconds is None and not stopped
                if data_phase:
                    progress = guided.setdefault("dataPreparation", {})
                    for model in guided.get("modelAssets", []):
                        if model.get("status") in ("checking", "downloading") and (stopped or data_failed):
                            code = "MODEL_CANCELLED" if stopped else "MODEL_TIMEOUT" if data_timed_out else "MODEL_INTERRUPTED"
                            model.update(status="blocked", reasonCode=code, message="准备已中断。下次将复用已核验文件和可用断点。")
                            self._record(task, f"[MODEL] {model['repoId']} · [REASON] {code}", "warning", "runner", settings)
                    progress.update(status="stopped" if stopped else "failed" if data_failed else "ready",
                                    budgetHours=preparation_hours, finishedAt=timestamp(),
                                    message="已停止准备实验数据。" if stopped else reason,
                                    timedOut=data_timed_out and not stopped,
                                    durationSeconds=round(time.monotonic() - preparation_started, 1))
                if status in ("resource_recovery", "protocol_regenerate") and not stopped:
                    regenerate_protocol = status == "protocol_regenerate"
                    blocker = _current_execution_blocker(task)
                    guided["inputRepairReason"] = blocker["message"]
                    guided.pop("executionBlocker", None)
                    if regenerate_protocol:
                        guided["regenerateForInputs"] = True
                        guided.pop("codeGeneration", None)
                        settings.pop("workflowApprovedDesign", None)
                    self._queue_data_preparation(guided)
                    task.update(status="queued", phase="等待补齐实验资源", decision=None, progress=None,
                                updatedAt=timestamp(), lastRunExitCode=None)
                    task["activeSeconds"] += round(time.monotonic() - started, 1)
                    task["summary"] = summarize_task(task)
                    task.pop("activity", None)
                    settings.pop("preparedDatasets", None)
                    settings.pop("preparedResources", None)
                    settings.pop("datasetPreparationSeconds", None)
                    settings["resourceRecovery"] = True
                    self.run_configs[task_id] = settings
                    self.workers.pop(task_id, None)
                    self._record(task, reason if regenerate_protocol else
                                 f"已记录{EXECUTION_STEP_LABELS[blocker['step']]}的缺项。平台将先准备资源，再使用本轮剩余的实验运行预算续跑。",
                                 source="runner")
                    self._save()
                    self._dispatch()
                    return
                if status == "protocol_review" and not stopped:
                    previous_protocol = guided.get("experimentProtocol") or {}
                    if previous_protocol.get("status") == "frozen":
                        guided.setdefault("protocolHistory", []).append(previous_protocol)
                    if protocol.scope(task) != draft["scope"]:
                        reason = "核对期间研究条件发生变化，请重新补全协议。"
                    guided.update(experimentProtocol=draft, stage="protocol_review", error="")
                    if blocker := _current_execution_blocker(task):
                        guided["inputRepairReason"] = blocker["message"]
                    if settings.get("preparedDatasets") is not None:
                        self._remember_workflow_inputs(task_id, settings)
                    elif guided.get("dataPreparation", {}).get("status") == "running":
                        guided["dataPreparation"].update(status="paused", message=reason)
                    task.update(status="decision", phase="等待确认实验协议", decision=None, progress=None, updatedAt=timestamp())
                    task["activeSeconds"] += round(time.monotonic() - started, 1)
                    task.pop("activity", None)
                    task["summary"] = summarize_task(task)
                    self.workers.pop(task_id, None)
                    self._record(task, reason)
                    self._save()
                    self._dispatch()
                    return
                if status == "data_ready" and not stopped:
                    workflow = guided.get("workflowVersion") == 1
                    baseline = guided.get("baselineReproduction") or {}
                    choose_baseline = workflow and baseline.get("status") in {"optional", "failed", "needs_confirmation"}
                    if choose_baseline:
                        if settings.get("repairFailure"):
                            guided["experimentRepair"].update(status="paused", message="需要重新确认文献基线，已暂停修复。")
                        guided.update(stage="baseline_review", error="")
                        self._remember_workflow_inputs(task_id, settings)
                        task.update(status="decision", phase=_baseline_review_phase(baseline), decision=None)
                    else:
                        next_phase = ("等待重现文献方法代码" if _workflow_needs_baseline(guided, settings)
                                      else "数据与模型已就绪，等待下一阶段" if workflow
                                      else "数据已就绪，等待实验资源")
                        task.update(status="queued", phase=next_phase)
                        self.run_configs[task_id] = settings
                    task.update(progress=None, updatedAt=timestamp())
                    task["activeSeconds"] += round(time.monotonic() - started, 1)
                    task.pop("activity", None)
                    task["summary"] = summarize_task(task)
                    self._record(task, f"已准备 {len(settings['preparedDatasets'])} 项实验数据，用时 {data_seconds:.1f} 秒。"
                                 f"后续实验可运行 {budget / 60:g} 分钟。", source="runner")
                    self.workers.pop(task_id, None)
                    self._save()
                    self._dispatch()
                    return
                if status == "candidate_review" and not stopped:
                    if settings.get("repairFailure"):
                        guided["experimentRepair"].update(status="paused", message=reason)
                    guided.update(stage="candidate_review", error="")
                    receipt = guided.setdefault("candidateImplementation", {})
                    receipt.update(status="ready", message=reason)
                    receipt.setdefault("finishedAt", timestamp())
                    task.update(status="decision", phase="等待确认实验运行", decision=None, progress=None, updatedAt=timestamp())
                    task["activeSeconds"] += round(time.monotonic() - started, 1)
                    task.pop("activity", None)
                    task["summary"] = summarize_task(task)
                    self._remember_workflow_inputs(task_id, settings)
                    self.workers.pop(task_id, None)
                    self._record(task, reason, source="runner")
                    self._save()
                    self._dispatch()
                    return
                if status == "target_wait" and not stopped:
                    if guided and guided.get("stage") == "data" and settings.get("preparedDatasets") is None:
                        self._queue_data_preparation(guided)
                    task["gpuWaiting"] = True
                    self.run_configs[task_id] = settings
                    self.workers.pop(task_id, None)
                    self._mark_gpu_wait(task, reason)
                    self._dispatch()
                    return
                if status == "gpu_wait" and not stop.is_set():
                    if not task.get("gpuWaiting"):
                        task["activeSeconds"] += round(time.monotonic() - started, 1)
                    task["gpuWaiting"] = True
                    if guided:
                        guided.update(stage="design", error="")
                    self.run_configs[task_id] = settings
                    self.gpu_retry_at[task_id] = time.monotonic() + GPU_RECHECK_SECONDS
                    self.workers.pop(task_id, None)
                    self._mark_gpu_wait(task, reason)
                    self._dispatch()
                    return
                if stopped:
                    status = "stopped"
                    reason = "已停止准备实验数据。" if data_phase else "已发送停止请求并结束本地跟踪。"
                    if guided and guided["stage"] in {"data", "design"}:
                        guided["resumeStage"] = guided["stage"]
                elif guided and guided["stage"] == "design" and status != "completed" and not prestart_failed:
                    status = "guided_error"
                if candidate_phase and not data_phase and status in {"stopped", "guided_error", "decision"}:
                    guided.setdefault("candidateImplementation", {}).update(
                        status="stopped" if stopped else "failed", message=reason, finishedAt=timestamp())
                    self._remember_workflow_inputs(task_id, settings)
                duration = round(time.monotonic() - started, 1)
                attempt_duration = round(duration + (0 if data_phase else settings.get("datasetPreparationSeconds", 0)), 1)
                blocker = _current_execution_blocker(task) if status in {"decision", "completed"} else None
                if blocker and not repair_reason:
                    status, reason = "decision", _execution_blocker_reason(blocker, launcher_exit_code)
                if guided:
                    repair_state = guided.get("experimentRepair") or {}
                    if (repair_state.get("attempt") == task["attempt"]
                            and repair_state.get("status") in {"queued", "diagnosing", "collecting", "rediagnosing", "checking", "running"}):
                        succeeded = launcher_exit_code == 0 and not stopped and not blocker
                        repair_state.update(status="success" if succeeded else "paused" if stopped else "failed",
                                            message="验证通过，修复后实验正常退出。" if succeeded else reason)
                        if repair_state.get("history"):
                            repair_state["history"][-1].update(result=repair_state["message"], finishedAt=timestamp())
                    steps = guided.get("executionSteps", [])
                    if status in {"decision", "stopped", "failed"}:
                        for row in steps:
                            if row["state"] == "running":
                                row["state"] = "failed"
                    if status in {"decision", "completed"}:
                        reused_run = any(row["step"] == "run" and row["state"] == "reused" for row in steps)
                        execution = True if guided["stage"] == "run" or reused_run else None
                        if execution is None and (prestart_failed or
                                                  (guided["stage"] == "deploy" and (launcher_exit_code or steps))):
                            execution = False
                        guided["lastExperiment"] = {
                            "attempt": task["attempt"], "startedAt": started_at, "durationSeconds": attempt_duration,
                            "executionReached": execution, "outcomeReason": reason,
                        }
                        if blocker:
                            guided["lastExperiment"]["inputRequirementsBlocked"] = True
                    stage = "data_error" if data_failed else "design_error" if status == "guided_error" else "finished"
                    guided.update(stage=stage, error=reason if stage in {"data_error", "design_error"} else "")
                    guided.pop("retry", None)
                task.update(status=status, updatedAt=timestamp())
                task.pop("gpuWaiting", None)
                task.pop("gpuWaitReason", None)
                task.pop("activity", None)
                task["phase"] = {"completed": "实验收敛", "decision": "等待研究决策", "stopped": "实验已停止",
                                 "failed": "执行失败", "guided_error": "实验设计待继续"}[status]
                if data_failed:
                    task["phase"] = "数据与模型准备待处理"
                elif blocker:
                    task["phase"] = "实验输入待核对"
                if repair_reason:
                    task["phase"] = "实验修复待裁决"
                task["activeSeconds"] += duration
                if status == "completed":
                    task["progress"] = 100
                if status == "decision":
                    task["decision"] = decision_for(task, reason)
                task["summary"] = summarize_task(task)
                self.workers.pop(task_id, None)
                self._record(task, f"{reason} 本轮用时 {attempt_duration:g} 秒。",
                             "warning" if status in {"decision", "failed", "guided_error"} else "info")
                self._save()
                self._dispatch()

    def stop(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            worker = self.workers.get(task_id)
            regeneration = self.direction_regeneration_jobs.get(task_id)
            if regeneration:
                regeneration.set()
                message = "已请求停止重新生成研究点，正在等待当前分析退出。"
                task["guided"]["directionRegeneration"]["message"] = message
                self._record(task, message, source="researcher")
            elif worker:
                worker.set()
                self._record(task, "请求停止，等待当前操作退出。", source="researcher")
                task["phase"] = "正在停止"
            elif task["status"] in {"queued", "decision", "direction", "guided_error"}:
                guided = task.get("guided")
                stage = (guided_resume_stage(task) or guided["stage"]) if guided else None
                task.update(status="stopped", phase="实验已停止", decision=None)
                if guided:
                    guided["stage"] = "finished"
                    repairs = guided.get("experimentRepair") or {}
                    if repairs.get("status") in {"queued", "running"}:
                        repairs.update(status="paused", message="研究者已停止修复或续跑。")
                    guided.pop("retry", None)
                    if stage == "data" and guided.get("dataPreparation", {}).get("status") != "ready":
                        guided.setdefault("dataPreparation", {}).update(status="stopped", finishedAt=timestamp(),
                                                                         message="已停止准备实验数据。")
                    if stage in PRE_DEPLOYMENT_STAGES:
                        guided["resumeStage"] = stage
                    else:
                        guided.pop("resumeStage", None)
                self.run_configs.pop(task_id, None)
                self.gpu_retry_at.pop(task_id, None)
                self._record(task, "结束任务并保留已有研究记录。", source="researcher")
            elif task["status"] in FINISHED:
                return
            task["updatedAt"] = timestamp()
            task["summary"] = summarize_task(task)
            self._save()

    def _set_next_validation(self, task):
        guided = task.get("guided")
        if guided:
            if blocker := _current_execution_blocker(task):
                guided["inputRepairReason"] = blocker["message"]
            self._queue_data_preparation(guided)
            guided.pop("resumeStage", None)
        task.pop("gpuWaiting", None)
        task.pop("gpuWaitReason", None)
        task.update(status="queued", decision=None, phase="等待新一轮验证", progress=0, nextVariant="revise",
                    draft="", package=None, lastRunExitCode=None)

    def decide(self, task_id, body):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task.get("reproduction"):
                raise InputError("请在论文复现面板保存参数或冻结方案的裁决。")
            option = body.get("option")
            options = (task.get("decision") or {}).get("options", [])
            media_choice = _media_end_option(task)
            confirm_end = bool(media_choice and option == media_choice["id"])
            if confirm_end:
                options = [media_choice, *options]
            if task["status"] != "decision" or not any(row["id"] == option for row in options):
                raise InputError("该研究决策已经处理或选项无效。")
            guided = task.get("guided")
            label = next(row["label"] for row in options if row["id"] == option)
            if confirm_end:
                option = "revise"
            new_command = string_field(body, "command", 10000) if option == "revise" else ""
            requested_route = string_field(body, "evaluationRouteId", 72)
            selected_route = None
            if requested_route:
                routes = ((guided or {}).get("inputRequirements") or {}).get("routes", [])
                selected_route = next((row for row in routes if row["id"] == requested_route), None)
                if option != "revise" or selected_route is None:
                    raise InputError("该评测路线当前不可用，请刷新任务状态。")
            if guided and option == "revise":
                self._check_guided_target(guided)
                if _awaiting_evaluation_route(guided) and not selected_route:
                    raise InputError("请先选择本轮评测路线。")
            config = self._task_settings(task) if option == "revise" else None
            if guided and option == "revise" and guided.get("stage") != "data_error":
                self._checked_execution_plan(guided, guided.get("executionPlan"), config)
            if new_command:
                if guided:
                    raise InputError("此任务使用已生成的实验代码，继续验证时将创建新的实验目录。")
                task["command"] = self._nonsecret_text(new_command, reject=True)
            self._record(task, f"决定「{label}」。", source="researcher")
            task.update(decision=None, updatedAt=timestamp())
            if option == "revise":
                if confirm_end:
                    intent = next(r for r in _active_input_requirements(guided) if r["role"] == "video")
                    guided["mediaEndScope"] = _media_end_scope(task, intent)
                    guided["mediaEndKey"] = next(r.get("timingReviewKey", "") for r in guided["mediaVerification"]
                                                 if r["requirementId"] == intent["id"])
                    self._record(task, media_choice["description"], source="researcher")
                elif media_choice or selected_route:
                    guided.pop("mediaEndScope", None)
                    guided.pop("mediaEndKey", None)
                if selected_route:
                    guided["evaluationRoute"] = selected_route.copy()
                    self._record(task, f"选择评测路线「{selected_route['label']}」。", source="researcher")
                self._set_next_validation(task)
                self.run_configs[task_id] = config
            elif option == "conclude":
                task.update(status="completed", phase="人工收敛", progress=100)
            else:
                task.update(status="stopped", phase="保留现有证据")
            task["summary"] = summarize_task(task)
            self._save()
            self._dispatch()

    def update_profile(self, task_id, body):
        changes = research_profile(body.get("profile", {}))
        with self.lock:
            task = self._task(task_id, writable=True)
            self._reject_secrets(changes)
            previous = task.get("profile", {})
            if task.get("authors") and any(key in changes and changes[key] != previous.get(key, "") for key in AUTHOR_PROFILE_FIELDS):
                task.update(authors=[], correspondingResearcherId="", draft="")
            if any(key in changes and changes[key] != previous.get(key, "") for key in ("dataset", "protocol")):
                for row in task.get("literatureBenchmarks", []):
                    row["comparable"] = False
            task["profile"] = dict(previous, **changes)
            task.update(package=None, updatedAt=timestamp())
            self._save()
            if changes:
                self._record(task, "更新研究资料或稿件信息。", source="researcher")
            return copy.deepcopy(task["profile"])

    def list_researchers(self):
        with self.lock:
            return [dict(row) for row in self.researchers.values()]

    def create_researcher(self, body):
        return self.save_researcher(body)

    def save_researcher(self, body, researcher_id=None):
        with self.lock:
            previous = self.researchers.get(researcher_id)
            if researcher_id is not None and previous is None:
                raise InputError("这位研究者已从名录移除，请刷新列表。")
            try:
                researcher = new_researcher({**(previous or {}), **body}, researcher_id)
            except ValueError as error:
                raise InputError(str(error)) from error
            self._reject_secrets({key: value for key, value in researcher.items() if key != "id"})
            researcher_id = researcher["id"]
            if researcher["orcid"] and any(row["id"] != researcher_id and row["orcid"] == researcher["orcid"]
                                           for row in self.researchers.values()):
                raise InputError("这条 ORCID 已在研究者名录中。")
            if researcher == previous:
                return dict(researcher)
            self.researchers[researcher_id] = researcher
            try:
                self._save()
            except OSError:
                if previous is None:
                    self.researchers.pop(researcher_id)
                else:
                    self.researchers[researcher_id] = previous
                raise
            return dict(researcher)

    def delete_researcher(self, researcher_id):
        with self.lock:
            previous = self.researchers.copy()
            if self.researchers.pop(researcher_id, None) is None:
                return
            try:
                self._save()
            except OSError:
                self.researchers = previous
                raise

    def set_task_authors(self, task_id, body):
        try:
            researcher_ids, corresponding = author_selection(body)
        except ValueError as error:
            raise InputError(str(error)) from error
        with self.lock:
            task = self._task(task_id, writable=True)
            previous_authors = task.get("authors", [])
            existing = {row["id"]: row for row in previous_authors}
            authors = []
            for researcher_id in researcher_ids:
                researcher = self.researchers.get(researcher_id) or existing.get(researcher_id)
                if researcher is None:
                    raise InputError("有研究者已从名录移除，请更新选择。")
                authors.append(dict(researcher))
            profile = task.get("profile", {})
            if authors != previous_authors or corresponding != task.get("correspondingResearcherId", ""):
                previous = task.copy()
                profile = dict(profile, **author_profile(authors, corresponding))
                task.update(authors=authors, correspondingResearcherId=corresponding, profile=profile,
                            draft="", package=None, updatedAt=timestamp())
                try:
                    self._save()
                except OSError:
                    self.tasks[task_id] = previous
                    raise
                self._record(task, f"保存论文署名，共 {len(authors)} 位作者。", source="researcher")
            return {"authors": copy.deepcopy(authors), "correspondingResearcherId": corresponding, "profile": dict(profile)}

    def update_benchmarks(self, task_id, body):
        rows = cleaned_rows(literature_rows, body.get("literatureBenchmarks"))
        with self.lock:
            task = self._task(task_id, writable=True)
            self._reject_secrets(rows)
            task.update(literatureBenchmarks=rows, package=None, updatedAt=timestamp())
            self._record(task, f"更新文献对照，共 {len(rows)} 条，其中 {sum(row['comparable'] for row in rows)} 条确认可比。",
                         source="researcher")
            assessment = evaluate(task)
            if (task["status"] == "decision" and assessment["mode"] == "literature"
                    and task.get("lastRunExitCode") == 0):
                if assessment["achieved"]:
                    task.update(status="completed", phase="实验收敛", progress=100, decision=None)
                    self._record(task, assessment["reason"])
                else:
                    task["decision"] = decision_for(task, assessment["reason"])
                task["summary"] = summarize_task(task)
            self._save()
            return assessment

    def _start_journal(self, task, journal):
        task_id = task["id"]
        if task_id in self.journal_jobs:
            return copy.deepcopy(task["journal"])
        if task.get("authors"):
            task["draft"] = ""
        if not journal["name"]:
            task.update(journal=journal, package=None, updatedAt=timestamp())
            self._save()
            return copy.deepcopy(journal)
        if len(self.journal_jobs) >= 16:
            journal.update(status="needs_review", message="期刊查询队列已满，请稍后重新查询。")
            task.update(journal=journal, package=None, updatedAt=timestamp())
            self._record(task, journal["message"], "warning")
            self._save()
            return copy.deepcopy(journal)
        pending = dict(journal, status="searching", message="正在查询期刊的官方投稿页面。")
        task.update(journal=pending, package=None, updatedAt=timestamp())
        self.journal_jobs.add(task_id)
        self._record(task, f"开始查询「{journal['name']}」的投稿要求。")
        self._save()
        threading.Thread(target=self._look_up_journal, args=(task_id, journal), daemon=True).start()
        return copy.deepcopy(pending)

    def _look_up_journal(self, task_id, journal):
        with self.journal_slots:
            try:
                result = lookup_journal(journal["name"], journal["officialUrl"], journal["articleType"])
            except Exception:
                result = dict(journal, status="error", checkedAt=timestamp(), message="未能读取期刊官方要求，请稍后重试。")
        with self.lock:
            task = self._task(task_id)
            task.update(journal=dict(journal, **result), package=None, updatedAt=timestamp())
            if task.get("authors"):
                task["draft"] = ""
            self.journal_jobs.discard(task_id)
            status = task["journal"]["status"]
            message = "已核实期刊投稿要求。" if status == "verified" else "期刊投稿要求查询结束，仍需人工核对。"
            self._record(task, message, "info" if status == "verified" else "warning")
            if not self.closed:
                self._save()

    def update_journal(self, task_id, body):
        with self.lock:
            task = self._task(task_id, writable=True)
            current = task.get("journal", {})
            journal = new_journal({key: body.get(key, current.get(key, "")) for key in ("name", "officialUrl", "articleType")})
            self._reject_secrets(journal)
            message = f"设置目标期刊为「{journal['name']}」。" if journal["name"] else "清除目标期刊。"
            self._record(task, message, source="researcher")
            return self._start_journal(task, journal)

    def build_package(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task["status"] != "completed":
                raise InputError("研究收敛后可以生成投稿包。")
            if task["id"] in self.packaging:
                raise InputError("该研究的投稿包正在生成。")
            journal = task.get("journal") or {}
            if journal.get("status") == "searching":
                raise InputError("正在查询期刊官方要求，请在查询结束后生成投稿包。")
            if stale_journal(journal):
                self._start_journal(task, new_journal(journal))
                raise InputError("正在刷新超过一天的期刊要求。请在查询结束后重新生成投稿包。")
            snapshot = copy.deepcopy(dict(task, evaluation=evaluate(task)))
            settings = self._task_settings(task)
            self.packaging.add(task_id)
            self._record(task, "请求生成投稿文件包。", source="researcher")
        directory = self.data_dir / "submissions"
        candidate = directory / f"{task_id}-{uuid4().hex}.zip"
        try:
            directory.mkdir(exist_ok=True)
            result = build_submission(snapshot, settings, candidate)
            with self.lock:
                task = self._task(task_id)
                fields = ("journal", "profile", "literatureBenchmarks", "metrics", "authors", "correspondingResearcherId")
                if task["status"] != "completed" or any(task.get(key) != snapshot.get(key) for key in fields):
                    raise InputError("研究证据或期刊要求已更新，请重新生成投稿包。")
                os.replace(candidate, directory / f"{task_id}.zip")
                result["filename"] = f"submission-{task_id[:8]}.zip"
                task.update(package=result, updatedAt=timestamp())
                self._record(task, "已生成投稿文件包。")
                self._save()
                return copy.deepcopy(result)
        except Exception:
            with self.lock:
                self._record(self._task(task_id), "投稿文件包生成未完成。", "warning")
            raise
        finally:
            candidate.unlink(missing_ok=True)
            with self.lock:
                self.packaging.discard(task_id)

    def package_bytes(self, task_id):
        with self.lock:
            task = self._task(task_id)
            path = self.data_dir / "submissions" / f"{task_id}.zip"
            if not task.get("package") or not path.is_file():
                raise InputError("请先生成投稿文件包。")
            return path.read_bytes()

    def draft(self, task_id):
        with self.lock:
            task = self._task(task_id, writable=True)
            if task["status"] != "completed":
                raise InputError("研究收敛后可以生成论文草稿。")
            if task_id in self.drafting:
                raise InputError("该论文草稿正在生成。")
            snapshot, settings = copy.deepcopy(task), self._task_settings(task)
            self.drafting.add(task_id)
            self._record(task, "请求生成论文草稿。", source="researcher")
        try:
            draft = generate_draft(snapshot, settings)
            with self.lock:
                task = self._task(task_id)
                fields = ("journal", "profile", "authors", "correspondingResearcherId")
                if any(task.get(key) != snapshot.get(key) for key in fields):
                    raise InputError("稿件资料已更新，请重新生成论文草稿。")
                task.update(draft=self._nonsecret_text(draft, settings=settings), updatedAt=timestamp())
                self._record(task, "已根据本次研究记录生成论文草稿。")
                self._save()
                return task["draft"]
        except Exception:
            with self.lock:
                self._record(self._task(task_id), "论文草稿生成未完成。", "warning")
            raise
        finally:
            with self.lock:
                self.drafting.discard(task_id)

    def close(self):
        with self.lock:
            self.closed = True
            if self.gpu_retry_timer is not None:
                self.gpu_retry_timer.cancel()
                self.gpu_retry_timer = None
            for stop in self.workers.values():
                stop.set()
            for stop in self.dataset_jobs.values():
                stop.set()
            for stop in self.related_literature_jobs.values():
                stop.set()
            for stop in self.direction_regeneration_jobs.values():
                stop.set()
            for stop in self.decision_chat_jobs.values():
                stop.set()
            for stop in self.environment_jobs.values():
                stop.set()
            for stop in self.project_deletions.values():
                stop.set()
            self._save()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with self.lock:
                if not self.workers:
                    return
            time.sleep(0.05)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, code, content, mime, headers=None):
        self._response_headers(code, mime, len(content), headers)
        self.wfile.write(content)

    def _response_headers(self, code, mime, length, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'self'; base-uri 'none'")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _json(self, value, code=HTTPStatus.OK, headers=None):
        content = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send(code, content, "application/json; charset=utf-8", headers)

    def _trusted(self):
        port = self.server.server_port
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if port == 80:
            hosts.update({"localhost", "127.0.0.1"})
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        return host in hosts and (origin is None or origin.lower() == f"http://{host}")

    def _cookie_name(self):
        return f"research_session_{self.server.server_port}"

    def _session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return ""
        cookie = cookies.get(self._cookie_name())
        return cookie.value if cookie and re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie.value) else ""

    def _session_cookie(self, token):
        # The server listens exclusively on HTTP loopback by design.
        age = SESSION_SECONDS if token else 0
        return f"{self._cookie_name()}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"

    def _require_admin(self):
        if self.server.workspace.auth.status(self._session_token())["authenticated"]:
            return True
        self._json({"error": "请先登录自动化科研平台。"}, HTTPStatus.UNAUTHORIZED)
        return False

    def _session_status(self, token):
        status = self.server.workspace.auth.status(token)
        return dict(status, features={"researcherDirectory": True, "researcherEditing": True, "guidedResearch": True,
                                      "literatureIntake": True, "researchActivity": True, "researchRecovery": True,
                                      "githubDatasetSuggestions": True, "multiAiServices": True, "experimentExecutionPlans": True,
                                      "earlyDatasetPreparation": True, "taskLifecycle": True})

    def _auth_post(self, action):
        auth = self.server.workspace.auth
        previous_token = self._session_token()
        body = self._read_json()
        if action == "logout":
            auth.logout(previous_token)
            token = ""
        elif action == "setup":
            token = auth.setup(body, previous_token)
        else:
            token = auth.login(body, previous_token)
        return self._json(self._session_status(token), headers={"Set-Cookie": self._session_cookie(token)})

    def do_GET(self):
        if not self._trusted():
            return self._json({"error": "仅可在本机访问自动化科研平台。"}, HTTPStatus.FORBIDDEN)
        url = urlsplit(self.path)
        if url.path == "/api/auth/status":
            return self._json(self._session_status(self._session_token()))
        if url.path.startswith("/api/") and not self._require_admin():
            return
        if url.path == "/api/researchers":
            return self._json({"researchers": self.server.workspace.list_researchers()})
        if url.path == "/api/state":
            selected = parse_qs(url.query).get("taskId", [""])[0]
            return self._json(self.server.workspace.state(selected))
        task_logs = re.fullmatch(r"/api/tasks/([a-z0-9]+)/logs", url.path)
        if task_logs:
            return self._research_logs(task_logs.group(1), parse_qs(url.query, keep_blank_values=True))
        download = re.fullmatch(r"/api/tasks/([a-z0-9]+)/package", url.path)
        if download:
            task_id = download.group(1)
            try:
                content = self.server.workspace.package_bytes(task_id)
            except (InputError, OSError) as error:
                return self._json({"error": str(error) if isinstance(error, InputError) else "无法读取投稿文件包。"},
                                  HTTPStatus.NOT_FOUND)
            return self._send(HTTPStatus.OK, content, "application/zip",
                              {"Content-Disposition": f'attachment; filename="submission-{task_id[:8]}.zip"'})
        entry = ASSETS.get(url.path)
        if entry and (PUBLIC / entry[0]).is_file():
            content = (PUBLIC / entry[0]).read_bytes()
            if url.path == "/":
                content = content.replace(b"{{APP_VERSION}}", APP_VERSION.encode("utf-8"))
                content = content.replace(b"{{RELEASE_NOTES}}", _release_notes_html().encode("utf-8"))
            return self._send(HTTPStatus.OK, content, entry[1])
        self._json({"error": "找不到此资源。"}, HTTPStatus.NOT_FOUND)

    def _research_logs(self, task_id, query):
        workspace = self.server.workspace
        try:
            if query.get("download", [""])[0] != "1":
                before = query.get("before", [None])[0]
                limit = query.get("limit", ["100"])[0]
                return self._json(workspace.log_page(task_id, before, limit))
            with tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b") as content:
                workspace.write_log_export(task_id, content)
                length = content.tell()
                content.seek(0)
                headers = {"Content-Disposition": f'attachment; filename="research-log-{task_id[:8]}.txt"'}
                self._response_headers(HTTPStatus.OK, "text/plain; charset=utf-8", length, headers)
                shutil.copyfileobj(content, self.wfile)
        except InputError as error:
            return self._json({"error": str(error)}, HTTPStatus.NOT_FOUND)
        except ValueError as error:
            return self._json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (OSError, sqlite3.Error):
            return self._json({"error": "无法读取研究日志。请检查数据目录。"}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _read_json(self, limit=1_000_000):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if size < 0 or size > limit:
                raise InputError("请求大小超出限制。")
            if size and self.headers.get_content_type() != "application/json":
                raise InputError("请使用 JSON 请求。")
            value = json.loads(self.rfile.read(size)) if size else {}
        except (ValueError, UnicodeError) as error:
            if isinstance(error, InputError):
                raise
            raise InputError("请求包含无效 JSON。") from error
        if not isinstance(value, dict):
            raise InputError("请求内容必须是 JSON 对象。")
        return value

    def do_POST(self):
        if not self._trusted():
            return self._json({"error": "仅可在本机访问自动化科研平台。"}, HTTPStatus.FORBIDDEN)
        workspace = self.server.workspace
        if not workspace.begin_post():
            return self._json({"error": "工作台正在更新，请稍后刷新。"}, HTTPStatus.SERVICE_UNAVAILABLE)
        try:
            return self._post()
        finally:
            workspace.end_post()

    def _post(self):
        path = urlsplit(self.path).path
        try:
            action = re.fullmatch(r"/api/auth/(setup|login|logout)", path)
            if action:
                return self._auth_post(action.group(1))
            if not self._require_admin():
                return
            body = self._read_json(TASK_REQUEST_LIMIT if path == "/api/tasks" else 1_000_000)
            workspace = self.server.workspace
            if path == "/api/tasks":
                return self._json({"id": workspace.create(body)}, HTTPStatus.CREATED)
            if path == "/api/researchers":
                return self._json({"researcher": workspace.create_researcher(body)}, HTTPStatus.CREATED)
            researcher_action = re.fullmatch(r"/api/researchers/([a-f0-9]{32})/(update|delete)", path)
            if researcher_action:
                researcher_id, operation = researcher_action.groups()
                if operation == "update":
                    return self._json({"researcher": workspace.save_researcher(body, researcher_id)})
                workspace.delete_researcher(researcher_id)
                return self._json({"ok": True})
            if path == "/api/settings":
                workspace.update_settings(body)
                return self._json({"ok": True})
            if path == "/api/settings/gpus":
                return self._json({"gpus": workspace.refresh_gpu_inventory()})
            if path == "/api/settings/code-space":
                return self._json(workspace.code_directory_space())
            if path == "/api/settings/github/check":
                return self._json({"github": workspace.check_github(body)})
            if path == "/api/settings/ai-services":
                return self._json({"service": workspace.save_ai_service(body)}, HTTPStatus.CREATED)
            service_action = re.fullmatch(r"/api/settings/ai-services/([a-f0-9]{32})(?:/(delete|check))?", path)
            if service_action:
                service_id, operation = service_action.groups()
                if operation == "check":
                    return self._json({"connection": workspace.check_ai_service(service_id)})
                if operation == "delete":
                    workspace.delete_ai_service(service_id)
                    return self._json({"ok": True})
                return self._json({"service": workspace.save_ai_service(body, service_id)})
            if path == "/api/connections/check":
                return self._json({"connections": workspace.check_connections()})
            lifecycle_action = re.fullmatch(r"/api/tasks/([a-f0-9]{32})/(archive|restore|delete)", path)
            if lifecycle_action:
                task_id, operation = lifecycle_action.groups()
                if operation == "archive":
                    return self._json(workspace.archive_task(task_id))
                if operation == "restore":
                    return self._json(workspace.restore_task(task_id))
                return self._json(workspace.delete_task(task_id, body))
            action = re.fullmatch(r"/api/tasks/([a-z0-9]+)/(stop|decision|decision-chat|draft|journal|benchmarks|profile|authors|package|direction|directions-regenerate|guided-retry|evaluation|literature-discovery|dataset-suggestions|dataset-sources|execution-plan|environment-space|conda-environments|conda-environment|ai-service|gpu|baseline|candidate|models|repair|protocol|reproduction)", path)
            if action:
                task_id, name = action.groups()
                if name == "stop":
                    workspace.stop(task_id)
                elif name == "protocol":
                    return self._json(workspace.update_protocol(task_id, body))
                elif name == "repair":
                    return self._json(workspace.update_experiment_repair(task_id, body))
                elif name == "decision":
                    workspace.decide(task_id, body)
                elif name == "decision-chat":
                    return self._json({"messages": workspace.discuss_decision(task_id, body)})
                elif name == "direction":
                    workspace.select_direction(task_id, body)
                elif name == "directions-regenerate":
                    return self._json(workspace.regenerate_directions(task_id))
                elif name == "ai-service":
                    workspace.update_task_ai_service(task_id, body)
                elif name == "gpu":
                    workspace.update_task_gpu(task_id, body)
                elif name == "literature-discovery":
                    return self._json(workspace.refresh_related_literature(task_id))
                elif name == "dataset-suggestions":
                    return self._json({"lookup": workspace.search_direction_datasets(task_id, body)})
                elif name == "dataset-sources":
                    workspace.update_dataset_sources(task_id, body)
                elif name == "execution-plan":
                    return self._json({"executionPlan": workspace.update_execution_plan(task_id, body)})
                elif name == "environment-space":
                    return self._json(workspace.refresh_disk_space(task_id))
                elif name == "conda-environments":
                    return self._json(workspace.refresh_conda_environments(task_id))
                elif name == "conda-environment":
                    return self._json(workspace.select_conda_environment(task_id, body))
                elif name == "guided-retry":
                    return self._json(workspace.retry_guided(task_id))
                elif name == "baseline":
                    return self._json(workspace.update_baseline_reproduction(task_id, body))
                elif name == "models":
                    return self._json(workspace.update_models(task_id, body))
                elif name == "candidate":
                    return self._json(workspace.update_candidate_implementation(task_id, body))
                elif name == "reproduction":
                    return self._json(workspace.update_reproduction(task_id, body))
                elif name == "draft":
                    return self._json({"draft": workspace.draft(task_id)})
                elif name == "journal":
                    return self._json({"journal": workspace.update_journal(task_id, body)})
                elif name == "benchmarks":
                    return self._json({"evaluation": workspace.update_benchmarks(task_id, body)})
                elif name == "evaluation":
                    return self._json({"evaluation": workspace.update_guided_evaluation(task_id, body)})
                elif name == "profile":
                    return self._json({"profile": workspace.update_profile(task_id, body)})
                elif name == "authors":
                    return self._json(workspace.set_task_authors(task_id, body))
                elif name == "package":
                    return self._json({"package": workspace.build_package(task_id)})
                return self._json({"ok": True})
            return self._json({"error": "找不到此操作。"}, HTTPStatus.NOT_FOUND)
        except AuthError as error:
            return self._json({"error": str(error)}, error.status)
        except InputError as error:
            return self._json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except CredentialStoreError as error:
            return self._json({"error": str(error)}, HTTPStatus.INTERNAL_SERVER_ERROR)
        except (OSError, ValueError, sqlite3.Error):
            return self._json({"error": "无法完成平台操作。请检查运行目录和配置。"}, HTTPStatus.INTERNAL_SERVER_ERROR)


class LocalHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if os.name == "nt" and exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()


def main():
    parser = argparse.ArgumentParser(description="自动化科研平台")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".research-data")
    parser.add_argument("--empty", action="store_true", help="创建没有演示记录的平台实例")
    parser.add_argument("--open", action="store_true", help="在默认浏览器中打开平台")
    parser.add_argument("--remember-secrets", action="store_true", help="使用当前 Windows 账号加密保存 API 密钥和 SSH 口令")
    parser.add_argument("--integration-control", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口须为 0 至 65535。")
    try:
        server = LocalHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as error:
        if error.errno in (errno.EADDRINUSE, 10048) or getattr(error, "winerror", None) == 10048:
            parser.exit(1, f"自动化科研平台未启动，端口 {args.port} 已被占用。请检查现有实例，或用 --port 指定其他端口。\n")
        if error.errno in (errno.EACCES, 10013) or getattr(error, "winerror", None) == 10013:
            parser.exit(1, f"自动化科研平台无法监听端口 {args.port}。请检查端口占用或系统权限。\n")
        raise
    control = IntegrationControl(server, args.integration_control.resolve()) if args.integration_control else None
    directory = args.data_dir.resolve()
    try:
        with workspace_lease(directory), server:
            server.workspace = Workspace(directory, seed_demo=not args.empty, remember_secrets=args.remember_secrets)
            url = f"http://127.0.0.1:{server.server_port}"
            print(f"Research Platform: {url}", flush=True)
            try:
                if control:
                    control.start()
                if args.open:
                    webbrowser.open(url, new=2)
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.workspace.close()
    except (WorkspaceInUse, CredentialStoreError) as error:
        server.server_close()
        parser.exit(1, f"{error}\n")
    finally:
        if control:
            control.finish()


if __name__ == "__main__":
    main()
