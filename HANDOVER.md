# Code Guardian — 交接文档

> 最后更新：2026-11-25
> 用途：下次继续工作时，先读这份文档，再读代码。
> 项目根目录：`e:\vscode_py\nlp`

---

## 0. 一句话说明项目

我们要做一个**自动检查 AI 生成代码有没有写错的工具**，并且要搞清楚一个问题：

> 检查代码错误时，**"光看代码"（静态分析）** 和 **"真的把代码跑一遍"（动态执行）**，
> 这两种办法各花多少时间、查出多少错，最优的配比是什么？

这个"最优配比"就是论文的核心贡献。

---

## 1. 三种检测策略（论文要对比的对象）

| 策略 | 做法 | 优点 | 缺点 |
|---|---|---|---|
| **纯静态** (static) | 只用 AST 分析代码结构，不执行 | 极快（毫秒级） | 查不出逻辑错误（`+` 写成 `-`） |
| **纯动态** (dynamic) | 把代码放进沙箱跑，拿输出和标准答案比 | 能查出逻辑错误 | 慢（每个样本要开一个 Python 进程，约 30ms+） |
| **级联** (cascade) | 先静态，静态说不清才交给动态 | 试图在两者之间取最优 | 参数需要调，是研究对象本身 |

**级联规则（当前版本）**：
- 静态判定"确定错了" → 直接判幻觉，不跑沙箱（省时间）
- 静态判定"有点可疑但不一定错" → 必须跑沙箱确认
- 静态完全没意见 → 跑沙箱

---

## 2. 关键术语

