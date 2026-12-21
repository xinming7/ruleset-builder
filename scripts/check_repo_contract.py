#!/usr/bin/env python3
"""仓库可执行契约检查。

把过去只写在 AGENTS.md / README.md / 注释里的易漂移事实收敛为可运行的检查：
workflow 发布门禁、最小权限、内核更新流程、发布 action、脚本契约、模板字段和文档示例。
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = Path(".github/workflows")
EXPECTED_WORKFLOWS = {
    "build-mihomo.yml": "Build mihomo Ruleset",
    "build-singbox.yml": "Build sing-box Ruleset",
    "publish-manual-rules.yml": "Publish Manual Rulesets",
    "update-kernel.yml": "Update Kernel",
    "validate.yml": "Validate",
}
AGENTS_MAX_BYTES = 6500
AGENTS_MAX_LINES = 95


@dataclass(frozen=True)
class Violation:
    code: str
    message: str

    def render(self) -> str:
        return f"{self.code}: {self.message}"


def _add(out: list[Violation], code: str, message: str) -> None:
    out.append(Violation(code, message))


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _norm(value: str) -> str:
    return value.replace(" ", "").replace('"', "'")


def _trigger_map(doc: Mapping[str, Any]) -> dict[str, Any]:
    raw = doc.get("on")
    if raw is None and True in doc:  # PyYAML 1.1 会把未加引号的 on 解析成 True
        raw = doc[True]
    if raw is None:
        return {}
    if isinstance(raw, str):
        return {raw: {}}
    if isinstance(raw, list):
        return {str(item): {} for item in raw}
    return dict(raw) if isinstance(raw, dict) else {}


def _jobs(doc: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(k): _mapping(v) for k, v in _mapping(doc.get("jobs")).items()}


def _steps(job: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [_mapping(step) for step in _list(job.get("steps"))]


def _run(step: Mapping[str, Any]) -> str:
    return _text(step.get("run"))


def _uses(step: Mapping[str, Any]) -> str:
    return _text(step.get("uses"))


def _with(step: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(step.get("with"))


def _shell_code(job: Mapping[str, Any]) -> str:
    runs = [_run(step) for step in _steps(job)]
    kept: list[str] = []
    for line in "\n".join(runs).splitlines():
        if line.lstrip().startswith("#"):
            continue
        kept.append(line)
    return "\n".join(kept)


def _job_permission(job: Mapping[str, Any], key: str) -> str | None:
    permissions = job.get("permissions")
    if isinstance(permissions, dict):
        value = permissions.get(key)
        return value if isinstance(value, str) else None
    return None


def _top_permission(doc: Mapping[str, Any], key: str) -> str | None:
    permissions = doc.get("permissions")
    if isinstance(permissions, dict):
        value = permissions.get(key)
        return value if isinstance(value, str) else None
    return None


def _find_steps(job: Mapping[str, Any], *, name: str | None = None, uses_prefix: str | None = None) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for step in _steps(job):
        if name is not None and step.get("name") != name:
            continue
        if uses_prefix is not None and not _uses(step).startswith(uses_prefix):
            continue
        found.append(step)
    return found


def _all_runs(doc: Mapping[str, Any]) -> str:
    return "\n".join(_shell_code(job) for job in _jobs(doc).values())


def check_workflow_inventory(workflows: Mapping[str, Mapping[str, Any]]) -> list[Violation]:
    out: list[Violation] = []
    expected = set(EXPECTED_WORKFLOWS)
    actual = set(workflows)
    if actual != expected:
        _add(out, "workflow-inventory", f"workflow 文件应为 {sorted(expected)}，实际 {sorted(actual)}")
    for filename, expected_name in EXPECTED_WORKFLOWS.items():
        doc = workflows.get(filename)
        if doc is None:
            continue
        actual_name = _text(doc.get("name"))
        if actual_name != expected_name:
            _add(out, "workflow-name", f"{filename} 的 name 应为 {expected_name!r}，实际 {actual_name!r}")

    for filename in ("build-mihomo.yml", "build-singbox.yml", "publish-manual-rules.yml"):
        doc = workflows.get(filename)
        if not doc:
            continue
        conc = _mapping(doc.get("concurrency"))
        if conc.get("group") != "push-to-rules" or conc.get("cancel-in-progress") is not False:
            _add(out, "concurrency-push", f"{filename} 必须使用 push-to-rules 且 cancel-in-progress: false")

    upd = workflows.get("update-kernel.yml")
    if upd:
        conc = _mapping(upd.get("concurrency"))
        if conc.get("group") != "update-kernel" or conc.get("cancel-in-progress") is not False:
            _add(out, "concurrency-update-kernel", "update-kernel.yml 必须使用独立 concurrency group update-kernel")
        if "release" in _trigger_map(upd):
            _add(out, "kernel-trigger", "update-kernel.yml 不能依赖 release 事件级联")

    val = workflows.get("validate.yml")
    if val:
        conc = _mapping(val.get("concurrency"))
        group = _text(conc.get("group"))
        if group != "validate-${{ github.ref }}" or conc.get("cancel-in-progress") is not True:
            _add(out, "concurrency-validate", "validate.yml 必须使用 validate-${{ github.ref }} 且 cancel-in-progress: true")
    return out


def check_build_mihomo(doc: Mapping[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    triggers = _trigger_map(doc)
    push = _mapping(triggers.get("push"))
    if push.get("branches") != ["main"]:
        _add(out, "mihomo-trigger", "build-mihomo.yml 只允许从 main 的 push 触发发布")
    if set(_list(push.get("paths"))) != {"mihomo/**/*.yaml", "mihomo/**/*.txt"}:
        _add(out, "mihomo-paths", "build-mihomo.yml 的 push paths 必须覆盖 mihomo/**/*.yaml 与 .txt")
    schedule = _list(triggers.get("schedule"))
    if not any(_mapping(item).get("cron") == "0 3 * * 1" for item in schedule):
        _add(out, "mihomo-schedule", "build-mihomo.yml 必须每周一 UTC 03:00 定时构建")
    dispatch = _mapping(triggers.get("workflow_dispatch"))
    inputs = _mapping(dispatch.get("inputs"))
    behavior = _mapping(inputs.get("behavior"))
    if set(_list(behavior.get("options"))) != {"all", "domain", "ipcidr"} or behavior.get("default") != "all":
        _add(out, "mihomo-inputs", "build-mihomo.yml 的 behavior 输入必须支持 all/domain/ipcidr")
    if _mapping(inputs.get("build_all")).get("type") != "boolean":
        _add(out, "mihomo-inputs", "build-mihomo.yml 必须提供 boolean build_all 输入")

    jobs = _jobs(doc)
    for job_name in ("detect", "build", "commit"):
        if job_name not in jobs:
            _add(out, "mihomo-jobs", f"build-mihomo.yml 缺少 job {job_name}")
    detect = jobs.get("detect", {})
    build = jobs.get("build", {})
    commit = jobs.get("commit", {})
    if not detect or not build or not commit:
        return out

    if _job_permission(detect, "contents") != "read":
        _add(out, "mihomo-permissions", "detect job 必须只有 contents: read")
    if _job_permission(build, "contents") != "read":
        _add(out, "mihomo-permissions", "build job 必须只有 contents: read")
    if _job_permission(commit, "contents") != "write":
        _add(out, "mihomo-permissions", "commit job 必须明确 contents: write")
    if _top_permission(doc, "contents") == "write":
        _add(out, "mihomo-permissions", "build-mihomo.yml 不能在工作流顶层授予 contents: write")

    detect_code = _shell_code(detect)
    detect_checkout = _find_steps(detect, uses_prefix="actions/checkout@")
    if not detect_checkout or _with(detect_checkout[0]).get("fetch-depth") != 0:
        _add(out, "mihomo-base-diff", "detect checkout 必须 fetch-depth: 0 以做 base commit 全区间 diff")
    if 'git diff --name-only "$BEFORE" HEAD' not in detect_code:
        _add(out, "mihomo-base-diff", "detect 必须用 github.event.before..HEAD 计算变更")
    if "mihomo/domain/ mihomo/ipcidr/" not in detect_code:
        _add(out, "mihomo-base-diff", "base commit 不可用时必须退化为全量构建")
    if "HEAD~1" in detect_code:
        _add(out, "mihomo-base-diff", "detect 不能再依赖 HEAD~1")
    if build.get("needs") != "detect" or "has_changes" not in _text(build.get("if")):
        _add(out, "mihomo-build-gate", "build job 必须依赖 detect 的有效变更结果")
    strategy = _mapping(build.get("strategy"))
    if "detect.outputs.matrix" not in _text(strategy.get("matrix")):
        _add(out, "mihomo-matrix", "build 必须使用 detect 输出的 behavior matrix")

    build_code = _shell_code(build)
    if "releases/download/kernel-v1/mihomo-linux-amd64" not in build_code:
        _add(out, "mihomo-kernel", "build 必须下载 kernel-v1 的固定 mihomo-linux-amd64 资产")
    if ".assets.mihomo.sha256" not in build_code or "sha256sum" not in build_code:
        _add(out, "mihomo-kernel", "build 必须校验 mihomo 内核 SHA256")
    if "convert-ruleset" not in build_code:
        _add(out, "mihomo-compile", "build 必须调用 mihomo convert-ruleset")
    uploads = [s for s in _steps(build) if _uses(s).startswith("actions/upload-artifact@")]
    if not uploads or _with(uploads[0]).get("name") != "mrs-${{ matrix.behavior }}":
        _add(out, "mihomo-artifact", "build 必须按 behavior 上传 mrs-<behavior> artifact")

    commit_if = _norm(_text(commit.get("if")))
    if "needs.build.result=='success'" not in commit_if:
        _add(out, "mihomo-build-success-guard", "commit 必须要求 needs.build.result == 'success'")
    if "github.ref=='refs/heads/main'" not in commit_if:
        _add(out, "mihomo-main-guard", "commit 只能在 refs/heads/main 发布")
    if "always()" in commit_if:
        _add(out, "mihomo-main-guard", "commit 不能用 always() 绕过构建成功门禁")
    if commit.get("needs") != "build":
        _add(out, "mihomo-build-success-guard", "commit 必须直接依赖 build job")

    commit_steps = _steps(commit)
    checkout_idx = next((i for i, s in enumerate(commit_steps) if _uses(s).startswith("actions/checkout@")), None)
    artifact_idx = next((i for i, s in enumerate(commit_steps) if _uses(s).startswith("actions/download-artifact@")), None)
    if checkout_idx is None or artifact_idx is None or checkout_idx > artifact_idx:
        _add(out, "mihomo-artifact-order", "commit 必须先 checkout 再 download-artifact，避免 artifacts/ 被 clean 掉")
    commit_code = _shell_code(commit)
    if "uniq -d" not in commit_code or "*.mrs" not in commit_code:
        _add(out, "mihomo-collision", "commit 必须检测跨 behavior 同名 .mrs 产物")
    publish = [s for s in commit_steps if _uses(s) == "./.github/actions/publish-rules"]
    if len(publish) != 1:
        _add(out, "mihomo-publish", "commit 必须调用一次 publish-rules action")
    else:
        inp = _with(publish[0])
        expected = {
            "dir": "mihomo",
            "source-dir": "mihomo",
            "source-patterns": "*.yaml *.txt",
            "ext": "mrs",
            "artifact-dir": "artifacts",
        }
        for key, value in expected.items():
            if inp.get(key) != value:
                _add(out, "mihomo-publish", f"publish-rules 入参 {key} 应为 {value!r}，实际 {inp.get(key)!r}")
    return out


def check_build_singbox(doc: Mapping[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    triggers = _trigger_map(doc)
    push = _mapping(triggers.get("push"))
    if push.get("branches") != ["main"]:
        _add(out, "singbox-trigger", "build-singbox.yml 只允许从 main 的 push 触发发布")
    if set(_list(push.get("paths"))) != {"singbox/**/*.json"}:
        _add(out, "singbox-paths", "build-singbox.yml 的 push paths 必须覆盖 singbox/**/*.json")
    schedule = _list(triggers.get("schedule"))
    if not any(_mapping(item).get("cron") == "10 3 * * 1" for item in schedule):
        _add(out, "singbox-schedule", "build-singbox.yml 必须每周一 UTC 03:10 错峰构建")
    dispatch = _mapping(triggers.get("workflow_dispatch"))
    inputs = _mapping(dispatch.get("inputs"))
    if "files" not in inputs or _mapping(inputs.get("build_all")).get("type") != "boolean":
        _add(out, "singbox-inputs", "build-singbox.yml 必须提供 files/build_all 输入")

    jobs = _jobs(doc)
    build = jobs.get("build", {})
    if not build:
        _add(out, "singbox-jobs", "build-singbox.yml 缺少 build job")
        return out
    if _job_permission(build, "contents") != "write":
        _add(out, "singbox-permissions", "build job 必须明确 contents: write（它同时负责发布）")
    if _top_permission(doc, "contents") == "write":
        _add(out, "singbox-permissions", "build-singbox.yml 不能在工作流顶层授予 contents: write")

    checkout = _find_steps(build, uses_prefix="actions/checkout@")
    if not checkout or _with(checkout[0]).get("fetch-depth") != 0:
        _add(out, "singbox-base-diff", "build checkout 必须 fetch-depth: 0 以做 base commit 全区间 diff")
    code = _shell_code(build)
    if 'git diff --name-only "$BEFORE" HEAD' not in code:
        _add(out, "singbox-base-diff", "build 必须用 github.event.before..HEAD 计算变更")
    if "find singbox/rules -maxdepth 1" not in code:
        _add(out, "singbox-base-diff", "base commit 不可用时必须退化为全量构建")
    if "HEAD~1" in code:
        _add(out, "singbox-base-diff", "build 不能再依赖 HEAD~1")
    if "releases/download/kernel-v1/sing-box-linux-amd64" not in code:
        _add(out, "singbox-kernel", "build 必须下载 kernel-v1 的固定 sing-box-linux-amd64 资产")
    if '.assets["sing-box"].sha256' not in code or "sha256sum" not in code:
        _add(out, "singbox-kernel", "build 必须校验 sing-box 内核 SHA256")
    if "rule-set compile" not in code:
        _add(out, "singbox-compile", "build 必须调用 sing-box rule-set compile")
    uploads = [s for s in _steps(build) if _uses(s).startswith("actions/upload-artifact@")]
    if not uploads or _with(uploads[0]).get("name") != "srs-rulesets":
        _add(out, "singbox-artifact", "build 必须上传 srs-rulesets artifact")

    publish = [s for s in _steps(build) if _uses(s) == "./.github/actions/publish-rules"]
    if len(publish) != 1:
        _add(out, "singbox-publish", "build-singbox.yml 必须调用一次 publish-rules action")
    else:
        step = publish[0]
        if "github.ref=='refs/heads/main'" not in _norm(_text(step.get("if"))):
            _add(out, "singbox-main-guard", "sing-box 发布步骤必须只在 refs/heads/main 执行")
        inp = _with(step)
        expected = {
            "dir": "singbox",
            "source-dir": "singbox/rules",
            "source-patterns": "*.json",
            "ext": "srs",
            "artifact-dir": "output",
        }
        for key, value in expected.items():
            if inp.get(key) != value:
                _add(out, "singbox-publish", f"publish-rules 入参 {key} 应为 {value!r}，实际 {inp.get(key)!r}")
    return out


def check_publish_manual(doc: Mapping[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    triggers = _trigger_map(doc)
    push = _mapping(triggers.get("push"))
    if push.get("branches") != ["main"]:
        _add(out, "manual-trigger", "publish-manual-rules.yml 只允许 main push 发布")
    if "manual-rules/**" not in _list(push.get("paths")):
        _add(out, "manual-trigger", "publish-manual-rules.yml 必须监听 manual-rules/** 变更")
    if "workflow_dispatch" not in triggers:
        _add(out, "manual-trigger", "publish-manual-rules.yml 必须支持 workflow_dispatch")
    if _top_permission(doc, "contents") != "write":
        _add(out, "manual-permissions", "publish-manual-rules.yml 需要 contents: write 发布 rules 分支")

    jobs = _jobs(doc)
    publish_job = jobs.get("publish", {})
    if not publish_job:
        _add(out, "manual-jobs", "publish-manual-rules.yml 缺少 publish job")
        return out
    steps = _steps(publish_job)
    validate_idx = next((i for i, s in enumerate(steps) if "validate_manual_rules.py" in _run(s)), None)
    publish_steps = [(i, s) for i, s in enumerate(steps) if _uses(s) == "./.github/actions/publish-rules"]
    if validate_idx is None:
        _add(out, "manual-validation", "publish 前必须运行 validate_manual_rules.py")
    if len(publish_steps) != 2:
        _add(out, "manual-publish", "publish-manual-rules.yml 必须分别发布 mihomo 与 sing-box 手工成品")
    expected_targets = {
        "mihomo": ("manual/mihomo", "manual-rules/mihomo", "*.mrs", "mrs"),
        "singbox": ("manual/singbox", "manual-rules/singbox", "*.srs", "srs"),
    }
    for idx, step in publish_steps:
        if validate_idx is not None and idx < validate_idx:
            _add(out, "manual-validation", "validate_manual_rules.py 必须在发布 action 之前执行")
        if "github.ref=='refs/heads/main'" not in _norm(_text(step.get("if"))):
            _add(out, "manual-main-guard", "手工成品发布步骤必须只在 refs/heads/main 执行")
        inp = _with(step)
        source_dir = str(inp.get("source-dir", ""))
        target = expected_targets.get(source_dir.removeprefix("manual-rules/"))
        if target is None:
            _add(out, "manual-publish", f"未知手工成品 source-dir: {source_dir!r}")
            continue
        expected = {
            "dir": target[0],
            "source-dir": target[1],
            "source-patterns": target[2],
            "ext": target[3],
            "allow-empty": "true",
            "honor-keep-list": "false",
        }
        for key, value in expected.items():
            if inp.get(key) != value:
                _add(out, "manual-keep-isolation" if key == "honor-keep-list" else "manual-publish",
                     f"{target[3]} 发布入参 {key} 应为 {value!r}，实际 {inp.get(key)!r}")
    return out


def check_update_kernel(doc: Mapping[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    triggers = _trigger_map(doc)
    schedule = _list(triggers.get("schedule"))
    if not any(_mapping(item).get("cron") == "0 2 * * 1" for item in schedule):
        _add(out, "kernel-schedule", "update-kernel.yml 必须每周一 UTC 02:00 运行")
    inputs = _mapping(_mapping(triggers.get("workflow_dispatch")).get("inputs"))
    kernel = _mapping(inputs.get("kernel"))
    if set(_list(kernel.get("options"))) != {"all", "mihomo", "sing-box"}:
        _add(out, "kernel-inputs", "kernel 输入必须支持 all/mihomo/sing-box")
    force = _mapping(inputs.get("force"))
    if force.get("type") != "boolean" or force.get("default") is not False:
        _add(out, "kernel-inputs", "force 输入必须是默认 false 的 boolean")

    env = _mapping(doc.get("env"))
    if env.get("GH_REPO") != "${{ github.repository }}":
        _add(out, "kernel-gh-repo", "update-kernel.yml 必须在无 checkout job 可用的 GH_REPO 环境变量")
    if env.get("KERNEL_RELEASE") != "kernel-v1" or env.get("MANIFEST_ASSET") != "kernel-manifest.json":
        _add(out, "kernel-env", "KERNEL_RELEASE / MANIFEST_ASSET 必须指向 kernel-v1 与 kernel-manifest.json")

    jobs = _jobs(doc)
    prepare = jobs.get("prepare", {})
    fetch = jobs.get("fetch", {})
    publish = jobs.get("publish", {})
    for name, job in (("prepare", prepare), ("fetch", fetch), ("publish", publish)):
        if not job:
            _add(out, "kernel-jobs", f"update-kernel.yml 缺少 job {name}")
    if not prepare or not fetch or not publish:
        return out
    if _job_permission(prepare, "contents") != "read":
        _add(out, "kernel-permissions", "prepare job 必须只有 contents: read")
    if _job_permission(fetch, "contents") != "write":
        _add(out, "kernel-permissions", "fetch job 需要 contents: write 覆盖 Release 资产")
    if _job_permission(publish, "contents") != "write" or _job_permission(publish, "actions") != "write":
        _add(out, "kernel-permissions", "publish job 需要 contents: write + actions: write")

    strategy = _mapping(fetch.get("strategy"))
    if strategy.get("fail-fast") is not False:
        _add(out, "kernel-fail-fast", "fetch matrix 必须 fail-fast: false")
    if "prepare.outputs.matrix" not in _text(strategy.get("matrix")):
        _add(out, "kernel-matrix", "fetch 必须使用 prepare 生成的 matrix")
    fetch_code = _shell_code(fetch)
    if "scripts/fetch-kernel.sh" not in fetch_code or "--upload" not in fetch_code:
        _add(out, "kernel-fetch", "fetch 必须调用 scripts/fetch-kernel.sh <name> --upload")
    upload_results = [s for s in _steps(fetch) if _uses(s).startswith("actions/upload-artifact@")]
    if not upload_results or _with(upload_results[0]).get("name") != "kernel-result-${{ matrix.kernel }}":
        _add(out, "kernel-result-artifact", "fetch 必须用唯一 artifact 名 kernel-result-<kernel> 回传结果")
    if "results/${NAME}.json" not in fetch_code:
        _add(out, "kernel-result-artifact", "fetch 必须写 results/<kernel>.json 供 publish 汇总")
    if "L_MM" not in fetch_code or "C_MM" not in fetch_code:
        _add(out, "kernel-minor-gate", "定时更新必须保留同 minor 版本闸门")
    publish_steps = _steps(publish)
    download = [s for s in publish_steps if _uses(s).startswith("actions/download-artifact@")]
    if not download or _with(download[0]).get("pattern") != "kernel-result-*" or _with(download[0]).get("merge-multiple") is not True:
        _add(out, "kernel-aggregate", "publish 必须按 kernel-result-* 合并下载矩阵结果")
    publish_code = _shell_code(publish)
    if 'gh release upload "$KERNEL_RELEASE" "$MF"' not in publish_code or ".assets" not in publish_code:
        _add(out, "kernel-manifest", "publish 必须按结果回写并上传 kernel-manifest.json")
    notes = _find_steps(publish, name="Update release notes")
    if not notes or "gh release edit" not in _run(notes[0]) or "自动生成" not in _run(notes[0]):
        _add(out, "kernel-release-notes", "publish 必须按 manifest 重渲染自动生成的 Release 描述")
    dispatch = _find_steps(publish, name="Dispatch rebuild")
    if not dispatch:
        _add(out, "kernel-explicit-dispatch", "update-kernel.yml 必须显式 dispatch 构建 workflow")
    else:
        dispatch_code = _run(dispatch[0])
        if "gh workflow run build-mihomo.yml --ref main -f build_all=true" not in dispatch_code:
            _add(out, "kernel-explicit-dispatch", "内核更新后必须显式触发 mihomo 全量重建")
        if "gh workflow run build-singbox.yml --ref main -f build_all=true" not in dispatch_code:
            _add(out, "kernel-explicit-dispatch", "内核更新后必须显式触发 sing-box 全量重建")
    return out


def check_validate(doc: Mapping[str, Any]) -> list[Violation]:
    out: list[Violation] = []
    triggers = _trigger_map(doc)
    if "pull_request" not in triggers:
        _add(out, "validate-trigger", "validate.yml 必须运行于 pull_request")
    push = _mapping(triggers.get("push"))
    if push.get("branches") != ["main"]:
        _add(out, "validate-trigger", "validate.yml 的 push 只应监听 main")
    required_paths = {"mihomo/**", "singbox/**", "manual-rules/**", "rules-README.md", "README.md", "AGENTS.md", ".github/**", "scripts/**", "tests/**", "requirements.txt"}
    missing_paths = sorted(required_paths - set(_list(push.get("paths"))))
    if missing_paths:
        _add(out, "validate-push-paths", f"validate.yml push paths 缺少 {missing_paths}")
    schedule = _list(triggers.get("schedule"))
    if not any(_mapping(item).get("cron") == "0 4 * * *" for item in schedule):
        _add(out, "validate-schedule", "validate.yml 必须每天 UTC 04:00 运行")
    if "workflow_dispatch" not in triggers:
        _add(out, "validate-trigger", "validate.yml 必须支持 workflow_dispatch")
    if _top_permission(doc, "contents") != "read":
        _add(out, "validate-readonly", "validate.yml 顶层必须 contents: read")

    jobs = _jobs(doc)
    for name in ("lint-workflows", "validate-rules", "contract"):
        if name not in jobs:
            _add(out, "validate-jobs", f"validate.yml 缺少 job {name}")
    lint = jobs.get("lint-workflows", {})
    check = jobs.get("validate-rules", {})
    contract = jobs.get("contract", {})
    if not lint or not check or not contract:
        return out
    for job_name, job in jobs.items():
        for perm, value in _mapping(job.get("permissions")).items():
            if value != "read":
                _add(out, "validate-readonly", f"validate.yml job {job_name} 不能申请 {perm}: {value}")

    install = _find_steps(lint, name="Install actionlint (pinned)")
    if not install:
        _add(out, "validate-actionlint-pin", "lint-workflows 必须固定 actionlint 下载")
    else:
        env = _mapping(install[0].get("env"))
        version = _text(env.get("VERSION"))
        sha = _text(env.get("SHA256"))
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            _add(out, "validate-actionlint-pin", "actionlint VERSION 必须是固定 semver")
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            _add(out, "validate-actionlint-pin", "actionlint SHA256 必须是 64 位小写十六进制")
        if "sha256sum -c" not in _run(install[0]):
            _add(out, "validate-actionlint-pin", "actionlint 安装步骤必须校验 SHA256")
    lint_code = _shell_code(lint)
    if "actionlint" not in lint_code or "yaml.safe_load" not in lint_code or "json.loads" not in lint_code:
        _add(out, "validate-lint", "lint-workflows 必须运行 actionlint 并解析全部 YAML/JSON")

    check_code = _shell_code(check)
    if "scripts/check.sh" not in check_code:
        _add(out, "validate-check-command", "validate-rules 必须运行统一入口 scripts/check.sh")

    contract_if = _text(contract.get("if"))
    if "github.event_name == 'schedule'" not in contract_if or "github.event_name == 'workflow_dispatch'" not in contract_if:
        _add(out, "validate-contract-gate", "contract 只能按 schedule / workflow_dispatch 运行")
    contract_code = _shell_code(contract)
    for token in (
        "git/trees/rules?recursive=1",
        "keep-rulesets.txt",
        "comm -23",
        "manual-rules/mihomo",
        "manual-rules/singbox",
        "curl",
        '"200"',
    ):
        if token not in contract_code:
            _add(out, "validate-contract", f"contract job 缺少关键检查片段 {token!r}")
    for side in ("mihomo", "singbox", "manual/mihomo", "manual/singbox"):
        ext = "mrs" if side.endswith("mihomo") else "srs"
        raw_grep = f"grep -E '^{side}/[^/]+\\.{ext}$' /tmp/tree.txt"
        if raw_grep in contract_code and f"({raw_grep} || true)" not in contract_code:
            _add(out, "validate-empty-grep", f"{side} 产物 tree 提取必须在空集合时继续")
    return out


def check_publish_action(root: Path) -> list[Violation]:
    out: list[Violation] = []
    path = root / ".github/actions/publish-rules/action.yml"
    if not path.is_file():
        _add(out, "action-missing", "缺少 .github/actions/publish-rules/action.yml")
        return out
    try:
        doc = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as exc:
        _add(out, "action-parse", f"publish-rules action YAML 解析失败: {exc}")
        return out
    inputs = _mapping(doc.get("inputs"))
    required = {"dir", "source-dir", "source-patterns", "ext", "artifact-dir", "message", "token"}
    if not required.issubset(inputs):
        _add(out, "action-inputs", f"publish-rules 缺少必填入参 {sorted(required - set(inputs))}")
    defaults = {
        "allow-empty": "false",
        "honor-keep-list": "true",
    }
    for name, value in defaults.items():
        if _mapping(inputs.get(name)).get("default") != value:
            _add(out, "action-input-defaults", f"publish-rules 入参 {name} 默认值应为 {value!r}")
    runs = _mapping(doc.get("runs"))
    steps = [_mapping(step) for step in _list(runs.get("steps"))]
    code = "\n".join(_run(step) for step in steps)
    required_fragments = (
        "git clone",
        "rules-README.md",
        "keep-rulesets.txt",
        "HONOR_KEEP_LIST",
        "ALLOW_EMPTY",
        "source-manifest.json",
        "GITHUB_SHA",
        "(src",
        "for attempt in 1 2 3",
        "git push",
    )
    for token in required_fragments:
        if token not in code:
            _add(out, "action-publish", f"publish-rules 脚本缺少关键行为 {token!r}")
    if 'if [ ! -d "$ARTIFACT_DIR" ]' not in code:
        _add(out, "action-artifact-dir", "publish-rules 必须在产物目录缺失时红灯退出")
    if 'find "$ARTIFACT_DIR"' not in code or '-name "*.${EXT}"' not in code:
        _add(out, "action-artifact-glob", "publish-rules 必须按扩展名枚举待发布产物")
    if 'if [ "$copied" -eq 0 ]' not in code:
        _add(out, "action-empty-guard", "publish-rules 必须拒绝空产物发布（除非 allow-empty）")
    return out


def check_scripts(root: Path) -> list[Violation]:
    out: list[Violation] = []
    fetch = root / "scripts/fetch-kernel.sh"
    if not fetch.is_file():
        _add(out, "script-fetch-kernel", "缺少 scripts/fetch-kernel.sh")
    else:
        code = fetch.read_text(encoding="utf-8")
        required = (
            "mihomo-linux-amd64-v1-$1.gz",
            "sing-box-${1#v}-linux-amd64.tar.gz",
            'OUT_NAME="mihomo-linux-amd64"',
            'OUT_NAME="sing-box-linux-amd64"',
            './sing-box version',
            "rule-set compile",
            'gh release upload "$KERNEL_RELEASE"',
            "--clobber",
        )
        for token in required:
            if token not in code:
                _add(out, "script-fetch-kernel", f"fetch-kernel.sh 缺少硬约定 {token!r}")
        if code.count("mktemp -d") < 2:
            _add(out, "script-singbox-isolation", "fetch-kernel.sh 必须在干净临时目录验证 sing-box 二进制")
    check = root / "scripts/check.sh"
    if not check.is_file():
        _add(out, "script-check", "缺少统一本地检查入口 scripts/check.sh")
    else:
        code = check.read_text(encoding="utf-8")
        for token in ("validate_rules.py", "validate_manual_rules.py", "check_repo_contract.py", "unittest discover -s tests"):
            if token not in code:
                _add(out, "script-check", f"scripts/check.sh 缺少命令 {token!r}")
    return out


def check_keep_list(root: Path) -> list[Violation]:
    out: list[Violation] = []
    path = root / ".github/keep-rulesets.txt"
    if not path.is_file():
        _add(out, "keep-list", "缺少 .github/keep-rulesets.txt")
        return out
    names = []
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.split("#", 1)[0].strip()
        if value:
            names.append(value)
    if "v2fly-google" not in names:
        _add(out, "keep-list", "keep-rulesets.txt 必须保留外部历史契约 v2fly-google")
    sources = {p.stem for p in (root / "singbox/rules").glob("*.json")}
    sources |= {p.stem for p in (root / "mihomo").glob("*/*.yaml")}
    sources |= {p.stem for p in (root / "mihomo").glob("*/*.txt")}
    if "v2fly-google" in sources:
        _add(out, "keep-list", "v2fly-google 不应通过重新添加源文件来绕过 keep 清单")
    return out


def _fenced_blocks(text: str, language: str) -> list[str]:
    pattern = rf"```{re.escape(language)}\n(.*?)```"
    return [match.group(1) for match in re.finditer(pattern, text, flags=re.DOTALL)]


def check_readme_examples(readme_text: str) -> list[Violation]:
    out: list[Violation] = []
    seen_domains = 0
    seen_ipcidrs = 0
    seen_singbox = 0

    for block in _fenced_blocks(readme_text, "yaml"):
        try:
            data = _mapping(yaml.safe_load(block))
        except yaml.YAMLError as exc:
            _add(out, "readme-examples", f"README YAML 示例解析失败: {exc}")
            continue
        if "payload" not in data:
            continue
        payload = _list(data.get("payload"))
        behavior = data.get("behavior")
        if behavior not in {"domain", "ipcidr"} or not payload or not all(isinstance(v, str) for v in payload):
            _add(out, "readme-mihomo-example", "README mihomo 示例必须包含合法 behavior 和非空字符串 payload")
            continue
        if behavior == "domain":
            seen_domains += 1
        else:
            seen_ipcidrs += 1

    for block in _fenced_blocks(readme_text, "json"):
        try:
            data = _mapping(json.loads(block))
        except json.JSONDecodeError as exc:
            _add(out, "readme-examples", f"README JSON 示例解析失败: {exc}")
            continue
        if "version" not in data and "rules" not in data:
            continue
        if data.get("version") != 5 or not _list(data.get("rules")):
            _add(out, "readme-singbox-example", "README sing-box 规则示例必须为 version 5 且 rules 非空")
            continue
        seen_singbox += 1

    if seen_domains == 0:
        _add(out, "readme-mihomo-example", "README 缺少可解析的 mihomo domain 示例")
    if seen_ipcidrs == 0:
        _add(out, "readme-mihomo-example", "README 缺少可解析的 mihomo ipcidr 示例")
    if seen_singbox == 0:
        _add(out, "readme-singbox-example", "README 缺少可解析的 sing-box 规则示例")
    return out

def _product_names(root: Path) -> tuple[set[str], set[str], set[str], set[str]]:
    mihomo = {p.stem for p in (root / "mihomo").glob("*/*.yaml")}
    mihomo |= {p.stem for p in (root / "mihomo").glob("*/*.txt")}
    singbox = {p.stem for p in (root / "singbox/rules").glob("*.json")}
    manual_mihomo = {p.stem for p in (root / "manual-rules/mihomo").glob("*.mrs")}
    manual_singbox = {p.stem for p in (root / "manual-rules/singbox").glob("*.srs")}
    return mihomo, singbox, manual_mihomo, manual_singbox


RAW_URL_RE = re.compile(r"https://raw\.githubusercontent\.com/xinming7/ruleset-builder/rules/([^\s`\"')]+)")


def check_rule_urls(label: str, text: str, products: tuple[set[str], set[str], set[str], set[str]]) -> list[Violation]:
    out: list[Violation] = []
    mihomo, singbox, manual_mihomo, manual_singbox = products
    for match in RAW_URL_RE.finditer(text):
        rel = match.group(1).rstrip(".,;")
        if rel.startswith("mihomo/") and rel.endswith(".mrs"):
            stem = rel.removeprefix("mihomo/").removesuffix(".mrs")
            if stem not in mihomo:
                _add(out, "doc-rule-url", f"{label} 引用了不存在的自动 mihomo 产物 {rel}")
        elif rel.startswith("singbox/") and rel.endswith(".srs"):
            stem = rel.removeprefix("singbox/").removesuffix(".srs")
            if stem not in singbox:
                _add(out, "doc-rule-url", f"{label} 引用了不存在的自动 sing-box 产物 {rel}")
        elif rel.startswith("manual/mihomo/") and rel.endswith(".mrs"):
            stem = rel.removeprefix("manual/mihomo/").removesuffix(".mrs")
            if stem != "<name>" and stem not in manual_mihomo:
                _add(out, "doc-rule-url", f"{label} 引用了不存在的手工 mihomo 产物 {rel}")
        elif rel.startswith("manual/singbox/") and rel.endswith(".srs"):
            stem = rel.removeprefix("manual/singbox/").removesuffix(".srs")
            if stem not in {"<name>"} and stem not in manual_singbox:
                _add(out, "doc-rule-url", f"{label} 引用了不存在的手工 sing-box 产物 {rel}")
        else:
            _add(out, "doc-rule-url", f"{label} 含未识别的 rules 分支 raw URL: {rel}")
    return out


def check_agent_context(agents: str) -> list[Violation]:
    out: list[Violation] = []
    for marker in (
        "scripts/check.sh",
        "README.md",
        "<!-- github-delivery-workflow:start -->",
        "<!-- github-delivery-workflow:end -->",
    ):
        if marker not in agents:
            _add(out, "agents-context", f"AGENTS.md 缺少高价值约束/入口 {marker!r}")
    for stale in ("actions/checkout@v", "custom_lanip.json", "## 部署与 CI"):
        if stale in agents:
            _add(out, "agents-context", f"AGENTS.md 不应再复制易漂移事实 {stale!r}")
    size = len(agents.encode("utf-8"))
    lines = len(agents.splitlines())
    if size > AGENTS_MAX_BYTES:
        _add(out, "agents-context-budget", f"AGENTS.md 为 {size} 字节，超过预算 {AGENTS_MAX_BYTES}")
    if lines > AGENTS_MAX_LINES:
        _add(out, "agents-context-budget", f"AGENTS.md 为 {lines} 行，超过预算 {AGENTS_MAX_LINES}")
    return out


def check_docs(root: Path) -> list[Violation]:
    out: list[Violation] = []
    readme_path = root / "README.md"
    rules_readme_path = root / "rules-README.md"
    agents_path = root / "AGENTS.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    rules_readme = rules_readme_path.read_text(encoding="utf-8") if rules_readme_path.is_file() else ""
    agents = agents_path.read_text(encoding="utf-8") if agents_path.is_file() else ""
    if not readme:
        _add(out, "docs", "缺少 README.md")
    if not rules_readme:
        _add(out, "docs", "缺少 rules-README.md")
    if not agents:
        _add(out, "docs", "缺少 AGENTS.md")

    out.extend(check_readme_examples(readme))
    products = _product_names(root)
    out.extend(check_rule_urls("README.md", readme, products))
    out.extend(check_rule_urls("rules-README.md", rules_readme, products))

    for pattern in (".github/workflows/*.yml", "scripts/*", "tests/*.py"):
        for path in sorted(root.glob(pattern)):
            if path.is_file() and path.name not in readme:
                _add(out, "readme-inventory", f"README 目录结构未列出 {path.relative_to(root)}")
    if "tests/" not in readme:
        _add(out, "readme-inventory", "README 目录结构未列出 tests/")
    out.extend(check_agent_context(agents))
    return out


def check_templates(root: Path) -> list[Violation]:
    out: list[Violation] = []
    issue_path = root / ".github/ISSUE_TEMPLATE/task.yml"
    pr_path = root / ".github/pull_request_template.md"
    if not issue_path.is_file():
        _add(out, "issue-template", "缺少 .github/ISSUE_TEMPLATE/task.yml")
    else:
        data = _mapping(yaml.safe_load(issue_path.read_text(encoding="utf-8")))
        ids = {str(_mapping(item).get("id")) for item in _list(data.get("body"))}
        required = {"background", "goal", "scope", "out_of_scope", "acceptance", "risks"}
        if not required.issubset(ids):
            _add(out, "issue-template", f"Issue 模板缺少字段 {sorted(required - ids)}")
    if not pr_path.is_file():
        _add(out, "pr-template", "缺少 .github/pull_request_template.md")
    else:
        text = pr_path.read_text(encoding="utf-8")
        for token in ("Closes #", "检查状态", "Codex review", "风险与回滚", "Agent 自查", "合并确认", "head branch"):
            if token not in text:
                _add(out, "pr-template", f"PR 模板缺少关键项 {token!r}")
    return out


def load_workflows(root: Path) -> dict[str, dict[str, Any]]:
    workflows: dict[str, dict[str, Any]] = {}
    for path in sorted((root / WORKFLOW_DIR).glob("*.yml")):
        workflows[path.name] = _mapping(yaml.safe_load(path.read_text(encoding="utf-8")))
    return workflows


def check_workflows(workflows: Mapping[str, Mapping[str, Any]]) -> list[Violation]:
    out = check_workflow_inventory(workflows)
    if "build-mihomo.yml" in workflows:
        out.extend(check_build_mihomo(workflows["build-mihomo.yml"]))
    if "build-singbox.yml" in workflows:
        out.extend(check_build_singbox(workflows["build-singbox.yml"]))
    if "publish-manual-rules.yml" in workflows:
        out.extend(check_publish_manual(workflows["publish-manual-rules.yml"]))
    if "update-kernel.yml" in workflows:
        out.extend(check_update_kernel(workflows["update-kernel.yml"]))
    if "validate.yml" in workflows:
        out.extend(check_validate(workflows["validate.yml"]))
    return out


def check_repository(root: Path = ROOT) -> list[Violation]:
    out: list[Violation] = []
    try:
        workflows = load_workflows(root)
    except (OSError, yaml.YAMLError) as exc:
        _add(out, "workflow-parse", f"workflow YAML 解析失败: {exc}")
        workflows = {}
    out.extend(check_workflows(workflows))
    out.extend(check_publish_action(root))
    out.extend(check_scripts(root))
    out.extend(check_keep_list(root))
    out.extend(check_docs(root))
    out.extend(check_templates(root))
    return out


def main() -> int:
    violations = check_repository(ROOT)
    if violations:
        for violation in violations:
            print(f"::error::{violation.render()}")
        print(f"\n仓库契约检查失败：{len(violations)} 项", file=sys.stderr)
        return 1
    print("仓库契约检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
