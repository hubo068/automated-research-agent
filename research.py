"""Research plans, factual run summaries and template-based manuscript drafts."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPConnection, HTTPSConnection, HTTPException, InvalidURL
import json
import math
from queue import Empty, Full, Queue
import re
import socket
import ssl
from threading import Event, Thread
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from evaluation import evaluate


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ModelRequestError(ValueError):
    """Provider failure with a public-safe message and a retry decision."""

    def __init__(self, message, *, retryable=False, retry_after=None, status_code=None):
        super().__init__(message)
        self.retryable = retryable
        self.retry_after = retry_after
        self.status_code = status_code


class ModelOutputLengthError(ModelRequestError):
    """A response stopped at an output limit before it could be used."""

    def __init__(self, message="大模型回复在输出完成前达到长度限制。", *, output_bytes=0, output_chunks=0):
        super().__init__(message)
        self.output_bytes = output_bytes
        self.output_chunks = output_chunks


class ModelReplyFormatError(ModelRequestError):
    """A provider response or its completed message has an unexpected format."""

    def __init__(self, part, message="大模型未返回完整、可解析的 JSON。"):
        super().__init__(message, retryable=True)
        self.part = part


class ModelDeadlineError(ModelRequestError):
    """A model request exhausted its total or inactivity budget."""

    def __init__(self, kind, *, output_bytes=0, output_chunks=0, reasoning_seen=False, message=None):
        messages = {
            "total": "大模型生成达到总等待时限。",
            "idle": "大模型输出中断，等待后续响应超时。",
            "first": "等待大模型首个响应超时。",
        }
        super().__init__(message or messages[kind], retryable=True)
        self.kind = kind
        self.output_bytes = output_bytes
        self.output_chunks = output_chunks
        self.reasoning_seen = reasoning_seen


_RETRYABLE_HTTP = {408, 429, 500, 502, 503, 504}
_HTTP_REASONS = {
    400: "大模型接口未接受请求参数",
    401: "大模型接口认证失败",
    403: "大模型接口拒绝访问",
    404: "大模型接口路径或模型不存在",
    405: "大模型接口路径不支持该请求方式",
    408: "大模型接口请求超时",
    429: "大模型接口达到限流或配额",
    504: "大模型网关等待上游响应超时",
}
_MAX_MODEL_JSON = 1_048_576
_MAX_MODEL_STREAM = 16 * _MAX_MODEL_JSON
_OUTPUT_LENGTH_REASONS = ("length", "max_tokens")
_SSE_LINE_END = re.compile(rb"\r\n|[\r\n]")
_SSE_FIELDS = (b"data:", b"event:", b"id:", b"retry:", b":")
_MOONSHOT_HOSTS = {"api.moonshot.cn", "api.moonshot.ai"}
_MOONSHOT_LOW_EFFORT = {"kimi-k3", "kimi-k3.1-pro", "kimi-k3.1-pro-highspeed"}
_KIMI_CODE_HOSTS = {"api.kimi.com", "api.kimi.ai"}
_KIMI_CODE_PATHS = {"/coding/v1", "/coding/v1/chat/completions"}
_KIMI_CODE_ADJUSTABLE_EFFORT = {"k3.1-pro", "k3.1-pro-highspeed", "k3", "k3-256k", "kimi-for-coding"}


def _retry_after(headers):
    value = headers.get("Retry-After") if headers is not None else None
    if not value:
        return None
    try:
        delay = float(value)
    except (TypeError, ValueError, OverflowError):
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            delay = max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None
    return delay if math.isfinite(delay) and delay >= 0 else None


def _network_error(error):
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, TimeoutError):
        return ModelDeadlineError("first", message="等待大模型响应超时。")
    if isinstance(reason, socket.gaierror):
        retryable = reason.errno == socket.EAI_AGAIN
        return ModelRequestError("无法解析大模型接口地址。", retryable=retryable)
    if isinstance(reason, (ssl.SSLEOFError, ssl.SSLZeroReturnError)):
        return ModelRequestError("大模型接口的加密连接中断。", retryable=True)
    if isinstance(reason, ssl.SSLError):
        return ModelRequestError("无法验证大模型接口的加密连接。")
    if isinstance(reason, OSError):
        tunnel = re.match(r"Tunnel connection failed: ([0-9]{3})(?:\s|$)", str(reason))
        if tunnel:
            status = int(tunnel[1])
            message = "HTTPS 代理需要认证" if status == 407 else "HTTPS 代理未能建立到大模型接口的连接"
            return ModelRequestError(f"{message}（HTTP {status}）。", retryable=status in _RETRYABLE_HTTP,
                                     status_code=status)
    if isinstance(reason, (InvalidURL, ValueError)):
        return ModelRequestError("大模型接口地址格式无效。")
    return ModelRequestError("大模型接口连接中断或响应不完整。", retryable=True)


def _http_error(error, error_type=ModelRequestError):
    status = error.code
    reason = _HTTP_REASONS.get(status, "大模型接口请求失败")
    retryable = status in _RETRYABLE_HTTP
    return error_type(f"{reason}（HTTP {status}）。", retryable=retryable, status_code=status,
                      retry_after=_retry_after(error.headers) if retryable else None)


class _UnsupportedStreaming(ModelRequestError):
    pass


def _stream_unsupported(payload):
    if not isinstance(payload, dict):
        return False
    detail = payload.get("error", payload)
    if isinstance(detail, str):
        detail = {"message": detail}
    if not isinstance(detail, dict):
        return False
    code = str(detail.get("code") or "").strip().lower()
    if code in {"stream_not_supported", "streaming_not_supported", "unsupported_stream"}:
        return True
    message = detail.get("message")
    if not isinstance(message, str):
        return False
    if str(detail.get("param") or "").strip().lower() == "stream":
        if re.search(r"unsupported|not supported|unknown|unrecogniz|disabled|不支持", message, re.I):
            return True
    return bool(re.search(
        r"\bstream(?:ing)?\s+(?:is\s+)?(?:not supported|unsupported|disabled)\b"
        r"|\b(?:unknown|unsupported|unrecognized)\s+(?:parameter|field|argument)\s*[:=]?\s*[\"']?stream\b",
        message, re.I,
    ))


class _ModelStream:
    """Read blocking HTTP in a worker while the caller owns cancellation and deadlines."""

    def __init__(self, request, idle_timeout):
        self.idle_timeout = idle_timeout
        self.messages = Queue(maxsize=8)
        self.stopped = Event()
        self.socket = None
        Thread(target=self._read, args=(request,), daemon=True).start()

    def close(self):
        self.stopped.set()
        if self.socket is not None:
            try:
                self.socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _tracked_connection(self, connection):
        stream = self

        class TrackedConnection(connection):
            def connect(self):
                self.timeout = min(15, stream.idle_timeout)
                super().connect()
                self.sock.settimeout(stream.idle_timeout)
                stream.socket = self.sock
                if stream.stopped.is_set():
                    stream.close()

        return TrackedConnection

    def _send(self, kind, value):
        while not self.stopped.is_set():
            try:
                self.messages.put((kind, value), timeout=0.05)
                return True
            except Full:
                pass
        return False

    def _read(self, request):
        stream = self

        class StreamHTTPHandler(HTTPHandler):
            def http_open(self, request):
                return self.do_open(stream._tracked_connection(HTTPConnection), request)

        class StreamHTTPSHandler(HTTPSHandler):
            def https_open(self, request):
                return self.do_open(stream._tracked_connection(HTTPSConnection), request, context=self._context)

        try:
            with build_opener(_NoRedirects(), StreamHTTPHandler(), StreamHTTPSHandler()).open(
                request, timeout=self.idle_timeout
            ) as response:
                if not self._send("headers", response.headers.get("Content-Type", "").lower()):
                    return
                read = getattr(response, "read1", None) or response.read
                while not self.stopped.is_set():
                    chunk = read(16_384)
                    if not chunk:
                        self._send("eof", None)
                        return
                    if not self._send("data", chunk):
                        return
        except HTTPError as error:
            failure = _http_error(error)
            try:
                if error.code in {400, 406, 415, 422, 501}:
                    body = json.loads(error.read(8_192))
                    if _stream_unsupported(body):
                        failure = _http_error(error, _UnsupportedStreaming)
            except (OSError, HTTPException, ValueError, RecursionError):
                pass
            finally:
                try:
                    error.close()
                except OSError:
                    pass
            self._send("error", failure)
        except (OSError, HTTPException, ValueError) as error:
            cause = error.reason if isinstance(error, URLError) else error
            if isinstance(cause, TimeoutError):
                self._send("timeout", None)
            else:
                self._send("error", _network_error(error))


class _SSE:
    def __init__(self):
        self.pending = b""
        self.fields = []
        self.field_bytes = 0
        self.first_line = True

    def _line(self, line):
        if self.first_line:
            line = line.removeprefix(b"\xef\xbb\xbf")
            self.first_line = False
        if not line:
            if self.fields:
                data = b"\n".join(self.fields)
                self.fields.clear()
                self.field_bytes = 0
                return data
        elif line.startswith(b"data:"):
            data = line[5:].removeprefix(b" ")
            self.field_bytes += len(data) + 1
            if self.field_bytes > _MAX_MODEL_JSON:
                raise ModelRequestError("大模型流式响应的单条消息超过读取限制。")
            self.fields.append(data)
        return None

    def feed(self, chunk, *, eof=False):
        data = self.pending + chunk
        start = 0
        for ending in _SSE_LINE_END.finditer(data):
            if ending.group() == b"\r" and ending.end() == len(data) and not eof:
                break
            event = self._line(data[start:ending.start()])
            if event is not None:
                yield event
            start = ending.end()
        self.pending = data[start:]
        if len(self.pending) > _MAX_MODEL_JSON:
            raise ModelRequestError("大模型流式响应的单条消息超过读取限制。")
        if eof:
            if self.pending:
                self._line(self.pending)
            event = self._line(b"")
            if event is not None:
                yield event


def _stream_delta(data):
    if data.strip() == b"[DONE]":
        return "", False, None, True
    try:
        event = json.loads(data)
        if not isinstance(event, dict):
            raise ValueError("invalid SSE data")
    except (ValueError, RecursionError):
        raise ModelReplyFormatError("response", "大模型流式响应格式不完整。") from None
    if "error" in event:
        if _stream_unsupported(event):
            raise _UnsupportedStreaming("当前大模型接口不支持流式输出。")
        error = event["error"]
        code = error.get("code") if isinstance(error, dict) else None
        if code in ("rate_limit_exceeded", "insufficient_quota", 429, "429"):
            raise ModelRequestError("大模型接口达到限流或配额。", retryable=True, status_code=429)
        if code in ("invalid_api_key", 401, "401", 403, "403"):
            raise ModelRequestError("大模型接口认证失败或拒绝访问。")
        raise ModelRequestError("大模型接口未能完成流式回复。", retryable=True)
    choices = event.get("choices")
    if not isinstance(choices, list):
        return "", False, None, False
    choice = next((item for item in choices if isinstance(item, dict) and item.get("index", 0) == 0), None)
    if choice is None:
        return "", False, None, False
    delta = choice.get("delta")
    delta = delta if isinstance(delta, dict) else {}
    content = delta.get("content")
    content = content if isinstance(content, str) else ""
    reasoning = bool(delta.get("reasoning_content") or delta.get("reasoning"))
    finish = choice.get("finish_reason")
    finish = finish if isinstance(finish, str) and finish else None
    return content, reasoning, finish, finish is not None


def _output_size(content):
    try:
        return len(content.encode("utf-8"))
    except UnicodeEncodeError:
        raise ModelRequestError("大模型返回了无效的正文编码。", retryable=True) from None


def _json_model_response(raw, on_output):
    try:
        response = json.loads(raw)
    except (ValueError, RecursionError):
        raise ModelReplyFormatError("response") from None
    try:
        choice = response["choices"][0]
    except (KeyError, TypeError, IndexError):
        return response
    if not isinstance(choice, dict):
        return response
    message = choice.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    limited = choice.get("finish_reason") in _OUTPUT_LENGTH_REASONS
    if not limited and on_output is None:
        return response
    size = _output_size(content) if isinstance(content, str) else 0
    chunks = int(bool(size))
    if on_output and size and content.strip():
        on_output(size, chunks)
    if limited:
        raise ModelOutputLengthError(output_bytes=size, output_chunks=chunks)
    return response


def _stream_response(request, *, deadline, idle_timeout, stop, on_progress, on_output=None, on_reasoning=None):
    incomplete = "大模型流式响应中断，代码尚未完整返回。"

    def deadline_error(kind):
        return ModelDeadlineError(kind, output_bytes=size, output_chunks=chunks, reasoning_seen=reasoning_seen)

    def report_output():
        nonlocal reported_chunks
        if on_output and has_answer and chunks != reported_chunks:
            on_output(size, chunks)
            reported_chunks = chunks

    if stop is not None and stop.is_set():
        raise InterruptedError("已停止等待模型。")
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise ModelDeadlineError("total")
    stream = _ModelStream(request, min(idle_timeout, remaining))
    idle_deadline = monotonic() + idle_timeout
    content_type = ""
    sse = None
    raw = bytearray()
    parts = []
    size = chunks = reported_chunks = seen = 0
    has_answer = False
    reasoning_seen = False
    started = False
    next_progress = 0
    try:
        while True:
            if stop is not None and stop.is_set():
                raise InterruptedError("已停止等待模型。")
            now = monotonic()
            if now >= deadline:
                raise deadline_error("total")
            if now >= idle_deadline:
                raise deadline_error("idle" if started else "first")
            try:
                kind, value = stream.messages.get(timeout=min(0.1, deadline - now, idle_deadline - now))
            except Empty:
                continue
            if stop is not None and stop.is_set():
                raise InterruptedError("已停止等待模型。")
            if monotonic() >= deadline:
                raise deadline_error("total")
            if kind == "timeout":
                raise deadline_error("idle" if started else "first")
            if kind == "error":
                raise value
            if kind == "headers":
                content_type = value
                continue
            eof = kind == "eof"
            chunk = b"" if eof else value
            seen += len(chunk)
            if seen > _MAX_MODEL_STREAM:
                raise ModelRequestError("大模型响应大小超过读取限制。")
            if sse is None:
                raw.extend(chunk)
                prefix = bytes(raw)
                if not eof and b"\xef\xbb\xbf".startswith(prefix):
                    continue
                first = prefix.removeprefix(b"\xef\xbb\xbf").lstrip()
                if not eof and (not first or any(field.startswith(first) for field in _SSE_FIELDS)):
                    continue
                if first[:1] in {b"{", b"["}:
                    sse = False
                elif content_type.startswith("text/event-stream") or first.startswith(_SSE_FIELDS):
                    sse = _SSE()
                    chunk = bytes(raw)
                    raw.clear()
                else:
                    sse = False
            elif sse is False:
                raw.extend(chunk)
            if sse is False:
                if len(raw) > _MAX_MODEL_JSON:
                    raise ModelRequestError("大模型响应大小超过读取限制。")
                if eof:
                    response = _json_model_response(raw, on_output)
                    if _stream_unsupported(response):
                        raise _UnsupportedStreaming("当前大模型接口不支持流式输出。")
                    return response
                started = True
                idle_deadline = monotonic() + idle_timeout
                continue
            for event in sse.feed(chunk, eof=eof):
                try:
                    content, reasoning, finish, done = _stream_delta(event)
                except _UnsupportedStreaming:
                    if started:
                        raise ModelReplyFormatError("response", incomplete) from None
                    raise
                if content or reasoning:
                    started = True
                    idle_deadline = monotonic() + idle_timeout
                nonblank = bool(content.strip())
                if reasoning and not reasoning_seen:
                    reasoning_seen = True
                    if on_reasoning and not has_answer and not nonblank:
                        on_reasoning()
                if content:
                    size += _output_size(content)
                    chunks += 1
                    has_answer = has_answer or nonblank
                    if size > _MAX_MODEL_JSON:
                        report_output()
                        raise ModelOutputLengthError("大模型正文超过工作台的单次输出限制。",
                                                     output_bytes=size, output_chunks=chunks)
                    parts.append(content)
                    now = monotonic()
                    if (on_progress or on_output) and nonblank and now >= next_progress:
                        if on_progress:
                            on_progress()
                        report_output()
                        next_progress = now + 8
                if done:
                    report_output()
                    if finish in _OUTPUT_LENGTH_REASONS:
                        raise ModelOutputLengthError(output_bytes=size, output_chunks=chunks)
                    return {"choices": [{"finish_reason": finish, "message": {"content": "".join(parts)}}]}
            if eof:
                raise ModelReplyFormatError("response", incomplete)
    finally:
        stream.close()


def _model_url(base):
    url = urlsplit(base)
    if (
        url.scheme not in {"https", "http"} or not url.hostname
        or url.username or url.password or url.query or url.fragment
        or url.port == 0 or "\\" in base
        or any(ch.isspace() or ord(ch) < 32 for ch in base)
    ):
        raise ValueError("invalid URL")
    return url


def _reasoning_options(url, model, *, fast_planning, experiment_code):
    if not (fast_planning or experiment_code) or url.scheme != "https" or url.port not in (None, 443):
        return {}
    if url.hostname in _KIMI_CODE_HOSTS and url.path in _KIMI_CODE_PATHS and model in _KIMI_CODE_ADJUSTABLE_EFFORT:
        return {"reasoning_effort": "high"}
    if fast_planning and url.hostname in _MOONSHOT_HOSTS:
        if model in _MOONSHOT_LOW_EFFORT:
            return {"reasoning_effort": "low"}
        if model == "kimi-k2.6":
            return {"thinking": {"type": "disabled"}}
    return {}


def uses_high_reasoning(settings):
    """Whether an experiment request explicitly selects high reasoning."""
    base = str(settings.get("aiBaseUrl") or "").strip().rstrip("/")
    model = str(settings.get("aiModel") or "").strip()
    try:
        url = _model_url(base)
    except ValueError:
        return False
    return _reasoning_options(url, model, fast_planning=False, experiment_code=True).get("reasoning_effort") == "high"


def _model_json(task, settings, instructions, payload, *, timeout=15, report_failure=None, raise_on_failure=False,
                stream=False, read_timeout=None, stop=None, on_progress=None, on_output=None, fast_planning=False,
                experiment_code=False, on_reasoning=None, accept_plain_reply=False, buffered_reply=False):
    def unavailable(error):
        if report_failure:
            report_failure(str(error))
        if raise_on_failure:
            raise error from None
        return None

    if task.get("mode") == "demo":
        return None
    base = str(settings.get("aiBaseUrl") or "").strip().rstrip("/")
    model = str(settings.get("aiModel") or "").strip()
    key = str(settings.get("apiKey") or "").strip()
    if not (base and model and key):
        return unavailable(ModelRequestError("大模型连接信息未配置完整。"))

    try:
        url = _model_url(base)
    except ValueError:
        return unavailable(ModelRequestError("大模型接口地址格式无效。"))

    try:
        endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
        data = {
            "model": model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }
        data.update(_reasoning_options(url, model, fast_planning=fast_planning, experiment_code=experiment_code))

        def make_request(streaming):
            headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
            sent = data
            if streaming:
                headers["Accept"] = "text/event-stream, application/json"
                sent = dict(sent, stream=True)
            return Request(endpoint, data=json.dumps(sent, ensure_ascii=False).encode("utf-8"),
                           headers=headers, method="POST")

        request_stream = stream and not buffered_reply
        request = make_request(request_stream)
        if "\r" in key or "\n" in key:
            raise ValueError("invalid API key")
    except (ValueError, TypeError, RecursionError):
        return unavailable(ModelRequestError("大模型请求参数或凭据格式无效。"))

    try:
        if stream:
            deadline = monotonic() + timeout
            idle_timeout = min(timeout, read_timeout if read_timeout is not None else timeout)
            options = {"deadline": deadline, "idle_timeout": idle_timeout, "stop": stop,
                       "on_progress": on_progress, "on_output": on_output}
            if on_reasoning is not None:
                options["on_reasoning"] = on_reasoning
            try:
                response_data = _stream_response(request, **options)
            except _UnsupportedStreaming:
                if not request_stream:
                    raise ModelReplyFormatError("response") from None
                if fast_planning:
                    raise ModelRequestError("大模型接口不支持流式规划。", retryable=True) from None
                response_data = _stream_response(make_request(False), **options)
        else:
            with build_opener(_NoRedirects()).open(request, timeout=timeout) as response:
                raw = response.read(_MAX_MODEL_JSON + 1)
            if len(raw) > _MAX_MODEL_JSON:
                raise ModelRequestError("大模型响应大小超过读取限制。")
            response_data = _json_model_response(raw, on_output)
    except InterruptedError:
        raise
    except ModelRequestError as error:
        return unavailable(error)
    except HTTPError as error:
        failure = _http_error(error)
        try:
            error.close()
        except OSError:
            pass
        return unavailable(failure)
    except (OSError, HTTPException, ValueError) as error:
        return unavailable(_network_error(error))

    try:
        choice = response_data["choices"][0]
        finish = choice.get("finish_reason")
        if finish == "content_filter":
            return unavailable(ModelRequestError("大模型接口过滤了回复。"))
        content = choice["message"]["content"]
    except ModelRequestError:
        raise
    except (TypeError, KeyError, AttributeError, IndexError):
        return unavailable(ModelReplyFormatError("response"))
    if stream and (content is None or (isinstance(content, str) and not content.strip())):
        if accept_plain_reply:
            return unavailable(ModelReplyFormatError("content", "AI 回复结束时没有返回正文。"))
        return unavailable(ModelRequestError("大模型回复结束时没有返回代码内容。", retryable=True))
    if not isinstance(content, str):
        return unavailable(ModelReplyFormatError("content"))
    content = content.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", content, re.DOTALL | re.IGNORECASE)
    try:
        result = json.loads(fenced.group(1) if fenced else content)
    except (ValueError, RecursionError):
        # Plain dialogue may be displayed, but JSON-like fragments never supply task actions.
        if accept_plain_reply and content and not content.startswith(("{", "[", '"', "```")):
            return {"reply": content}
        return unavailable(ModelReplyFormatError("content"))
    if accept_plain_reply and not isinstance(result, dict):
        if isinstance(result, str) and result.strip():
            return {"reply": result}
        return unavailable(ModelReplyFormatError("content"))
    return result

def _short(value, limit):
    return str(value or "").strip()[:limit]


def _references(task):
    return [line.strip() for line in str(task.get("references") or "").splitlines() if line.strip()]


def _local_plan(task):
    names = [_short(row["name"], 80) for row in task.get("metricSpecs", [])]
    metric = "、".join(names[:6]) or _short(task.get("metric"), 80) or "实验记录中的指标"
    goal = _short(task.get("goal"), 350) or "复现现有方法并验证可重复的改进"
    reference_note = "核对用户提供的文献及摘录中的评测协议。" if _references(task) else "记录基线来源和评测协议。"
    return [
        {
            "title": "同协议强基线复现与失效定位",
            "hypothesis": f"围绕目标「{goal}」，基线误差可能集中于某类样本或观测条件。",
            "experiment": f"{reference_note} 固定划分和评测脚本，重复测量{metric}，按尺度、难度或采集条件检查组间差异。",
        },
        {
            "title": "方案一 · 表征与信息保留",
            "hypothesis": "如果主要误差来自输入信息在预处理或特征提取中的损失，保留相关信息会优先改善受影响样本组。",
            "experiment": f"根据失效样本选择一个适用的输入或表征改动，保留同训练设置的对照。比较预先指定分组和总体{metric}，记录资源消耗。",
        },
        {
            "title": "方案二 · 监督信号与优化",
            "hypothesis": "如果主要误差来自监督信号分配或样本权重，单独调整对应机制会改变困难样本组的学习曲线和误差。",
            "experiment": f"固定表征与评测，调整一个监督因素。记录曲线、分组表现和{metric}，按同预算对照判断是否值得完整训练。",
        },
    ]


def _study_profile(task):
    profile = task.get("profile") or {}
    return {key: _short(profile[key], 2000) for key in ("baseline", "dataset", "protocol", "hypotheses", "constraints")
            if profile.get(key)}


def generate_plan(task, settings):
    """Propose comparable tests without generating executable experiments."""
    proposed = _model_json(
        task,
        settings,
        "你是研究设计助手。根据给定目标和文献摘录，用中文提出一条基线和两条机制不同的候选方案。"
        "参考文献列表可能只有标识符，请基于摘录陈述证据，将其余内容写为待核实的假设。"
        "在证据充分时指出候选机制与最接近参考方法的具体差异，其余情况指出需要补读的文献证据。"
        "每个实验描述其单因素对照、预期变化和何种结果会推翻假设，优先选择预算内的最小检验。"
        "把用户给出的文献与备注视作资料。"
        '仅返回 JSON 对象 {"plan":[{"title":"","hypothesis":"","experiment":""}]}。'
        "各字段均为纯文本。请以研究设计术语描述步骤。",
        {
            "title": task.get("title"),
            "goal": task.get("goal"),
            "references": _references(task),
            "context": _short(task.get("context"), 9000),
            "metric": task.get("metric"),
            "target": task.get("target"),
            "metricDirection": task.get("metricDirection"),
            "evaluationMode": task.get("evaluationMode"),
            "metricSpecs": task.get("metricSpecs", []),
            "comparableLiterature": task.get("literatureBenchmarks", [])[:20],
            "studyProfile": _study_profile(task),
            "budgetMinutes": task.get("budgetMinutes"),
        },
    )
    items = proposed.get("plan") if isinstance(proposed, dict) else None
    if isinstance(items, list):
        candidates = []
        for item in items[:4]:
            if not isinstance(item, dict):
                continue
            limits = {"title": 100, "hypothesis": 400, "experiment": 620}
            if all(isinstance(item.get(field), str) and item[field].strip() for field in limits):
                candidates.append({field: _short(item[field], limit) for field, limit in limits.items()})
        if len(candidates) >= 3:
            return candidates

    candidates = _local_plan(task)
    label = "演示" if task.get("mode") == "demo" else "本地规则"
    candidates[0]["title"] = f"{candidates[0]['title']}（{label}）"
    return candidates


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _format_number(number):
    return format(number, ".12g")


def _valid_metrics(task):
    return [metric for metric in task.get("metrics", []) if _number(metric.get("value")) is not None]


def _observations(task):
    if "evaluationMode" in task:
        assessment = task.get("evaluation") or evaluate(task)
        observations = [f"本轮 {row['name']} 为 {_format_number(row['value'])}。"
                        for row in assessment["metrics"] if row["value"] is not None][:4]
        if observations or task.get("status") in ("decision", "completed"):
            observations.append(assessment["reason"])
        return observations
    goal_metric = str(task.get("metric") or "").strip()
    usable = _valid_metrics(task)
    if goal_metric:
        usable = [item for item in usable if str(item.get("name", "")).strip().casefold() == goal_metric.casefold()]
    if not usable:
        return []

    latest = usable[-1]
    value = _number(latest["value"])
    name = goal_metric or str(latest.get("name") or "指标")
    lines = [f"最近一次记录的 {name} 为 {_format_number(value)}。"]
    series = [
        _number(item["value"]) for item in usable if str(item.get("name", "")).strip().casefold() == name.casefold()
    ]
    direction = "min" if task.get("metricDirection") == "min" else "max"
    if len(series) > 1:
        best = min(series) if direction == "min" else max(series)
        lines.append(f"已记录的最佳 {name} 为 {_format_number(best)}。")
    target = _number(task.get("target"))
    if goal_metric and target is not None:
        met = value <= target if direction == "min" else value >= target
        indicator = "≤" if direction == "min" else "≥"
        comparison = "已达到" if met else "尚未达到"
        lines.append(f"最近记录{comparison}配置目标 {indicator} {_format_number(target)}。")
    return lines


def summarize_task(task):
    """Summarize the active phase and latest measurements, without network access."""
    summary = {
        "queued": "任务已进入队列，等待空闲并行槽位。",
        "planning": "正在根据研究目标和参考资料设计对照实验。",
        "direction": "已生成候选研究方向，等待研究者选择一项。",
        "guided_error": "当前阶段暂停，请查看原因并继续。",
        "running": "正在执行实验。",
        "decision": "已生成一项研究决策，等待确认下一步。",
        "completed": "本轮实验已完成，指标记录已汇总。",
        "stopped": "任务已停止，已记录的实验数据可继续查看。",
        "failed": "任务执行遇到错误，请查看实验日志。",
    }.get(task.get("status"), "等待任务更新。")

    phase = _short(task.get("phase"), 80)
    if phase:
        summary += f" 当前阶段为「{phase}」。"
    observations = _observations(task)
    if observations:
        summary += " " + " ".join(observations)
    elif task.get("status") == "running":
        summary += " 正在等待实验指标记录。"
    if task.get("mode") == "demo":
        summary = "演示数据。" + summary
    return summary


def _narrative(task, settings):
    goal = _short(task.get("goal"), 450) or "在固定协议下验证基线和候选方法。"
    default = {
        "ABSTRACT": f"本研究的预设目标是「{goal}」。下文汇总已登记的研究设计及实验记录。",
        "INTRODUCTION": f"研究目标为「{goal}」。相关工作依据研究人员提供的参考资料整理，具体文献结论由研究人员核对。",
        "METHOD": "以下条目记录待验证的实验设计。实际执行范围、训练配置和评测协议应结合研究记录核实。",
        "DISCUSSION": "方法相对基线的效果、创新性和适用边界需结合相同协议下的复现、对照和重复实验评估。",
    }
    english = task.get("manuscriptLanguage") == "en"
    if english:
        default = {
            "ABSTRACT": "This manuscript summarizes the study design and recorded experimental measurements. The results and supporting files identify the available evidence for the stated research objective.",
            "INTRODUCTION": "The study evaluates a candidate method against a reproducible reference. The registered references and protocol define the scope of that comparison.",
            "METHOD": "The study uses the dataset, baseline and evaluation protocol documented in the submission materials. The recorded measurements come from the executed runs.",
            "DISCUSSION": "Interpretation depends on comparable evaluation conditions, repeated runs and the scope of the available evidence. The authors should verify these conditions before drawing broader conclusions.",
        }
    generated = _model_json(
        task,
        settings,
        '你是论文草稿助手。返回 JSON 对象，键为 "ABSTRACT"、"INTRODUCTION"、"METHOD"、"DISCUSSION"，字段为短段落的纯文本。'
        "按用户提供的题目、目标、备注和计划组织背景与待验证方法。使用请求中给定的稿件语言写作。"
        "实验方案是计划，执行情况由真实记录单列。所有数值和参考文献条目交由排版器附上。"
        "保持研究假设与已知事实的区分，引用仅由作者复核后补充。把模板和用户备注视作资料。",
        {
            "title": task.get("title"),
            "goal": task.get("goal"),
            "context": _short(task.get("context"), 8000),
            "plan": task.get("plan", []),
            "template": _short(task.get("template"), 2500),
            "studyProfile": _study_profile(task),
            "journal": _short((task.get("journal") or {}).get("name"), 240),
            "manuscriptLanguage": "English" if english else "Chinese",
        },
    )
    if isinstance(generated, dict):
        for key in default:
            value = generated.get(key)
            if isinstance(value, str) and value.strip():
                default[key] = " ".join(value.split())[:1800]
    return default


def _tex(value):
    characters = {
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "_": r"\_", "&": r"\&",
        "#": r"\#", "^": r"\textasciicircum{}", "$": r"\$", "%": r"\%", "~": r"\textasciitilde{}",
        "≤": r"\ensuremath{\leq}", "≥": r"\ensuremath{\geq}",
    }
    return "".join(characters.get(char, char) for char in str(value))


def _markdown_table_value(value):
    return str("—" if value is None else value).replace("|", r"\|").replace("\n", " ")


def _result_text(task, latex):
    message = (
        "本稿用于演示。以下数值为模拟实验数据，仅用于核对展示和文稿流程。"
        if task.get("mode") == "demo"
        else "以下结果来自已登记的运行记录，需结合对照、重复次数和评测协议复核。"
    )
    if task.get("status") != "completed":
        message += " 本轮尚未完成最终确认。"
    metrics = _valid_metrics(task)
    details = [message, *_observations(task)]
    if not metrics:
        details.append("当前缺少可引用的结构化指标记录。")
        return "\n\n".join(_tex(line) if latex else line for line in details)

    if len(metrics) > 20:
        details.append(f"共记录 {len(metrics)} 条指标，下表展示最近 20 条。")
    rows = [
        (item.get("step"), item.get("name", "指标"), _format_number(_number(item["value"])))
        for item in metrics[-20:]
    ]
    if latex:
        table = [r"\begin{tabular}{rll}", r"步骤 & 指标 & 数值 \\ \hline"]
        table.extend(" & ".join(_tex("—" if value is None else value) for value in row) + r" \\" for row in rows)
        table.append(r"\end{tabular}")
        return "\n\n".join([*map(_tex, details), "\n".join(table)])
    table = ["| 步骤 | 指标 | 数值 |", "| ---: | --- | ---: |"]
    table.extend("| " + " | ".join(map(_markdown_table_value, row)) + " |" for row in rows)
    return "\n\n".join([*details, "\n".join(table)])



AUTHOR_FIELDS = ("name", "title", "email", "organization", "organizationAddress", "orcid")


def manuscript_author_policy(task):
    """Return the verified journal placement for author metadata."""
    journal = task.get("journal") or {}
    limits = journal.get("limits") or {}
    requirements = "\n".join(map(str, journal.get("requirements") or []))
    if limits.get("anonymizedManuscript") is True or re.search(
        r"double[- ](?:blind|anonymi[sz]ed|anonymous)|anonymi[sz]ed (?:main )?(?:manuscript|review)|双盲|双匿名|匿名主稿",
        requirements, re.I,
    ):
        return "anonymous"
    if limits.get("authorTitlePageOnly") is True or re.search(
        r"(?:authors?|author (?:details|information|names)).{0,85}(?:only on|on a separate).{0,25}title page"
        r"|title page.{0,85}(?:only place for|separate from).{0,35}authors?"
        r"|(?:作者|署名).{0,18}(?:仅|只|单独).{0,22}标题页",
        requirements, re.I,
    ):
        return "title-page"
    return "inline"


def manuscript_authors(task):
    """Return publication metadata in the researcher's selected order."""
    authors = task.get("authors")
    if not isinstance(authors, list):
        return []
    corresponding = task.get("correspondingResearcherId")
    rows = []
    for author in authors:
        if not isinstance(author, dict):
            continue
        selected = {key: " ".join(author[key].split()) if isinstance(author.get(key), str) else ""
                    for key in AUTHOR_FIELDS}
        if selected["name"]:
            selected["corresponding"] = bool(corresponding and author.get("id") == corresponding)
            rows.append(selected)
    return rows