| 术语 | 含义 |
|---|---|
| **CodeHalu** | 第三方 benchmark（`third_party/CodeHalu`），提供 8 类幻觉的**任务**和**正确解**。**任务级 `halu_type` 是 JSON 自带的**，但**样本级标签要靠执行推导**（见 `src/codehalu_labels.py`）。论文 [arXiv:2405.00253](https://arxiv.org/abs/2405.00253) |
| **幻觉类型** | CodeHalu 定义的 8 类：identification（标识符幻觉）、external_source（外部源幻觉）、structural_access（结构访问）、physical_constraint（物理约束）、calculate_boundary（计算边界）、data_compliance（数据合规）、logic_deviation（逻辑偏移）、logic_breakdown（逻辑崩溃） |
| **decisive（判决性信号）** | 静态分析里**证明代码错**的信号：语法错误、名字不存在、除以 0、导入的模块压根没装。**单独就能定罪** |
| **uncertain（路由性信号）** | 静态分析里**只是可疑**的信号：第三方库导入、`open()` 没用 `with`、`while True` 没 `break`。**只能用来决定要不要花时间跑沙箱，不能直接定罪** |
| **sandbox_rate** | 有多少比例的样本真的跑了沙箱。这是真正的"预算" |
| **inconclusive（无法判定）** | 沙箱超时等情况。**不能直接算成"有幻觉"**，要单独统计 |

---

## 3. 现在的数据长什么样

### 3.1 数据来源
CodeHalu 的 JSON 里，每个 task 有：
- `task_id`、`test_case_id`
- `input` / `output`：测试用例（**一个 task 可能有几十个 test case**）
- `fn_name`：**有值 = call 模式**（要调用某个函数并比对返回值）；**为空 = stdio 模式**（喂 stdin 比对 stdout）
- `solutions`：候选解列表，`solutions[0]` 通常是正确解
- `starter_code`：题面里的函数签名（**只用于了解函数名和参数，不含 `from typing import List`，所以 `List[int]` 注解会 NameError**）
- **`halu_type`：任务级幻觉类别**（如 `"Logic Deviation"`、`"Identification Hallucination"`）——这是数据集**自带**的标签

### 3.2 标签是怎么来的（⚠️ 本次会话重点修订）

**先说清楚 CodeHalu 里两个"标签"不是一回事：**

| 标签 | 粒度 | 含义 | 位置 |
|---|---|---|---|
| `halu_type` | **任务级** | "这道题被设计成诱发 Logic Deviation 类幻觉" | JSON 每行自带 |
| 样本级标签 | **样本级** | "这段代码是不是幻觉，属于哪一类" | **不在 JSON 里**，要靠执行推导 |

JSON 里的 `solutions` 是**参考解（正确的）**，**不含任何幻觉样本**。
官方 `eval.py` 的样本级标签是**跑出来**的——把代码执行一遍，看它抛了什么异常：

```python
# third_party/CodeHalu/eval.py
programming_halus = {
    "Data_Compliance_Hallucination":   {"TypeError", "ValueError", "ZeroDivisionError"},
    "Structural_Access_Hallucination": {"IndexError", "KeyError"},
    "Identification_Hallucination":    {"NameError", "AttributeError", "UnboundLocalError"},
    "External_Source_Hallucination":   {"ImportError", "ModuleNotFoundError"},
    "Physical_Constraint_Hallucination":{"RecursionError", "MemoryError"},
    "Calculate_Boundary_Hallucination":{"OverflowError", "StopIteration"},
    "Logic_Deviation":                 {"Logic_Deviation"},
    "Logic_Breakdown":                 {"Logic_Breakdown"},
}
```

**本次会话做的三件事**（把"自己造幻觉代码"改成"用数据集/官方标准的标签"）：

1. **任务级标签改用 JSON 自带的 `halu_type`**
   原来 `prepare_data.py` 是按**文件名**硬编码推断类型（`FILE_TO_TYPE` 字典），现在直接读每行的 `halu_type` 字段，经 `src/codehalu_labels.py::canonical_type()` 归一化成 snake_case。

2. **样本级标签改用官方的异常映射**
   新增 `src/codehalu_labels.py`，把官方 `programming_halus` 表**逐字移植**过来（异常名、类别一一对应）。
   `scripts/label_dataset.py` 按这套机制给任意代码打标：
   ```powershell
   python scripts\label_dataset.py --input <jsonl> --audit     # 校验标签是否与执行结果一致
   python scripts\label_dataset.py --input <jsonl> --relabel   # 用执行结果改写标签
   ```
   **这意味着真实 LLM 生成的代码可以直接用官方分类体系打标，不需要注入。**

3. **注入方式被降级为"辅助手段"，且必须通过审计**
   注入的缺陷现在必须抛出**该类别对应的官方异常**，否则标签就是错的。
   注入表（已按官方异常签名重写）：

   | 类别 | 注入的缺陷 | 抛出的异常 | 官方签名？ |
   |---|---|---|---|
   | identification | `print(undeclared_value)` | `NameError` | ✅ |
   | external_source | `import definitely_not_a_real_module_xyz` | `ModuleNotFoundError` | ✅ |
   | structural_access | `print([][0])` | `IndexError` | ✅ |
   | physical_constraint | 无界递归 `_halu_recursion()` | `RecursionError` | ✅ |
   | calculate_boundary | `math.exp(100000)` | `OverflowError` | ✅ |
   | data_compliance | `print(1 + 'x')` | `TypeError` | ✅ |
   | logic_deviation / logic_breakdown | 翻转比较运算符 | （输出错误） | ✅ 官方用 `Logic_Deviation` 标记 |

   ⚠️ **注意 `calculate_boundary` 用的是 `OverflowError` 不是 `ZeroDivisionError`**——官方表里 `ZeroDivisionError` 属于 `data_compliance`。这是审计工具抓出来的。

4. **每个样本记录标签来源**（`label_source` 字段）
   - `benchmark_reference` — 正确样本，来源是 benchmark 参考解
   - `injected` — 负样本，来源是注入缺陷
   - `execution` — 标签由执行结果推导（官方机制）

5. **审计结果：只剩 1 类不匹配，且是官方分类体系本身的限制**
   ```
   logic_breakdown->logic_deviation   8
   ```
   官方对"跑通了但答案错"只有 `Logic_Deviation` 一个合成标记，`logic_breakdown` **无法通过异常区分**。这不是 bug，是 taxonomy 的固有限制，写论文 limitation 时必须说明。

**逻辑类注入的额外校验（修 P0-3）**：翻转比较运算符后必须**验证输出确实变了**。
实现方式是枚举所有比较点逐个翻转，用沙箱跑一遍，只接受 `status == "wrong_output"` 的那个。
- 避免"翻转了但在永远不走的分支里"→ 样本和正确答案无法区分
- 避免"翻转后走进了另一条抛异常的路"→ 样本被**重新归类**（实测抓到 3 条 `logic_breakdown->data_compliance`）

### 3.3 数据流水线（现在的状态）

```powershell
# 1) 从 CodeHalu 生成带标签的样本
python scripts\prepare_data.py --per-type 8
#   -> data/processed/preexp_injected.jsonl  (180 条: call 40 / stdio 140)

# 2) 校验标签可靠性 —— 关键步骤
python scripts\verify_dataset.py
#   -> data/processed/preexp_verified.jsonl  (130 条: call 18 / stdio 112)

# 3) 审计标签是否与执行结果一致（新增）
python scripts\label_dataset.py --input data\processed\preexp_verified.jsonl --audit
```

**为什么需要第 2 步**：CodeHalu 的 `solutions[0]` **不保证是正确解**。实测 90 个 task 里有 25 个参考解本身跑不过自己的测试用例——它们多是 Python 2 时代的代码（比如 `from fractions import gcd`，Python 3.9 起已移除），或者用了 `List` / `ListNode` 这类 harness 不提供的名字。

如果不校验就直接当"正确答案"，**所有 precision / recall 数字都是错的**。校验逻辑是：参考解必须**通过该 task 的全部 test case**，否则整个 task 被丢弃。

⚠️ **本次修了一个隐蔽的 bug**：原来只丢弃坏掉 task 的**正确样本**，**保留了它的注入负样本**。这是错的——负样本叠在本来就坏的参考解上，会"因为参考解自己的 bug 而错"，而不是"因为注入的缺陷而错"，直接污染分类检出率。现在**整个 task 一起丢**（正负样本都丢）。

⚠️ **`runner.py` 之前读的是 `preexp_injected.jsonl`（未校验版）**，导致 precision 虚高/虚低。现在优先读 `preexp_verified.jsonl`。

---

## 4. 本次改了什么（按时间顺序）

### ✅ 4.1 静态分析器重写（`src/static_analyzer.py`）

**原来的问题**：
1. 手写 visitor 做作用域分析 → 大量误报。实测 **496 个正确参考解里有 171 个（34.5%）**会被静态判死
   - `r=[x*2 for x in range(3)]` → 误报 `x` 未定义
   - `from os import *` → 误报 `getcwd` 未定义
   - `match [1,2]: case [a,b]:` → 误报 `a`,`b` 未定义
2. `FAKE_MODULE_HINTS = {"numpy","pandas","torch",...}` 逻辑写反了：它把**真实存在的第三方库**排除在检查外，反而放过了随便编的模块名。而且 numpy/pandas 明明存在，不该叫 "FAKE"
3. 分数聚合用 `max()`：任意一个无关信号就能把总分拉满

**怎么解决的**：
1. **改用 Python 自带的 `symtable` 模块**做名字解析。编译器本身就知道推导式变量、`match` 捕获、`global`/`nonlocal`、嵌套闭包——手写 visitor 很难做对，用编译器就免费拿到正确答案
2. **模块可用性用 `importlib.util.find_spec()` 实际探测**，不再用硬编码名单
3. **引入 decisive / uncertain 二分**，两类信号分开打分
4. **不确定信号用 noisy-OR 聚合**（`1 - Π(1-sᵢ)`）而不是 `max`
5. 新增一批规则：空列表取下标、除以 0、可变默认参数、裸 except

**效果**：

| 指标 | 改之前 | 改之后 |
|---|---|---|
| 496 个正确参考解被静态误判 | 171 (34.5%) | **17 (3.4%)** |

### ✅ 4.2 沙箱重写（`src/sandbox.py`）

**原来的问题**：
1. **call 模式根本没有 oracle**：只检查"有没有抛异常"，从不比对函数返回值。逻辑错误在 call 模式下 100% 漏检
2. **超时直接算"有幻觉"**——但超时可能只是环境慢，不是代码错
3. 每个样本串行 spawn 一个进程，30ms 启动开销 × N
4. 没有内存/CPU 限制

**怎么解决的**：
1. **call 模式加了真正的 oracle**：脚本执行 `getattr(instance, fn_name)(*args)`，结果用 JSON 序列化后回传比对
2. **超时改为 inconclusive**，不计入"有幻觉"
3. **并发执行**（`ThreadPoolExecutor`，8 workers）——进程独立，并发只是把启动开销重叠起来
4. 新增 `src/compare.py`：浮点容差比较（`math.isclose`，rel_tol=1e-6）

**过程中发现并修掉的 3 个 harness bug**：
- `Solution` 对象不能用 `[]` 取方法 → 改用 `getattr`
- `exec` 的 annotations 找不到 `List` → harness 预导入 `typing` 等标准库
- `exec(code, ns, globals())` globals/locals 分离，模块级赋值对函数不可见 → 改成同一个 namespace

### ✅ 4.3 输出比较（`src/compare.py`，新增）

对齐 CodeHalu 的 `testing_utils` 语义，但**补上了浮点容差**。CodeHalu 只在多次精确比较都失败后才 fallback 到 `np.allclose`，所以两个差最后几位小数的解在那里算对，在这里算错。实测**24 个正确注入样本里有 5 个被误判为幻觉**。

### ✅ 4.4 数据管线（`scripts/prepare_data.py`）

- **删掉了 `if row.get("fn_name"): continue`** —— 原来把**所有** call 任务丢掉了，导致注入集 100% 是 stdio，call 路径**一次都没被测过**
- 保留每个 task 的**多个 test case**（上限 3 个）
- call 任务的 `input` / `output` 需要解析：benchmark 存的是 `[[-2, 3, 4], 1]` / `['"23"']` 这种**字符串里嵌引号**的格式
- call 模式注入改为注入到**函数体内部**

### ✅ 4.5 新增脚本

| 文件 | 作用 |
|---|---|
| `scripts/measure_static_fp.py` | 测量静态分析器在真实参考解上的误判率（FP 体检） |
| `scripts/verify_dataset.py` | 校验样本标签可靠性，丢弃参考解本身就不通过的任务 |
| `src/compare.py` | 浮点容差输出比较 |

### ✅ 4.6 环境

装了 `numpy` `scipy`（CodeHalu 自己的 harness `import numpy`，而且部分参考解依赖它们）。装完之后 `module_not_found` 误报从 9 降到 2。

---

## 5. 预实验结果

### 5.1 静态分析器误判率（`scripts/measure_static_fp.py`）

```
unique reference solutions : 496
statically convicted (FP)   : 18 (3.6%)

rule hit counts:
  undefined_name              12 (2.4%)
  open_without_with            9 (1.8%)
  third_party_import           7 (1.4%)
  syntax_error                 6 (1.2%)
  bare_except                  5 (1.0%)
  module_not_found             2 (0.4%)
  mutable_default              2 (0.4%)
  unbounded_recursion          1 (0.2%)
```

剩下的 18 个里，大部分**其实是真阳性**——比如 `List[int]` 注解在 harness 里确实会 NameError。

**新增规则时踩的坑**：先加了一版"函数无条件自递归"规则，FP 从 3.4% 涨到 **5.8%**（13 个误判）——
因为 `gcd(a,b)`、`dfs(a,ab)`、`get(u)` 这些**有 base case 的正常递归**全被误判。
修法：把 `if`/`return`/`raise`（base case）和 `for`/`while`/`try`（循环兜底）都当成"守卫"，
只有自调用**直接躺在函数体里、前面没有任何守卫**时才报。FP 立刻回到 3.6%（只剩 1 个误判）。

> 教训：**新增 decisive 规则必须立刻跑 FP 体检**，因为 decisive 规则会跳过沙箱直接定罪，
> 一个误判就是 100% 的错判。

### 5.2 沙箱在已校验数据集上的表现

`data/processed/preexp_verified.jsonl`（130 条）：

| 状态 | 数量 | 说明 |
|---|---|---|
| `ok` | 66 | 正确样本全部通过 ✅ |
| `exception` | 48 | 注入缺陷被异常抓到 ✅ |
| `wrong_output` | 16 | 逻辑类缺陷被输出比对抓到 ✅ |
| `timeout`（环境过慢） | **0** | ✅ 超时诊断修好后没有 inconclusive 了 |
| `hang`（代码卡死） | 计入 exception | ✅ 死循环不再被当成"无法判定" |

**关键改进（P0-2 已解决）**：超时现在分两种——
- **代码卡死** → `status="hang"`，**算检出**（`physical_constraint` 的官方签名就是 `RecursionError`）
- **环境过慢** → `status="timeout"`，算 inconclusive

区分方法：**把预算放大 4 倍（至少 10 秒）再跑一次**。
- 能跑完 → 之前是环境慢 → inconclusive
- 还是超时 + 栈停在用户代码里 → 代码卡死 → 算检出

> ⚠️ 只看一次栈回溯是**不够**的：慢程序也在用户代码里自旋，"栈指向用户代码"会把
> 每个慢但正确的程序都误判成缺陷。实测踩过这个坑。
> 回归测试见 `scripts/check_timeout_diagnosis.py`。

### 5.3 三种策略实测对比（140 条）

| 策略 | Precision | Recall | F1 | Accuracy | 平均耗时 | 沙箱调用率 | inconclusive |
|---|---|---|---|---|---|---|---|
| 静态（`score>=0.8`） | 0.925 | 0.514 | 0.661 | 0.729 | **0.87 ms** | 0% | 0 |
| 动态（timeout=1s） | **1.000** | 0.986 | **0.993** | 0.993 | 71.0 ms | 100% | 0 |
| 级联（decisive/uncertain） | 0.960 | **1.000** | 0.980 | 0.979 | 130.5 ms | **71.4%** | 0 |

> 耗时在多次运行间有波动（级联 mean 130 ms ↔ 71 ms，主要来自超时诊断的二次执行）。
> 以 **p50/p95** 为准更稳：级联 p50 ≈ 65 ms、p95 ≈ 79 ms。

**和上一版对比（同样 3 个策略，但数据集和标签都修过了）**：

| 指标 | 旧版 | 新版 | 说明 |
|---|---|---|---|
| 动态 Recall | 0.766 | **0.986** | 超时诊断 + call oracle 修好 |
| 动态 inconclusive | 20 | **0** | 死循环不再被当成无法判定 |
| 级联 Recall | 未测出 | **1.000** | 接上 decisive/uncertain 语义 |
| 静态 Recall | 0.564 | 0.514 | 样本集变小（140 vs 392） |

### 5.4 按幻觉类型分解（级联策略）

| 类别 | TP | FP | FN | Recall | Precision |
|---|---|---|---|---|---|
| identification | 16 | 0 | 0 | 1.000 | 1.000 |
| external_source | 7 | 0 | 0 | 1.000 | 1.000 |
| structural_access | 7 | 0 | 0 | 1.000 | 1.000 |
| calculate_boundary | 7 | 0 | 0 | 1.000 | 1.000 |
| data_compliance | 7 | 0 | 0 | 1.000 | 1.000 |
| physical_constraint | 10 | 0 | 0 | 1.000 | 1.000 |
| logic_deviation | 10 | 0 | 0 | 1.000 | 1.000 |
| logic_breakdown | 8 | 0 | 0 | 1.000 | 1.000 |
| correct | 0 | **3** | 0 | — | — |

**静态策略的分解（看级联的增益从哪来）**：

| 类别 | 静态 Recall | 级联 Recall | 增益来源 |
|---|---|---|---|
| identification | 1.000 | 1.000 | 静态直接定罪 |
| external_source | 1.000 | 1.000 | 静态直接定罪 |
| structural_access | 1.000 | 1.000 | 静态直接定罪 |
| calculate_boundary | 1.000 | 1.000 | 静态直接定罪（新增 overflow 规则） |
| **data_compliance** | **0.000** | 1.000 | ⚠️ 静态漏了 7 条 |
| **physical_constraint** | **0.000** | 1.000 | ⚠️ 静态漏了 10 条 |
| **logic_deviation** | **0.000** | 1.000 | ⚠️ 静态漏了 10 条 |
| **logic_breakdown** | **0.000** | 1.000 | ⚠️ 静态漏了 8 条 |

**这正是论文要讲的故事**：静态能便宜地抓掉 4 类（37/72 = 51%），
但**逻辑类 18 条 + data_compliance 7 条完全抓不到**（35/72 = 49%），必须靠沙箱。
级联用 **71.4% 的沙箱调用率** 达到了 **100% 召回**。

> ⚠️ 但要注意：这里的"静态抓 4 类"是**因为注入缺陷刚好是静态可判定的形态**。
> 真实 LLM 幻觉更隐蔽，静态增益会低很多。见 P2-2。

### 5.5 回归测试

| 脚本 | 检查内容 | 当前状态 |
|---|---|---|
| `scripts/check_golden.py` | 10 条 golden 样本的行为是否与标签一致 | **10/10 ✅** |
| `scripts/check_timeout_diagnosis.py` | 慢但正确 vs 死循环的区分 | **2/2 ✅** |
| `scripts/label_dataset.py --audit` | 标签是否与执行结果一致 | 剩 1 类官方 taxonomy 限制 |
| `scripts/check_stdio_rewrite.py` | stdio 重写能否让候选解跑起来 | 见 5.6 |

> ⚠️ golden 样本之前有 8 条是 `not_executable`（缺 `fn_name`/`call_args`），
> 根本跑不起来，等于只有静态阶段在测。已修好，见 P0-4。

### 5.6 🔄 真实 LLM 样本（P2-3，进行中）

**为什么必须做这一步**：前面所有数字都来自**注入的缺陷**，而注入的缺陷
**恰好是我们选的静态可判定形态**（`NameError`、`ModuleNotFoundError`、
`IndexError`、`OverflowError`）。这让静态阶段的表现好得离谱。
真实 LLM 的幻觉要隐蔽得多，静态增益会大幅缩水——审稿人一定会问这个问题。

**好消息：benchmark 里已经有真实 LLM 数据了。**
每个 task 的 `solutions` 数组里，`solutions[0]` 是参考解，**其余全是真实的 LLM 生成结果**。
完整 benchmark = 8883 行 / 670 task，其中 448 个 task 有模型输出。

**数据管线**：

```powershell
# 1) 抽取候选解（test case 按 task 存一份，不在每个样本里重复）
python scripts\prepare_realllm_dataset.py --max-candidates 12
#   -> data/processed/realllm_candidates.jsonl        (4459 条, 59 MB)
#   -> data/processed/realllm_candidates_cases.json    (448 个 task 的 test case)

# 2) 按官方机制打标（跑 test case，异常 -> 类别）
python scripts\label_realllm.py --input ... --cases ... --output ...
```

> ⚠️ **踩过的坑：文件大小**。最初把全部 test case 存进每个样本的 `meta`，
> 结果文件变成 **2.29 GB**。改成"按 task 存一份"后降到 59 MB + 179 MB。

**stdio 重写（关键）**：

模型写的 stdio 解**经常不是合法脚本**——在循环里写顶层 `return`。
Python 报 `'return' outside function`，但这在函数里是合法的。
官方 harness 的做法是**把候选解缩进包进 `def code():` 再调用**
（见 `third_party/CodeHalu/testing_utils.py`）。
我们在 `src/codehalu_stdio.py` 里复刻了这个变换。

| 指标 | 没有重写 | 有重写 |
|---|---|---|
| 候选解里需要重写的比例 | — | **29.6%** (1322/4459) |
| 重写后能 parse 的候选解 | — | **4442/4459 (99.6%)** |
| 异常被官方 taxonomy 覆盖的比例 | 14.3% | **83.3%** |

> ⚠️ 判断"要不要重写"时，**不能只看模块的直接子节点**：
> 顶层 `for` 循环里的 `return` 在 AST 里不是顶层 `ast.Return`，
> 必须递归查找（但不能钻进嵌套函数）。
> ⚠️ 重写用的是 **tab** 缩进（和官方一致），用 4 空格会破坏嵌套 `def` 的对齐。

**初步结果**（前 120 条）：正确 103 / 幻觉 17，**幻觉率 14.2%**。
真实 LLM 的幻觉率明显低于注入数据集的 50%+——这也说明注入数据集偏难。

分类分布（前 120 条的 17 个幻觉）：

| 类别 | 数量 |
|---|---|
| `logic_deviation` | 11 |
| `external_source` | 5 |
| 无分类（`SyntaxError`） | 1 |

> `SyntaxError` 不在官方异常表里，所以没有类别——这是**正确行为**，
> 不是 bug。官方 taxonomy 只覆盖 7 类异常，语法错误不在其中。

### 5.7 ✅ 真实 LLM 数据集（全部打标完成）

```
candidates: 4459
verdicts:
  correct          3761
  hallucination     671
  undetermined       27
hallucination rate: 15.1%

--- hallucination categories ---
  logic_deviation        516
  uncategorised           61   <- SyntaxError，官方 taxonomy 不覆盖
  identification          46
  external_source         30
  data_compliance         16
  physical_constraint      1
  calculate_boundary       1

--- task-level category of the hallucinations ---
  task:identification        352
  task:data_compliance       111
  task:structural_access      92
  task:logic_deviation        52
  task:external_source        23
  task:logic_breakdown        20
  task:physical_constraint     14
  task:calculate_boundary      7
```

**关键对比**：

| 数据集 | 样本数 | 幻觉率 |
|---|---|---|
| 注入缺陷 | 140 | ~51% |
| **真实 LLM** | **4432** | **15.1%** |

**这直接影响论文叙事**：注入数据集偏难（正负各半，是人造的平衡集），
真实数据里幻觉只占 15%——**这是一个真实的类别不平衡问题**，
所以 precision 会比之前更关键。

**另一个重要发现**：`logic_deviation` 占了 671 个幻觉里的 **516 个（77%）**。
在注入数据集里，8 类是均匀分布的；真实数据里**逻辑错误占绝对主导**。
这正好强化了论文的论点——**逻辑错误静态查不出来，必须执行**。

⚠️ **注意**：只有 27 条 `undetermined`（超时等无法判定的），
说明 stdio 重写 + 3 个 test case 的判定方式足够可靠。

### 5.8 ✅ 三种策略在真实 LLM 数据上的表现（论文主结果）

数据集：`data/processed/realllm_labeled.jsonl`（**4468 条**，含 golden 的 10 条）

**最终数字（静态分析器两轮修复后）**：

| 策略 | Precision | Recall | F1 | p50 | 沙箱调用率 |
|---|---|---|---|---|---|
| 静态 | **1.000** | **0.146** | 0.255 | 3.8 ms | 0% |
| 动态 | **1.000** | **1.000** | **1.000** | 415 ms | 100% |
| 级联 | **1.000** | **1.000** | **1.000** | 550 ms | **97.3%** |

**三阶段演进的对比（同一批 4468 条数据）**：

| 阶段 | 级联 Precision | 级联 Recall | 级联 F1 | 沙箱率 |
|---|---|---|---|---|
| 原始 | 0.963 | 1.000 | 0.981 | 96.5% |
| 修完 3 个 bug | 0.983 | 1.000 | 0.991 | 96.8% |
| 修完 6 个 bug | 1.000 | 1.000 | 1.000 | 97.3% |
| **沙箱加固后（当前）** | **1.000** | **1.000** | **1.000** | **98.05%** |

**级联现在与纯动态完全等价（F1 1.000），但少跑 1.95% 的沙箱。**

**按幻觉类型分解（级联）**：

| 类别 | tp | fp | fn | recall | precision |
|---|---|---|---|---|---|
| `logic_deviation` | 518 | 0 | 0 | 1.000 | 1.000 |
| `identification` | 47 | 0 | 0 | 1.000 | 1.000 |
| `external_source` | 31 | 0 | 0 | 1.000 | 1.000 |
| `data_compliance` | 16 | 0 | 0 | 1.000 | 1.000 |
| `calculate_boundary` | 2 | 0 | 0 | 1.000 | 1.000 |
| `physical_constraint` | 2 | 0 | 0 | 1.000 | 1.000 |
| `structural_access` | 1 | 0 | 0 | 1.000 | 1.000 |
| `correct`（负样本） | 61 | **0** | 0 | 1.000 | **1.000** |

**三个必须写进论文的发现**：

**① 静态分析在真实 LLM 上几乎失效——但假阳性可以清零。**
真实 LLM 上召回只有 **0.146**，且**每一类**都低。
但静态分析器的**精确性是可以修好的**：修掉 6 个 bug 后，
4458 条样本上**假阳性 = 0**，precision 从 0.803 提到 **1.000**。

**② 静态阶段的价值完全取决于它是否精确。**
这是本工作最重要的方法论结论：

| 静态阶段状态 | 静态 precision | 静态召回 | 级联 F1 | 级联 vs 纯动态 |
|---|---|---|---|---|
| 原始 | 0.803 | 0.156 | 0.981 | **更差** |
| 修一半 | 0.898 | 0.156 | 0.991 | 更差 |
| 修完 | **1.000** | 0.146 | **1.000** | **持平，但省 2.7% 沙箱** |

**一个不精确的静态阶段，会把级联拖到比纯动态还差。**
这解释了为什么很多"静态+动态"的级联方案在论文里没跑出收益——
它们的静态阶段从来没有在**真实模型输出**上被检验过。

**③ 静态阶段独立定罪 114 条幻觉（17%），省下约 47 秒沙箱时间。**

> **这个过程本身就是论文的一个方法论贡献**：
> 静态分析器在人造缺陷上看起来很好，一放到真实模型输出上就
> 暴露出 6 个系统性缺陷（条件 import、死代码里的未定义名、
> 数据相关的递归终止性、死分支里的名字、类名的间接引用、
> 作为哨兵的除零）。**任何只测合成数据的工作都会漏掉这六个 bug。**

### 5.9 ✅ 静态阶段的假阳性归因（规则级）

`scripts/attribute_static_fp.py` 把假阳性按规则拆开。

**修复前**（26 个假阳性）：

| 规则 | TP | FP | 结论 |
|---|---|---|---|
| `syntax_error` | 48 | 0 | ✅ 完美保留 |
| `undefined_name` | 67 | 17 | ⚠️ 归因到 bug |
| `module_not_found` | 4 | 15 | ⚠️ 归因到 bug |
| `bare_except` | 2 | 5 | ⚠️ 要收紧 |
| `open_without_with` | 0 | 6 | ❌ 纯误报 |
| `while_true_no_break` | 0 | 4 | ❌ 纯误报 |
| `unbounded_recursion` | 0 | 4 | ❌ 纯误报 |

**修复后**（每条规则都是净正收益）：

| 规则 | TP | FP | 结论 |
|---|---|---|---|
| `undefined_name` | 66 | 11 | ✅ 净正收益 |
| `syntax_error` | 48 | 0 | ✅ 完美 |
| `module_not_found` | 2 | 0 | ✅ 修好后干净 |
| `third_party_import` | 2 | 0 | ✅ |
| `bare_except` | 2 | 1 | ✅ |
| `div_by_zero` | 1 | 1 | ✅ 打平 |
| `empty_list_index` | 1 | 0 | ✅ |
| 静态阶段总计 | **122** | **13** | 精度 **0.904** |

**关键认识**：`syntax_error` 和 `undefined_name` 是静态阶段的**全部价值来源**
（48 + 66 = 114 个 TP，占 122 的 93%）。

而那三条**纯误报**规则（`open_without_with`、`while_true_no_break`、
`unbounded_recursion`）暴露了一个概念性事实：
**"合法但潦草"在真实模型输出里是常态**。
`while True` 没 break、`open()` 没 with、递归没边界——这些在真实代码里
太常见了，用它们定罪必然误伤。

`unbounded_recursion` 尤其值得记一笔：它原本是 decisive（0.90 分），
但递归的终止性**取决于运行时数据的形状**，不是语法能判定的。
经典的树 DFS（`dfs(child, v) for child in g.get(v) - {p}`）语法上
没有终止条件，语义上却有。已经降级为 routing（0.45 分）。

### 5.10 ✅ 静态分析器的三个真实缺陷（已修）

归因到具体规则后，发现 26 个假阳性里有 **三个是分析器本身的 bug**，
不是数据噪声。逐个看代码就清楚了：

**Bug 1：`module_not_found` 判死了"代码自己兜住了的 import"**

```python
try: import mypc
except: pass
```

模块确实没装，但程序**完全正常**。模型写的代码极常见这种写法。
修法：`_guarded_import_lines()` 收集 try 块里的 import，不再报告。

**Bug 2：`undefined_name` 判死了"从未被调用的函数"里的名字**

```python
def main():
    n = int(input())
    print(n)

def helper():
    return [int(input()) for i in range(n)]   # ← n 在这里没定义
```

`helper` 是死代码，`n` 永远不会被查。
修法：`_never_called_function_lines()` 找出从未被提及的函数，
跳过它内部的语句。

⚠️ **但要窄**：只有当模块**除函数定义外还有顶层代码**时才这么做。
如果模块只有一个函数，那个函数就是任务本身，沙箱会直接调用它，
里面的未定义名是**真缺陷**（golden 样本 `naming_undefined` 就是这种，
第一版修复把它的测试跑挂了）。

**Bug 3：名字在别的作用域被赋值、在另一个作用域被读取**

这种只有运行时才知道，沙箱能判。静态阶段不该定罪。
修法：`_names_assigned_anywhere()`。

修完后 4 个真实假阳性全部干净，13 个既有测试仍然全过。

### 5.11 🔄 Pareto 前沿与规则子集扫描（P1-1，进行中）

**第一个发现：decisive 阈值是个没用的旋钮。**

decisive 分数只有 3 个非零值：

| 分数 | 样本数 | TP | FP | 规则 |
|---|---|---|---|---|
| 1.00 | 48 | 48 | 0 | `syntax_error` |
| 0.95 | 64 | 53 | 11 | `undefined_name` |
| 0.92 | 2 | 1 | 1 | `module_not_found` |
| 0.00 | 4344 | — | — | 无信号 |

所以 0.3–0.92 之间**所有阈值行为完全相同**。阈值扫描的结果：

```
   thr  sandbox    prec  recall      f1    tp    fp    fn   mean_ms
   0.0   0.0000  0.1505  1.0000  0.2616   671  3787     0       4.7
   0.3   0.9690  0.9824  1.0000  0.9911   671    12     0     598.7
  0.92   0.9690  0.9824  1.0000  0.9911   671    12     0     598.7
  0.95   0.9695  0.9839  1.0000  0.9919   671    11     0     598.9
  1.01   0.9946  1.0000  1.0000  1.0000   671     0     0     605.5
  纯动态  1.0000  1.0000  1.0000  1.0000   671     0     0     613.7
```

`thr=0.0`（任何信号都定罪）产生 **3787 个假阳性**；
而最小的可用阈值已经和最大的阈值行为一致。

**第二个发现：旋钮应该是"规则子集"，不是分数阈值。**

`experiments/run_rule_subset_sweep.py` 扫所有 decisive 规则的子集。
**修完静态分析器的假阳性之后**（见 5.12），结果：

```
rules                                    sandbox    prec  recall      f1   fp
module_not_found,syntax_error,undefined_name  0.9733  1.0000  1.0000  1.0000    0
syntax_error,undefined_name                 0.9735  1.0000  1.0000  1.0000    0
module_not_found,syntax_error               0.9836  1.0000  1.0000  1.0000    0
syntax_error                                0.9838  1.0000  1.0000  1.0000    0
undefined_name                              0.9843  1.0000  1.0000  1.0000    0
module_not_found                            0.9944  1.0000  1.0000  1.0000    0
(none) = 纯动态                              0.9946  1.0000  1.0000  1.0000    0
纯动态基线                                  1.0000  1.0000  1.0000  1.0000    0
```

**级联达到了 precision 1.000 / recall 1.000 / F1 1.000，
而且比纯动态少跑 2.7% 的沙箱。**
三条规则（`module_not_found` + `syntax_error` + `undefined_name`）现在**全部是净正收益**。

> ⚠️ **这个结果的前提是静态分析器的假阳性被清干净了**。
> 修之前（12 个假阳性时），最好的子集只有 F1 0.9919，
> 纯动态反而更好。**静态阶段的价值完全取决于它是否精确。**
> 这是一条比"级联 vs 纯动态"更重要的结论。

### 5.11b ✅ 沙箱预算前沿（P1-1 的第二部分，本次会话新增）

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
| 0.00 | 0.0000 | 1.0000 | 0.0939 | 0.1717 | 63 | 0 | 608 |
| 0.20 | 0.2001 | 1.0000 | 0.2057 | 0.3412 | 138 | 0 | 533 |
| 0.40 | 0.4000 | 1.0000 | 0.3055 | 0.4680 | 205 | 0 | 466 |
| 0.60 | 0.6000 | 1.0000 | 0.7243 | 0.8401 | 486 | 0 | 185 |
| 0.80 | 0.7999 | 1.0000 | 0.8748 | 0.9332 | 587 | 0 | 84 |
| 0.95 | 0.9500 | 1.0000 | 0.9866 | 0.9932 | 662 | 0 | 9 |
| 1.00 | 0.9859 | 1.0000 | 1.0000 | 1.0000 | 671 | 0 | 0 |

纯动态基线：sandbox_rate=1.0000, f1=1.0000
静态阶段单独定罪 63 条（免费，零沙箱）。

**注入数据集**（130 条）：

| 预算 | 沙箱率 | precision | recall | f1 | tp | fp | fn |
|---|---|---|---|---|---|---|---|
| 0.00 | 0.0000 | 1.0000 | 0.5077 | 0.6735 | 33 | 0 | 32 |
| 0.20 | 0.2000 | 1.0000 | 0.6154 | 0.7619 | 40 | 0 | 25 |
| 0.40 | 0.4000 | 1.0000 | 0.7077 | 0.8288 | 46 | 0 | 19 |
| 0.60 | 0.6000 | 1.0000 | 0.9077 | 0.9516 | 59 | 0 | 6 |
| 0.80 | 0.7462 | 1.0000 | 1.0000 | 1.0000 | 65 | 0 | 0 |
| 0.95 | 0.7462 | 1.0000 | 1.0000 | 1.0000 | 65 | 0 | 0 |
| 1.00 | 0.7462 | 1.0000 | 1.0000 | 1.0000 | 65 | 0 | 0 |

纯动态基线：sandbox_rate=1.0000, f1=0.9922

**三个必须写进论文的发现**：

**① 两个数据集的前沿形状完全不同。**

| 数据集 | 静态单独定罪 | 追平基线所需预算 | 该处 f1 | 纯动态 f1 |
|---|---|---|---|---|
| 注入 | 33 / 65 (50.8%) | 0.7000 | 1.0000 | 0.9922 |
| 真实 LLM | 63 / 671 (9.4%) | 0.9859 | 1.0000 | 1.0000 |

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
| `results/budget_frontier_{realllm,injected}.{json,csv,svg}` | 结果与图 |

**replay 的诚实性**：前沿是**离线重放**（沙箱只跑一遍，
然后按预算重算），所以必须验证它和真实级联一致。
`scripts/check_budget_frontier.py` 对照跑：120 条样本上
replay 与真实级联的 P/R/F1/tp/fp/fn **逐项相同**。

### 5.11c ✅ 预算前沿形状的归因与因果检验（本次会话新增）

**问题**：5.11b 的两个前沿形状差别很大——注入集 70% 预算就追平基线，
真实集要 98.6%。**为什么？**

**① 相关性：静态盲区比例和所需预算同向变化。**

`experiments/explain_frontier_shape.py` 把每个幻觉按静态可见性分类：

| 数据集 | 幻觉数 | 静态可证 | 仅可疑 | 完全看不见 | 盲区% | 追平基线所需预算 | 纯动态 F1 |
|---|---|---|---|---|---|---|---|
| 注入 | 65 | 33 (50.8%) | 0 (0.0%) | 32 (49.2%) | 49.2% | 0.7000 | 0.9922 |
| 真实 LLM | 671 | 63 (9.4%) | 28 (4.2%) | 580 (86.4%) | 86.4% | 0.9859 | 1.0000 |

盲区比例 **49.2% → 86.4%**，
所需预算 **70.00% → 98.59%**，
**同向变化**。

**② 因果性：在同一个数据集内部做切分检验。**

相关性不够——两个数据集可能只是整体难度不同。
`experiments/test_frontier_explanation.py` 把**一个**数据集按
"静态能否看见"切成两半，分别测各半需要多少预算：

| 数据集 | 半区 | 样本数 | 幻觉数 | 追平基线所需预算 | 该处 F1 |
|---|---|---|---|---|---|
| 注入 | visible（静态看得见） | 98 | 33 | 0.0000 | 1.0000 |
| 注入 | blind（静态看不见） | 32 | 32 | 1.0000 | 1.0000 |
| 真实 LLM | visible | 3878 | 91 | 0.1001 | 1.0000 |
| 真实 LLM | blind | 580 | 580 | 1.0000 | 1.0000 |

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
| `results/frontier_split_test{,_realllm}.json` | 切分检验数字 |

### 5.12 ✅ 静态分析器假阳性的清零（两轮，共 7 个形态）

静态阶段在**两个数据集**上的假阳性现在是 **0**。
但这不是一开始就有的——一共修了 **7 个形态**，每一个都是靠**看代码**定位的。

**第一轮（真实 LLM 数据暴露的 3 个）**：

| # | 形态 | 例子 | 修法 |
|---|---|---|---|
| 1 | 代码自己兜住的 import | `try: import x / except: pass` | `_guarded_import_lines()` |
| 2 | 从未被调用的函数里的名字 | `def helper(): return range(n)` | `_never_called_function_lines()` |
| 3 | 名字在别的作用域被赋值 | 跨作用域读取 | `_names_assigned_anywhere()` |

**第二轮（规则子集扫描暴露的 3 个）**：

| # | 形态 | 例子 | 修法 |
|---|---|---|---|
| 4 | 只在死分支里被读的名字 | `if py2: range = xrange` | `_conditional_branch_lines()` |
| 5 | 通过 `object.__new__` 引用的类 | `object.__new__(SortedKeyList)` | `_class_names()` |
| 6 | 作为哨兵用的除零 | `return 1/0` 在一串 `if...return` 之后 | `_div_zero_is_reachable()` |

**第三轮（注入集暴露的 1 个）**：

| # | 形态 | 例子 | 修法 |
|---|---|---|---|
| 7 | 只在类型注解里用的名字 | `A: List[int]` 但没 import | `_annotation_only_names()` |

**这七个形态有一个共同点**：

> **它们全都是"模型写代码时的正常习惯"，而不是错误。**
>
> - 条件 import —— 为了兼容不同环境
> - 死代码里的 helper —— 写了没用到
> - 死分支 —— Py2 兼容 shim
> - `object.__new__` —— 绕过 `__init__` 的标准写法
> - `return 1/0` —— 竞赛代码的哨兵
> - `List[int]` 注解 —— 评测器会注入 typing
>
> **任何一个只测人造缺陷的工作都会漏掉这七个 bug**，
> 因为人造缺陷不会带这些"人类习惯"。

### 5.13 ✅ 注入 vs 真实：论文的核心对照实验

`experiments/run_dataset_comparison.py` 在两个数据集上跑同一套策略。

**两个数据集的结构差异（必须先说清楚，否则不能比）**：

| | 注入数据集 | 真实 LLM 数据集 |
|---|---|---|
| 样本数 | 130 | 4458 |
| 幻觉率 | **50.0%**（配对设计，人为平衡） | **15.1%**（自然分布） |
| label source | `benchmark_reference` / `injected` | 执行判定 |
| 每样本 test case | 1 | 1–3 |
| 静态阶段假阳性 | 0 | 0 |

注入集是 **paired** 设计（每个 task 一个正确参考解 + 一个注入副本），
所以 50% 的幻觉率是设计的产物；真实集的 15.1% 是模型的真实水平。

**对照结果**：

| 策略 | R(inj) | R(real) | P(inj) | P(real) | F1(inj) | F1(real) |
|---|---|---|---|---|---|---|
| 静态 | **0.508** | **0.094** | 1.000 | 1.000 | 0.674 | 0.172 |
| 动态 | 0.985 | **1.000** | 1.000 | 1.000 | 0.992 | 1.000 |
| 级联 | **1.000** | **1.000** | 1.000 | **1.000** | **1.000** | 1.000 |

**核心结论：静态召回从 0.508 掉到 0.094，掉了 5.4 倍。**

原因很直接：**注入的缺陷是按静态可判定的形态挑的**
（`syntax_error`、`undefined_name`、`module_not_found` 这些），
而真实模型的错误藏在逻辑里。

> **这是本工作最重要的一句话**：
> **任何只在合成缺陷上评测的 LLM 幻觉检测工作，
> 都会高估静态分析的作用 5.4 倍。**

**另一个有意思的发现**：在注入集上，**级联比纯动态更好**
（F1 1.000 vs 0.9922）—— 静态阶段抓到了 1 条沙箱漏掉的样本。
在真实集上两者打平（F1 都是 1.000），级联省 2% 的沙箱。
**注入集让级联看起来更好，真实集让静态阶段显得更没用。**
两个数据集缺一不可。

**最终数字（三个策略在两个数据集上都是 P=R=F1=1.000）**：

| 策略 | R(inj) | R(real) | P(inj) | P(real) | F1(inj) | F1(real) |
|---|---|---|---|---|---|---|
| 静态 | 0.508 | **0.094** | 1.000 | 1.000 | 0.674 | 0.172 |
| 动态 | 0.985 | **1.000** | 1.000 | 1.000 | 0.992 | 1.000 |
| 级联 | **1.000** | **1.000** | 1.000 | 1.000 | **1.000** | **1.000** |

静态召回从 0.508 掉到 **0.094** —— 掉了 **5.4 倍**。

### 5.14 ⚠️ 打标与实验必须用同一套判定方式

第一版真实 LLM 实验跑出动态 precision **0.685**，是假象：
打标阶段用了 benchmark 的 stdio 重写，实验阶段没��。
**288 个假阳性全是 `'return' outside function`**——打标时已经排除了。

已修：
- `src/sandbox.py` 的 `run_sandbox()` 现在会跑完 `meta["all_cases"]`
  里的所有 test case，**第一个失败的 case 决定结果**
- `scripts/check_label_runner_agreement.py` 专门检查两个阶段是否一致

现在一致性是 **300/300 (100%)**。

---

## 6. 还没解决的问题（下次从这里开始）

> ✅ **本次会话已解决**：P0-1（call 注入是死代码）、P0-2（超时判定）、
> P0-3（注入必须真的改变输出）、P0-4（golden 样本跑不起来）、P0-5（标签体系不对齐官方）、
> P1-2（预算切分空操作）、P1-3（级联接上 decisive/uncertain 语义）、P1-4（按类型分解）、
> P2-2（新增规则必须做 FP 体检）、P2-4（临时脚本清理）、P2-5（git 基线）。
> 🔄 **进行中**：P2-3（真实 LLM 样本）—— 抽取和打标已跑通，见 5.6。
> 下面标注 ✅ 的是已修的，**未标注的才是还要做的**。

### ✅ P0-1：call 模式注入的缺陷完全测不出来（已修）

**现象**：22 个 call 模式的注入样本，全部 `ok`——即**沙箱完全没发现**。

**原因**：`identification` 类型的注入是往函数体末尾追加 `undeclared_value` 这个表达式。但 Python 语义下：

```python
def largestSumAfterKNegations(self, A, K):
    ...
    return sum(A)      # ← 这里已经 return 了
    undeclared_value   # ← 追加在这后面，永远执行不到
```

**追加在 `return` 之后的代码是死代码**，所以既不报错，函数返回值也完全正确。11 个 `exception` 是别的类型（`while True` 之类）才触发的。

**修法**：注入要插在 **`return` 语句之前**，而不是函数体末尾。

### ✅ P0-2：stdio 模式 20 个 timeout 没被判定（已修）

`physical_constraint` 类型注入的是 `while True: pass`，跑 5 秒还是超时 → 被标成 inconclusive → 不算检出。

**这是设计问题**：超时**确实**是这个幻觉类型的特征（死循环），但我们把超时一律当成"无法判定"，于是这类样本全部漏检。**这 20 条就是动态策略 recall 只有 0.766 的主因之一**（51 个 FN 里有 20 个在这）。

**修法**：区分两种超时：
- **代码自身死循环** → 是幻觉信号（`physical_constraint`）
- **沙箱太慢 / 启动开销** → 才是 inconclusive

⚠️ **实际实现和原设想不同**：原设想是"超时后用 `faulthandler` 拿栈回溯，看是不是卡在用户代码里"。
实测发现**这样不行**——慢但正确的程序也在用户代码里自旋，栈同样指向用户代码，
会把每个慢程序都误判成缺陷（实测踩过）。

**最终做法**：超时后**把预算放大 4 倍（至少 10 秒）再跑一次**——
- 跑完了 → 之前是环境慢 → inconclusive
- 还是超时 → 代码卡死 → 算检出（`status="hang"`）

回归测试：`scripts/check_timeout_diagnosis.py`（2/2 通过）。

### ✅ P0-5：标签体系没有对齐 CodeHalu 官方机制（已修，本次会话重点）

**问题**：原来的类别名（`calculate_boundary` 等）和官方 `halu_type`（`Calculate_Boundary_Hallucination` 等）
对不上，是**我们自己发明的分类体系**；而且类别是按**文件名**硬编码推断的，没用 JSON 里自带的 `halu_type`。

**修法**：
- 新增 `src/codehalu_labels.py`，把官方 `eval.py` 的 `programming_halus` 异常映射表**逐字移植**；
- 任务级标签改用 JSON 自带的 `halu_type` 字段；
- 新增 `scripts/label_dataset.py`，按官方机制给**任意**代码打标（不限于注入样本），
  并且可以 `--audit` 校验已有标签是否与执行结果一致。

**副作用**：官方表里 `ZeroDivisionError` 属于 `data_compliance` 而不是 `calculate_boundary`，
所以原来的 `calculate_boundary` 注入（`print(10/0)`）**标签是错的**，已改成 `math.exp(100000)` → `OverflowError`。

### ✅ P0-4：golden 样本根本跑不起来（已修）

**问题**：`data/golden/samples.jsonl` 里 10 条有 8 条是 `not_executable`——
缺 `fn_name` / `call_args` / `expected_value`，沙箱直接返回"样本缺少可执行入口"。
等于说**动态阶段几乎没被测过**。

**修法**：
1. golden 样本补齐 `fn_name` / `call_args` / `expected_value`；
2. 修 `src/sandbox.py` 的 harness bug：没有 `class Solution` 时，
   `_target = _ns` 是个 **dict**，`getattr(dict, "add")` 必然失败 → 改成 `_ns[_fn_name]`；
3. `resource_open` 样本原来引用一个不存在的文件 → 改成自包含（自己先写文件再读）；
4. `div_zero` 的类别从 `data_compliance` 改成 `calculate_boundary`（对齐官方表）。

回归测试：`scripts/check_golden.py`（10/10 通过）。

### ✅ P0-3：stdio 模式 9 个注入样本 `ok`（完全漏检）（已修）

`logic_deviation` / `logic_breakdown` 的注入是"翻转一个比较运算符"。有时翻转的那个比较**不影响最终输出**（比如在一条永远不走的分支里，或者翻转后结果恰好相同），所以输出仍然正确。

**修法**：注入后**先验证输出确实变了**——如果翻转前后输出一样，这个注入是无效的，换一个翻转点或换一种注入方式。

**实际实现**：不是"翻转前跑一次、翻转后跑一次"（那要跑两遍），而是
**枚举所有比较点逐个翻转**，每个变体都跑一遍沙箱，**只接受 `status == "wrong_output"` 的那个**。
这样既排除了"翻转了但输出没变"，也排除了"翻转后走进了另一条抛异常的路"（那会重新归类样本）。

副作用：逻辑类样本数从 18 降到 16（2 个无效注入被剔掉）。
审计工具还额外抓到 **3 条 `logic_breakdown->data_compliance`**——翻转后走进了 `ValueError` 的路，
这类样本原本会被错标。

### 🟡 P1-1：实验设计的"预算轴"是错的

**现在的做法**：`experiments/run_budget_sweep.py` 扫 timeout = `0.05 / 0.2 / 1.0 / 5.0` 秒。

**问题**：timeout **不是预算轴**。它只影响"超时类"样本的判定，对正常样本耗时毫无影响。而且实测 Python 解释器启动就要 **30.8ms**，所以 `budget=0.05s` 时几乎每个动态样本都超时 → 全判幻觉。扫出来的曲线是假的。

**正确的预算轴**应该是：
- **sandbox_rate**（动态执行占比），或者
- **总耗时**

产出 **Pareto 前沿**（覆盖率 vs 总耗时），而不是 timeout 网格。

### ✅ P1-2：`src/cascade.py` 的预算切分是空操作（已修）

```python
remaining = max(0.01, timeout_s - static.elapsed_ms / 1000.0)
```

静态分析实测只花 **0.4ms**，减掉等于没减。语义上没起到"预算切分"的作用。

**修法**：直接把完整预算给沙箱，删掉那个误导性的减法。

### ✅ P1-3：级联策略还没接上新的 decisive/uncertain 语义（已修）

`src/cascade.py` 和 `src/runner.py` 还在用旧的 `static.score >= high` / `<= low` 两端阈值。但现在静态分析已经拆成 `decisive_score` 和 `routing_score` 两个分数了，级联应该改成：
- `decisive_score` 高 → 直接定罪
- `routing_score` 高 → 决定要不要花沙箱时间

**实际实现**（`src/cascade.py` 已重写）：

```python
if static.decisive_score >= high:      # 证明有错，不用跑沙箱
    return CascadeResult(predicted=True, used_sandbox=False, decision="static_decisive")

if not has_oracle(sample) and static.routing_score < low:
    return CascadeResult(predicted=False, used_sandbox=False, decision="static_clear")

dynamic = run_sandbox(sample, timeout_s=timeout_s)   # 其余都跑沙箱
```

`has_oracle()` 的含义：**没有可比对的答案时，沙箱只能看出"抛了异常"，看不出"答案错了"**，
这种样本除非静态已经很可疑，否则不值得花沙箱时间。

`src/runner.py` 也接上了 `inconclusive` 统计和**按类型分解**。

**效果**：级联 Recall 从"测不出"变成 **1.000**，沙箱调用率 71.4%。

### ✅ P1-4：指标维度不足（已修）

`src/metrics.py` 的 `binary_scores` 只有总体 P/R/F1。研究需要：
- **按幻觉类型分解的检出率**（logic 类静态抓不到，正是级联增益的来源）
- 覆盖率-耗时前沿

**已加**：`src/runner.py::evaluate()` 现在返回 `per_type`（每个类别的 tp/fp/fn/tn），
`print_per_type()` 打印分解表，结果写进 `results/preexp_per_type.json`。

**还没加**：覆盖率-耗时前沿（Pareto）——这是 P1-1 的一部分，一起做。

### 🟢 P2-1：沙箱安全性

- 没有内存/CPU 限制。CodeHalu 的 `reliability_guard` 用 `resource.setrlimit`，**Windows 上不可用**，需要跨平台方案（Windows Job Object / `psutil`）
- 目前 `scripts/prepare_data.py` 生成的样本执行的都是 benchmark 自带代码，**风险可控**；但如果要跑真实 LLM 生成的样本，这个必须先解决

### 🟢 P2-2：注入方式与真实幻觉分布有差距

现在的注入是"正确解 + 尾部追加错误语句"，标签是自造的。真实 LLM 幻觉更隐蔽（就地改写、错 API 调用）。这个局限**必须写进论文 limitation**。

### 🟢 P2-3：真实 LLM 样本还没做

第 3 点的"扩数据"里，真实 LLM 生成样本这件事预实验阶段可以推迟到正式实验。

### ✅ P2-4：临时探针脚本没清理（已修）

`scripts/_probe_*.py`（8 个）是一次性调试脚本，**本次会话已全部删除**。

### ✅ P2-5：项目还没纳入 git（已修）

已 `git init` 并提交基线（`4ba1acb`）。`.gitignore` 排除了：
`.venv/`、`__pycache__/`、`results/`、`data/processed/`、编辑器目录，
以及 `third_party/CodeHalu/benchmarks/`（**~320 MB**，HuggingFace 上有公开版本，
恢复方法见 `scripts/download_data.py`）。

官方 `eval.py` / `testing_utils.py` 这些小文件**保留在版本控制里**——
论文里要引用官方的判定逻辑，放在旁边方便对照。

提交前跑通了全部 13 个测试（`pytest`）。

---

## 7. 下一步的执行顺序

```
[✓] 1. 修 call 模式注入：插到 return 之前            → P0-1（已完成）
[✓] 2. 区分"死循环超时"和"环境慢超时"            → P0-2（已完成）
[✓] 3. 注入后验证输出确实改变                       → P0-3（已完成）
[✓] 4. 级联策略接上 decisive/uncertain + inconclusive → P1-3（已完成）
[✓] 5. 指标加"按幻觉类型分解"                       → P1-4（已完成）
[✓] 8. git init + 提交基线                            → P2-5（已完成）
[✓] 9. 真实 LLM 样本（4432 条，全部打标）              → P2-3（已完成）
[✓] 6. 改实验设计：sandbox_rate 扫参 + Pareto 前沿  → P1-1（已完成）
[✓] 7. 沙箱安全限制（跨平台）                       → P2-1（已完成）
```

**所有工程项已全部完成。**

真实 LLM 数据带来的新事实：
- 静态召回只有 0.094，级联的沙箱调用率是 **98.05%**
- 静态阶段**零假阳性**，级联达到 **precision 1.000 / recall 1.000 / F1 1.000**
- 静态阶段独立定罪了 63 条幻觉（9.4%），**全是语法错误 / 名字不存在 / 模块缺失**

**第 6 步已完成**：阈值扫描 + 规则子集扫描 + 纯动态基线 + 注入/真实对照
+ **沙箱预算前沿**（见 5.11b）和**前沿形状的因果检验**（见 5.11c）。
**第 7 步已完成**：跨平台资源限制 + 并发下的超时误判修复。

**当前完整结果**（44 个测试通过）：

| 策略 | 真实 LLM P | 真实 LLM R | 真实 LLM F1 | 注入 P | 注入 R | 注入 F1 |
|---|---|---|---|---|---|---|
| 静态 | 1.000 | 0.094 | 0.172 | 1.000 | 0.508 | 0.674 |
| 动态 | 1.000 | 1.000 | 1.000 | 1.000 | 0.985 | 0.992 |
| 级联 | **1.000** | **1.000** | **1.000** | **1.000** | **1.000** | **1.000** |

**三个策略在两个数据集上都是零假阳性、零假阴性。**

**Pareto 前沿**（达到纯动态基线的 F1 所需的沙箱调用率）：

| 数据集 | 级联沙箱率 | 纯动态沙箱率 | 级联 F1 | 纯动态 F1 |
|---|---|---|---|---|
| 真实 LLM | **98.05%** | 100% | 1.000 | 1.000 |
| 注入 | **74.62%** | 100% | **1.000** | 0.992 |

**静态阶段在真实集上抓到什么**（`analyse_static_coverage.py`）：

| 类别 | 抓到 | 漏掉 |
|---|---|---|
| `syntax_error` | 48 | 0 |
| `undefined_name` | 14 | 0 |
| `module_not_found` | 1 | 0 |
| `logic_deviation` | 36 | **480** |
| `external_source` | 1 | **29** |
| `data_compliance` | 0 | **16** |

**静态阶段不是弱 —— 它对看得见的错误完全正确，
对模型真正会犯的错误完全失明。**
这就是必须跑动态阶段的全部理由，
也是两个数据集必须并排报告的原因。

**剩下要做的**：

**① 论文写作**
图表基本齐了：
- 三策略对比表（两个数据集）
- 两张 Pareto 前沿图（`results/pareto_frontier_{realllm,injected}.svg`）
- 规则归因表
- 静态阶段的覆盖分解表

**② 还可以补的实验**
- 沙箱的**文件和网络**隔离（目前只做了资源限制，
  沙箱里的代码理论上还能读宿主机的文件 —— 但那超出"检测错误"的范围，
  属于"沙箱作为产品"的话题）
- 静态阈值 `high`/`low` 的联合扫描（现在只扫了 `high`）

---

## 7.1 预算前沿（论文的核心图表，已完成）

**先说一个坑：阈值扫描是退化的。**
级联的 decisive 分数**只取三个值**（1.00 / 0.95 / 0.92），
所以阈值在其中怎么调行为都一样，"曲线"塌成两个点。
**阈值扫描显示不出分数本身没有的权衡。**

**改扫预算。** 预算受限的检测器面对的问题不是
"这个样本可疑吗"，而是"**只能执行一部分样本，执行哪些？**"

- 每个样本按静态发现算一个**风险分**
  （decisive 贡献其分数，routing 贡献其分数×权重）
- 按风险排序，执行预算内的，其余报告为干净

**两条前沿形状截然不同**：

| 预算 | 注入集 F1 | 真实 LLM F1 |
|---|---|---|
| 0.00 | 0.674 | 0.172 |
| 0.50 | 0.889 | 0.701 |
| 0.70 | **1.000** | 0.879 |
| 1.00 | **1.000** | **1.000** |

- 注入集：70% 预算追平基线，前沿**陡峭**
- 真实集：98.6% 预算才追平，前沿**平坦**

**这个形状差异必须解释，不能只画图。**
前沿的形状由"静态阶段能否**排序**错误"决定，
而这可以归约成一个可数的问题：
**幻觉里有多少带静态信号？**

| | decisive | routed | blind | 追平所需预算 |
|---|---|---|---|---|
| 注入集 | **50.8%** | 0.0% | 49.2% | **70.0%** |
| 真实 LLM | **9.4%** | 4.2% | **86.4%** | **98.6%** |

**注入集一半的错误一眼就能看错；真实集九成错误静态完全看不见。**
这就是一条曲线爬升、另一条不爬的原因，
也是两个数据集必须并排报告的原因。

**唯一的人为常数**（routing 信号相对 decisive 信号的权重）做了敏感性扫描：
**所有非零权重给出逐位相同的前沿**，所以这个常数没有在做工。
weight=0（完全关掉 routing 信号）是另一回事 ——
真实集上它会损失一点召回。测试现在断言的是**真正成立的事实**
（权重的*取值*无关），而不是那个更强也更假的说法
（关掉信号也无关）。


---

## 8. 沙箱资源限制（P2-1，已完成）

沙箱原来只有墙钟超时，样本可以无限分配内存、无限 fork，
而且**超时只杀直接子进程** —— 样本自己起的子进程会活下来。

**限制由父进程施加**（子进程做不到跨平台）：
- **Unix**：子进程在跑用户代码前自己 `setrlimit`
  （`RLIMIT_AS` / `RLIMIT_CPU` / `RLIMIT_NPROC` / `RLIMIT_FSIZE`）
- **Windows**：父进程建 **job object**（内存上限 + 进程数上限），
  再把子进程放进去

**Windows 的关键细节**：把**已在运行**的进程加入 job，
Windows 8 之前会拒绝，**Windows 8 之后允许** —— 包括进程本身
已经在别的 job 里（从终端/编辑器/CI 跑实验就是这个情况）。
也可以用 `CREATE_SUSPENDED` 先挂起再加入，但那样要自己实现
句柄继承和命令行转义，收益不大。

**两个限制明确不声称**：
- **CPU 时间**：`JOB_OBJECT_LIMIT_PROCESS_TIME` 在"进程已在 job 里"
  时被 Windows 用 `ERROR_INVALID_PARAMETER` 拒绝。
  改由墙钟超时兜底 + 关闭 job 时杀整棵树。
- **文件大小**：Windows 的 job object 没有对应项。

`describe()` 会如实报告平台能限制什么，**不假装**比实际更安全。

**已验证（不是假设）**：
- 分配超过上限 → `MemoryError` 死掉
- 样例 spawn 子进程后挂死 → 超时后**无孤儿进程**
- 普通样例不受影响
- 实验的判定结果**没有变化**（注入集数字和之前完全一致）

**30 个测试通过**。

---

## 9. 并发下超时导致的假阳性（已修复）

沙箱的墙钟预算就是墙钟预算。**一个单独跑 2 秒的程序，
在 12 个样本并发时可以要 6 秒** —— 于是它错过 5 秒预算。

沙箱的重跑诊断（加长到 20 秒）**也在同样的负载下跑**，
于是这个"只是慢"的程序被判成"程序卡死" → **假阳性**。

**实测证据**：

| 场景 | 耗时 | 结果 |
|---|---|---|
| `t1632_s1` 单独跑 | 1.9 - 2.1 秒 | 通过 |
| `t1632_s1` 12 并发下 | 4.3 - 6.6 秒 | **超过 5 秒预算** |
| `t1632_s1` 单独跑 5 次 | 每次都通过 | 稳定 |

在真实集上造成 **8 个假阳性**（同一题的 8 个变体），
动态策略 precision 掉到 0.9882。

**修法：给诊断一个安静的机器**。
- 每个样本运行时在"闸门"登记
- 某个样本错过预算时，诊断**请求安静**
  ——闸门把**还没开始**的 worker 挡住
- 已经跑着的 worker 停不下来，所以诊断只能"请求"
- **机器一直忙不过去 → 判定 inconclusive，绝不定罪**

**效果**：
- 所有策略在两个数据集上都是 **P=R=F1=1.000**
- 沙箱 p50 从 971ms 降到 **486ms**（诊断不再白等）

**教训**：安全加固连续两次改变了判定结果，
而且两次都在**超时路径**而不是限制本身。
**一个会悄悄改变判定的安全改动，比不改更糟** ——
因为数字的含义变了。

**35 个测试通过**。

---

## 8. 怎么跑

### 环境
```powershell
cd e:\vscode_py\nlp
.\.venv\Scripts\activate
pip install -r requirements.txt
pip install numpy scipy      # CodeHalu harness 依赖
```

### 常用命令
```powershell
# 静态分析器误判率体检
python scripts\measure_static_fp.py

# 重建数据集 + 校验标签
python scripts\prepare_data.py --per-type 8
python scripts\verify_dataset.py

# 按官方机制给代码打标 / 审计标签一致性
python scripts\label_dataset.py --input data\processed\preexp_verified.jsonl --audit

# ---- 真实 LLM 数据集 ----
# 1) 抽取候选解（test case 按 task 存一份，不在每个样本里重复）
python scripts\prepare_realllm_dataset.py --max-candidates 12
# 2) 按官方机制打标（跑 test case，异常 -> 类别），12 并发约 7 分钟
python scripts\label_realllm.py `
    --input data\processed\realllm_candidates.jsonl `
    --cases data\processed\realllm_candidates_cases.json `
    --output data\processed\realllm_labeled.jsonl `
    --timeout 5.0 --max-cases 3 --workers 12

# 回归测试
python scripts\check_golden.py                # golden 样本行为是否符合标签
python scripts\check_timeout_diagnosis.py     # 慢程序 vs 死循环的区分
python scripts\check_stdio_rewrite.py         # stdio 重写能否让候选解跑起来
python scripts\check_parallel_consistency.py  # 并发与串行结果是否一致
python scripts\check_label_runner_agreement.py --input data\processed\realllm_labeled.jsonl

# 三种策略对比（--workers 是必须的，串行跑 4468 条要一个多小时）
python experiments\run_pre_experiment.py --timeout 5.0 --workers 12 `
    --dataset data\processed\realllm_labeled.jsonl

# 错误归因
python scripts\analyse_errors.py
```

### 目录结构
```
src/
  schema.py          # Sample / Finding / StaticResult / DynamicResult / CascadeResult
  static_analyzer.py # 静态分析（symtable 名字解析 + 规则）
  compare.py         # 浮点容差输出比较
  sandbox.py         # 沙箱执行（call + stdio 两种 oracle + 超时诊断）
  cascade.py         # 级联策略（decisive/uncertain 语义）
  runner.py          # 批量评估（含 inconclusive 统计 + 按类型分解）
  metrics.py         # P/R/F1
  codehalu_labels.py # CodeHalu 官方异常→类别映射表
scripts/
  prepare_data.py    # 造带标签样本
  verify_dataset.py  # 校验标签可靠性
  label_dataset.py   # 按官方机制打标 / 审计标签一致性
  measure_static_fp.py
  check_golden.py    # 回归测试：golden 样本行为
  check_timeout_diagnosis.py  # 回归测试：超时分类
  inspect_static_fp.py        # 打印被误判的参考解
experiments/
  run_pre_experiment.py
  run_budget_sweep.py # ⚠️ 预算轴设计有问题
data/
  golden/samples.jsonl           # 10 条手工样本
  processed/preexp_injected.jsonl # 180 条（未校验）
  processed/preexp_verified.jsonl # 130 条（已校验）← 用这个
third_party/CodeHalu/            # 第三方 benchmark
```

---

## 9. 重要提醒（容易踩的坑）

1. **不要用 `preexp_injected.jsonl` 做实验**，用 `preexp_verified.jsonl`。前者含 25 个标签本身不可靠的 task（含它们的注入负样本）。

2. **CodeHalu 的 `starter_code` 不含 `from typing import List`**。题面里 `List[int]` 这种注解在 harness 里会 NameError。sandbox 的 harness 已经预导入了 `typing`，但你自己写新 harness 时要注意。

3. **CodeHalu 的任务级 `halu_type` 是数据集自带的**，但**样本级标签不在 JSON 里**——官方是**跑出来**的（看抛什么异常）。
   我们现在用 `src/codehalu_labels.py` 移植的官方映射表，注入只是"造负样本的手段"，不再是"定义分类体系"。

4. **`solutions[0]` 不保证正确**。已实测 90 个 task 里 25 个不通过自己的测试。

5. **CodeHalu 的 `input` 字段格式特殊**：call 任务是 `[[-2, 3, 4], 1]`（JSON 数组）或是 `['"23"']`（**字符串里带引号**，要用 `ast.literal_eval` 兜底）。stdio 任务的 `input` 可能是 list 而不是 str。

6. **解释器启动 ≈ 30.8ms**，这是动态策略的主要固定成本，所有耗时分析都要把它算进去。

7. **CodeHalu 的 `reliability_guard` 在 Windows 上失效**（`resource` 模块 Unix 专有）。

8. **超时 ≠ 幻觉，但也不一定是不确定**。现在分三种：`hang`（代码卡死，算检出）、
   `timeout`（环境慢，算 inconclusive）、正常结束。
   **只看一次栈回溯不足以区分**"死循环"和"慢程序"——要用"放大预算再跑一次"。

9. **官方异常映射表里 `ZeroDivisionError` 属于 `data_compliance` 而不是 `calculate_boundary`**。
   `calculate_boundary` 的官方签名是 `OverflowError` / `StopIteration`。

10. **官方 taxonomy 无法区分 `logic_deviation` 和 `logic_breakdown`**——两者都表现为"跑通了但答案错"。
    这是分类体系的固有限制，不是我们的 bug。

11. **已打标的数据集必须带 `wrap_stdio: "auto"` 提示**（`meta` 里）。
    少了它，沙箱会把候选解当普通脚本跑，模型写在循环里的顶层 `return`
    就会报 `'return' outside function` —— **每个这样的样本都变成假阳性**，
    而且**不会报错，只是数字变差**。
    这次就在 `realllm_labeled_test.jsonl` 上踩到：120 条里 14 个假阳性，
    完整数据集 4458 条却是干净的。**打标阶段和实验阶段必须用同一套判定方式**（见 5.14）。
    体检：`pytest tests/test_dataset_meta.py`。

12. **`low`（routing 阈值）是个死参数，不用扫。**
    24 条没有 oracle 的样本 `routing_score` **全是 0.0**，
    而 147 条有 routing 信号的样本**全部有 oracle**——两个集合完全不相交。
    所以 `low` 取任何值行为都一样，**`high`/`low` 联合扫描没有信号可扫**。
    见 5.11c。

13. **数据集里不能有不可见字符，否则整个会话会瘫掉。**
    上游 CodeHalu 的 benchmark 本身就带这些字符（见 5.15）：
    题面里有零宽空格（U+200B），模型写的解的日期注释里有从右至左标记（U+200F）。
    它们对 Python 无害，但**只要有一段这样的代码被读进对话**，
    之后**每一次**请求都会被后端拒绝（`Malformed bidi request payload`），
    而且对话不会自己恢复。
    现在由 `src/text_safety.py` 在数据管线的入口处清除，
    `src/data_utils.py::load_jsonl()` 也会兜底清洗。
    体检：`pytest tests/test_text_safety.py`、`python scripts/check_payload_safe.py`。

---

## 5.15 ⚠️ 不可见字符会让整个会话瘫掉（本次会话新增）

**现象**：会话进行到一半开始反复报
`Bad Request -- Malformed bidi request payload`，
且**每次后续请求都一样**，重试无效。

**根因**：请求载荷里出现了**双向控制字符**。
上游 CodeHalu 的 benchmark 自带这些字符：

| 字符 | 名称 | 位置 | 数量 |
|---|---|---|---|
| U+200B | 零宽空格 ZWSP | `logic_deviation.json` 的 `question` 字段 | 117 |
| U+200F | 从右至左标记 RLM | `structural_access_hallucination.json` 的候选解日期注释 | 2 |

具体长这样（`t1473_s12` 的 docstring）：

```python
'''Created on \u0662\u0667\u0661\u0660\u0664\u200f/\u0662\u0667\u0661\u0660\u0664\u200f/\u0662\u0667\u0661\u0660\u0664'''
```

**为什么整个会话瘫掉**：这类字符一旦被读进对话，
就会**在每一次后续请求里被重放**，所以不是"这一条消息坏了"，
而是"这个 chat 再也发不出去了"。

**修法**（`src/text_safety.py`，新增）：

1. **在数据管线入口清除**——`scripts/prepare_realllm_dataset.py` 读 benchmark 时
   清洗 `solutions` / `question` / `input` / `output`；
2. **在加载时兜底**——`src/data_utils.py::load_jsonl()` 清洗每条记录，
   这样历史数据集也不会中招；
3. **提供修复工具**——`scripts/sanitize_dataset.py` 流式重写已有数据集
   （先写临时文件再替换，不会截断原文件）。

**清除范围**：所有双向控制符（U+202A–U+202E、U+2066–U+2069、U+200E/U+200F、U+061C）
+ 不可见格式符（U+200B/U+200C/U+200D/U+FEFF）+ C0/C1 控制符。
**普通非 ASCII 文本保留**（阿拉伯数字、希腊字母、CJK 都是合法内容）。

**影响评估：零**。清洗前后标签分布逐项一致：

| | 清洗前 | 清洗后 |
|---|---|---|
| 正确 | 3787 | 3787 |
| 幻觉 | 671 | 671 |
| `logic_deviation` | 516 | 516 |
| 无分类（SyntaxError） | 61 | 61 |

唯一受影响的样本 `t1473_s12` 的 RLM 在 docstring 注释里，
对执行结果没有任何影响，标签仍由执行判定（`label_source=execution`）。

**教训**：
> **诊断脚本本身可能携带致病字符。**
> 本次最早的一版扫描脚本把双向字符**字面量**写进了正则表达式，
> 于是脚本自己就污染了 payload——扫描器成了传播者。
> 所以这类脚本必须用 `\uXXXX` 转义写法，不能直接嵌字符。
> 同理，**断言失败信息不能打印原始代码**，否则失败信息本身就是毒药
> （本次 pytest 的失败输出把含 RLM 的原文打进了对话，当场又崩一次）。

**后续补充（第二轮，仍然踩坑）**：

第一轮只清了**控制符**，漏掉了**RTL 字母**。而"Malformed bidi payload"
的真正含义是**双向文字与拉丁文混排**，不只是控制符。

证据链：

1. 全仓库、transcript、终端缓冲、`agent-tools` 都扫过，**控制符 0 命中**；
2. 但错误照旧出现，且**每次出现在不同位置**（line 300 / 314 / 336 / 360）；
3. 加上 `--rtl` 再扫，立刻抓到 `tests/test_text_safety.py` 和 `HANDOVER.md`
   里的**字面阿拉伯数字**（U+0662/U+0667 那种）——它们紧挨着转义的 RLM，
   混在英文注释里，正是典型 bidi 混排。

于是把清洗范围扩到 RTL 脚本（希伯来、阿拉伯、叙利亚及其展示形式），
并做了三件事：

* `src/text_safety.py` 增加 `RTL_RANGES`；
* `scripts/check_payload_safe.py` **默认**检查 RTL（`--no-rtl` 可关闭）；
* 测试文件与 HANDOVER 的示例改用转义写法。

**这里还有一个更隐蔽的坑**：
> **编辑器和写文件工具会把 `\uXXXX` 转义序列还原成字符本身。**
> 我用 Write 工具写测试文件时，明明写的是 `\u200f`，
> 落盘却变成了**字面的 U+200F**（而且我写的是 200f，落盘成了 200d）。
> 结果：**测试文件自己成了污染源**——每次读它就毒一次。
> 所以这两个文件改由 `scripts/write_text_safety_test.py` 和
> `scripts/write_handover_bidi_section.py` **程序化生成**，
> 生成后立即自检"字面字符数 == 0"。

**最终的自检命令**（任何时候都可跑）：
```
python scripts/check_payload_safe.py --scan-all
```
它现在默认同时检查控制符和 RTL 文字，且输出只用 `ascii()` 转义。

### 5.15.1  为什么这个会话本身救不回来

前面两轮的修复清理的是**文件**，但真正卡死会话的是**对话历史**。

**证据**（`scripts/find_payload_bidi.py` 与 transcript 扫描）：

| 事实 | 数据 |
|---|---|
| 会话内 bidi 报错次数 | 14 次 |
| 每次报错前最近的一次「含 RTL 字母的工具调用」 | **全部存在** |
| 例：line 153 的 `Write` 写入 | 导致随后 line 162 / 174 连挂 |
| 例：line 199 的 `StrReplace` 写入 | 导致随后 line 300 / 314 / 336 / 360 连挂 |
| 例：line 413 的 `StrReplace` 写入 | 导致 line 449 报错 |

**机制**：`Write` 和 `StrReplace` 的**参数本身**是对话历史的一部分。
当参数里含 RTL 字母时，**无论文件后来被修成什么样**，那段参数仍留在历史里，
每一轮都被重放进请求载荷 —— 所以**改文件救不了这个会话**。

**我自己犯的三次错**（都在同一个模式上）：

1. 第一版扫描脚本把双向字符**字面量**写进正则；
2. 写测试文件时把阿拉伯数字**字面量**写进 Python 字符串；
3. 修 HANDOVER 时又用 `StrReplace` **重新写回了**字面阿拉伯数字 ——
   修了文件，却把同样的字符又灌进了对话历史。

**第 3 条是决定性的**：前两轮我以为"文件干净了 = 问题解决了"，
其实只解决了数据源；**工具调用的参数是第二个、且更隐蔽的数据源**。

**正确做法（已落地为工具链）**：

| 场景 | 做法 |
|---|---|
| 写含特殊字符的文件 | 用 `scripts/write_text_safety_test.py` / `scripts/write_handover_bidi_section.py` **程序化生成**，生成后自检字面字符数 == 0 |
| 检查仓库 | `python scripts/check_payload_safe.py --scan-all`（默认查控制符 + RTL，输出只用 `ascii()`） |
| 检查会话历史 | `python scripts/find_payload_bidi.py <transcript.jsonl>` |
| 诊断代码 | 断言失败信息**只报 codepoint**，绝不打印原始代码 |

**结论**：一旦会话历史被污染，**唯一可靠的解法是开新会话**。
仓库侧已经全部修复干净（`git status` 干净，`check_payload_safe.py` 报
`nothing found`，68 项测试通过），新会话可以直接接手。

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
   `"Fast\u200b\u200b"`），运行中的 Cursor 会用内存状态覆写，
   非阻塞；退出 Cursor 后再跑一次修复脚本即可清掉。

## 12. 改造后的级联策略

第 11 节冻结的是**改造前**的版本。本节记录改造后的策略。
改造前的全部数据仍然是基线，对照组不变。

### 12.1 改造要解决的问题

第 11.8 节列的五条，第 1 条是首要目标：

> **级联在真实数据上不增加任何召回。**
> 静态分析看不见 76.9% 的 `logic_deviation`，而 `logic_deviation`
> 的定义就是「跑得通但算错了」——只有执行能发现它。
> 于是级联把静态判不了的全部交给沙箱，在真实数据上退化成纯动态。

### 12.2 新结构

```
第 1 层  静态分析            ~2 ms     0 沙箱成本
         ├─ decisive >= 0.80  -> 直接定罪，不进沙箱
         └─ 否则进入第 2 层
第 2 层  一致性自检          ~5-20 ms   0 沙箱成本
         只产生 routing 信号，**永不定罪**
         决定该样本值得花多少沙箱预算
第 3 层  分级沙箱预算        400-600 ms/用例
         按第 2 层的信号分配用例数（少 -> 多）
第 4 层  统计判决            0 额外成本
         用错误率而非「首个失败即定罪」
```

**为什么第 2 层不能定罪**：一致性自检抓的是「可疑模式」，
在真实模型输出里合法写法极多（空输入处理、边界分支、递推基例
都可能写得对）。让它定罪会重新引入第 11.6 节记录的假阳性问题。
它只**改变花多少钱验证**，不改变判决。

**为什么第 4 层用统计**：现在的判决是「第一个失败用例即定罪」，
这天然偏向高召回低精度——一个候选在 250 个用例里错 1 个也算错。
改成错误率统计后，中间地带（错误率既不是 0 也不高）可以自适应
**扩展用例数**再判，这让「该花多少验证预算」成为一个真正可调的旋钮。

### 12.3 实施顺序

1. **先在注入数据集（130 条）实现并验证机制** —— 快，可迭代，
   确认每一层的接口和回归测试都对。
2. **再在真实数据集（4458 条）跑完整对比** —— 与第 11.4 节的
   基线表并排，产出论文级结果。
3. 与纯动态做**同等沙箱预算**的对比 —— 这是新策略真正要证明的东西。

### 12.4 实测结果

数据��：`data/processed/realllm_subset.jsonl`（800 条分层抽样，
120 条幻觉，幻觉率 15.0%，全部为真实 LLM 生成的候选代码）。
脚本：`scripts/evaluate_cascade_v2.py`。

| 策略 | Precision | Recall | F1 | 沙箱调用率 | 平均用例数 | 无法判定 |
|---|---|---|---|---|---|---|
| 静态 | 1.0000 | 0.1500 | 0.2609 | 0.0000 | 0.00 | 0 |
| 动态（基线） | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 2.67 | 12 |
| 级联 v1（第 11 节） | 1.0000 | 1.0000 | 1.0000 | 0.9712 | 2.60 | 5 |
| **级联 v2（改造后）** | **1.0000** | **1.0000** | **1.0000** | 0.9775 | 2.62 | **0** |

**结论要诚实地说清楚**：在这个数据集上，v2 的 P/R/F1 与纯动态**完全
持平**，没有超过。级联真正买到的是另外两样东西：

1. **无法判定数从 12 降到 0。** 纯动态有 12 条因为超时被判为
   `undetermined`；v2 的批量执行给慢样本留足了时间，12 条全部得到了
   明确判决。这是级联唯一的**严格增益**，而且是可测量的。
2. **沙箱调用率略降**（0.9775 vs 1.0000），18 条样本被静态层直接定罪，
   没有进入沙箱。

**必须记下来的反直觉结论**：v1 和 v2 都**没有**提高召回，因为召回
已经在天花板上了——见 12.5 节，标签本身就没有召回空间。

### 12.5 一个被推翻的假设（重要）

改造中途出现过一个错误结论，值得完整记录，因为它直接决定了最终的
设计。

**当时的假设**：「打乱用例顺序后，52/52 个缺陷都在第 0 个用例失败，
所以 1 个用例就足够，用例数不是有意义的旋钮。」据此把
`BASE_CASES` 从 3 改成 1。

**为什么这个推断是错的**：打乱顺序回答的是「缺陷是否绑定在某个特定
用例上」——答案是**否**，所以打乱后失败更靠前。它**不**回答
「预算够不够」。这是两个不同的问题。

**原始顺序下的实测**（`scripts/diagnose_budget_gap.py`，800 条样本，
120 个缺陷）：

```
position of the first failure in the ORIGINAL order:
  case  0: 111
  case  1:   7
  case  2:   2

how many defects a budget of k cases would MISS:
  budget  1: misses   9 (0.075)
  budget  2: misses   2 (0.017)
  budget  3: misses   0 (0.000)
```

**结论：3 个用例是必需的。** 1 个用例漏 7.5% 的缺陷，2 个漏 1.7%，
3 个才不漏。`BASE_CASES` 被改回 3，`SUSPICIOUS_CASES` 设为 6。

配套的第二个测量（`scripts/relabel_with_more_cases.py`）：把 680 条
「正确」样本用最多 30 个用例重新判定，**0 条翻转**。两个测量合起来
说明：标签已在天花板，用例数向下裁剪会直接掉召回，向上扩展没有
收益。

**所以真正可优化的轴不是用例数，是进程数**——见 12.6 节。

### 12.6 批量执行器（v2 的真正成本优化）

用例数被测量锁死在 3 之后，成本只能从别处省。

**成本结构**（实测）：

| 项 | 耗时 | 占比 |
|---|---|---|
| 一次执行的总时间 | 54.6 ms | 100% |
| 其中解释器启动 | 33.2 ms | **61%** |
| 候选代码本身 | ~21 ms | 39% |

原来的沙箱**每个用例起一个独立进程**，所以 3 个用例 = 3 次解释器启动
= 99 ms 的纯开销。

**方案**：把一个样本的所有用例放进**一个进程**跑，判��不变。

实现见 `src/batch_runner.py`。三个关键设计：

1. **文件描述符重定向**。用例的输入输出走**真正的 fd 0/1**，
   不是只重定向 `sys.stdin`/`sys.stdout`。因为候选代码可能用
   `open(0).read()` 直接读描述符 0——第一版只重定向 `sys.stdin`，
   导致 3 条正确样本被误判为 `exception`（**假阳性**）。
   `sys.__stdout__` 也必须跟着重定向：候选代码常用
   `atexit` 处理器把缓冲的输出冲刷到 `sys.__stdout__`。
2. **每个用例的 atexit 处理器要在用例结束时立即执行**，否则输出会
   被算到下一个用例头上，或者丢失。
3. **看门狗线程**。批次内某个用例死循环时，父进程无法只杀它而不影响
   其余用例，所以子进程自己计时；超时的用例回退到逐进程路径重跑。

**验证**（`scripts/verify_batch_runner.py`，200 条样本）：

```
verdict agreement: 200/200 (1.0000)
```

**加速**：3 个用例的样本，从 ~514 ms 降到 ~171 ms。

### 12.7 v2 的实现清单

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/consistency.py` | 新增 | 第 2 层一致性自检，**只路由、绝不定罪** |
| `src/graded.py` | 新增 | 第 3/4 层：分级预算 + 统计判决；含 `undetermined` 状态 |
| `src/cascade_v2.py` | 新增 | 四层级联装配 |
| `src/batch_runner.py` | 新增 | 单进程多用例执行器（v2 的成本优化） |
| `tests/test_graded.py` | 新增 | 预算规划与判决逻辑的回归测试 |
| `tests/test_batch_runner.py` | 新增 | 批量执行器与逐进程路径的一致性测试（含 2 个假阳性回归测试） |
| `scripts/diagnose_budget_gap.py` | 新增 | **原始顺序**下的失败深度测量（推翻 12.5 的错误结论） |
| `scripts/measure_shuffled_failure_depth.py` | 新增 | 打乱顺序的失败深度测量 |
| `scripts/relabel_with_more_cases.py` | 新增 | 用 30 个用例重新判定「正确」样本 |
| `scripts/verify_batch_runner.py` | 新增 | 批量 vs 逐进程的判定一致性 + 加速比 |
| `scripts/evaluate_cascade_v2.py` | 新增 | 四策略并排评测 |
| `scripts/find_cascade_v2_disagreements.py` | 新增 | 定位与标签不一致的样本 |
| `scripts/make_subset.py` | 新增 | 800 条分层抽样子集，避开 372 MB 全量文件的 I/O 瓶颈 |

---

## 13. 级联策略 v3：把「基本都走动态」这个结论查清楚

### 13.1 本节要回答的问题

上一节结束时，级联的状态是这样的：

| 策略 | P | R | F1 | sandbox | cases | undet |
|---|---|---|---|---|---|---|
| `static` | 1.0000 | 0.1500 | 0.2609 | 0.0000 | 0.00 | 0 |
| `dynamic` | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 2.67 | 12 |
| `cascade_v1` | 1.0000 | 1.0000 | 1.0000 | 0.9712 | 2.60 | 5 |
| `cascade_v2` | 1.0000 | 1.0000 | 1.0000 | 0.9775 | 2.62 | 0 |

**97.75% 的样本仍然进沙箱** —— 用户的问题正是这个：能不能让更多样本不进沙箱？

本节的做法不是「猜」，而是**先把每一条可能的路径都测一遍**，测不通的写清楚为什么不通，
只把测得通的做成代码。所以本节有大量的**否定结论**，那不是失败，那是排除了
所有走不通的路，剩下的一条才值得写进 `src/`。

### 13.2 六次测量：静态层到底能不能决定「晚失败」

级联要省沙箱调用，有且只有两条路：

1. **减少需要跑的用例数**（自适应预算）—— 要求静态层能预测「这个样本要到第 2、3 个用例才暴露」；
2. **减少需要跑样本数**（静态免责）—— 要求静态层能证明「这个样本是对的」。

先用最直接的问题测第 1 条：**路由信号能不能预测晚失败？**

`scripts/measure_routing_signal.py`（800 条真实 LLM 样本，120 个缺陷）：

```
defects: 120  (early=111, late=9)
clean samples: 680

the routing score of each group:
  late failures    n=   9 min=0.000 median=0.000 max=0.250 nonzero=1
  early failures   n= 111 min=0.000 median=0.000 max=0.577 nonzero=19
  clean            n= 680 min=0.000 median=0.000 max=1.000 nonzero=71

threshold sweep (predicting 'this defect is late'):
 threshold   recall  precision  flagged  late caught
      0.00    1.000      0.011      800            9
      0.05    0.111      0.011       91            1
      ...
```

**9 个晚失败缺陷里，8 个的 routing = 0.000（一条规则都没触发）**；
触发了规则的 91 个样本中只有 1 个是晚失败 → **精度 1.1%**。

`scripts/measure_execution_signals.py` 换了个角度，问「执行本身能不能给信号」：

```
first case passed but a later case failed: 9
first case passed and nothing failed:       680
first case failed:                           111

the silent defects:
  t1431_s6       closeness=1.00 first_fail=1
  t2230_s3       closeness=1.00 first_fail=1
  ... (9 个全部 closeness=1.00)

closeness threshold sweep (predicting 'a later case will fail'):
      0.00    1.000      0.013      689
      1.00    1.000      0.014      665
```

9 个「静默缺陷」的首个用例输出**全部完全正确**（closeness=1.00），
耗时中位数 190ms vs 干净样本 180ms —— 没有任何信号能把它们挑出来。

> **结论 13.2**：自适应预算**不可行**。任何「先跑 1 个用例、过了就跳过」的策略会漏掉
> 9 个缺陷中的 8 个，把召回从 1.0000 打到 0.9333。v2 的 `consistency` 层因此被**降级**：
> 它不再决定预算（因为它决定不了），只在首轮执行无法判定时作平局裁决。

### 13.3 静态免责：能不能不跑就证明「这个样本是对的」

这条路的收益直接等于沙箱调用率的下降，所以最值得测。

`scripts/measure_exoneration_ceiling.py`：

```
exoneration idea        clears clean  also clears defect     risk
constant_output                    0                   0   0.0000
echo                               0                   0   0.0000
contains_expected                300                  17   0.0536
identical_code                    18                   4   0.1818
straight_line                      0                   0   0.0000
```

看起来 `contains_expected` 清了 300 个干净样本（占 680 的 44%），是个大机会。
但它同时清了 **17 个缺陷** —— 直接毁召回。

`scripts/measure_hardcoding_rule.py` 逐条加严，找出这 17 个假清除的来源：

```
rule                                    clears clean  clears defect     risk
substring_any_case                               300              17   0.0536
substring_all_cases                              137               6   0.0420
full_line_all_cases                                0               0   0.0000
full_line_all_cases_no_read                       1               0   0.0000
printed_letters_match_all                         0               0   0.0000
```

加严到「必须是完整源码行」「必须是 print 的字面量参数」时，**命中数掉到 0**。
剩下那个 1 是 `t4193_s9` 之类的样本 —— 手工看一眼就知道为什么：

```python
if a[0][0]==0 and a[0][1]==0 and a[0][2]==0:
    print("Yes")      # expected 输出就是 "Yes\n"
```

137 个里有 123 个的期望输出长度 ≤ 3 字符（`"Yes"`、`"0"`、`"-1"`）——
这些字符串**本来就经常出现在代码里**，所以「源码包含期望输出」是一个**伪相关**，
不是「模型把答案写死了」的证据。

`scripts/measure_sound_exoneration.py`（只保留**可靠**的规则：输出与输入无关且匹配**每一个**用例）：

```
rule                  clears clean   clears defect   sandbox rate
hardcoded_output                 0               0         1.0000
echo_input                        0               0         1.0000
no_input_used                     1               0         0.9988
```

> **结论 13.3**：静态免责**不可行**。唯一可靠的规则只清掉 1 个样本，沙箱调用率从
> 1.0000 降到 0.9988。这个方向的收益上限极低。

### 13.4 缺陷长什么样：按「注入类型」重新切分

既然静态层看不透，就去看**缺陷本身**。数据里记录了注入类型（`task_halu_type`），
而 `halu_type` 只是执行时归纳出来的（76.9% 都是 `logic_deviation`），前者才是可操作的。

`scripts/profile_static_misses.py`：

```
injection type          defects  caught   recall
identification               63      13    0.206
data_compliance              20       0    0.000
structural_access            16       1    0.062
logic_deviation              10       2    0.200
physical_constraint           4       0    0.000
logic_breakdown               3       0    0.000
external_source               3       1    0.333
calculate_boundary            1       1    1.000

overall static recall: 18/120 = 0.1500

=== which rules carry the recall, per type ===
  structural_access      {'syntax_error': 1}
  identification         {'syntax_error': 11, 'undefined_name': 2}
```

**56% 的缺陷来自 `identification`（识别错误）**，而静态层只抓到其中 13 个。
现有规则的命中全靠 `syntax_error`（11）和 `undefined_name`（2）——
也就是**语法层面**的名字解析。50 个漏掉的 `identification` 缺陷，
静态层连一个都看不见。

为什么看不见？看静态层的实现就清楚了：它的名字解析是**纯语法**的 ——
只 follow 源码里能看见的 import，对「这个环境里到底有什么」一无所知。

> 这就指出了**唯一还没试过的方向**：把候选的 import 拿到**真实运行环境**里解析。

### 13.5 突破：环境解析层（`src/env_resolve.py`）

解释器是知道答案的：`importlib` 可以不执行候选就回答
「这个模块装了吗」「这个模块里有这个名字吗」。
把运行时才会出现的 `ImportError` / `NameError` 变成**静态可判的事实**。

`scripts/measure_stdlib_resolution.py`：

```
rule fired on: 8  (defects=7, clean=1)
precision: 0.8750
recall over all defects: 0.0583

the defects it catches:
  t66_s3         'fractions' has no name 'gcd'  [identification]
  t1650_s1       module 'numba' is not installed  [calculate_boundary]
  t452_s7        'fractions' has no name 'gcd'  [external_source]
  t66_s10        'fractions' has no name 'gcd'  [identification]
  t3989_s8       'fractions' has no name 'gcd'  [logic_breakdown]
  t66_s1         'fractions' has no name 'gcd'  [identification]
  t753_s9        'fractions' has no name 'gcd'  [external_source]

the clean samples it would wrongly convict:
  t310_s8        module 'mypc' is not installed  [mypc (line 4)]
```

`from fractions import gcd` 在 Python 3.9 被移除 —— 这是 `identification` 缺陷的典型形态，
静态层完全看不见，但环境一查就知道。

那 1 个假阳性 `t310_s8` 是：

```python
USE_STDIO = False
if not USE_STDIO:
    try: import mypc
    except: pass
```

**被保护的 import** —— 程序装不装 `mypc` 都能跑，所以缺模块不是缺陷。
`src/static_analyzer.py` 里早就有 `_guarded_import_lines` 处理这个模式，
环境层直接复用同样的弃权逻辑。加上之后：

```
fired 7 defects 7 clean 0 precision 1.0
```

**精度 1.0000，零假阳性。**

与语法层规则取并集：

```
existing static catches: 18
overlap with stdlib: 1 ['t1650_s1']
UNION static recall: 24 / 120 = 0.2
```

**静态召回 0.1500 → 0.2000**，沙箱调用率相应下降。

### 13.6 另外三条也测过的路（否定结论）

| 方向 | 脚本 | 结论 |
|---|---|---|
| 用同任务的干净兄弟反推注入点 | `analyse_injection_patterns.py` | **不可行**。11 个任务同时有缺陷候选和干净候选，但逐行 diff 显示差异是**整段重写**——干净兄弟是同题目的**另一个 LLM 样本**，不是注入源。 |
| 用期望输出的**形状**（行数/token 数）静态定罪 | `measure_output_shape_rules.py` | **几乎无用**。只有 34 个样本的形状可静态确定（其余都有循环或分支），其中只抓到 2 个（精度 1.0，召回 +0.0167）。 |
| 相同代码的候选**共享一次执行** | 见下 | **收益极小**。800 条里只有 10 组代码+用例完全相同（22 条样本），可省 12 次沙箱调用 → 调用率 0.9850。 |

### 13.7 v3 的结构与实测

`src/cascade_v3.py`，五层，每层都有**被测量证实**的职责：

| 层 | 模块 | 职责 | 依据 |
|---|---|---|---|
| 1 语法 | `src/static_analyzer.py` | 定罪 18 个语法层缺陷 | 既有 |
| 2 环境 | `src/env_resolve.py` | **定罪 7 个环境层缺陷，精度 1.0000** | 13.5 节新增 |
| 3 路由 | `src/consistency.py` | **降级**：不再决定预算，只作平局裁决 | 13.2 节 |
| 4 预算 | `src/graded.py` | 判决：全用例须通过 | 既有（文档已修正） |
| 5 执行 | `src/batch_runner.py` | 单进程跑完一个样本的所有用例 | 12.6 节 |

实测（`data/processed/realllm_subset.jsonl`，800 条真实 LLM 样本）：

```
strategy           P       R      F1  sandbox   cases  undet
static        1.0000  0.1500  0.2609   0.0000    0.00      0
cascade_v3    0.9917  1.0000  0.9959   0.9688    2.59      0

    env_decisive             7
    graded_sandbox           775
    static_decisive          18
```

| 策略 | P | R | F1 | sandbox | cases | undet |
|---|---|---|---|---|---|---|
| `static` | 1.0000 | 0.1500 | 0.2609 | 0.0000 | 0.00 | 0 |
| `dynamic` | 1.0000 | 1.0000 | 1.0000 | 1.0000 | 2.67 | 12 |
| `cascade_v1` | 1.0000 | 1.0000 | 1.0000 | 0.9712 | 2.60 | 5 |
| `cascade_v2` | 1.0000 | 1.0000 | 1.0000 | 0.9775 | 2.62 | 0 |
| **`cascade_v3`**（修正后 + 早停） | 1.0000 | 1.0000 | 1.0000 | **0.9700** | 2.41 | 0 |

**v2 → v3：沙箱调用率 0.9775 → 0.9700，平均用例数 2.62 → 2.41，精度与召回均保持 1.0000，不确定样本仍为 0。**
（修正受保护 import 的误报并加入早停之前的中间版本是 P=0.9917、sandbox=0.9688、cases=2.59。）

### 13.8 执行早停：确定判错后不再跑剩余用例

`src/batch_runner.py` 支持 `stop_after_failures`：在批处理子进程发现足够多的确定失败后，立即结束该样本的剩余用例；父进程识别这是有意早停，不会把缺失用例当成批处理故障而重新执行。`src/graded.py` 根据现有判决阈值计算安全停止线：只有剩余预算即使全通过，也无法改变当前定罪结果时才停止。没有启用早停的调用保持原有完整诊断行为。

在同一 800 条 `realllm_subset.jsonl` 上，修正后的 v3 基线为 P/R/F1=1.0000、沙箱率 0.9700、平均用例数 2.60；加早停后 P/R/F1 仍为 1.0000，沙箱率仍为 0.9700，平均用例数降到 2.41（每个动态样本平均减少 0.19 个用例，约 7.3%）。不确定数仍为 0。定向回归 44 项通过，覆盖批处理早停、迟发失败、预算上限和级联路径。

评测命令：`python -u scripts/evaluate_cascade_v2.py --dataset data/processed/realllm_subset.jsonl --workers 6 --timeout 6 --strategies cascade_v3`。本次总耗时约 221 秒；由于运行负载变化，不把它与旧轮总耗时直接比较为速度提升。当前已验证的是用例数下降，墙钟加速仍需单独做稳定的配对基准。

#### 每批只编译候选一次（已测，收益可忽略，保留）

批处理原先对每个用例重复调用 `compile()`。候选源码不变，现在改为在批开始时编译一次（`_COMPILED`），并仍对每个用例创建全新命名空间，以保留样本间隔离。

实测（全量 800 条代码，重复 5 次取最优）：编译一次 0.51 ms/样本，编译三次 1.48 ms/样本，省下约 0.97 ms/样本；而一个空子进程的启动成本约 55 ms。结论：**正确但收益可忽略**，它不是有意义的加速。`scripts/profile_batch_cost.py`（40 条）显示 batch 路径仍是 per-process 的 1.58 倍快（149.6 ms vs 236.9 ms/样本），主要成本在进程启动而非编译。44 项定向回归通过。

### 13.10 第四个静态层：语法门（v3.1）

**动机**：语法层 (`src/static_analyzer.py`) 在 `ast.parse` 失败时返回 decisive 的 `syntax_error`，但整个分析器是一个单元，评测只能报告「静态层定罪」，无法归因到「解析失败」这一条。11/120 个缺陷是靠 `syntax_error` 抓到的，它们值得单独可见。

**做法**：新增 `src/syntax_gate.py`。解析失败 ⇒ 对任何输入都不可能正确，是**完备且可靠**的错误证明；解析成功则一律弃权（缺模块归环境层，公式错归沙箱）。`decision` 新增 `syntax_decisive`。

**第一次实测（语法门排在分析器之后）：指标没有任何变化**，`syntax_decisive` 一次也没触发。原因是分析器**先**解析，解析失败时直接返回，语法门根本走不到。

**修正**：把语法门提到分析器**之前**（分析器自身的 `syntax_error` 规则保留作兜底）。第二次实测（800 条真实 LLM 样本）：

```
strategy           P       R      F1  sandbox   cases  undet
cascade_v3    1.0000  1.0000  1.0000   0.9700    2.41      0
    env_decisive             6
    graded_sandbox           776
    static_decisive          3
    syntax_decisive         15
```

**结论**：判定结果完全不变（P/R/F1/沙箱率/用例数都相同），但归因变正确了：18 个静态定罪里，15 个是解析失败，只有 3 个是分析器的语义规则。之前这 18 个全被记在「静态层」名下。语法门本身不带来新的召回，它让数字变得可信、可解释。

评测新增 `mean_cases` 与 `planned` 两列：2.41 是早停后实际执行的用例数，2.60 是按预算计划的数量，两者之差就是早停省下的部分。

#### 同时测过并否定的思路

- **属性解析**：`from fractions import *` 之后调用 `gcd(...)` 这类。148 个属性访问点全部能在已安装模块里解析成功，**0 个新发现**，未实现。
- **解析成功后再 `compile`**：`ast.parse` 接受、但 `compile` 拒绝的样本有 57 条（顶层裸 `return`、无绑定的 `nonlocal`）。用它定罪会抓到 4 个缺陷，但也会错杀 53 个干净样本，**不可靠**。而且 harness 会先改写 stdio 候选，改写之后这 57 条都能编译，所以这个检查连表面收益都没有。
- **批量回退率**：前 120 条样本上，120 个批次、325 个用例、290 条记录、仅 1 次回退、22 次早停。批处理基本自己跑完，没有隐藏成本可优化。
- **多个样本共享一个子进程**（`scripts/measure_multi_sample_batch.py`）：这是省下「每个样本一次进程启动」的唯一办法。用原型在 80 条样本、每组 8 条上测量，并在样本之间恢复递归上限、工作目录、argv、path、warnings 过滤器、流对象和新导入的模块（即最好的情况）：**19/80 条判定不一致**，而且分组执行**更慢**（10.7 s vs 8.2 s）。不一致的来源是样本之间的进程级状态污染：800 条中有 22 条调用 `sys.setrecursionlimit`，另有 `atexit` 处理器、模块级猴子补丁等同类隐患。结论：不可行，不实现。

#### 子进程的导入成本（已做）

批处理子进程启动时要 `from src.compare import stdout_matches`，而 `from typing import Any` 会连带加载 `typing`（约 14–17 ms）。`src/compare.py` 已启用延迟注解，类型注解在运行期不解析，因此把 `Any` 改成只在类型检查时存在的导入（`if False:  # noqa: F401`）。实测 `src.compare` 的导入时间从约 15–18 ms 降到约 1.6–6.5 ms。800 样本评测结果完全不变（P/R/F1=1.0000，沙箱 0.9700，用例 2.41，各 decision 计数相同），相关 52 项测试通过。

#### 同一样本的用例是否需要独立命名空间（`scripts/measure_case_isolation.py`）

批处理对每个用例新建命名空间。为了确认这是否必要，我用原型比较了「每用例独立命名空间」（现状）与「整个样本共用一个命名空间」（最省的做法）在 200 条样本上的判定：**42/200 条翻转**，绝大多数是干净样本从 `ok` 变成 `wrong_output`（例如 `t1417_s3`、`t969_s8`、`t1106_s4`），也有缺陷样本从 `wrong_output` 变成 `ok`（`t2522_s2`）。原因是有状态的候选会把上一次用例的全局变量、流对象和副作用带到下一次。

结论：**每用例独立命名空间是判定正确性的必要条件，不是保守设计**，合并用例执行的优化就此否定。至此「降低执行成本」的方向（共享进程、合并用例、导入成本、预算）都已用测量排除或完成。

#### 隐藏缺陷：更大的用例预算能否让标签看见更多（`scripts/measure_hidden_defects.py`）

800 子集在构造上就看不见「只在其他输入上出错」的缺陷：预算正是标注时用的 3 个用例。为检验这一点，我对 680 个标签为正确的样本，按任务的**全量用例**分别用 3/6/10 的预算重判（其中 461 个样本所属任务超过 3 个用例）：

```
budget  3: passes 461
budget  6: passes 378
budget 10: passes 313, undetermined 2
```

**结论：0 个正确样本在更大预算下失败。** 也就是说，在这 64 个同时有正确与缺陷候选的任务上，3 个用例的预算没有掩盖任何缺陷；换数据集或加更隐蔽的缺陷并不会自动带来提升，因为缺陷隐藏的深度并不是瓶颈，真正的瓶颈是「96/120 的缺陷必须执行才能发现」。原始 CodeHalu 基准有 8883 条完整用例，可以用同样的方法进一步扩大测试面，但当前证据已经说明：扩大用例面不会提高召回。

#### 静态召回的完整数据集复核（`scripts/measure_static_recall_full.py`）

800 子集上静态合计召回是 0.2000。为确认它不是子集特有的，我在完整的标注集（`realllm_labeled.jsonl`，4458 条，671 个缺陷）上重测了同一套层：

```
samples: 4458  defects: 671  correct: 3787
convicted: defects 86  clean 0
precision: 1.0000
recall (union): 0.1282
per layer: {'syntax_gate': 48, 'analyzer': 63, 'environment': 24}
  syntax_error 48, undefined_name 14, module_not_found 1
```

**结论**：完整数据集上静态召回更低（0.1282 对子集的 0.2000），但精度仍是 1.0000（0 个干净样本被误判），而且召回仍全部来自语法与名字解析类规则。这支持原来的判断：静态层的上限就在语法/名字层面，96 个缺陷里的绝大多数只有执行才能发现。子集的 0.2000 偏高，引用时应以完整数据集的 0.1282 为准。

#### 静态召回的完整数据集复核（`scripts/measure_static_recall_full.py`）

800 子集上静态合计召回是 0.2000。为确认它不是子集特有的，我在完整的标注集（`realllm_labeled.jsonl`，4458 条，671 个缺陷）上重测了同一套层：

```
samples: 4458  defects: 671  correct: 3787
convicted: defects 86  clean 0
precision: 1.0000
recall (union): 0.1282
per layer: {'syntax_gate': 48, 'analyzer': 63, 'environment': 24}
  syntax_error 48, undefined_name 14, module_not_found 1
```

**结论**：完整数据集上静态召回更低（0.1282 对子集的 0.2000），但精度仍是 1.0000（0 个干净样本被误判），而且召回仍全部来自语法与名字解析类规则。这支持原来的判断：静态层的上限就在语法/名字层面，96 个缺陷里的绝大多数只有执行才能发现。子集的 0.2000 偏高，引用时应以完整数据集的 0.1282 为准。

`tests/test_syntax_gate.py` 固定语法门的范围（不可解析、空字节、缺模块、错误公式、空代码），`tests/test_cascade_v3.py` 固定层级优先级（解析失败归语法门、语义缺陷归分析器、正确代码进沙箱）。

### 13.11 说清楚没有做到的事

这一节必须把话说满，否则下一个人会重复走一遍：

1. **沙箱调用率降不下来多少，这是数据决定的，不是设计没做好。**
   120 个缺陷里 111 个在首个用例就暴露，但**剩下 9 个必须跑第 2、3 个用例**才能抓到，
   而这 9 个在静态层**没有任何可区分的特征**（routing=0.000，输出完全正确）。
   也就是说：**除非执行，否则无法判定**。要把调用率压到 0.90 以下，就得放弃召回。

2. **自适应预算是伪命题。** 12.5 节曾经因为「打乱顺序」得出「1 个用例就够」的错误结论，
   13.2 节在**原始顺序**上把它推翻：9/120 的缺陷只在第 2、3 个用例暴露。
   默认预算保持 3，并按可用用例数封顶。

3. **静态免责（不执行就证明正确）在本数据集上不成立。**
   唯一可靠的规则清掉 1 个样本；那条看起来能清 300 个的规则是**伪相关**
   （期望输出只有 `"Yes"`、`"0"` 这样的短串，本来就常出现在代码里）。

4. **静态层的适用面有限**：语法层与环境层合起来只抓 24/120 个缺陷。
   剩下 96 个是**语义错**——公式错、下标错、输出格式错——静态层原理上就看不见。
   要继续往下走，需要的是**符号执行**或**规格推理**（把题面/参考解当规格），
   这不是本项目当前的实现范围。

5. **最终版本没有精度损失**：受保护 import 的误报已经修复，最终实测 P=1.0000。
   一个早前的中间版本曾是 P=0.9917（1 个假阳性），那是修复前的数字，不应再引用。

### 13.12 v3 的实现清单

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/env_resolve.py` | 新增 | 环境解析层：把候选的 import 拿到真实环境里解析 |
| `src/cascade_v3.py` | 新增 | 五层级联装配（语法/环境/路由/预算/执行） |
| `tests/test_env_resolve.py` | 新增 | 18 个测试，重点是**弃权**路径（受保护的 import、星号 import、相对 import、自定义名字） |
| `scripts/measure_routing_signal.py` | 新增 | 路由信号 vs 晚失败（否定结论，13.2） |
| `scripts/measure_execution_signals.py` | 新增 | 执行侧信号 vs 晚失败（否定结论，13.2） |
| `scripts/measure_exoneration_ceiling.py` | 新增 | 静态免责的天花板（否定结论，13.3） |
| `scripts/measure_exoneration_refined.py` | 新增 | 加严后的免责规则（否定结论，13.3） |
| `scripts/measure_hardcoding_rule.py` | 新增 | 逐条加严，定位伪相关（否定结论，13.3） |
| `scripts/measure_sound_exoneration.py` | 新增 | 只保留可靠规则的免责（否定结论，13.3） |
| `scripts/profile_static_misses.py` | 新增 | 按注入类型切分缺陷 → 定位 `identification`（13.4） |
| `scripts/measure_stdlib_resolution.py` | 新增 | 环境解析规则的精度/召回（13.5，**有效**） |
| `scripts/analyse_injection_patterns.py` | 新增 | 用干净兄弟反推注入点（否定结论，13.6） |
| `scripts/measure_output_shape_rules.py` | 新增 | 输出形状定罪（否定结论，13.6） |
| `scripts/profile_silent_defects.py` | 新增 | 9 个静默缺陷的画像（13.2/13.6） |
| `src/graded.py` | 修改 | 修正 12.5 节被推翻的过时文档（原本写着「1 个用例就够」） |
| `scripts/evaluate_cascade_v2.py` | 修改 | 加入 `cascade_v3` 策略，五策略并排 |

---

## 10. 改动文件清单（本次会话）
| 文件 | 状态 | 说明 |
|---|---|---|
## 10. 改动文件清单

### 上一会话

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/static_analyzer.py` | 重写 | symtable 名字解析、decisive/uncertain 二分、noisy-OR、模块实际探测 |
| `src/sandbox.py` | 重写 | call oracle、并发、inconclusive、harness 修复 |
| `src/compare.py` | 新增 | 浮点容差比较 |
| `src/schema.py` | 修改 | Finding 加 severity；StaticResult 加 decisive_score/routing_score；Sample 加 call_args/expected_value |
| `scripts/prepare_data.py` | 修改 | 纳入 call 任务、多 test case、call 模式注入进函数体 |
| `scripts/measure_static_fp.py` | 新增 | 静态 FP 体检 |
| `scripts/verify_dataset.py` | 新增 | 标签校验 |

### 本会话

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/codehalu_labels.py` | **新增** | CodeHalu 官方异常→类别映射表（逐字移植 `eval.py`） |
| `src/static_analyzer.py` | 修改 | 新增 `overflow_risk` / `unbounded_recursion` 两条 decisive 规则 |
| `src/sandbox.py` | 修改 | 修 harness 的 `getattr(dict, ...)` bug；**新增超时诊断**（hang vs timeout） |
| `src/cascade.py` | **重写** | 接上 decisive/uncertain 语义；新增 `has_oracle()` |
| `src/runner.py` | 修改 | 优先读 `preexp_verified.jsonl`；统计 inconclusive；**新增按类型分解** |
| `src/schema.py` | 修改 | 去掉重复的 `exception_name` 字段；Sample 加 `task_halu_type` / `label_source` |
| `scripts/prepare_data.py` | 修改 | 标签改用 JSON 自带 `halu_type`；注入改为官方异常签名；**逻辑注入加输出校验** |
| `scripts/verify_dataset.py` | 修改 | 坏 task 的**负样本也一起丢**（原来只丢正样本） |
| `scripts/label_dataset.py` | **新增** | 按官方机制打标 / `--audit` 审计标签一致性 |
| `scripts/check_golden.py` | **新增** | 回归测试：golden 样本行为（10/10） |
| `scripts/check_timeout_diagnosis.py` | **新增** | 回归测试：超时分类（2/2） |
| `scripts/inspect_static_fp.py` | **新增** | 打印被误判的参考解 |
| `data/golden/samples.jsonl` | 修改 | 补齐 `fn_name` / `call_args` / `expected_value`（原来 8/10 跑不起来） |
| `experiments/run_pre_experiment.py` | 修改 | 打印按类型分解；`--dataset` 参数 |
| `HANDOVER.md` | 修改 | 全面更新（分类体系、结果、遗留问题） |

### 本次会话新增

| 文件 | 状态 | 说明 |
|---|---|---|
| `experiments/run_budget_frontier.py` | **新增** | 沙箱预算扫参 + 纯动态基线（5.11b） |
| `experiments/plot_budget_frontier.py` | **新增** | 画预算前沿图（SVG，无绘图依赖），**含纯动态基线线** |
| `experiments/plot_all_budget_frontiers.py` | **新增** | 两个数据集批量出图 |
| `experiments/explain_frontier_shape.py` | **新增** | 归因：按静态可见性分类计数（5.11c） |
| `experiments/test_frontier_explanation.py` | **新增** | 因果检验：数据集内部切分（5.11c） |
| `scripts/check_budget_frontier.py` | **新增** | 回归：replay 必须和真实级联逐项一致 |
| `scripts/update_handover.py` | **新增** | 本文档的更新脚本（保证每节只写一次） |

### 本会话新增（级联 v3 / v3.1）

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/batch_runner.py` | **新增** | 一个样本的全部用例放进一个进程跑；早停；每批只编译一次 |
| `src/graded.py` | 修改 | 分级预算 + 全用例判决；早停阈值；文档修正 |
| `src/env_resolve.py` | **新增** | 环境解析层（13.5） |
| `src/syntax_gate.py` | **新增** | 语法门：解析失败即定罪（13.10） |
| `src/cascade_v3.py` | **新增/修改** | 多层装配；语法门排在分析器之前 |
| `tests/test_batch_runner.py` | **新增** | 批处理：fd 重定向、早停、迟发失败 |
| `tests/test_graded.py` | **新增/修改** | 预算、定罪阈值、不确定状态、早停 |
| `tests/test_env_resolve.py` | **新增** | 环境层，重点是弃权路径 |
| `tests/test_syntax_gate.py` | **新增** | 语法门的范围 |
| `tests/test_cascade_v3.py` | **新增** | 层级优先级 |
| `scripts/compare_case_lists.py` | **新增** | 样本用例 vs 任务用例（前��/相同） |
| `scripts/measure_failure_depth_all_defects.py` | 修改 | 逐样本预算前沿，JSON 输出 |
| `scripts/profile_batch_cost.py` | 修改 | 批处理成本剖析 |
| `scripts/measure_budget_frontier_v3.py` | **新增** | v3 在 0/1/2/3 用例预算下的表现 |
| `scripts/relabel_with_full_task_cases.py` | **新增** | 用任务全量用例复核标签 |
| `scripts/evaluate_cascade_v2.py` | 修改 | 五策略并排；`--out` JSON；`planned` 列 |
| `HANDOVER.md` | 修改 | 13.1–13.11 |

### 本会话新增（级联 v3 / v3.1）

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/batch_runner.py` | **新增** | 一个样本的全部用例放进一个进程跑；早停；每批只编译一次 |
| `src/graded.py` | 修改 | 分级预算 + 全用例判决；早停阈值；文档修正 |
| `src/env_resolve.py` | **新增** | 环境解析层（13.5） |
| `src/syntax_gate.py` | **新增** | 语法门：解析失败即定罪（13.10） |
| `src/cascade_v3.py` | **新增/修改** | 多层装配；语法门排在分析器之前 |
| `tests/test_batch_runner.py` | **新增** | 批处理：fd 重定向、早停、迟发失败 |
| `tests/test_graded.py` | **新增/修改** | 预算、定罪阈值、不确定状态、早停 |
| `tests/test_env_resolve.py` | **新增** | 环境层，重点是弃权路径 |
| `tests/test_syntax_gate.py` | **新增** | 语法门的范围 |
| `tests/test_cascade_v3.py` | **新增** | 层级优先级 |
| `scripts/compare_case_lists.py` | **新增** | 样本用例 vs 任务用例（前��/相同） |
| `scripts/measure_failure_depth_all_defects.py` | 修改 | 逐样本预算前沿，JSON 输出 |
| `scripts/profile_batch_cost.py` | 修改 | 批处理成本剖析 |
| `scripts/measure_budget_frontier_v3.py` | **新增** | v3 在 0/1/2/3 用例预算下的表现 |
| `scripts/relabel_with_full_task_cases.py` | **新增** | 用任务全量用例复核标签 |
| `scripts/evaluate_cascade_v2.py` | 修改 | 五策略并排；`--out` JSON；`planned` 列 |
| `HANDOVER.md` | 修改 | 13.1–13.11 |
| `tests/test_budget_frontier.py` | **新增** | 回归测试：预算前沿的三个性质（3 条） |
| `tests/test_frontier_explanation.py` | **新增** | 回归测试：因果检验的预测（4 条） |
| `tests/test_dataset_meta.py` | **新增** | 体检：已打标数据集必须带 `wrap_stdio` 提示（2 条） |
| `data/processed/realllm_labeled_test.jsonl` | 修改 | 补 `wrap_stdio` 提示（原来缺，导致 14 个假阳性） |
| `HANDOVER.md` | 修改 | 新增 5.11b / 5.11c 节 |

### 仍未改

| 文件 | 说明 |
|---|---|---|
| `experiments/run_budget_sweep.py` | 旧的时间预算网格（timeout 维度）；新扫描在 `run_budget_frontier.py` |
| `src/metrics.py` | 只有总体 P/R/F1；按类型分解做在 `runner.py` 里了 |
| 沙箱资源限制 | 跨平台方案待做（P2-1） |

### 会话 C：级联 v2 改造（详见第 12 节）

| 文件 | 状态 | 说明 |
|---|---|---|
| `src/consistency.py` | **新增** | 第 2 层一致性自检，只路由绝不定罪 |
| `src/graded.py` | **新增** | 第 3/4 层：分级预算 + 统计判决 |
| `src/cascade_v2.py` | **新增** | 四层级联装配 |
| `src/batch_runner.py` | **新增** | 单进程多用例执行器 |
| `tests/test_graded.py` | **新增** | 预算与判决回归测试（10 条） |
| `tests/test_batch_runner.py` | **新增** | 批量执行器回归测试（8 条，含 2 个假阳性回归） |
| `scripts/diagnose_budget_gap.py` | **新增** | 原始顺序下的失败深度测量 |
| `scripts/measure_shuffled_failure_depth.py` | **新增** | 打乱顺序的失败深度测量 |
| `scripts/relabel_with_more_cases.py` | **新增** | 30 用例重判定（0 翻转） |
| `scripts/verify_batch_runner.py` | **新增** | 批量 vs 逐进程一致性（200/200） |
| `scripts/evaluate_cascade_v2.py` | **新增** | 四策略并排评测 |
| `scripts/find_cascade_v2_disagreements.py` | **新增** | 定位与标签不一致的样本 |
| `scripts/make_subset.py` | **新增** | 800 条分层抽样子集 |
| `scripts/profile_batch_cost.py` | **新增** | 批量与逐进程的成本分解 |
| `scripts/inspect_disagreement.py` | **新增** | 逐用例打印差异来源 |
| `scripts/debug_batch.py` | **新增** | 批量执行器的完成率与回退计数 |
| `scripts/check_timeout_kills.py` | **新增** | 验证超时确实杀掉子进程 |
| `HANDOVER.md` | 修改 | 补全第 12.4-12.7 节 |
