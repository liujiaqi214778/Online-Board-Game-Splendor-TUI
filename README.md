# Online Board Game TUI

基于 Python 3.14 与 `asyncio` 的轻量级命令行联机桌游平台，采用纯命令式交互与彩色 ANSI 终端棋盘展示，内置完整官方规则的 **《璀璨宝石（Splendor）》**（支持 2–4 人联机）。

> 框架分层架构设计、联机协议时序与代码实现详解请参阅：**[ARCHITECTURE.md](ARCHITECTURE.md)**。

---

## 功能特性

- **多人在线大厅与房间系统**：支持查看在线玩家与房间列表、动态创建或加入房间、准备自动开局、中途退赛结算与赛后原房再来一局。
- **完整《璀璨宝石》桌游规则**：支持 2–4 人自适应筹码池与贵族数量、发展卡永久折扣与黄金万能币自动抵扣、明牌保留与牌库顶盲扣（他人视角隐藏暗牌）、超 10 枚筹码弃币、多贵族拜访选择、15 分最后一轮补齐回合及少卡决胜。
- **回合倒计时与超时托管**：支持每回合倒计时提醒（剩余 10 秒提示）与超时自动托管（自动跳过/自动弃多余筹码/自动选贵族），避免牌局卡死。
- **内置实时聊天**：支持大厅公共聊天、房间内聊天以及玩家点对点私聊。
- **纯命令式无撕裂终端体验**：动态上下文提示符实时指示所在房间与行动回合，异步推送自动清行重绘，不打断当前输入。

---

## 环境准备（基于 `uv` + Python 3.14）

本项目使用 [`uv`](https://docs.astral.sh/uv/) 管理虚拟环境与依赖，固定使用 **Python 3.14**（见 `.python-version` 与 `pyproject.toml`）：

```bash
# 安装/同步 Python 3.14 虚拟环境及全部依赖
uv sync
```

---

## 快速使用

### 1. 启动服务端

```bash
uv run server.py
# 或使用已注册的脚本入口：
uv run boardgame-server --host 0.0.0.0 --port 26104 --rooms 4
```

可选参数：
- `--host`：监听地址（默认 `0.0.0.0`）
- `--port`：监听端口（默认 `26104`）
- `--max-players`：最大同时在线人数（默认 `30`）
- `--rooms`：启动时预创建的默认房间数（默认 `4`）
- `--turn-timeout`：覆盖单回合行动时限（秒，默认 `60`）

### 2. 启动客户端

开启两个或更多终端窗口连接服务端（本机测试默认连接 `127.0.0.1`，局域网联机传入服务端 IP）：

```bash
uv run client.py --name alice
uv run client.py --name bob

# 连接远程/局域网服务器：
uv run boardgame-client --host 192.168.1.10 --port 26104 --name alice
```

### 3. 开局流程示例

1. `alice` 输入 `join 0` 加入 0 号房，再输入 `ready` 准备；
2. `bob` 输入 `join 0` 加入 0 号房，再输入 `ready` 准备；
3. 满足人数且全员准备后自动开局，轮到行动的玩家（提示符显示 `[Splendor | YOUR TURN] >`）输入桌游指令即可对战。

---

## 命令手册

### 大厅与房间命令

| 命令 | 说明 |
| :--- | :--- |
| `refresh` / `ls` | 刷新并显示当前在线玩家与所有房间状态 |
| `create [game]` | 创建并加入一个新房间（默认 `Splendor`） |
| `join <room_id>` | 加入指定编号的等待中房间 |
| `info [room_id]` | 查看指定房间（或当前房间）的座位与准备状态 |
| `ready` | 切换准备 / 取消准备状态 |
| `leave` | 离开当前房间（若在对局中则视为认输退赛并返回大厅） |
| `chat <msg>` | 在当前房间（未进房则在大厅）发送聊天消息 |
| `send <user> <msg>` | 向指定在线玩家发送私聊消息 |
| `help` / `exit` | 查看当前模式帮助 / 断开连接并退出客户端 |

### 《璀璨宝石（Splendor）》对局命令

颜色简写：`w`=白(White), `u`=蓝(Blue), `g`=绿(Green), `r`=红(Red), `b`=黑(Black), `y`=黄/黄金(Gold)

| 命令（支持简写） | 示例 | 说明 |
| :--- | :--- | :--- |
| `take <c1> <c2> <c3>` (`t`) | `take r u g` | 拿取 3 种不同颜色宝石各 1 枚 |
| `take <c> <c>` (`t`) | `take w w` | 拿取 2 枚同色宝石（需银行该色余量 `>= 4`） |
| `buy <tier> <slot>` (`b`) | `buy 1 3` | 购买场上第 `tier` 级（1–3）第 `slot` 号卡槽（1–4）的发展卡 |
| `reserve <tier> [slot]` (`u`) | `reserve 2 1` / `reserve 3` | 保留场上明牌，或省略 `slot` 从牌库顶盲扣暗牌，并获 1 枚黄金 |
| `redeem [1-3]` (`r`) | `redeem 1` | 购买自己保留区的第 `1–3` 张卡牌（默认 `1`） |
| `discard <c...>` (`d`) | `discard r b` | 筹码总数超过 10 枚时弃回多余筹码 |
| `noble <index>` (`n`) | `noble 2` | 同时满足多名贵族条件时选择拜访的贵族编号 |
| `pass` (`p`) | `pass` | 跳过当前回合 |
| `board` / `leave` | `board` | 重新打印当前棋盘 / 认输并退出当前对局 |

### 服务端控制台管理命令

在运行 `server.py` 的终端可直接输入：
- `report`：输出在线人数、连接统计、运行时长及玩家/房间列表
- `lock` / `unlock`：锁定或解锁服务器（锁定时禁止新玩家登录）
- `kick <user...>` / `kickall`：踢出指定玩家或全部玩家
- `quit` / `exit`：优雅关闭服务器

---

## 运行测试

```bash
uv run pytest -v
```

---

## 架构与代码实现文档

- **[系统架构与代码实现总览（ARCHITECTURE.md）](ARCHITECTURE.md)**
  - [通信协议与帧传输层（`protocol/`）](protocol/README.md)
  - [纯逻辑游戏引擎接口（`engine/`）](engine/README.md)
  - [《璀璨宝石》规则状态机实现（`engine/splendor/`）](engine/splendor/README.md)
  - [纯异步服务端实现（`server/`）](server/README.md)
  - [命令行异步客户端实现（`client/`）](client/README.md)
  - [ANSI 视图渲染与命令解析（`client/renderers/`）](client/renderers/README.md)
  - [自动化测试说明（`tests/`）](tests/README.md)
