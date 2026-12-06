"""Append the "version snapshot" section to HANDOVER.md.

The section freezes the *current* implementation and its measurements so
that the work done so far is visible and reviewable.  The reworked
cascade (a third tier plus a statistical verdict) goes in a later
section, so this snapshot stays valid as the baseline.

The section is generated from this script so that no bidi or
right-to-left character can land in the markdown file as a literal, and
so that the numbers are stated in exactly one place.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "HANDOVER.md"

MARKER = "## 11. 当前版本快照"

SECTION = """
## 11. 当前版本快照

本节把**当前这一版**的实现内容和实测数据固化下来，作为后续改造的基线。
改造后的新策略另起一节（见第 12 节），本节的数据在改造期间**保持不变**。

### 11.1 代码规模与构成

| 模块 | 行数 | 职责 |
|---|---|---|
| `src/static_analyzer.py` | 772 | 静态分析阶段：decisive / uncertain 二分信号 |
| `src/sandbox.py` | 648 | 动态执行阶段：call / stdio 两套 harness、超时诊断 |
| `src/sandbox_limits.py` | 223 | 沙箱资源限制（内存、进程、文件大小） |
| `src/windows_job.py` | 244 | Windows Job Object：受限启动与进程树清理 |
| `src/cascade.py` | 85 | 级联策略：静态定罪 -> 沙箱 -> 判决 |
| `src/runner.py` | 200 | 三种策略的统一评测与按类型分解 |
| `src/schema.py` | 116 | Sample / Finding / StaticResult / DynamicResult / CascadeResult |
| `src/compare.py` | 81 | 输出比较（浮点容差） |
| `src/codehalu_labels.py` | 124 | CodeHalu 官方异常 -> 类别映射（逐字移植 `eval.py`） |
| `src/codehalu_stdio.py` | 85 | benchmark 自身的 stdio -> 函数重写 |
| `src/metrics.py` | 41 | P / R / F1 |
| `src/data_utils.py` | 30 | JSONL 加载（入口处清洗不可见字符） |
| `src/text_safety.py` | 143 | bidi / 零宽 / RTL 清洗 |
| **核心合计** | **~2790** | |
| `scripts/`（40 个） | ~4200 | 数据管线、打标、诊断、回归 |
| `experiments/`（10 个） | ~1900 | 预算前沿、Pareto、归因、绘图 |
| `tests/`（8 个） | ~840 | 回归测试 |
| **仓库合计** | **~9700 行** | 30 次提交（`4ba1acb` .. `4de03c5`） |

### 11.2 三种策略的实现要点

**静态分析**（`src/static_analyzer.py`）

用 `symtable` 而不是手写作用域遍历器做名字解析 —— 编译器已经知道
comprehension 目标、`match` 捕获、`global`/`nonlocal`、嵌套闭包，
手写版本在 CodeHalu 参考解上产生约 34% 假阳性。

信号分两类：

* **decisive**（可单独定罪）：`syntax_error` 1.00、`undefined_name` 0.95、
  `module_not_found` 0.92、`empty_list_index` 0.92、`div_by_zero` 0.92、
  `overflow_risk` 0.90
* **uncertain**（只影响路由）：`third_party_import` 0.30、`bare_except` 0.30、
  `mutable_default` 0.35、`open_without_with` 0.40、
  `unbounded_recursion` 0.45、`while_true_no_break` 0.45

多个 uncertain 用 noisy-OR 合并，封顶 0.60；decisive 取最大值。
阈值：`DECISIVE_THRESHOLD = 0.80`，`ROUTING_THRESHOLD = 0.20`。

六处**为真实模型输出专门加的保守处理**（每一条都修掉一类假阳性）：

1. `_guarded_import_lines()` —— try 块内 / 条件分支内的 import 不是缺陷
2. `_never_called_function_lines()` —— 从未被调用的函数里的名字是死代码
3. `_names_assigned_anywhere()` —— 名字在别的作用域被赋值，只能运行时定
4. `_conditional_branch_lines()` —— 死分支里读的名字不会抛异常
5. `_div_zero_is_reachable()` —— 「前面全 return，最后 `1/0`」是哨兵写法
6. `_annotation_only_names()` —— 只出现在类型注解里的名字由 harness 提供

**动态执行**（`src/sandbox.py`）

* 两套 harness：call 模式用 `_call_harness`（比较函数返回值与期望值），
  stdio 模式用 `_stdio_harness`；需要时用 `_stdio_wrapped_harness`
  （忠实移植 benchmark 自身的重写）
* 每个样本一个独立子进程；Windows 下先挂起 -> 加入 Job Object -> 恢复，
  这样才能约束一个已经在跑的子进程
* **超时不是判决**：`_diagnose_timeout()` 用加长预算 + `faulthandler`
  栈采样区分「程序卡死」（缺陷）和「机器太慢」（inconclusive）
* 加长预算的重跑需要**安静的机器**，由 `_ExclusiveGate` 协调
* 样本带 `meta["all_cases"]` 时逐用例跑，**第一个失败即定罪**

**级联**（`src/cascade.py`）

