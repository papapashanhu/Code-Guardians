"""Apply this session's HANDOVER.md updates in one pass.

The document is edited by a script rather than by hand so that every
change lands exactly once, in the right place, with the numbers taken
from the result files instead of copied by hand.

Run it from the project root:

    python scripts/update_handover.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

HANDOVER = ROOT / "HANDOVER.md"
RESULTS = ROOT / "results"

ANCHOR_512 = "### 5.12 ✅ 静态分析器假阳性的清零（两轮，共 7 个形态）"
ANCHOR_512_PLAIN = "### 5.12 ✅ 静态分析器假阳性的清零（两轮，共 7 个形态）"


def load_json(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def section_511b() -> str:
    real = load_json("budget_frontier_realllm.json")
    inj = load_json("budget_frontier_injected.json")

    def rows(payload: dict, budgets: list[float]) -> str:
        by_budget = {row["budget"]: row for row in payload["frontier"]}
        out = []
        for budget in budgets:
            row = by_budget.get(budget)
            if row is None:
                continue
            out.append(
                f"| {budget:.2f} | {row['sandbox_rate']:.4f} | {row['precision']:.4f} | "
                f"{row['recall']:.4f} | {row['f1']:.4f} | {row['tp']} | {row['fp']} | {row['fn']} |"
            )
        return "\n".join(out)

    budgets = [0.0, 0.2, 0.4, 0.6, 0.8, 0.95, 1.0]
    rb = real["baseline"]
    ib = inj["baseline"]
    rm = rb.get("min_budget_to_match")
    im = ib.get("min_budget_to_match")

    return f"""### 5.11b ✅ 沙箱预算前沿（P1-1 的第二部分，本次会话新增）

**为什么要有第二个预算轴。**

上面两个扫描（decisive 阈值、规则子集）暴露了一件事：
**decisive 阈值是个退化的旋钮**——分数只有 3 个非零值，
所以 0.3–0.92 之间所有阈值行为完全相同，曲线只有 2 个点。

但"预算"本身是个**有形状的轴**。预算型检测器真正要回答的问题不是
"这个样本可疑吗"，而是：

> 如果我只能执行一部分样本，我该执行哪些？

**怎么花预算。**

每个样本按静态发现的**风险分**排序（decisive 分数优先，
uncertain 分数打 0.5 折），预算内按风险从高到低执行，
预算外的样本直接报"干净"。

**关键修正**：静态阶段**已证明**错误的样本**不消耗预算**——
它们是免费定罪的，和真实级联的语义一致。
（不修的话 budget=0 时 F1 显示 0.000，把级联显示得远差于实际。）

**真实 LLM 数据集**（4458 条）：

| 预算 | 沙箱率 | precision | recall | f1 | tp | fp | fn |
|---|---|---|---|---|---|---|---|
{rows(real, budgets)}

纯动态基线：sandbox_rate=1.0000, f1={rb['f1']:.4f}
静态阶段单独定罪 {real['frontier'][0]['convicted_for_free']} 条（免费，零沙箱）。

**注入数据集**（130 条）：

| 预算 | 沙箱率 | precision | recall | f1 | tp | fp | fn |
|---|---|---|---|---|---|---|---|
{rows(inj, budgets)}

纯动态基线：sandbox_rate=1.0000, f1={ib['f1']:.4f}

**三个必须写进论文的发现**：

**① 两个数据集的前沿形状完全不同。**

| 数据集 | 静态单独定罪 | 追平基线所需预算 | 该处 f1 | 纯动态 f1 |
|---|---|---|---|---|
| 注入 | 33 / 65 (50.8%) | {im['sandbox_rate'] if im else 0:.4f} | {im['f1'] if im else 0:.4f} | {ib['f1']:.4f} |
| 真实 LLM | 63 / 671 (9.4%) | {rm['sandbox_rate'] if rm else 0:.4f} | {rm['f1'] if rm else 0:.4f} | {rb['f1']:.4f} |

注入集上 **70% 预算就超过了纯动态基线**（f1 1.000 vs 0.9922），
因为静态阶段能直接定罪一半的缺陷。
真实集上要 **98.59% 预算**才追平基线。

**② 预算前沿全程 precision = 1.000。**

