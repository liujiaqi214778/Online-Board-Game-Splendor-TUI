# Online Board Game TUI

基于 Python 3.14 与 `asyncio` 的轻量级命令行联机桌游平台，采用纯命令式交互与彩色 ANSI 终端棋盘展示，目前已内置 **《璀璨宝石（Splendor）》**（支持 2–4 人联机）。

- **已支持游戏指南**：**[《璀璨宝石（Splendor）》游戏规则、棋盘界面说明与对局命令](engine/splendor/README.md)**
- **框架设计与源码导读**：**[系统架构与代码实现详解（ARCHITECTURE.md）](ARCHITECTURE.md)**

---

## 功能特性

- **多人在线大厅与房间系统**：支持查看在线玩家与房间列表、动态创建或进退房间（`join/cd`、`leave/quit`）、准备自动开局、中途退赛结算与赛后原房再来一局。
- **开局前房间参数配置**：默认无回合时间限制（`Unlimited`），开局前可在房间内通过 `set` 命令自由调整回合时限（如 `set timeout 60`）以及具体游戏参数（如目标分数）。
- **可选回合倒计时与超时托管**：若设置了回合时间限制，支持剩余 10 秒提醒与超时自动托管推进，避免牌局卡死。
- **内置实时聊天**：支持大厅公共聊天、房间内聊天以及玩家点对点私聊。
- **插件化游戏扩展**：游戏规则引擎与终端渲染器均通过注册表解耦，方便接入新的回合制桌游。

---

## 环境准备（基于 `uv` + Python 3.14）

本项目使用 [`uv`](https://docs.astral.sh/uv/) 管理虚拟环境与依赖，固定使用 **Python 3.14**（见 `.python-version` 与 `pyproject.toml`）：

```bash
# 安装/同步 Python 3.14 虚拟环境及全部依赖
uv sync
```

---

## 快速使用（直接复制即可本地联机）

### 1. 启动服务端

```bash
uv run server.py --host 127.0.0.1 --port 26104
# 或使用已注册的脚本入口：
uv run boardgame-server --host 127.0.0.1 --port 26104 --rooms 4
```

可选参数：
- `--host`：监听地址（本地运行用 `127.0.0.1`，对局域网开放可用 `0.0.0.0`）
- `--port`：监听端口（默认 `26104`）
- `--max-players`：最大同时在线人数（默认 `30`）
- `--rooms`：启动时预创建的默认房间数（默认 `4`）
- `--turn-timeout`：全局覆盖房间默认单回合时限（秒，不传则默认无限制）

### 2. 启动客户端

客户端支持**默认纯命令模式（`cli`）**与**可交互全屏界面模式（`tui`）**两种前端，默认使用 `cli` 模式：

```bash
# 默认纯命令模式（--mode cli）
uv run client.py --host 127.0.0.1 --port 26104 --name alice
uv run client.py --host 127.0.0.1 --port 26104 --name bob

# 可交互 Textual TUI 模式（支持鼠标点击 + 键盘导航）
uv run client.py --host 127.0.0.1 --port 26104 --name alice --tui
# 等价写法：uv run boardgame-client --host 127.0.0.1 --port 26104 --name alice --mode tui
```

可选参数：
- `--host` / `--port`：服务端地址与端口（默认 `127.0.0.1:26104`）
- `--name`：玩家昵称（1–15 字符，不含空格）
- `--mode {cli,tui}`：前端界面模式，默认 `cli`
- `--tui`：`--mode tui` 的快捷开关

### 3. 开局流程示例

1. `alice` 输入 `cd 0`（或 `join 0`）进入 0 号房；
2. （可选）开局前设置房间参数，例如：`set timeout 60`（默认不限时）；
3. `alice` 输入 `ready`，`bob` 输入 `cd 0` 后输入 `ready`；
4. 满足人数且全员准备后自动开局，进入对局后可随时输入 `help` 查看当前游戏指令，具体玩法与棋盘读法详见 **[《璀璨宝石》游戏指南](engine/splendor/README.md)**。

---

## 平台通用命令

### 大厅与房间命令

| 命令 | 说明 |
| :--- | :--- |
| `refresh` / `ls` | 刷新并显示当前在线玩家与所有房间状态 |
| `create [game]` | 创建并加入一个新房间（默认 `Splendor`） |
| `join <room_id>` / `cd <room_id>` | 加入指定编号的等待中房间（`cd ..` 也可退回大厅） |
| `info [room_id]` | 查看指定房间（或当前房间）的座位、房间参数与准备状态 |
| `set [key value]` | 查看或修改开局前房间参数（如 `set timeout 60`、`set timeout off`） |
| `ready` | 切换准备 / 取消准备状态（全员准备自动开局） |
| `leave` / `quit` | 离开当前房间回到大厅（若在对局中则视为认输退赛） |
| `chat <msg>` | 在当前房间（未进房则在大厅）发送聊天消息 |
| `send <user> <msg>` | 向指定在线玩家发送私聊消息 |
| `help` / `exit` | 查看当前模式帮助 / 断开服务器连接并退出客户端 |

> 游戏对局内的专属操作命令与棋盘界面说明请查阅对应游戏文档：
> - **[《璀璨宝石（Splendor）》规则、棋盘图解与对局命令](engine/splendor/README.md)**

### 服务端控制台管理命令

在运行服务端的终端可直接输入：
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

## 文档导航

- **[《璀璨宝石（Splendor）》规则、棋盘说明与对局命令](engine/splendor/README.md)**
- **[系统架构与代码实现总览（ARCHITECTURE.md）](ARCHITECTURE.md)**
  - [通信协议与帧传输层（`protocol/`）](protocol/README.md)
  - [纯逻辑游戏引擎接口（`engine/`）](engine/README.md)
  - [纯异步服务端实现（`server/`）](server/README.md)
  - [命令行异步客户端实现（`client/`）](client/README.md)
  - [可交互 Textual TUI 前端（`client/tui/`）](client/tui/README.md)
  - [ANSI 视图渲染与命令解析（`client/renderers/`）](client/renderers/README.md)
  - [自动化测试说明（`tests/`）](tests/README.md)
