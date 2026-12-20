# `protocol/` — 共享通信协议与帧传输层

本目录定义了服务端与客户端共享的**二进制分帧传输（Length-Prefixed Framing）**与**结构化 JSON 信封（Envelope）**，零业务依赖、零第三方库依赖。

---

## 1. 模块文件与职责

| 文件 | 核心类 / 函数 | 功能说明 |
| :--- | :--- | :--- |
| `transport.py` | `JsonStream`, `encode_frame` | 基于 `asyncio` TCP 流的 4 字节大端长度头封包/解包、并发写锁保护与异常断连检测 |
| `messages.py` | `make_request`, `make_response`, `make_error`, `make_event` | 统一定义 `req` / `res` / `evt` 三类信封构造函数、协议版本号与标准错误码 |

---

## 2. 帧格式与传输流设计

TCP 是字节流协议，不存在天然消息边界。本层采用 **`4 字节无符号大端整数（UTF-8 字节长度） + UTF-8 JSON 字节流`** 解决半包、粘包与多字节字符（中文、ANSI 转义码）长度计算问题：

```text
+-------------------------------+-----------------------------------------------+
|  Length Header (4 Bytes, !I)  |          UTF-8 JSON Payload (N Bytes)         |
|       0x00 0x00 0x00 0x3A     |   {"kind":"req","id":"a1b2","action":"..."}   |
+-------------------------------+-----------------------------------------------+
|<--------- readexactly(4) ---->|<-------------- readexactly(N) --------------->|
```

### 核心实现要点
1. **字节长度而非字符长度**：`encode_frame()` 先执行 `json.dumps(...).encode("utf-8")` 得到 `bytes`，再以 `len(body)` 打包 4 字节长度头（上限 `MAX_FRAME_BYTES = 1 MiB` 防止恶意大包内存溢出）。
2. **精确帧读取**：`JsonStream.recv()` 使用 `await reader.readexactly(4)` 和 `await reader.readexactly(length)`，即使网络极端分片（每次只到达 1 字节）也能完整重组帧；遇到对端正常关闭（空 EOF）返回 `None`，遇到半包截断抛出 `ProtocolError`。
3. **单连接并发写安全**：`JsonStream.send()` 内置 `asyncio.Lock`，确保同一客户端同时触发“请求响应回包”与“房间广播推送”时，底层字节帧绝不会交错污染。

---

## 3. 信封模型（Envelope）与交互时序

单条 TCP 连接上同时承载 **RPC 请求-响应（通过 `id` 关联）** 与 **服务端全双工主动推送（`evt`）**：

```mermaid
sequenceDiagram
    participant C as Client (NetworkClient)
    participant S as Server (ClientSession)

    C->>S: {"kind": "req", "id": "f91c", "action": "room.ready", "data": {}}
    S-->>C: {"kind": "evt", "event": "room.updated", "data": {"room": {...}}}
    S-->>C: {"kind": "evt", "event": "game.started", "data": {"game": "Splendor"}}
    S-->>C: {"kind": "evt", "event": "game.state", "data": {"view": {...}}}
    S->>C: {"kind": "res", "id": "f91c", "ok": true, "data": {"ready": true}}
```

### 三类信封结构

- **请求（`req`，Client -> Server）**
  ```json
  {"kind": "req", "id": "a1b2c3d4", "action": "game.action", "data": {"action": {"type": "take_gems", "colors": ["r", "u", "g"]}}}
  ```
- **响应（`res`，Server -> Client）**
  ```json
  {"kind": "res", "id": "a1b2c3d4", "ok": false, "data": {}, "error": {"code": "RULE_VIOLATION", "message": "Coins exceed limit"}}
  ```
- **推送事件（`evt`，Server -> Client）**
  ```json
  {"kind": "evt", "event": "game.state", "data": {"room_id": 0, "game": "Splendor", "view": {...}, "events": [...]}}
  ```