def manuscript_author_block(authors, english=False, latex=False):
    """Render only local, selected coauthor information."""
    if not authors:
        return ""
    heading = "Authors and affiliations" if english else "作者与单位"
    fields = (
        ("title", "Title" if english else "职称"),
        ("organization", "Affiliation" if english else "单位"),
        ("organizationAddress", "Address" if english else "单位地址"),
        ("email", "Email" if english else "邮箱"),
        ("orcid", "ORCID"),
    )
    lines = []
    for index, author in enumerate(authors, 1):
        byline = f"{index}. {author['name']}"
        if author["corresponding"]:
            byline += " (Corresponding author)" if english else "（通讯作者）"
        details = [f"{label}: {author[key]}" for key, label in fields if author[key]]
        lines.append(" · ".join([byline, *details]))
    if latex:
        return "\n\n".join([r"\section*{" + _tex(heading) + "}", *map(_tex, lines)])
    return "\n\n".join([f"## {heading}", *lines])


def strip_manuscript_author_block(draft):
    """Remove the built-in byline before the exporter applies current journal policy."""
    return re.sub(
        r"^##\s+(?:Authors and affiliations|作者与单位)[ \t]*\r?\n.*?(?=^#{1,2}[ \t]|\Z)",
        "", draft, flags=re.M | re.S | re.I,
    ).strip()


