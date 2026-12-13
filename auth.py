"""Local administrator credentials and in-memory browser sessions."""

import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
from collections import deque
from http import HTTPStatus


SESSION_SECONDS = 8 * 60 * 60
PASSWORD_ROUNDS = 600_000
FAILURE_WINDOW = 60
MAX_FAILURES = 5


class AuthError(ValueError):
    def __init__(self, message, status=HTTPStatus.BAD_REQUEST):
        super().__init__(message)
        self.status = status


class PlatformAuth:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.account = None
        self.sessions = {}
        self.failures = deque()
        if path.exists():
            self.account = self._load_account()

    def _load_account(self):
        try:
            record = json.loads(self.path.read_text(encoding="utf-8"))
            username = record["username"]
            salt = bytes.fromhex(record["salt"])
            digest = bytes.fromhex(record["digest"])
            iterations = record["iterations"]
            if (not isinstance(username, str) or not 2 <= len(username) <= 40 or not username.isprintable()
                    or len(salt) != 16 or len(digest) != 32 or type(iterations) is not int
                    or not 600_000 <= iterations <= 10_000_000):
                raise ValueError("Invalid account record")
            return username, salt, digest, iterations
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise RuntimeError("无法读取管理员账号配置。请核查数据目录内的 admin.json。") from error

    def _save_account(self, username, salt, digest):
        record = {
            "username": username,
            "salt": salt.hex(),
            "digest": digest.hex(),
            "iterations": PASSWORD_ROUNDS,
        }
        temporary = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False)
        temp_path = temporary.name
        try:
            with temporary:
                json.dump(record, temporary, ensure_ascii=False)
            os.replace(temp_path, self.path)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)

    @staticmethod
    def _credentials(body):
        username = body.get("username")
        password = body.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            raise AuthError("请输入用户名和密码。")
        username = username.strip()
        if not 2 <= len(username) <= 40 or not username.isprintable():
            raise AuthError("用户名须为 2 至 40 个可显示字符。")
        if not 8 <= len(password) <= 256:
            raise AuthError("密码须为 8 至 256 个字符。")
        try:
            return username, password.encode("utf-8")
        except UnicodeEncodeError as error:
            raise AuthError("密码包含无效字符。") from error

    @staticmethod
    def _derive(password, salt, iterations):
        return hashlib.pbkdf2_hmac("sha256", password, salt, iterations)

    def _new_session(self, previous_token):
        self.sessions.pop(previous_token, None)
        self._prune_sessions()
        token = secrets.token_urlsafe(32)
        self.sessions[token] = time.monotonic() + SESSION_SECONDS
        return token

    def _prune_sessions(self):
        now = time.monotonic()
        for token in [token for token, expires in self.sessions.items() if expires <= now]:
            del self.sessions[token]

    def setup(self, body, previous_token):
        with self.lock:
            if self.account is not None:
                raise AuthError("管理员已经创建，请登录。", HTTPStatus.CONFLICT)
            username, password = self._credentials(body)
            salt = secrets.token_bytes(16)
            digest = self._derive(password, salt, PASSWORD_ROUNDS)
            self._save_account(username, salt, digest)
            self.account = username, salt, digest, PASSWORD_ROUNDS
            return self._new_session(previous_token)

    def login(self, body, previous_token):
        with self.lock:
            if self.account is None:
                raise AuthError("请先创建管理员账号。", HTTPStatus.CONFLICT)
            now = time.monotonic()
            while self.failures and now - self.failures[0] >= FAILURE_WINDOW:
                self.failures.popleft()
            if len(self.failures) >= MAX_FAILURES:
                raise AuthError("尝试次数过多，请稍后再试。", HTTPStatus.TOO_MANY_REQUESTS)
            expected_name, salt, expected_digest, iterations = self.account
            try:
                username, password = self._credentials(body)
                digest = self._derive(password, salt, iterations)
                matches = hmac.compare_digest(digest, expected_digest) and username == expected_name
            except AuthError:
                matches = False
            if not matches:
                self.failures.append(now)
                raise AuthError("用户名或密码错误。", HTTPStatus.UNAUTHORIZED)
            self.failures.clear()
            return self._new_session(previous_token)

    def status(self, token):
        with self.lock:
            self._prune_sessions()
            result = {"configured": self.account is not None, "authenticated": token in self.sessions}
            if result["authenticated"]:
                result.update(username=self.account[0], role="admin")
            return result

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
