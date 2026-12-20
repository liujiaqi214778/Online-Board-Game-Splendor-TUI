# `server/` — 纯 `asyncio` 单事件循环服务端

本目录实现了高内聚、**零多线程锁**的游戏服务端。所有客户端会话、大厅状态、房间生命周期与回合倒计时均运行在同一个 `asyncio` 事件循环中，彻底消除了跨线程写 Socket 与读写锁死锁问题。

---

## 1. 模块组成

| 文件 | 核心类 | 职责 |
| :--- | :--- | :--- |
| `app.py` | `GameServer` | `asyncio.start_server` 监听管理、客户端读写协程生命周期、非阻塞管理员控制台 |
| `lobby.py` | `LobbyManager` | 登录校验、在线列表、房间创建/加入/退出、动作路由、大厅/房间/私聊消息与管理指令 |
| `room.py` | `Room`, `RoomStatus` | 单个房间的准备与开局状态机、按玩家视角推送 `game.state`、协程回合倒计时器 |
| `session.py` | `ClientSession` | 单个客户端连接封装（昵称、所在房间、准备状态、`reply` / `push` 发送辅助） |

---

## 2. 服务端内部并发与对象关系图

```text
+-------------------------------------------------------------------------+
|                     Single asyncio Event Loop (GameServer)              |
|                                                                         |
|  Client 1 ──▶ JsonStream ──▶ ClientSession ──┐                          |
|  Client 2 ──▶ JsonStream ──▶ ClientSession ──┼──▶ LobbyManager          |
|  Client N ──▶ JsonStream ──▶ ClientSession ──┘      │                   |
|                                                     ├──▶ Room #0        |
|  Admin CLI (executor stdin) ────────────────────────┤      ├─ GameEngine|
|                                                     │      ├─ GameState |
|                                                     │      └─ TimerTask |
|                                                     └──▶ Room #1 ...    |
+-------------------------------------------------------------------------+
```

---

## 3. 房间生命周期与协程回合计时器

```mermaid
stateDiagram-v2
    [*] --> WAITING: 创建房间
    WAITING --> WAITING: join / leave / ready (未全员准备或人数 < min_players)
    WAITING --> PLAYING: 人数 >= min_players 且全员 READY (自动开局)
    PLAYING --> PLAYING: game.action -> 广播裁剪视图 + 重置 TimerTask
    PLAYING --> PLAYING: TimerTask 超时 -> engine.handle_timeout + 重置 TimerTask
    PLAYING --> WAITING: 正常决出胜负 或 玩家退出致人数不足 -> 重置全员 ready=False
```

### 协程回合计时器（`Room._arm_turn_timer`）
- 每次轮到新行动玩家（或进入弃币/选贵族子阶段）时，创建轻量协程任务 `_run_turn_timer(actor)`：
  - 若回合时限 `> 15s`，在剩余 `10s` 时向当前行动者单播 `game.timer_warning` 提醒；
  - 到时未行动则自动调用 `engine.handle_timeout(state, actor)`（主阶段自动跳过、弃币阶段自动弃除多余筹码、选贵族阶段自动选首张），广播最新棋盘并推进下一回合；
  - 一旦玩家在时限内提交合法动作，旧计时协程立即 `cancel()` 并重新挂载新计时器。

---

## 4. 服务端管理员指令

在交互式终端启动 `uv run server.py --host 127.0.0.1` 后，可直接输入：
- `report`：查看在线人数、连接统计、运行时间、所有玩家及房间状态；
- `lock` / `unlock`：锁定或解锁服务器（锁定时拒绝新登录）；
- `kick <user...>` / `kickall`：踢出指定或全部在线玩家；
- `quit` / `exit`：通知所有客户端、清理计时任务并优雅关闭事件循环。