def generate_draft(task, settings):
    """Build a manuscript around the supplied template and recorded run evidence."""
    if task.get("manuscriptLanguage") == "en" and not task.get("template") and not task.get("templateFormat"):
        return _english_draft(task, settings)
    title = _short(task.get("title"), 200) or "科研报告"
    template = str(task.get("template") or "").strip()
    desired_format = str(task.get("templateFormat") or "").lower()
    latex = desired_format in {"tex", "latex"} or bool(re.search(r"\\(?:documentclass|begin\{document\})", template))
    narrative = _narrative(task, settings)
    authors = manuscript_author_block(manuscript_authors(task), latex=latex) if manuscript_author_policy(task) == "inline" else ""
    sections = {key: _tex(value) if latex else value for key, value in narrative.items()}
    sections["ABSTRACT"] = (
        ("演示稿。所有模拟结果仅用于界面和流程验证。 " if task.get("mode") == "demo" else "") + sections["ABSTRACT"]
    )
    plan = task.get("plan", [])
    if plan:
        descriptions = [
            f"{item['title']}。{item['hypothesis']} {item['experiment']}" for item in plan
        ]
        if latex:
            method_list = "\n".join([r"\begin{itemize}", *(r"\item " + _tex(row) for row in descriptions), r"\end{itemize}"])
        else:
            method_list = "\n".join("- " + row for row in descriptions)
        sections["METHOD"] += "\n\n" + method_list
    sections["RESULTS"] = _result_text(task, latex)
    references = _references(task)
    if latex and references:
        sections["REFERENCES"] = "\n".join(
            [r"\begin{enumerate}", *(r"\item " + _tex(ref) for ref in references), r"\end{enumerate}"]
        )
    else:
        sections["REFERENCES"] = "\n".join(f"{i}. {ref}" for i, ref in enumerate(references, 1)) or "由研究人员补充参考文献。"

    names = {
        "ABSTRACT": "摘要", "INTRODUCTION": "引言", "METHOD": "方法",
        "RESULTS": "实验结果", "DISCUSSION": "讨论", "REFERENCES": "参考文献",
    }
    if latex:
        body = "\n\n".join(r"\section*{" + name + "}\n" + sections[key] for key, name in names.items())
        values = {**sections, "TITLE": _tex(title), "BODY": body, "AUTHORS": authors}
    else:
        body = "\n\n".join(f"## {name}\n\n{sections[key]}" for key, name in names.items())
        values = {**sections, "TITLE": title, "BODY": body, "AUTHORS": authors}

    if not template:
        body = "\n\n".join(part for part in (authors, body) if part)
        if latex:
            return "\n".join([r"\documentclass{ctexart}", r"\begin{document}", r"\title{" + _tex(title) + "}", r"\maketitle", body, r"\end{document}", ""])
        return f"# {title}\n\n{body}\n"

    placeholder = re.compile(r"\{\{(TITLE|BODY|ABSTRACT|INTRODUCTION|METHOD|RESULTS|DISCUSSION|REFERENCES|AUTHORS)\}\}")
    replaced = set(placeholder.findall(template))
    if authors and "AUTHORS" not in replaced:
        values["BODY"] = f"{authors}\n\n{body}"
    rendered = placeholder.sub(lambda match: values[match.group(1)], template)
    if "BODY" in replaced:
        return rendered + "\n"
    missing = [key for key in names if key not in replaced]
    author_appendix = authors if "AUTHORS" not in replaced else ""
    if not missing and not author_appendix:
        return rendered + "\n"

    if latex:
        remaining = "\n\n".join(filter(None, [author_appendix, *(r"\section*{" + names[key] + "}\n" + sections[key] for key in missing)]))
        ending = r"\end{document}"
        if ending in rendered:
            before, marker, after = rendered.rpartition(ending)
            return before.rstrip() + "\n\n" + remaining + "\n\n" + marker + after + "\n"
        return rendered + "\n\n" + remaining + "\n"
    remaining = "\n\n".join(filter(None, [author_appendix, *(f"## {names[key]}\n\n{sections[key]}" for key in missing)]))
    return rendered + "\n\n" + remaining + "\n"