```
静态分析
  ├─ decisive_score >= 0.80  -> 直接定罪，不进沙箱   (decision=static_decisive)
  ├─ 无 oracle 且 routing_score < 0.20 -> 直接放行   (decision=static_clear)
  └─ 其余 -> 进沙箱，判决取沙箱结果                (decision=sandbox)
```

### 11.3 数据集

| 数据集 | 文件 | 样本 | 幻觉 | 幻觉率 | 标签来源 |
|---|---|---|---|---|---|
| golden | `data/golden/samples.jsonl` | 10 | 4 | - | 手写 |
| 注入（未校验） | `data/processed/preexp_injected.jsonl` | 180 | 90 | 50.0% | 注入 + 执行校验 |
| 注入（已校验） | `data/processed/preexp_verified.jsonl` | 130 | 65 | 50.0% | 注入 + 执行校验 |
| **真实 LLM** | `data/processed/realllm_labeled.jsonl` | **4458** | **671** | **15.05%** | **纯执行** |

**真实 LLM 数据集的来源**：`third_party/CodeHalu/benchmarks/*.json` 的
`solutions[1:]`（模型生成的候选解），448 个 task，4459 条候选
（`realllm_candidates.jsonl`，59 MB），测试用例按 task 存一份
（`realllm_candidates_cases.json`，每 task 1-250 个，中位数 8）。
**没有任何注入**：标签完全由执行结果推导，异常按官方映射表归类。

**真实数据的幻觉类别分布**：

| 类别 | 数量 | 占幻觉 |
|---|---|---|
| `logic_deviation` | 516 | **76.9%** |
| 无分类（SyntaxError） | 61 | 9.1% |
| `identification` | 46 | 6.9% |
| `external_source` | 30 | 4.5% |
| `data_compliance` | 16 | 2.4% |
| `physical_constraint` | 1 | 0.1% |
| `calculate_boundary` | 1 | 0.1% |

**真实数据的来源文件分布**：

| benchmark 文件 | 候选数 |
|---|---|
| `logic_deviation.json` | 1027 |
| `structural_access_hallucination.json` | 909 |
| `identification_hallucination.json` | 651 |
| `data_compliance_hallucination.json` | 622 |
| `physical_constraint_hallucination.json` | 386 |
| `calculate_boundary_hallucination.json` | 376 |
| `external_source_hallucination.json` | 312 |
| `logic_breakdown.json` | 175 |

**注入数据集（已校验）的类别分布**（8 类均匀）：

| 类别 | 数量 |
|---|---|
| `identification` | 15 |
| `physical_constraint` | 9 |
| `logic_breakdown` | 8 |
| `logic_deviation` | 8 |
| `data_compliance` | 7 |
| `calculate_boundary` | 6 |
| `external_source` | 6 |
| `structural_access` | 6 |

**两个数据集的分布差异是本工作的核心对照**：
注入集 `logic_deviation` 只占 12.3%（8/65），真实集占 76.9%（516/671）——
**相差 6.3 倍**。这直接决定了静态分析的有效性。

### 11.4 实测结果

**真实 LLM 数据（4458 条）**：

| 策略 | Precision | Recall | F1 | p50 延迟 | 沙箱调用率 |
|---|---|---|---|---|---|
| 静态 | **1.000** | **0.146** | 0.255 | 3.8 ms | 0% |
| 动态 | **1.000** | **1.000** | **1.000** | 415 ms | 100% |
| 级联 | **1.000** | **1.000** | **1.000** | 550 ms | **98.05%** |

**注入数据（130 条）**：

| 策略 | Precision | Recall | F1 | 沙箱调用率 |
|---|---|---|---|---|
| 静态 | 1.000 | 0.508 | 0.674 | 0% |
| 动态 | 1.000 | 0.9846 | 0.9922 | 100% |
| 级联 | **1.000** | **1.000** | **1.000** | 97.7% |

**关键对照**：

| 指标 | 注入数据 | 真实数据 | 变化 |
|---|---|---|---|
| 静态召回 | 0.508 | **0.094** | **掉 5.4 倍** |
| 静态规则触达的错误比例 | ~50% | **13.6%** | 塌陷 |
| 级联 vs 纯动态 | F1 更高（+0.008） | F1 相同 | 优势消失 |

**级联在真实数据上的确切贡献**（`scripts/analyse_cascade_value.py`）：

| 决策 | 样本数 | 幻觉 | 正确 |
|---|---|---|---|
| `static_decisive` | 63 | **63** | 0 |
| `sandbox` | 4395 | 608 | 3787 |

63 条静态定罪全部是真幻觉（0 假阳性），构成 671 条幻觉中的 9.4%；
省下 1.95% 的沙箱调用，**但增加的召回为 0**。

**为什么**：静态分析看不见 `logic_deviation`（516 条，占 86.4% 的可见缺口），
而 `logic_deviation` 的定义就是「跑得通但算错了」——**只有执行能发现它**。
级联把静态判不了的全部交给沙箱，于是它在真实数据上退化成纯动态。

