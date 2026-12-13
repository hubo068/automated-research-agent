"""Background connectivity checks for the configured research services."""

import json
import threading
import time
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from research import _network_error
from runner import _configure_known_hosts


REFRESH_SECONDS = 90
SERVICE_FIELDS = {
    "ssh": ("remoteHost", "remotePort", "remoteUser", "remotePassword"),
    "ai": ("aiBaseUrl", "aiModel", "apiKey"),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_ai(settings):
    base = settings["aiBaseUrl"].rstrip("/").removesuffix("/chat/completions")
    try:
        request = Request(base + "/models", headers={"Authorization": f"Bearer {settings['apiKey']}"})
        with build_opener(NoRedirect()).open(request, timeout=7) as response:
            raw = response.read(786432)
    except HTTPError as error:
        code = error.code
        error.close()
        if code == 401:
            return "failed", "模型列表请求认证失败（HTTP 401）。"
        if code == 403:
            return "attention", "模型列表请求被拒绝（HTTP 403），生成接口的权限尚未验证。"
        if code == 407:
            return "failed", "HTTPS 代理需要认证（HTTP 407）。"
        if 300 <= code < 400 or code in (404, 405, 429):
            return "attention", f"API 地址有响应，模型列表暂无法验证（HTTP {code}）。"
        return "failed", f"API 请求失败（HTTP {code}）。"
    except (OSError, HTTPException, ValueError) as error:
        return "failed", str(_network_error(error))

    try:
        payload = json.loads(raw)
    except ValueError:
        return "attention", "API 地址已响应，但模型列表无法解析。请检查接口路径和代理返回的内容。"
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return "attention", "API 可达，但未返回可核对的模型列表。"
    if not any(isinstance(row, dict) and row.get("id") == settings["aiModel"] for row in rows):
        return "attention", "API 可达，模型列表中未找到所配置的模型。"
    return "connected", "已通过 API 认证，所配置模型出现在模型列表中。"


def check_ssh(settings):
    try:
        import paramiko
    except ImportError:
        return "attention", "已配置实验服务器，请先安装 SSH 依赖以检查连接。"
    password = settings.get("remotePassword") or None
    try:
        with paramiko.SSHClient() as client:
            _configure_known_hosts(client)
            client.set_missing_host_key_policy(paramiko.RejectPolicy())
            client.connect(settings["remoteHost"], port=settings["remotePort"], username=settings["remoteUser"],
                           password=password, timeout=6, banner_timeout=6, auth_timeout=6,
                           allow_agent=password is None, look_for_keys=password is None)
        return "connected", "SSH 连接和账号认证成功。"
    except paramiko.AuthenticationException:
        return "failed", "SSH 账号认证失败，请检查账号、口令或密钥。"
    except paramiko.BadHostKeyException:
        return "failed", "SSH 主机指纹与本机记录不一致。"
    except paramiko.SSHException as error:
        if "known_hosts" in str(error):
            return "attention", "SSH 主机指纹尚未写入本机可信记录。"
        return "failed", "SSH 握手失败，请检查服务器配置。"
    except (OSError, ValueError):
        return "failed", "无法连接实验服务器，请检查网络、地址和端口。"


class ConnectionMonitor:
    def __init__(self):
        self.lock = threading.Lock()
        self.states = {}
        self.signatures = {}
        self.finished = {}
        self.workers = {}

    def snapshot(self, settings, force=False):
        with self.lock:
            now = time.monotonic()
            for service, fields in SERVICE_FIELDS.items():
                members = tuple(settings.get(key, "") for key in fields)
                configured = all(bool(value) for value in (members[:3] if service == "ssh" else members))
                changed = self.signatures.get(service) != members
                self.signatures[service] = members
                if changed:
                    self.finished.pop(service, None)
                    self.states[service] = self._state("unknown", "等待检查当前连接配置。")
                if not configured:
                    self.states[service] = self._state("unconfigured", "请在运行设置中填写连接配置。")
                    continue
                if service in self.workers:
                    continue
                elapsed = now - self.finished.get(service, float("-inf"))
                if elapsed >= (3 if force else REFRESH_SECONDS):
                    self.states[service] = self._state("checking", "正在检查连接。")
                    self.workers[service] = members
                    threading.Thread(target=self._run, args=(service, members, settings.copy()), daemon=True).start()
            return {service: dict(state) for service, state in self.states.items()}

    @staticmethod
    def _state(status, message, checked_at=""):
        return {"status": status, "message": message, "checkedAt": checked_at}

    def _run(self, service, signature, settings):
        try:
            status, message = (check_ssh if service == "ssh" else check_ai)(settings)
        except Exception:
            status, message = "failed", "连接检查未能完成。"
        with self.lock:
            del self.workers[service]
            if self.signatures.get(service) == signature:
                self.finished[service] = time.monotonic()
                checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self.states[service] = self._state(status, message, checked_at)
