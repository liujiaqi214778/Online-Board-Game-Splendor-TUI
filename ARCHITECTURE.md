# 框架架构设计与代码实现详解

本文档详细介绍 Online Board Game TUI 框架的**分层架构、联机生命周期流转、核心代码实现与新桌游接入规范**。常规使用与启动方法请参见主页 [README.md](README.md)。

---

## 1. 整体分层架构

框架遵循四大设计原则：**全异步无锁化、结构化帧协议、服务端唯一权威（Server-Authoritative）、规则引擎与终端 UI 彻底解耦**。

```text
+===================================================================================+
|                              CLIENT PROCESS (asyncio)                             |
|                                                                                   |
|   stdin ──▶ BoardGameCLI (client/cli.py)                                          |
|                 ├── 命令解析 / 棋盘渲染 ──▶ GameRenderer (client/renderers/)       |
|                 └── 异步 RPC & 事件订阅 ──▶ NetworkClient (client/net.py)          |
+=======================================▲===========================================+
                                        │
                      TCP + 4-Byte Length-Prefixed UTF-8 JSON
                           protocol/ (req / res / evt 信封)
                                        │
+=======================================▼===========================================+
|                      SERVER PROCESS (Single asyncio Event Loop)                   |
|                                                                                   |
|   GameServer (server/app.py) ──▶ ClientSession (server/session.py)                |
|                                        │                                          |
|                                        ▼                                          |
|                              LobbyManager (server/lobby.py)                       |
|                                        │                                          |
|                    ┌───────────────────┼───────────────────┐                      |
|                    ▼                   ▼                   ▼                      |
|                Room #0             Room #1             Room #N  (server/room.py)  |
|             (TimerTask)         (TimerTask)         (TimerTask)                   |
|                    │                                                              |
|                    ▼  纯内存调用 (零网络 / 零 UI / 原子校验)                       |
|           GameEngine / SplendorEngine (engine/ & engine/splendor/)                |
+===================================================================================+
```

```mermaid
flowchart TB
    subgraph Client["Client (纯异步命令行客户端)"]
        CLI["BoardGameCLI<br/>三态提示符 & 非阻塞输入"]
        RND["GameRenderer / SplendorRenderer<br/>ANSI 定宽棋盘渲染 & 命令翻译"]
        NET["NetworkClient<br/>req_id->Future 匹配 & 事件队列"]
        CLI --> RND
        CLI --> NET
    end

    subgraph Proto["Protocol (共享协议层)"]
        FRM["JsonStream<br/>4B 大端字节长度头 + UTF-8 JSON"]
    end

    subgraph Server["Server (单事件循环无锁服务端)"]
        APP["GameServer & ClientSession"]
        LOB["LobbyManager<br/>鉴权 / 房间路由 / 聊天 / 管理指令"]
        RM["Room<br/>WAITING <-> PLAYING & 协程倒计时"]
        APP --> LOB --> RM
    end

    subgraph Engine["Engine (纯逻辑游戏引擎层)"]
        REG["GAME_REGISTRY"]
        SPL["SplendorEngine<br/>状态机 / 子阶段 / 视角裁剪"]
        REG --> SPL
    end

    NET <==>|"req / res / evt"| FRM <==> APP
    RM --> SPL
```

### 各子目录深度说明文档

| 模块目录 | 核心职责 | 模块文档 |
| :--- | :--- | :--- |
| [`protocol/`](protocol/) | 4 字节长度前缀帧编解码（`readexactly`）与 `req/res/evt` JSON 信封模型 | [protocol/README.md](protocol/README.md) |
| [`engine/`](engine/) | 零 IO 的 `GameEngine` 抽象契约、领域事件 `DomainEvent` 与插件注册表 | [engine/README.md](engine/README.md) |
| [`engine/splendor/`](engine/splendor/) | 《璀璨宝石》标准规则状态机、子阶段（弃币/选贵族）、暗扣视角裁剪与 JSON 牌库 | [engine/splendor/README.md](engine/splendor/README.md) |
| [`server/`](server/) | 纯 `asyncio` 单事件循环服务端、房间状态机与协程回合倒计时器 | [server/README.md](server/README.md) |
| [`client/`](client/) | 非阻塞标准输入命令行会话、RPC/推送单连接多路复用与无撕裂终端刷新 | [client/README.md](client/README.md) |
| [`client/renderers/`](client/renderers/) | ANSI 可见列宽精确对齐工具、大厅/房间面板与 Splendor 彩色棋盘渲染器 | [client/renderers/README.md](client/renderers/README.md) |
| [`tests/`](tests/) | 协议分片拆包测试、Splendor 规则与排版单元测试、双端联机集成测试 | [tests/README.md](tests/README.md) |

---

## 2. 联机生命周期与数据流转流程

从客户端连入鉴权、进房准备、自动开局，到权威引擎执行动作并按玩家视角下发裁剪视图的完整时序如下：