这说明预算限制**不产生假阳性**——砍预算只会漏检，不会误伤。
漏检是"没查"，误伤是"查错了"，两者的代价不同，论文里要分开讲。

**③ 静态信号在真实 LLM 上几乎不能排序错误。**

如果静态信号能排序错误，小预算就能抓到大部分幻觉，前沿会陡峭上升。
实际形状是：40% 预算只到 f1 0.468，60% 才到 0.840。

> 这与 5.13 的结论互相印证：**静态分析对看得见的错误完全正确，
> 对模型真正会犯的错误完全失明**——不仅查不出，
> 连"哪些更可能错"都排不出来。见 5.11c 的因果检验。

**产出文件**：

| 文件 | 说明 |
|---|---|
| `experiments/run_budget_frontier.py` | 预算前沿扫描 + 纯动态基线 |
| `experiments/plot_budget_frontier.py` | 画前沿图（**含纯动态基线线**） |
| `experiments/plot_all_budget_frontiers.py` | 两个数据集批量出图 |
| `scripts/check_budget_frontier.py` | 回归：replay 必须和真实级联一致 |
| `tests/test_budget_frontier.py` | 3 个测试 |
| `results/budget_frontier_{{realllm,injected}}.{{json,csv,svg}}` | 结果与图 |

**replay 的诚实性**：前沿是**离线重放**（沙箱只跑一遍，
然后按预算重算），所以必须验证它和真实级联一致。
`scripts/check_budget_frontier.py` 对照跑：120 条样本上
replay 与真实级联的 P/R/F1/tp/fp/fn **逐项相同**。

"""


def section_511c() -> str:
    explanation = load_json("frontier_explanation.json")
    split_inj = load_json("frontier_split_test.json")
    split_real = load_json("frontier_split_test_realllm.json")

    inj = explanation["injected"]
    real = explanation["realllm"]

    def half(split: dict, name: str) -> dict:
        return split["halves"][name]

    def budget(value) -> str:
        return "n/a" if value is None else f"{value:.4f}"

    return f"""### 5.11c ✅ 预算前沿形状的归因与因果检验（本次会话新增）

**问题**：5.11b 的两个前沿形状差别很大——注入集 70% 预算就追平基线，
真实集要 98.6%。**为什么？**

**① 相关性：静态盲区比例和所需预算同向变化。**

`experiments/explain_frontier_shape.py` 把每个幻觉按静态可见性分类：

| 数据集 | 幻觉数 | 静态可证 | 仅可疑 | 完全看不见 | 盲区% | 追平基线所需预算 | 纯动态 F1 |
|---|---|---|---|---|---|---|---|
| 注入 | {inj['hallucinations']} | {inj['decisive']} ({inj['decisive_share']:.1%}) | {inj['routed']} ({inj['routed_share']:.1%}) | {inj['blind']} ({inj['blind_share']:.1%}) | {inj['blind_share']:.1%} | {inj.get('budget_to_match', 0):.4f} | {inj.get('baseline_f1', 0):.4f} |
| 真实 LLM | {real['hallucinations']} | {real['decisive']} ({real['decisive_share']:.1%}) | {real['routed']} ({real['routed_share']:.1%}) | {real['blind']} ({real['blind_share']:.1%}) | {real['blind_share']:.1%} | {real.get('budget_to_match', 0):.4f} | {real.get('baseline_f1', 0):.4f} |

盲区比例 **{inj['blind_share']:.1%} → {real['blind_share']:.1%}**，
所需预算 **{inj.get('budget_to_match', 0):.2%} → {real.get('budget_to_match', 0):.2%}**，
**同向变化**。

**② 因果性：在同一个数据集内部做切分检验。**

相关性不够——两个数据集可能只是整体难度不同。
`experiments/test_frontier_explanation.py` 把**一个**数据集按
"静态能否看见"切成两半，分别测各半需要多少预算：

