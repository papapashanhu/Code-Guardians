"""Append the final "why the chat keeps dying" section to HANDOVER.md.

The section is written from this script so that no bidi or right-to-left
character can land in the markdown file as a literal.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "HANDOVER.md"

MARKER = "### 5.15.1  为什么这个会话本身救不回来"

SECTION = """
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
    print(f"appended the section ({len(written)} chars total)")
    print(f"literal bidi/RTL characters in HANDOVER.md: {len(bad)}")
    if bad:
        raise SystemExit("the file still contains literal characters")


if __name__ == "__main__":
    main()
