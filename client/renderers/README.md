# `client/renderers/` — 游戏终端视图渲染与命令解析层

本目录将具体桌游的**终端排版渲染**与**命令行语法解析**从通用网络客户端中解耦出来。每款接入框架的游戏只需在此注册一个 `GameRenderer` 子类。

---

## 1. 文件说明

| 文件 | 核心对象 | 功能 |
| :--- | :--- | :--- |
| `base.py` | `GameRenderer`, `RENDERER_REGISTRY`, `visible_len`, `pad_right`, `box_line` | 渲染器抽象接口、ANSI 可见宽度对齐工具集、大厅与房间通用 ASCII 表格渲染 |
| `splendor.py` | `SplendorRenderer` | 《璀璨宝石》92 列定宽 ANSI 彩色棋盘渲染器与简写命令（`take/t`, `buy/b`, `reserve/u`, `redeem/r` 等）解析器 |

---

## 2. ANSI 颜色转义码精确对齐原理

Python 内置的 `str.ljust()` 会把 `\033[1;37;41m` 等不可见的 ANSI 颜色控制符计入字符串长度，导致带颜色的终端表格右边框严重错位。
`base.py` 通过正则剥离控制序列计算**真实可见列宽**：

```python
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

def visible_len(text: str) -> int:
    return len(_ANSI_RE.sub("", text))

def pad_right(text: str, width: int) -> str:
    return text + " " * max(0, width - visible_len(text))
```

单元测试（`tests/test_splendor.py`）会逐行校验渲染输出的 `visible_len(line) == 92`，确保无论 2 人局还是 4 人局（5 张贵族 + 多张保留牌）边框始终严丝合缝。

---

## 3. Splendor 渲染器说明

`SplendorRenderer`（[`splendor.py`](splendor.py)）负责将服务端下发的裁剪视图渲染为 92 列定宽彩色面板，并将玩家输入的简写命令翻译为结构化动作字典。完整的**棋盘界面各区域字段图解、颜色代号与对局命令表**已集中收录于：

- **[《璀璨宝石（Splendor）》游戏规则、棋盘说明与对局命令（`engine/splendor/README.md`）](../../engine/splendor/README.md)**
