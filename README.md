# Code Guardian（预实验）

面向 CI/CD 的轻量代码幻觉检测原型：对比 **纯静态 / 纯动态 / 级联** 三种策略的耗时与检出率。

分类沿用 [CodeHalu](https://arxiv.org/abs/2405.00253)（mapping/naming/resource/logic），本仓库的贡献点是级联触发与时间预算，而不是重新发明分类。

## 当前状态

- 已克隆 `third_party/CodeHalu`（含 8 类 benchmark JSON）
- 黄金样本 `data/golden/samples.jsonl` 可立刻跑通三种策略
- CodeHalu 原始文件是「任务 + 正确解」，不是带幻觉标签的生成代码。预实验用 **正确解 + 类型注入** 构造正负例

## 环境

```powershell
cd e:\vscode_py\nlp
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
```

## 跑通预实验

```powershell
# 单元测试
python -m pytest -q

# 黄金样本（约 10 条，几十秒内）
python experiments\run_pre_experiment.py --timeout 1.0

# 从 CodeHalu 注入一批任务级样本后再跑
python scripts\prepare_data.py --per-type 8
python experiments\run_pre_experiment.py --timeout 1.0 --injected
```

结果写到 `results/preexp_summary.json` 和 `results/preexp_rows.csv`。

预算网格（主实验雏形）：

```powershell
python experiments\run_budget_sweep.py --injected
```

默认扫描预算 `50ms / 200ms / 1s / 5s` 和级联阈值 `high=0.6/0.7/0.8/0.9`，汇总表在 `results/budget_sweep.csv`。

## 级联规则（第一版）

- 静态分数 ≥ `high`（默认 0.8）：直接判幻觉，不进沙箱
- 有测试或期望输出：用剩余预算跑沙箱
- 无测试且分数 ≤ 0.2：直接放行
- 未知 import、`open()` 无 with 等只作为**不确定信号**（分数 < 0.6），必须进沙箱，避免把合法第三方库直接判死

逻辑类错误（例如 `+` 写成 `-`）静态通常抓不到，这是级联相对纯静态的增益来源。
