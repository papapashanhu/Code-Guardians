"""Append the "reworked cascade" section to HANDOVER.md.

The rework is a three-tier cascade with a statistical verdict:

    static analysis (decisive conviction)
        -> consistency self-check (routing only, never convicts)
        -> graded sandbox budget (how many test cases to spend)
        -> statistical verdict (error rate over the cases that ran)

The section is a placeholder with the design and the plan; the measured
numbers are filled in once the rework has been run.  It is generated
from this script so that no bidi or right-to-left character can land in
the markdown file as a literal.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "HANDOVER.md"

MARKER = "## 12. 改造后的级联策略"

SECTION = """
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

（待填：改造完成后把数据写在这里）

| 策略 | Precision | Recall | F1 | 沙箱调用率 | 平均用例数 |
|---|---|---|---|---|---|
| 静态 | | | | | |
| 动态（基线） | | | | | |
| 级联 v1（第 11 节） | | | | | |
| **级联 v2（改造后）** | | | | | |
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
    print(f"appended the rework section ({len(written)} chars total)")
    print(f"literal bidi/RTL characters in HANDOVER.md: {len(bad)}")
    if bad:
        raise SystemExit("the file still contains literal characters")


if __name__ == "__main__":
    main()
