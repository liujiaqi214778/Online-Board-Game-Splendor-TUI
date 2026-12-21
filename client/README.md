# `client/` — 纯命令式异步 TUI 客户端

本目录实现了**完全事件驱动（零轮询）**的命令行终端客户端。客户端不运行任何游戏规则逻辑，仅负责把用户输入的命令翻译成协议请求发给服务端，并将服务端推送的视图渲染到终端。

---

## 1. 模块组成

| 路径 | 核心类 | 职责 |
| :--- | :--- | :--- |
| `net.py` | `NetworkClient`, `ServerError` | 单连接多路复用：用 `req_id -> asyncio.Future` 匹配 RPC 响应，同时异步分发服务端 `evt` 推送 |
| `cli.py` | `BoardGameCLI` | 默认纯命令行前端（`--mode cli`）：管理非阻塞标准输入、三态上下文与无撕裂动态 Prompt |
| `renderers/` | `GameRenderer`, `SplendorRenderer` | CLI 模式下的 ASCII/ANSI 定宽表格渲染与命令解析器 |
| `tui/` | `BoardGameTUIApp`, `SplendorTUIView` | 可交互全屏前端（`--mode tui` / `--tui`）：基于 `Textual` 支持鼠标点击与键盘导航（详见 [`tui/README.md`](tui/README.md)） |

---

## 2. 客户端异步事件流

```text
  stdin (loop.add_reader)                  TCP Socket (JsonStream)
           │                                         │
           ▼                                         ▼
     _input_queue                           NetworkClient._read_loop
           │                                   ├── kind == "res" ──▶ Future.set_result()
           ▼                                   └── kind == "evt" ──▶ _on_server_event()
  BoardGameCLI._dispatch_line                                              │
           │                                                               ▼
           └────── await net.request(...) ◀─────────────────────── _emit() 清行打印
                                                                   并重绘动态 Prompt
```

```mermaid
flowchart TD
    STDIN["终端输入 (add_reader)"] --> IQ["asyncio.Queue"]
    IQ --> CLI["BoardGameCLI._dispatch_line"]
    CLI -- "net.request(action, data)" --> NET["NetworkClient"]
    NET <--> SOCK["TCP JsonStream"]
    SOCK -- "kind == res" --> FUT["唤醒对应 req_id 的 Future"]
    SOCK -- "kind == evt" --> EVT["BoardGameCLI._on_server_event"]
    EVT --> OUT["\\r\\033[K 清行输出棋盘/通知 + 恢复 Prompt"]
```

---

## 3. 终端无撕裂输出与三态上下文

1. **解决异步推送冲乱输入行**：当用户正在输入命令时收到服务端广播（如他人进房、聊天或对手落子更新棋盘），`_emit()` 会先输出 `\r\033[K` 清除当前未提交的提示符行，完整打印新棋盘或消息后，立即在底部恢复最新的动态 Prompt。
2. **三态自适应上下文提示符**：
   - 大厅态：`[Lobby | alice] > `
   - 房间等待态：`[Room #0 | alice (READY)] > `
   - 对局态：`[Splendor | YOUR TURN] > ` / `[Splendor | YOUR TURN (DISCARD_GEMS)] > ` / `[Splendor | turn: bob] > `
