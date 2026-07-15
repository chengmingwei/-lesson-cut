# -*- coding: utf-8 -*-
"""obs-websocket v5 客户端。

协议要点（参考 obs-websocket 5.x 规范）：
- 传输帧统一为 JSON: ``{"op": <OpCode>, "d": <payload>}``
- OpCode 定义：
    0 Hello, 1 Identify, 2 Identified, 3 Reidentify, 5 Event,
    6 Request, 7 RequestResponse, 8 RequestBatch, 9 RequestBatchResponse
- 鉴权算法：
    secret = base64(sha256(password + salt))
    auth   = base64(sha256(secret + challenge))

客户端运行在独立 asyncio 事件循环所在的后台线程内，
通过 :meth:`call` 提供同步阻塞接口，避免污染 pywebview 主线程。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import threading
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

import websockets
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from ..utils.exceptions import ObsConnectionError, ObsRequestError
from ..utils.logger import get_logger
from .event_bus import EventBus

_LOG = get_logger("obs.ws")

# OpCode 常量
_OP_HELLO = 0
_OP_IDENTIFY = 1
_OP_IDENTIFIED = 2
_OP_REIDENTIFY = 3
_OP_EVENT = 5
_OP_REQUEST = 6
_OP_REQUEST_RESPONSE = 7

_REQUEST_TIMEOUT: float = 8.0
_CONNECT_TIMEOUT: float = 6.0
_RECONNECT_BASE_DELAY: float = 2.0
_RECONNECT_MAX_DELAY: float = 20.0
_EVENT_SUB_ALL: int = (1 << 0) | (1 << 1) | (1 << 2) | (1 << 3) | (1 << 4)  # 常规事件


@dataclass
class _PendingRequest:
    """挂起中的请求, 使用 asyncio.Future 承接响应。"""

    future: "asyncio.Future[dict[str, Any]]"


class ObsWebSocketClient:
    """obs-websocket v5 异步客户端 + 同步封装。

    使用方式::

        bus = EventBus()
        client = ObsWebSocketClient(bus)
        client.configure(host, port, password)
        client.start()  # 后台线程持续维持连接
        info = client.call("GetVersion")
        client.stop()
    """

    def __init__(self, bus: EventBus) -> None:
        """构造客户端。

        :param bus: 事件总线，用于分发 OBS 事件与连接状态变更。
        """
        self._bus: EventBus = bus
        self._host: str = "127.0.0.1"
        self._port: int = 4455
        self._password: str = ""
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ws: Optional[Any] = None  # WebSocketClientProtocol
        self._connected_flag = threading.Event()
        self._stop_flag = threading.Event()
        self._pending: dict[str, _PendingRequest] = {}
        self._identified: bool = False
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # 配置 / 生命周期
    # ------------------------------------------------------------------
    def configure(self, host: str, port: int, password: str) -> None:
        """更新连接配置（不立即重连；由调用方决定）。"""
        with self._lock:
            self._host = host or "127.0.0.1"
            self._port = int(port or 4455)
            self._password = password or ""

    @property
    def is_connected(self) -> bool:
        """当前是否已完成 Identified 握手。"""
        return self._connected_flag.is_set() and self._identified

    def start(self) -> None:
        """启动后台 asyncio 线程与自动重连循环（幂等）。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop_flag.clear()
        self._thread = threading.Thread(target=self._thread_main, name="obs-ws", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        """停止后台线程并关闭连接（幂等）。"""
        self._stop_flag.set()
        loop = self._loop
        if loop is not None:
            asyncio.run_coroutine_threadsafe(self._close_ws(), loop)
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        self._thread = None
        self._connected_flag.clear()
        self._identified = False

    # ------------------------------------------------------------------
    # 同步请求接口
    # ------------------------------------------------------------------
    def call(self, request_type: str, data: Optional[dict[str, Any]] = None,
             timeout: float = _REQUEST_TIMEOUT) -> dict[str, Any]:
        """发起一次同步 RPC 调用，阻塞直到响应或超时。

        :param request_type: obs-websocket 请求类型（例如 ``StartRecord``）。
        :param data:         请求数据体（可为 None）。
        :param timeout:      超时秒数。
        :returns:            响应中的 ``responseData``（可能为空字典）。
        :raises ObsConnectionError: 未连接或握手未完成。
        :raises ObsRequestError:    响应状态非成功或超时。
        """
        if not self.is_connected or self._loop is None:
            raise ObsConnectionError("未连接到 OBS", detail={"request": request_type})
        request_id = uuid.uuid4().hex
        future: "asyncio.Future[dict[str, Any]]" = self._loop.create_future()
        self._pending[request_id] = _PendingRequest(future=future)
        payload = {"requestType": request_type, "requestId": request_id,
                   "requestData": data or {}}
        try:
            self._submit_send({"op": _OP_REQUEST, "d": payload})
            return self._wait_future(future, timeout, request_type)
        finally:
            self._pending.pop(request_id, None)

    def _wait_future(self, future: "asyncio.Future[dict[str, Any]]",
                     timeout: float, request_type: str) -> dict[str, Any]:
        """等待请求 Future 完成的公共实现。"""
        loop = self._loop
        assert loop is not None
        try:
            wait_future = asyncio.run_coroutine_threadsafe(
                asyncio.wait_for(future, timeout=timeout), loop,
            )
            return wait_future.result(timeout=timeout + 1.0)
        except asyncio.TimeoutError as exc:
            raise ObsRequestError(
                "OBS 请求超时", detail={"request": request_type, "timeout": timeout},
            ) from exc
        except Exception as exc:
            if isinstance(exc, ObsRequestError):
                raise
            raise ObsRequestError(
                "OBS 请求失败", detail={"request": request_type, "error": str(exc)},
            ) from exc

    # ------------------------------------------------------------------
    # 内部：asyncio 线程主循环 + 自动重连
    # ------------------------------------------------------------------
    def _thread_main(self) -> None:
        """后台线程入口, 建立事件循环并进入重连循环。"""
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._reconnect_loop())
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:  # noqa: BLE001
                pass
            loop.close()
            self._loop = None

    async def _reconnect_loop(self) -> None:
        """带指数退避的自动重连主循环。"""
        delay = _RECONNECT_BASE_DELAY
        while not self._stop_flag.is_set():
            try:
                await self._connect_and_run()
                delay = _RECONNECT_BASE_DELAY
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("[ws] 连接异常, err=%s, 下次重试 %.1fs", exc, delay)
                self._bus.publish("obs.disconnected", {"error": str(exc)})
            if self._stop_flag.is_set():
                break
            await asyncio.sleep(delay)
            delay = min(_RECONNECT_MAX_DELAY, delay * 1.5)

    async def _connect_and_run(self) -> None:
        """建立单次连接并运行到断开。"""
        url = f"ws://{self._host}:{self._port}"
        _LOG.info("[ws] 正在连接, url=%s", url)
        try:
            async with websockets.connect(
                url,
                open_timeout=_CONNECT_TIMEOUT,
                ping_interval=15,
                ping_timeout=10,
                max_size=8 * 1024 * 1024,
            ) as ws:
                self._ws = ws
                await self._handshake(ws)
                self._connected_flag.set()
                self._identified = True
                self._bus.publish("obs.connected", {"host": self._host, "port": self._port})
                await self._read_loop(ws)
        except (InvalidURI, InvalidHandshake, OSError, ConnectionClosed) as exc:
            raise ObsConnectionError("OBS WebSocket 连接失败", detail={"error": str(exc)}) from exc
        finally:
            self._connected_flag.clear()
            self._identified = False
            self._ws = None

    async def _close_ws(self) -> None:
        """请求端主动关闭 ws（供 stop() 使用）。"""
        ws = self._ws
        if ws is not None:
            try:
                await ws.close()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------
    # 内部：握手、鉴权、读循环
    # ------------------------------------------------------------------
    async def _handshake(self, ws: Any) -> None:
        """完成 Hello -> Identify -> Identified 三步握手。

        :raises ObsConnectionError: 消息异常或鉴权失败。
        """
        hello = await self._recv_json(ws)
        if hello.get("op") != _OP_HELLO:
            raise ObsConnectionError("首帧非 Hello", detail={"frame": hello})
        d = hello.get("d") or {}
        identify_data: dict[str, Any] = {
            "rpcVersion": d.get("rpcVersion", 1),
            "eventSubscriptions": _EVENT_SUB_ALL,
        }
        auth_meta = d.get("authentication")
        if auth_meta is not None:
            identify_data["authentication"] = self._compute_auth(
                self._password, auth_meta.get("salt", ""), auth_meta.get("challenge", ""),
            )
        elif self._password:
            _LOG.info("[ws] 服务端未要求鉴权, 忽略已配置的密码")
        await self._send_json(ws, {"op": _OP_IDENTIFY, "d": identify_data})
        identified = await self._recv_json(ws)
        if identified.get("op") != _OP_IDENTIFIED:
            raise ObsConnectionError("鉴权失败或响应异常", detail={"frame": identified})
        _LOG.info("[ws] Identified ok, negotiatedRpcVersion=%s",
                  (identified.get("d") or {}).get("negotiatedRpcVersion"))

    @staticmethod
    def _compute_auth(password: str, salt: str, challenge: str) -> str:
        """按 obs-websocket 5.x 规范计算鉴权串。

        算法::
            secret = base64(sha256(password + salt))
            auth   = base64(sha256(secret + challenge))
        """
        secret_hash = hashlib.sha256((password + salt).encode("utf-8")).digest()
        secret = base64.b64encode(secret_hash).decode("ascii")
        auth_hash = hashlib.sha256((secret + challenge).encode("utf-8")).digest()
        return base64.b64encode(auth_hash).decode("ascii")

    async def _read_loop(self, ws: Any) -> None:
        """持续读取服务端消息, 解析事件与请求响应。"""
        async for message in ws:
            try:
                frame = json.loads(message)
            except (json.JSONDecodeError, TypeError):
                _LOG.warning("[ws] 收到无法解析的帧, ignored")
                continue
            op = frame.get("op")
            data = frame.get("d") or {}
            if op == _OP_EVENT:
                self._dispatch_event(data)
            elif op == _OP_REQUEST_RESPONSE:
                self._dispatch_response(data)
            else:
                _LOG.debug("[ws] 未处理的 op=%s", op)

    def _dispatch_event(self, data: dict[str, Any]) -> None:
        """把服务端事件推到内部事件总线。"""
        event_type = data.get("eventType", "Unknown")
        payload = data.get("eventData") or {}
        _LOG.debug("[ws] event, type=%s", event_type)
        self._bus.publish(f"obs.event.{event_type}", payload)

    def _dispatch_response(self, data: dict[str, Any]) -> None:
        """把 RequestResponse 回填到挂起 future。"""
        request_id = data.get("requestId", "")
        pending = self._pending.pop(request_id, None)
        if pending is None:
            _LOG.debug("[ws] 收到未知 requestId, id=%s", request_id)
            return
        status = data.get("requestStatus") or {}
        if status.get("result"):
            pending.future.set_result(data.get("responseData") or {})
            return
        err = ObsRequestError(
            status.get("comment") or "OBS 请求返回失败",
            detail={"code": status.get("code"), "type": data.get("requestType")},
        )
        pending.future.set_exception(err)

    # ------------------------------------------------------------------
    # 发送封装
    # ------------------------------------------------------------------
    def _submit_send(self, frame: dict[str, Any]) -> None:
        """把 send 任务投递到 asyncio 线程。"""
        loop = self._loop
        ws = self._ws
        if loop is None or ws is None:
            raise ObsConnectionError("连接尚未就绪, 无法发送")
        asyncio.run_coroutine_threadsafe(self._send_json(ws, frame), loop)

    @staticmethod
    async def _send_json(ws: Any, frame: dict[str, Any]) -> None:
        """协程内发送一帧 JSON。"""
        await ws.send(json.dumps(frame, ensure_ascii=False))

    @staticmethod
    async def _recv_json(ws: Any) -> dict[str, Any]:
        """协程内接收一帧 JSON。"""
        raw = await ws.recv()
        return json.loads(raw)