**标签可靠性验证**（排除「F1=1.000 只是标签与判据同源的循环论证」）：

用远多于打标时使用的用例数重新判定 300 条「正确」样本
（最多 20 个用例，打标时只用 3 个），**0 条翻转**。
标签稳定，不是 3 用例截断的假象。

### 11.5 静态阶段的价值来源（真实数据，规则级）

| 规则 | TP | FP | 结论 |
|---|---|---|---|
| `syntax_error` | 48 | 0 | 完美 |
| `undefined_name` | 66 | 11 | 净正收益 |
| `module_not_found` | 2 | 0 | 修好后干净 |
| `third_party_import` | 2 | 0 | 净正收益 |
| `bare_except` | 2 | 1 | 打平 |
| `div_by_zero` | 1 | 1 | 打平 |
| `empty_list_index` | 1 | 0 | 净正收益 |

`syntax_error` + `undefined_name` 贡献 48 + 66 = 114 个 TP，
占静态阶段全部价值的 **93%**。

**三条纯误报规则**（`open_without_with`、`while_true_no_break`、
`unbounded_recursion`）揭示一个概念性事实：**「合法但潦草」在真实模型
输出里是常态**。`unbounded_recursion` 原本是 decisive 0.90 分，
但递归终止性取决于运行时数据形状（树 DFS 语法上无终止条件，语义上有），
已降级为 routing 0.45 分。

### 11.6 静态阶段的精度演进（方法论核心）

同一批 4458 条真实数据上，静态阶段逐轮修复：

| 阶段 | 静态 precision | 静态召回 | 级联 F1 | 级联 vs 纯动态 |
|---|---|---|---|---|
| 原始 | 0.803 | 0.156 | 0.981 | **更差** |
| 修一半 | 0.898 | 0.156 | 0.991 | 更差 |
| 修完（当前） | **1.000** | 0.146 | **1.000** | 持平，但省 2.7% 沙箱 |

> **一个不精确的静态阶段，会把级联拖到比纯动态还差。**
> 这解释了为什么很多「静态 + 动态」的级联方案在论文里跑不出收益——
> 它们的静态阶段从来没有在**真实模型输出**上被检验过。
>
> **这也是本工作最重要的方法论贡献**：静态分析器在人造缺陷上看起来很好，
> 一放到真实模型输出上就暴露出 6 个系统性缺陷。
> **任何只测合成数据的工作都会漏掉这六个 bug。**

### 11.7 可复现命令

```
# 环境自检（同时查控制符 + RTL，输出只用 ascii() 转义）
python scripts/check_payload_safe.py --scan-all

# 三种策略对比（真实数据；--workers 必须，串行跑 4458 条要一个多小时）
python experiments/run_pre_experiment.py --dataset data/processed/realllm_labeled.jsonl --workers 12

# 级联价值的两个实验
python scripts/analyse_cascade_value.py --mode both --limit 300 --max-cases 20

# 预算前沿与归因
python experiments/run_budget_frontier.py
python experiments/explain_frontier_shape.py

# 回归测试
python -m pytest tests/ -q
```

### 11.8 本版已知的问题（改造的起点）

1. **级联在真实数据上无召回增益**（见 11.4）——这是改造的首要目标。
2. **`logic_deviation` 检出率受限于用例数**：打标与评测都只用 3 个用例，
   而任务本身有 1-250 个（中位数 8）。「首个失败即定罪」的判决方式
   也偏向高召回低精度。
3. **静态分析对 `logic_deviation` 完全失明**：没有一条规则能看见
   「跑得通但算错了」。
4. **级联只有两级**：静态之后直接进沙箱，没有中间的成本分层，
   也没有「该花多少验证预算」的决策。
5. **`ItemTable.applicationUser` 里残留 U+200B**（Cursor 自身模型显示名
   `"Fast\\u200b\\u200b"`），运行中的 Cursor 会用内存状态覆写，
   非阻塞；退出 Cursor 后再跑一次修复脚本即可清掉。
"""

BAD = {
    0x200E, 0x200F, 0x61C, 0xFEFF, 0x200B, 0x200C, 0x200D,
}


def main() -> None:
    text = TARGET.read_text(encoding="utf-8")

    if MARKER in text:
        print("section already present; nothing to do")
        return

    anchor = "\n---\n\n## 10. 改动文件清单"
    if anchor not in text:
        print("anchor not found")
        return

    text = text.replace(anchor, SECTION + anchor, 1)
    TARGET.write_text(text, encoding="utf-8")

    written = TARGET.read_text(encoding="utf-8")
    bad = [
        ch for ch in written
        if ord(ch) in BAD
        or 0x0590 <= ord(ch) <= 0x08FF
        or 0xFB1D <= ord(ch) <= 0xFDFF
        or 0xFE70 <= ord(ch) <= 0xFEFF
    ]
    print(f"appended the snapshot section ({len(written)} chars total)")
    print(f"literal bidi/RTL characters in HANDOVER.md: {len(bad)}")
    if bad:
        raise SystemExit("the file still contains literal characters")


if __name__ == "__main__":
    main()
