# `engine/` — 纯逻辑游戏规则引擎层

本目录是**完全独立于网络传输与终端 UI 的纯领域规则层**。所有游戏引擎只操作内存状态对象，不读写 Socket、不调用 `print()`，可直接在单机或单元测试中确定性运行，也可被任意前端（TUI / Web / AI Bot）复用。

---

## 1. 目录结构

| 路径 | 核心抽象 | 说明 |
| :--- | :--- | :--- |
| `base.py` | `GameEngine`, `DomainEvent`, `RuleError` | 所有桌游必须实现的统一状态机接口、领域事件与原子性规则异常 |
| `registry.py` | `GameRegistry`, `GAME_REGISTRY` | 装饰器式插件注册中心（`@GAME_REGISTRY.register`），按游戏名自动发现与检索 |
| `splendor/` | `SplendorEngine` | 《璀璨宝石（Splendor）》官方完整规则引擎实现 |

---

## 2. 引擎架构与状态流转契约

服务端作为唯一权威（Server-Authoritative）持有真实 `State`，每次状态推进严格遵循 **“校验原子性 → 状态变更 → 产出领域事件 → 按玩家视角裁剪视图”** 管道：

```text
                        apply_action(state, player_id, action)
                                         │
                        ┌────────────────┴────────────────┐
                        ▼ (合法)                           ▼ (违规)
               原地提交状态变更                     抛出 RuleError
            产出 list[DomainEvent]               (保证 state 零脏改)
                        │
         ┌──────────────┼──────────────┐
         ▼              ▼              ▼
  get_view(p1)   get_view(p2)   get_view(p3)    <-- 视角裁剪 (隐藏他人暗牌/手牌)
```

```mermaid
flowchart LR
    A["Action Dict"] --> B{"GameEngine.apply_action"}
    B -- "违规" --> E["raise RuleError (状态回滚/不修改)"]
    B -- "合法" --> C["更新权威 GameState + 返回 DomainEvent[]"]
    C --> D1["get_view(state, 'alice')"]
    C --> D2["get_view(state, 'bob')"]
```

---

## 3. 如何接入一款新桌游

只需三步，无需改动 `server/` 或 `protocol/` 任何代码：

1. 在 `engine/<new_game>/` 下继承 `GameEngine`，实现：
   - `setup(player_ids, seed)`：初始化牌局状态；
   - `current_actors(state)`：返回当前应行动的玩家列表（支持单人回合、子阶段或多人同时行动）；
   - `apply_action(state, player_id, action)`：校验并执行动作；
   - `handle_timeout(state, player_id)`：回合超时的自动兜底策略；
   - `remove_player(state, player_id)`：中途掉线/退出处理；
   - `get_view(state, viewer_id)`：按观察者裁剪隐藏信息后的 JSON 字典；
   - `is_over(state)` 与 `get_result(state)`。
2. 在类上添加 `@GAME_REGISTRY.register` 并在 `engine/__init__.py` 导入该包。
3. 在 `client/renderers/` 注册对应的客户端命令解析与渲染器 `GameRenderer`。