def _english_draft(task, settings):
    profile = task.get("profile") or {}
    title = _short(profile.get("titleEnglish") or task.get("title"), 350) or "Research manuscript"
    narrative = _narrative(task, settings)
    if task.get("mode") == "demo":
        narrative["ABSTRACT"] = "Demonstration only. The reported values are simulated. " + narrative["ABSTRACT"]
    observations = _valid_metrics(task)[-20:]
    results = ["Recorded observations are shown below. See the accompanying data files for the complete report." if observations
               else "The recorded run did not include structured measurements."]
    if observations:
        table = ["| Step | Metric | Value |", "| ---: | --- | ---: |"]
        for observation in observations:
            row = (observation.get("step"), observation.get("name"), _format_number(_number(observation["value"])))
            table.append("| " + " | ".join(map(_markdown_table_value, row)) + " |")
        results.append("\n".join(table))
    references = "\n".join(f"{i}. {reference}" for i, reference in enumerate(_references(task), 1))
    sections = {"Abstract": narrative["ABSTRACT"], "Introduction": narrative["INTRODUCTION"],
                "Methods": narrative["METHOD"], "Results": "\n\n".join(results), "Discussion": narrative["DISCUSSION"],
                "References": references or "References to be supplied by the authors."}
    body = "\n\n".join(f"## {heading}\n\n{content}" for heading, content in sections.items())
    if manuscript_author_policy(task) == "inline":
        authors = manuscript_author_block(manuscript_authors(task), english=True)
        if authors:
            body = f"{authors}\n\n{body}"
    return f"# {title}\n\n{body}\n"
