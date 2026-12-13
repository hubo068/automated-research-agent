"""Build and check both Windows offline editions for a versioned GitHub Release."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZipFile

import build_development_bundle as development
import build_integration_bundle as integration
import build_windows_runtime as runtime_builder


ROOT = Path(__file__).resolve().parent
DISPLAY_VERSION = re.compile(r"(\d{4}\.\d{2}\.\d{2}-\d{2})（[1-9]\d*）", re.ASCII)


def release_info(root=ROOT, tag=None):
    display = integration.release_version(None, root, display=True)
    match = DISPLAY_VERSION.fullmatch(display)
    if not match or match[1].endswith("-00"):
        raise ValueError("VERSION must be YYYY.MM.DD-NN（count） with a positive daily number")
    version = match[1]
    datetime.strptime(version.split("-")[0], "%Y.%m.%d")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Tag {tag!r} does not match VERSION. Expected v{version}")
    history = json.loads((root / "CHANGELOG.json").read_text(encoding="utf-8-sig"))
    if (not isinstance(history, list) or not history or history[0].get("version") != display
            or sum(row.get("version") == display for row in history) != 1):
        raise ValueError("The latest changelog entry must match VERSION and be unique")
    changes = history[0].get("changes")
    if not isinstance(changes, list) or not changes or not all(isinstance(c, str) and c.strip() for c in changes):
        raise ValueError("The latest changelog entry must contain nonempty descriptions")
    return version, display, changes


def check_package(package, version, display, *, is_integration):
    prefix = "payload/" if is_integration else ""
    with ZipFile(package) as archive:
        manifest = json.loads(archive.read("release.json"))
        edition = "integration" if is_integration else "development"
        if manifest["version"] != version or manifest.get("edition", "integration") != edition:
            raise ValueError(f"Wrong package edition or version in {package.name}")
        files = manifest["files"]
        expected = {"release.json", *(prefix + name for name in files)}
        if is_integration:
            expected.update(integration.PACKAGE_FILES)
            expected.add("start-integration.cmd")
        else:
            for filename in (*development.PACKAGE_FILES, "启动开发版.cmd"):
                if filename not in files:
                    raise ValueError(f"Missing development launcher file {filename}")
        if len(archive.namelist()) != len(expected) or set(archive.namelist()) != expected:
            raise ValueError(f"Missing, duplicate or unexpected files in {package.name}")
        if archive.read(prefix + "VERSION").decode("utf-8").strip() != display:
            raise ValueError("Incorrect display version in package")
        marker = json.loads(archive.read(prefix + "runtime/" + runtime_builder.MARKER))
        if (marker["archiveSha256"] != runtime_builder.ARCHIVE_SHA256 or marker["platform"] != runtime_builder.PLATFORM
                or marker["pythonVersion"] != runtime_builder.VERSION):
            raise ValueError("Incorrect embedded runtime")
        # Smoke-test the actual shipped files in isolation, including the embedded Python search path.
        with tempfile.TemporaryDirectory(prefix="ar-smoke-") as folder:
            archive.extractall(folder)
            root = Path(folder) / prefix
            subprocess.run([str(root / "runtime" / "python.exe"), "-B", "-X", "utf8", "-c",
                            "import sys; sys.path.insert(0, sys.argv[1]); import server, paramiko, pypdf, docx, PIL, huggingface_hub; "
                            "print(server.APP_VERSION); sys.exit(server.APP_VERSION != sys.argv[2])",
                            str(root), display], cwd=root, check=True, timeout=120)
        return {name: digest for name, digest in files.items()
                if name in integration.PAYLOAD or name.startswith("runtime/")}


def sha256(path):
    with path.open("rb") as f:
        return integration.stream_digest(f)


def write_notes(output, display, changes, packages):
    checks = {path.name: sha256(path) for path in packages}
    lines = [
        f"# 自动化科研平台 {display}", "", "## 本版更新", "",
        *(f"- {change.strip()}" for change in changes),
        "", "## Windows x64 离线包", "",
        f"- 跳板机联调请下载 `{packages[0].name}`，解压后运行「一键更新联调版.cmd」。",
        f"- 本机开发请下载 `{packages[1].name}`，解压后运行「启动开发版.cmd」。",
        "- 两个 ZIP 均内置 Python 和工作台依赖。升级前请等待任务结束并备份数据目录。已安装同一版的用户无需重复升级。",
        "", "## SHA256", "",
        "下载后可在 PowerShell 中运行 `Get-FileHash -Algorithm SHA256 文件名.zip`，核对以下结果。", "",
        "```text", *(f"{digest}  {name}" for name, digest in checks.items()), "```", "",
    ]
    notes = output / "RELEASE_NOTES.md"
    notes.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    checks[notes.name] = sha256(notes)
    (output / "SHA256SUMS.txt").write_text(
        "".join(f"{digest}  {name}\n" for name, digest in checks.items()), encoding="ascii", newline="\n")


def build(tag, runtime, output):
    version, display, changes = release_info(tag=tag)
    output.mkdir(parents=True, exist_ok=False)
    first = integration.build_bundle(None, output, runtime)
    second = development.build_bundle(None, output, runtime)
    common = check_package(first, version, display, is_integration=True)
    if common != check_package(second, version, display, is_integration=False):
        raise ValueError("Shared source files or runtimes differ between the two editions")
    write_notes(output, display, changes, [first, second])
    print((output / "SHA256SUMS.txt").read_text(encoding="ascii"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="version tag, e.g. v2026.12.13-02")
    parser.add_argument("--check", action="store_true", help="only check VERSION, tag and changelog")
    parser.add_argument("--runtime", type=Path, help="verified Windows x64 runtime")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "release")
    args = parser.parse_args()
    if args.check:
        print(release_info(tag=args.tag)[1])
    elif not args.runtime or not args.tag:
        parser.error("--runtime and --tag are required when building packages")
    else:
        build(args.tag, args.runtime.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