```mermaid
sequenceDiagram
    participant A as Client A (alice)
    participant B as Client B (bob)
    participant L as LobbyManager / Room
    participant E as SplendorEngine

    A->>L: req: auth.login {name: "alice", version: "2.0"}
    L-->>A: res: ok {lobby: {...}}
    B->>L: req: auth.login {name: "bob", version: "2.0"}
    L-->>B: res: ok {lobby: {...}}

    A->>L: req: room.join {room_id: 0}
    B->>L: req: room.join {room_id: 0}
    L-->>A: evt: room.updated (bob joined)

    A->>L: req: room.ready
    B->>L: req: room.ready
    Note over L,E: 人数 >= min_players 且全员 ready -> 自动开局
    L->>E: setup(["alice", "bob"])
    L-->>A: evt: game.started + evt: game.state (view 裁剪为 alice 视角)
    L-->>B: evt: game.started + evt: game.state (view 裁剪为 bob 视角)
    Note over L: 启动当前行动玩家的协程倒计时 _run_turn_timer

    A->>L: req: game.action {type: "reserve", tier: 2, slot: null}
    L->>E: apply_action(state, "alice", action)
    E-->>L: DomainEvent("alice reserved a blind Tier-2 card...")
    L->>E: get_view(state, "alice") -> 展示暗扣牌真身
    L->>E: get_view(state, "bob") -> 隐藏为 {hidden: true, tier: 2}
    L-->>A: evt: game.state (alice 视角) + res: ok
    L-->>B: evt: game.state (bob 视角)
    Note over L: 取消旧计时协程并挂载 bob 的回合计时器
```

---

## 3. 核心代码实现解析

### 3.1 协议层：解决 TCP 半包/粘包与多字节编码长度（[`protocol/transport.py`](protocol/transport.py)）
所有消息统一先序列化为 UTF-8 `bytes`，再以其**字节长度**打包 4 字节大端无符号整数头（`struct.Struct("!I")`），读取侧通过 `asyncio.StreamReader.readexactly` 精确按帧边界重组，并用 `asyncio.Lock` 保护单连接并发写：

```python
HEADER_STRUCT = struct.Struct("!I")

def encode_frame(payload: Dict[str, Any]) -> bytes:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return HEADER_STRUCT.pack(len(body)) + body

# 读取侧严格按字节边界重组，彻底免疫 TCP 拆包/粘包
header = await self._reader.readexactly(HEADER_STRUCT.size)
(length,) = HEADER_STRUCT.unpack(header)
body = await self._reader.readexactly(length)
```

### 3.2 服务端：单事件循环无锁并发与协程计时器（[`server/room.py`](server/room.py)）
服务端摒弃了多线程混用与手写读写锁，`Room` 直接运行在主 `asyncio` 事件循环中：
- 所有会话字典、房间状态与 `game_state` 均在同一事件循环线程中推进，**零线程锁、零竞态、零死锁**；
- 回合超时通过 `asyncio.create_task(self._run_turn_timer(actor))` 管理：玩家按时提交合法动作即取消旧任务，超时则自动调用 `engine.handle_timeout(state, actor)` 执行兜底策略并广播最新棋盘。

### 3.3 引擎层：状态原子性、多步子阶段与视角裁剪（[`engine/`](engine/)）
`GameEngine` 将桌游规则收敛为纯内存状态机：
- **校验前置（状态原子性）**：[`SplendorEngine`](engine/splendor/engine.py) 在修改任何状态前先完成参数、银行余量与永久折扣支付校验；任一条件不满足即抛出 `RuleError`，服务端仅向该玩家返回 `RULE_VIOLATION` 错误响应，绝不污染牌局或打断计时；
- **多步子阶段**：通过 `TurnPhase`（`MAIN` → `DISCARD_GEMS` → `CHOOSE_NOBLE`）建模单回合内的连续决策（如拿币后超过 10 枚需弃币、同时满足多名贵族需选定其一）；
- **服务端唯一权威 + 视角裁剪**：客户端不运行本地规则引擎，每次状态转移后服务端对每位玩家分别调用 `engine.get_view(state, viewer_id=pid)`，确保盲扣暗牌仅持有者本人可见。

### 3.4 客户端：单连接 RPC/事件多路复用与定宽 ANSI 渲染（[`client/`](client/)）
- [`NetworkClient`](client/net.py) 维护 `_pending: Dict[req_id, asyncio.Future]`：收到 `kind == "res"` 时唤醒对应 `await net.request(...)`；收到 `kind == "evt"` 时异步触发界面回调；
- [`BoardGameCLI`](client/cli.py) 通过 `loop.add_reader` 非阻塞监听标准输入，推送到达时以 `\r\033[K` 清行打印棋盘并重绘动态上下文提示符；
- [`client/renderers/base.py`](client/renderers/base.py) 通过正则剥离 `\x1b\[[0-9;]*m` 计算真实可见列宽，保证彩色 ANSI 边框严格对齐。

---

## 4. 扩展新桌游指南

框架对新桌游完全开放，无需修改 `protocol/` 或 `server/`：

1. **注册规则引擎**：在 `engine/<your_game>/` 中继承 [`GameEngine`](engine/base.py) 并添加 `@GAME_REGISTRY.register` 装饰器，实现 `setup`、`current_actors`、`apply_action`、`handle_timeout`、`remove_player`、`get_view`、`is_over`、`get_result`，并在 [`engine/__init__.py`](engine/__init__.py) 导入。
2. **注册客户端渲染与命令解析**：在 `client/renderers/<your_game>.py` 中继承 [`GameRenderer`](client/renderers/base.py) 并添加 `@RENDERER_REGISTRY.register`，实现 `render_board(view, viewer_name)` 与 `parse_command(tokens, view)`，并在 [`client/renderers/__init__.py`](client/renderers/__init__.py) 导入。
3. 启动后在客户端大厅执行 `create <YourGame>` 即可创建该桌游房间联机游玩。
