# `engine/splendor/` — 《璀璨宝石（Splendor）》规则引擎

本模块实现了支持 **2–4 人** 的《璀璨宝石》标准桌游规则，包含多步子阶段（超上限弃币、多贵族二选一）、盲扣暗牌隐私裁剪与官方终局平手决胜规则。

---

## 1. 模块文件

| 文件 | 说明 |
| :--- | :--- |
| `cards.json` | 标准 90 张发展卡（1 级 40 张 / 2 级 30 张 / 3 级 20 张）与 10 张贵族卡数据 |
| `models.py` | `Card`、`ReservedCard`、`Noble`、`PlayerState`、`TurnPhase`、`SplendorState` 数据模型与颜色别名表 |
| `engine.py` | `SplendorEngine` 核心规则校验、扣币折扣计算、子阶段状态机、超时托管与视角裁剪 |

---

## 2. 回合与子阶段状态机

单名玩家的回合不仅包含主动作（`MAIN`），还可能进入 **弃币（`DISCARD_GEMS`）** 或 **选贵族（`CHOOSE_NOBLE`）** 子阶段，直到子阶段完成才推进到下一顺位玩家：

```text
                       ┌──────────────────────────────────────┐
                       │              MAIN 阶段               │
                       │ take_gems / reserve / buy_* / pass   │
                       └──────────────────┬───────────────────┘
                                          │
                           总筹码 (普币+黄金) > 10 ?
                             ├── 是 ──▶ [ DISCARD_GEMS 阶段 ] (discard_gems 直至 <= 10)
                             └── 否 ──────┐
                                          ▼
                            满足条件的场上贵族数量 ?
                             ├── 0 张 ──▶ 无需拜访
                             ├── 1 张 ──▶ 自动获得该贵族 (+3 分)
                             └── >=2 张 ▶ [ CHOOSE_NOBLE 阶段 ] (choose_noble 选 1 张)
                                          │
                                          ▼
                        有人 >= 15 分则标记 final_round = True
                        推进至下一玩家；若回到起始玩家且 final_round:
                           ──▶ 游戏结束 (高分胜；同分则已购发展卡少者胜)
```

```mermaid
stateDiagram-v2
    [*] --> MAIN
    MAIN --> DISCARD_GEMS: 拿币/保留后总筹码 > 10
    DISCARD_GEMS --> DISCARD_GEMS: 弃币后仍 > 10
    DISCARD_GEMS --> CheckNoble: 总筹码 <= 10
    MAIN --> CheckNoble: 总筹码 <= 10
    state CheckNoble <<choice>>
    CheckNoble --> CHOOSE_NOBLE: 同时满足 >= 2 张贵族
    CheckNoble --> NextTurn: 满足 0 或 1 张贵族(自动领取)
    CHOOSE_NOBLE --> NextTurn: choose_noble 选定 1 张
    NextTurn --> MAIN: 下一玩家行动
    NextTurn --> [*]: final_round 且轮回到起始玩家
```

---

## 3. 关键规则实现细节

1. **人数自适应筹码池**：2 人局每色 4 枚、3 人局每色 5 枚、4 人局每色 7 枚；黄金万能币（Gold / Yellow）恒为 5 枚；翻开贵族数为 `人数 + 1`。
2. **永久折扣与黄金抵扣计算（`_compute_payment`）**：
   - 对每种颜色 $c \in \{0..4\}$：实际需付筹码 $\text{effective}_c = \max(0, \text{cost}_c - \text{bonuses}_c)$；
   - 优先扣除对应颜色普通筹码 $\text{paid}_c = \min(\text{gems}_c, \text{effective}_c)$；
   - 缺口由黄金补齐 $\text{gold\_needed} = \sum_c (\text{effective}_c - \text{paid}_c)$；
   - 仅将玩家**实际支出的普通筹码与黄金**退回银行。
3. **明牌保留 vs 牌库盲扣（视角裁剪）**：
   - 保留场上明牌（`slot = 1..4`）：立即从对应等级牌库补齐空位，`blind = False`（所有人可见）；
   - 盲扣牌库顶牌（`slot = None`）：`blind = True`，在 `get_view(state, viewer_id)` 中仅对持有者自己（及终局结算后）暴露卡牌详情，其他玩家视角仅收到 `{"hidden": True, "blind": True, "tier": T}`。
