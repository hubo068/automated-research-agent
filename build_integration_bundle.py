"""Build a versioned, source-only Windows integration release."""

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
PAYLOAD = (
    "asset_reuse.py", "auth.py", "baseline_materials.py", "baseline_model_choices.py", "baseline_reproduction.py",
    "connections.py", "dataset_inspection.py",
    "dataset_transfer.py", "evaluation.py", "experiment_plan.py",
    "experiment_workflow.py", "experiment_protocol.py", "protocol_access.py",
    "experiment_dependencies.py", "research_steps.py",
    "github_client.py", "github_datasets.py", "gpu_resources.py",
    "experiment_repair.py", "repair_probe.py", "guided_research.py", "guided_runner.py", "integration_control.py", "journal.py", "media_annotations.py",
    "media_validation.py", "model_reuse.py", "model_assets.py", "model_check.py", "model_hub.py", "model_recommendations.py",
    "model_transfer.py", "asset_catalog.py", "paper_reproduction.py", "reproduction_evidence.py", "reproduction_execution.py", "research.py",
    "remote_assets.py", "remote_conda.py", "remote_project_cleanup.py", "research_logs.py", "researchers.py", "resource_archives.py",
    "resource_cache.py", "resource_discovery.py", "resource_requirements.py", "runner.py", "server.py", "submission.py", "windows_credentials.py",
    "VERSION", "CHANGELOG.json", "README.md", "PROJECT.md", "requirements-ssh.txt", "requirements-submission.txt",
    "public/app.js", "public/index.html", "public/style.css",
)
PACKAGE_FILES = ("integration_installer.py", "update-integration.cmd", "一键更新联调版.cmd", "启动联调版.cmd", "联调部署说明.txt")
RELEASE_VERSION = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]{0,63})(?:（[1-9][0-9]*）)?")


def stream_digest(source):
    digest = hashlib.sha256()
    for chunk in iter(lambda: source.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def release_version(version, source, *, display=False):
    try:
        configured = (source / "VERSION").read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        if version is None:
            raise
        configured = ""
    configured_match = RELEASE_VERSION.fullmatch(configured)
    if version is None or (configured_match and version == configured_match[1]):
        version = configured
    match = RELEASE_VERSION.fullmatch(version)
    if not match:
        raise ValueError("请填写有效的发布版本，可在末尾用全角括号附加正整数累计次数。")
    return version if display else match[1]


def build_bundle(version, output_dir, runtime=None):
    display_version = release_version(version, ROOT, display=True)
    version = display_version.partition("（")[0]
    package = {name: (ROOT / "deploy" / name).read_bytes() for name in PACKAGE_FILES}
    package["start-integration.cmd"] = package["启动联调版.cmd"]
    payload = {name: (ROOT / name).read_bytes() for name in PAYLOAD if name != "VERSION"}
    payload["VERSION"] = (display_version + "\n").encode("utf-8")
    for name, contents in {**package, **payload}.items():
        if name.endswith(".py"):
            compile(contents, name, "exec")
    checksums = {name: hashlib.sha256(contents).hexdigest() for name, contents in payload.items()}
    runtime_files = {}
    if runtime is not None:
        if not (runtime / "python.exe").is_file() or not (runtime / "runtime-provenance.json").is_file():
            raise ValueError("缺少可分发的 Windows x64 Python 或运行环境清单。请先准备嵌入式运行环境。")
        for entry in sorted(runtime.rglob("*")):
            if entry.is_symlink():
                raise ValueError(f"运行环境包含符号链接 {entry.name}")
            if entry.is_file() and "__pycache__" not in entry.parts and entry.suffix != ".pyc":
                name = "runtime/" + entry.relative_to(runtime).as_posix()
                with entry.open("rb") as contents:
                    checksums[name] = stream_digest(contents)
                runtime_files[name] = entry
    manifest = {"version": version, "files": checksums}
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = "-offline-x64" if runtime is not None else ""
    destination = output_dir / f"research-platform-integration-{version}{suffix}.zip"
    if destination.exists():
        raise ValueError("同版本联调包已存在，请使用新的版本号。")
    temporary = tempfile.NamedTemporaryFile(prefix=".bundle-", suffix=".tmp", dir=output_dir, delete=False)
    staging = Path(temporary.name)
    try:
        with temporary, ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=6) as bundle:
            bundle.writestr("release.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
            for name, contents in package.items():
                bundle.writestr(name, contents)
            for name, contents in payload.items():
                bundle.writestr("payload/" + name, contents)
            for name, source in runtime_files.items():
                bundle.write(source, "payload/" + name)
        with ZipFile(staging) as bundle:
            invalid = bundle.testzip()
            if invalid:
                raise OSError(f"打包校验失败 {invalid}")
            for name, expected in checksums.items():
                with bundle.open("payload/" + name) as contents:
                    if stream_digest(contents) != expected:
                        raise OSError(f"发布过程中源文件发生了变化 {name}")
        os.replace(staging, destination)
    finally:
        staging.unlink(missing_ok=True)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="覆盖源项目 VERSION，可附加全角括号中的累计次数")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--runtime", type=Path, help="包内携带已准备好的 Windows x64 Python 及依赖")
    args = parser.parse_args()
    try:
        result = build_bundle(args.version, args.output.resolve(), args.runtime.resolve() if args.runtime else None)
    except (OSError, ValueError, SyntaxError) as error:
        parser.exit(1, f"联调包生成失败。{error}\n")
    print(result)


if __name__ == "__main__":
    main()
