# Code Guardian

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue.svg)](https://www.python.org/)
[![Repository](https://img.shields.io/badge/GitHub-Code--Guardians-181717?logo=github)](https://github.com/papapashanhu/Code-Guardians)

面向 CI/CD 的 AI 生成代码幻觉检测原型，研究**静态分析**与**动态执行**如何以可验证、可控成本的方式级联。

English summary: Code Guardian separates static evidence into independently decisive signals and routing-only signals, then uses isolated sandbox execution for defects that cannot be proven from source structure alone. 本项目不把“看起来可疑”直接等同于“代码有错”。

> **结论摘要**：在真实 LLM 候选集上，静态层几乎零假阳性，但只能覆盖 12.82% 的幻觉；最终级联在 800 条分层子集上达到 P/R/F1 = 1.000，沙箱调用率 0.9700。动态执行证据仍是主判据。完整分析与负面结果见仓库中的论文和最终报告。

## 项目材料

- [`Code_Guardian_论文.docx`](Code_Guardian_论文.docx)：论文正文，包含方法、实验、讨论与复现附录
- [`code_guardian_final_report.pdf`](code_guardian_final_report.pdf)：项目成果报告
- [`HANDOVER.md`](HANDOVER.md)：开发历程、实验记录与问题修复清单
- [`PROJECT_INTRO.md`](PROJECT_INTRO.md)：面向非专业读者的项目介绍

## 核心方法

系统按成本递增分为五层：

1. **语法门**：解析失败直接定罪；解析成功则弃权。
2. **静态分析**：基于 AST 与 Python `symtable` 检查定义、语法和可见结构错误，只接受高置信证据。
3. **环境解析**：用 `importlib.util.find_spec()` 检查模块与接口可用性；不能把真实第三方库误判为幻觉。
4. **一致性路由**：仅决定验证路径和预算，不参与定罪。
5. **分级沙箱与批量执行**：每样本独立进程、每用例独立命名空间，支持失败早停、超时诊断、资源限制和预算控制。

关键正确性约束：

- 多个样本不能共享进程，否则递归上限、`atexit`、猴子补丁等进程级状态会污染判定。
- 多个用例不能共享命名空间，否则同一代码在不同用例下会产生互相影响的判定。
- 超时不等于幻觉；需通过放宽预算重跑区分“代码卡死”和“环境过慢”，后者记为 `inconclusive`。

## 数据集

| 数据集 | 规模 | 用途 |
|---|---:|---|
| 真实 LLM 候选集 | 4458 条，含 671 条幻觉 | 主评测集 |
| 人工注入并校验集 | 130 条 | 对照与因果分析 |
| Golden 样本 | 10 条 | 冒烟测试 |

真实样本标签由执行结果推导。打标和评测必须使用同一套 stdio 重写与 oracle，否则会产生大量假阳性。

## 主要结果

### 真实 LLM 全量静态复核

| 策略 | Precision | Recall | 沙箱率 | 说明 |
|---|---:|---:|---:|---|
| 静态层合计 | 1.0000 | 0.1282 | 0% | 定罪 86/671 个幻觉，0 个干净样本误判 |

分层贡献存在重叠：`environment` 24、`syntax_gate` 48、`analyzer` 63。

### 最终 v3 级联：800 条分层真实子集

| 策略 | Precision | Recall | F1 | 沙箱率 | 无法判定 |
|---|---:|---:|---:|---:|---:|
| dynamic | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 0 |
| cascade v3 | 1.0000 | 1.0000 | 1.0000 | 0.9700 | 0 |

归因计数：`syntax_decisive` 15、`static_decisive` 3、`env_decisive` 6、`graded_sandbox` 776。级联对完全判定是必要的，但主要收益是少量免执行样本和更清晰的责任归因，而非大幅降低沙箱调用。

### 注入集与真实集的差异

注入集静态召回为 0.5077，真实集早期对照口径为 0.0939，相差约 5.4 倍。原因是人工缺陷偏向静态可判定形态，而真实幻觉中 `logic_deviation` 占 76.9%，只有执行测试能够稳定发现。

预算前沿同样受静态可见性支配：注入集约 70% 沙箱预算即可追平基线，真实集需 98.59%；同一数据集内部的 visible/blind 切分进一步确认，静态信号对 blind 半区没有排序能力。

## 目录结构

```text
src/          静态分析、环境解析、沙箱、批量执行、级联与一致性模块
scripts/      数据准备、打标、审计、复核和消融脚本
experiments/  主实验、预算前沿、Pareto 与因果检验
tests/        单元与回归测试
docs/         进度汇报
data/golden/  随仓库发布的 Golden 冒烟样本
third_party/  CodeHalu 官方评估逻辑；benchmark 大数据文件不入库
```

完整实验输入位于未被 Git 跟踪的 `data/processed/`，结果位于 `results/`。虚拟环境和缓存也已排除。论文、报告及 Golden 样本随仓库发布。

## 环境

推荐 Python 3.12；其他 Python 3.10+ 版本原则上可用，但资源限制与 `symtable` 行为可能存在差异。

```powershell
git clone git@github.com:papapashanhu/Code-Guardians.git
cd Code-Guardians
python -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

运行时只依赖 `pytest`（用于验证）。生成 Word 论文还需安装 `python-docx`，生成 PDF 报告还需安装 `matplotlib`；这两个脚本属于文档生成工具，不是检测器运行依赖。

CodeHalu 的 benchmark JSON 体积约 320 MB，不随仓库发布。若 `third_party/CodeHalu/benchmarks` 缺失：

```powershell
python scripts\download_data.py
```

## 快速验证

以下检查只需要仓库内已有的 Golden 样本，不依赖 320 MB benchmark：

```powershell
python scripts\check_payload_safe.py --scan-all
python -m pytest tests\ -q
python scripts\check_golden.py
python scripts\check_timeout_diagnosis.py
```

与真实标签一致性的复核需要本地 `data/processed/realllm_labeled.jsonl`（该文件不随仓库发布）：

```powershell
python scripts\check_label_runner_agreement.py --input data\processed\realllm_labeled.jsonl --limit 300 --workers 12
```

若完整测试在当前机器挂起，可分批运行 `tests\test_static.py`、`tests\test_syntax_gate.py`、`tests\test_env_resolve.py` 和 `tests\test_cascade_v3.py`。

## 复现实验

下列 `data/processed/` 输入文件不随仓库发布；完整结果需要准备数据和 benchmark 后复现。论文与结果表可直接用于核对报告数字：

```text
data/processed/preexp_verified.jsonl
data/processed/realllm_labeled.jsonl
data/processed/realllm_subset.jsonl
data/processed/realllm_candidates_cases.json
```

主实验：

```powershell
python experiments\run_dataset_comparison.py --timeout 5.0 --workers 12
python experiments\run_pre_experiment.py --dataset data\processed\realllm_labeled.jsonl --timeout 5.0 --workers 12
python -u scripts\evaluate_cascade_v2.py --dataset data\processed\realllm_subset.jsonl --workers 6 --timeout 6 --strategies static,dynamic,cascade,cascade_v2,cascade_v3 --out data\processed\eval_cascade_v3.json
```

全量静态召回复核：

```powershell
python scripts\measure_static_recall_full.py --input data\processed\realllm_labeled.jsonl
```

预期结果为 `samples=4458`、`defects=671`、`convicted defects=86`、`convicted clean=0`、`precision=1.0000`、`recall(union)=0.1282`。

预算前沿与因果检验：

```powershell
python experiments\run_budget_frontier.py
python experiments\explain_frontier_shape.py
python experiments\test_frontier_explanation.py
```

结果文件位于 `results/budget_frontier_*.{csv,json,svg}`、`results/frontier_explanation.json` 和 `results/frontier_split_test*.json`。

可选重建真实标签（耗时较长）：

```powershell
python scripts\prepare_realllm_dataset.py --max-candidates 12
python scripts\label_realllm.py `
  --input data\processed\realllm_candidates.jsonl `
  --cases data\processed\realllm_candidates_cases.json `
  --output data\processed\realllm_labeled.jsonl `
  --timeout 5.0 --max-cases 3 --workers 12
```

## 口径说明

历史实验使用了不同数据规模和 runner 版本，数字不可逐格混用：

- 早期真实全量口径为 4468 条（含 golden），静态 recall 0.146，级联沙箱率存在 97.25% / 98.05% 两种阶段记录。
- 全量静态层复核为 4458 条，union recall 0.1282。
- 最终 v3 级联数字来自 800 条分层子集，沙箱率 0.9700。
- 注入集与真实集对照使用早期数据集比较口径，静态 recall 分别为 0.5077 与 0.0939。

正式引用时优先使用论文表格及对应结果 JSON/CSV，不要从旧实验脚本或旧版 README 中取数。

## 局限

- 沙箱尚未实现完整的文件系统与网络隔离，不应直接执行不受信任的真实世界代码。
- 目前主要覆盖 Python，且结论对其他语言和 Python 版本的外效度有限。
- `logic_deviation` 在真实幻觉中占绝大多数；没有可靠的规格或测试时，检测器无法凭静态结构判定输出是否正确。
- 静态免责不可用；降低预算只会增加漏检，缺乏预测晚期失败的路由信号。

## 引用与贡献

如果本项目对你的研究有帮助，请引用仓库中的 [`Code_Guardian_论文.docx`](Code_Guardian_论文.docx)，并注明具体实验结果所依据的论文表格或 `results/` 文件。欢迎通过 GitHub Issues 报告复现问题、实验口径差异或安全边界问题。
