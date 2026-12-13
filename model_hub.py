"""Isolate the official Hub client, its credentials and its network timeouts from experiment code."""
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ENDPOINT = "https://huggingface.co"
REASONS = {
    "HF_AUTH_REQUIRED": "Hugging Face 需要授权或令牌已失效，请检查工作台认证。",
    "HF_ACCESS_DENIED": "Hugging Face 拒绝访问，请核实许可和网络策略。",
    "HF_RESTRICTED": "私有或需要许可的模型不自动写入共享缓存，请指定已获授权的服务器路径。",
    "HF_NOT_FOUND": "未找到模型、版本或固定文件，请核实仓库 ID、版本及访问权限。",
    "HF_RATE_LIMITED": "Hugging Face 限流，请稍后重试。",
    "HF_NETWORK": "无法连接 Hugging Face，请检查网络、代理和证书。",
    "HF_CLIENT_UNAVAILABLE": "工作台未安装可用的 huggingface_hub 客户端。",
    "HF_MANIFEST_INVALID": "官方文件清单不完整、版本不一致或校验值缺失。",
    "MODEL_CHECKSUM_FAILED": "文件内容与官方清单不一致，未绑定模型。",
    "MODEL_DISK_FULL": "共享资产磁盘空间不足，请释放空间或指定已有模型。",
    "MODEL_LOCAL_SPACE": "工作台临时目录空间不足，无法暂存此分片。",
}


class ModelFailure(ValueError):
    def __init__(self, code, message=None, retry_after=0):
        self.code = code
        self.retry_after = retry_after
        super().__init__(message or REASONS[code])


def transfer_failure(exc):
    match = re.search(r"HTTP (401|403|404|429)", str(exc))
    code = {"401": "HF_AUTH_REQUIRED", "403": "HF_ACCESS_DENIED", "404": "HF_NOT_FOUND",
            "429": "HF_RATE_LIMITED"}.get(match[1] if match else "", "HF_NETWORK")
    return ModelFailure(code, retry_after=exc.retry_after_seconds)


def _client(repo, revision, name, folder):
    from huggingface_hub import HfApi, hf_hub_download
    token = os.environ.get("RESEARCH_HF_TOKEN") or False
    if name:
        path = hf_hub_download(repo_id=repo, revision=revision, filename=name, local_dir=folder,
                               endpoint=ENDPOINT, token=token, etag_timeout=12)
        return {"ok": Path(path).resolve() == (Path(folder) / name).resolve()}
    info = HfApi(endpoint=ENDPOINT, token=token).model_info(repo, revision=revision, files_metadata=True, timeout=18)
    if info.gated or info.private:
        return {"error": "HF_RESTRICTED"}
    if info.id.casefold() != repo.casefold() or not info.siblings or len(info.siblings) > 10000:
        return {"error": "HF_MANIFEST_INVALID"}
    files = []
    for f in info.siblings:
        item = {"path": f.rfilename, "size": f.size, "oid": f.blob_id, "type": "file"}
        if f.lfs:
            item["lfs"] = {"oid": f.lfs.sha256, "size": f.lfs.size}
        files.append(item)
    return {"sha": info.sha, "files": files}


def _worker():
    try:
        result = _client(*sys.argv[1:])
    except ImportError:
        result = {"error": "HF_CLIENT_UNAVAILABLE"}
    except Exception as exc:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
        retry = getattr(response, "headers", {}).get("Retry-After", "")
        code = {401: "HF_AUTH_REQUIRED", 403: "HF_ACCESS_DENIED", 404: "HF_NOT_FOUND",
                429: "HF_RATE_LIMITED"}.get(status, "HF_NETWORK")
        if type(exc).__name__ == "GatedRepoError":
            code = "HF_RESTRICTED"
        if getattr(exc, "errno", None) == 28:
            code = "MODEL_LOCAL_SPACE"
        result = {"error": code, "delay": int(retry) if re.fullmatch(r"\d{1,8}", retry) else 0}
    print(json.dumps(result))


def available():
    return importlib.util.find_spec("huggingface_hub") is not None


def call(repo, revision, stop, deadline, *, name="", folder=""):
    if not available():
        raise ModelFailure("HF_CLIENT_UNAVAILABLE")
    if stop.is_set():
        raise InterruptedError
    if time.monotonic() >= deadline:
        raise TimeoutError
    # The SDK sees only a fixed endpoint and validated identifiers, never paper URLs.
    env = dict(os.environ, HF_ENDPOINT=ENDPOINT, HF_HUB_DISABLE_IMPLICIT_TOKEN="1", HF_HUB_DISABLE_TELEMETRY="1",
               HF_HUB_DISABLE_PROGRESS_BARS="1", HF_HUB_DISABLE_XET="1", HF_HUB_DOWNLOAD_TIMEOUT="30")
    args = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), repo, revision, name, str(folder)]
    limit = deadline if name else min(time.monotonic() + 40, deadline)
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(args, stdout=output, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            try:
                while child.poll() is None:
                    if stop.wait(.25):
                        raise InterruptedError
                    if time.monotonic() >= limit:
                        if limit == deadline:
                            raise TimeoutError
                        raise ModelFailure("HF_NETWORK")
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        output.seek(0)
        try:
            result = json.loads(output.read(6 * 1024 * 1024))
        except (ValueError, UnicodeError):
            raise ModelFailure("HF_NETWORK") from None
    if "error" in result:
        raise ModelFailure(result["error"], retry_after=result.get("delay", 0))
    return result


if __name__ == "__main__":
    _worker()