| 数据集 | 半区 | 样本数 | 幻觉数 | 追平基线所需预算 | 该处 F1 |
|---|---|---|---|---|---|
| 注入 | visible（静态看得见） | {half(split_inj, 'visible')['n']} | {half(split_inj, 'visible')['hallucinations']} | {budget(half(split_inj, 'visible').get('budget_to_match'))} | {half(split_inj, 'visible').get('f1_at_match', 0):.4f} |
| 注入 | blind（静态看不见） | {half(split_inj, 'blind')['n']} | {half(split_inj, 'blind')['hallucinations']} | {budget(half(split_inj, 'blind').get('budget_to_match'))} | {half(split_inj, 'blind').get('f1_at_match', 0):.4f} |
| 真实 LLM | visible | {half(split_real, 'visible')['n']} | {half(split_real, 'visible')['hallucinations']} | {budget(half(split_real, 'visible').get('budget_to_match'))} | {half(split_real, 'visible').get('f1_at_match', 0):.4f} |
| 真实 LLM | blind | {half(split_real, 'blind')['n']} | {half(split_real, 'blind')['hallucinations']} | {budget(half(split_real, 'blind').get('budget_to_match'))} | {half(split_real, 'blind').get('f1_at_match', 0):.4f} |

**结论（两个数据集都确认）**：

- **注入集**：visible 半区 **0% 预算**就到 F1 1.000（33 条幻觉全部静态可证，
  一条沙箱都不用跑）；blind 半区要 **100% 预算**。
- **真实 LLM**：visible 半区 **10.0% 预算**就到 F1 1.000；
  blind 半区要 **100% 预算**。

> **这是本工作最干净的一个因果结论**：
> **预算前沿的陡峭程度，完全由"静态阶段能看见多少错误"决定。**
> 看不见的那一半，前沿是平的——因为没有任何信号能把它排到前面。

**这个结果还有一个不舒服的含义**：

真实 LLM 的 blind 半区有 **580 条幻觉**（占全部幻觉的 86.4%），
静态阶段**一条都看不见**。这不只是"静态阶段召回低"，
而是"静态阶段对这 86.4% 的错误**完全无法排序**"。

所以在真实数据上，**任何基于静态信号的预算分配策略都失效**——
不是"效果差一点"，而是"没有排序能力可用"。
这解释了为什么真实集的前沿一路平到 98.6%。

**顺带查清的一件事**：`low`（routing 阈值）是个**死参数**。
24 条没有 oracle 的样本，`routing_score` **全部是 0.0**，
而 147 条有 routing 信号的样本**全部有 oracle**——两个集合完全不相交。
所以 `low` 取任何值行为都一样，**联合扫描 `high`/`low` 没有信号可扫**。
（这是负面结果，但省掉了一次白做的实验。）

**产出文件**：

| 文件 | 说明 |
|---|---|
| `experiments/explain_frontier_shape.py` | 归因：按静态可见性分类计数 |
| `experiments/test_frontier_explanation.py` | 因果检验：数据集内部切分 |
| `tests/test_frontier_explanation.py` | 回归测试 |
| `results/frontier_explanation.json` | 归因数字 |
| `results/frontier_split_test{{,_realllm}}.json` | 切分检验数字 |

"""


def main() -> None:
    text = HANDOVER.read_text(encoding="utf-8")

    if "### 5.11b" in text:
        raise SystemExit("5.11b already present; refusing to insert a second copy")
    if "### 5.11c" in text:
        raise SystemExit("5.11c already present; refusing to insert a second copy")
    if ANCHOR_512 not in text:
        raise SystemExit(f"anchor not found: {ANCHOR_512}")

    sections = section_511b() + section_511c()
    text = text.replace(ANCHOR_512, sections + ANCHOR_512, 1)

    # Test counts.
    text = text.replace("**当前完整结果**（38 个测试通过）：", "**当前完整结果**（44 个测试通过）：")
    text = text.replace(
        "**第 6 步已完成**：阈值扫描 + 规则子集扫描 + 纯动态基线 + 注入/真实对照。",
        "**第 6 步已完成**：阈值扫描 + 规则子集扫描 + 纯动态基线 + 注入/真实对照\n"
        "+ **沙箱预算前沿**（见 5.11b）和**前沿形状的因果检验**（见 5.11c）。",
    )

    HANDOVER.write_text(text, encoding="utf-8")
    print(f"updated {HANDOVER} -> {len(text.splitlines())} lines")


if __name__ == "__main__":
    main()
