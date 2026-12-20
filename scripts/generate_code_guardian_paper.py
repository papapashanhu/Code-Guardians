from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "Code_Guardian_论文.docx"

DARK = "172235"
BLUE = "2D6CDF"
GREY = "5A6577"
LIGHT = "F2F5FA"


def set_east_asia(run, font: str) -> None:
    r_pr = run._element.get_or_add_rPr()
    fonts = r_pr.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, fonts)
    fonts.set(qn("w:eastAsia"), font)


def set_east_asia(run, font: str) -> None:
    r_pr = run._element.get_or_add_rPr()
    fonts = r_pr.rFonts
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, fonts)
    fonts.set(qn("w:eastAsia"), font)


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_text(cell, text: str, bold: bool = False, color: str = DARK, size: int = 9) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.space_before = Pt(0)
    r = p.add_run(str(text))
    r.bold = bold
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
    r.font.size = Pt(size)
    r.font.color.rgb = RGBColor.from_string(color)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER


def add_table(doc: Document, headers: list[str], rows: list[list], widths: list[float] | None = None, font_size: int = 9):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    for i, head in enumerate(headers):
        set_cell_shading(table.rows[0].cells[i], DARK)
        set_cell_text(table.rows[0].cells[i], head, bold=True, color="FFFFFF", size=font_size)
    for ridx, row in enumerate(rows):
        cells = table.add_row().cells
        for i, value in enumerate(row):
            if ridx % 2 == 0:
                set_cell_shading(cells[i], LIGHT)
            set_cell_text(cells[i], value, size=font_size)
    if widths:
        for row in table.rows:
            for i, width in enumerate(widths):
                row.cells[i].width = Cm(width)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return table


def add_caption(doc: Document, text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(8)
    r = p.add_run(text)
    r.font.size = Pt(9)
    r.font.color.rgb = RGBColor.from_string(GREY)
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
    return p


def add_body(doc: Document, text: str, first_indent: bool = True):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = 1.45
    p.paragraph_format.space_after = Pt(5)
    if first_indent:
        p.paragraph_format.first_line_indent = Cm(0.74)
    r = p.add_run(text)
    r.font.size = Pt(10.5)
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
    return p


def add_bullet(doc: Document, text: str, level: int = 0):
    p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
    p.paragraph_format.left_indent = Cm(0.8 + 0.5 * level)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(text)
    r.font.size = Pt(10)
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
    return p


def add_number(doc: Document, text: str):
    p = doc.add_paragraph(style="List Number")
    p.paragraph_format.left_indent = Cm(0.85)
    p.paragraph_format.line_spacing = 1.4
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run(text)
    r.font.size = Pt(10)
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
    return p


def add_code(doc: Document, text: str):
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.55)
    p.paragraph_format.right_indent = Cm(0.35)
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.15
    r = p.add_run(text)
    r.font.name = "Consolas"
    set_east_asia(r, "Consolas")
    r.font.size = Pt(8.5)
    r.font.color.rgb = RGBColor.from_string("1D3557")
    p_pr = p._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "F4F6F9")
    p_pr.append(shd)
    return p


def add_heading(doc: Document, text: str, level: int):
    p = doc.add_heading(text, level=level)
    p.paragraph_format.space_before = Pt(10 if level == 1 else 7)
    p.paragraph_format.space_after = Pt(5)
    for r in p.runs:
        r.font.name = "Times New Roman"
        set_east_asia(r, "黑体")
        r.font.color.rgb = RGBColor.from_string(DARK if level == 1 else BLUE)
    return p


def add_field(paragraph, instruction: str):
    run = paragraph.add_run()
    fld_char = OxmlElement("w:fldChar")
    fld_char.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    txt = OxmlElement("w:t")
    txt.text = "1"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([fld_char, instr, sep, txt, end])


def add_figure_placeholder(doc: Document, title: str, description: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run("【图占位】" + title)
    r.bold = True
    r.font.size = Pt(10)
    r.font.color.rgb = RGBColor.from_string(BLUE)
    set_east_asia(r, "黑体")
    add_caption(doc, description)


def config_styles(doc: Document):
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(10.5)
    for style_name, size in [("Title", 24), ("Heading 1", 15), ("Heading 2", 13), ("Heading 3", 11.5)]:
        style = doc.styles[style_name]
        style.font.name = "Times New Roman"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor.from_string(DARK if style_name in ("Title", "Heading 1") else BLUE)


def add_header_footer(section):
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = header.add_run("From Code Assistants to Code Guardians")
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor.from_string(GREY)
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = footer.add_run("Code Guardian  ·  ")
    r.font.size = Pt(8)
    r.font.color.rgb = RGBColor.from_string(GREY)
    add_field(footer, "PAGE")


doc = Document()
config_styles(doc)
section = doc.sections[0]
section.top_margin = Cm(2.3)
section.bottom_margin = Cm(2.1)
section.left_margin = Cm(2.5)
section.right_margin = Cm(2.3)
add_header_footer(section)

# ---------------- Cover ----------------
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_before = Pt(80)
r = p.add_run("From Code Assistants to Code Guardians")
r.bold = True
r.font.size = Pt(22)
r.font.color.rgb = RGBColor.from_string(DARK)
r.font.name = "Times New Roman"

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("Real-Time Hallucination Detection for AI-Generated Code in CI/CD Pipelines")
r.bold = True
r.font.size = Pt(16)
r.font.color.rgb = RGBColor.from_string(BLUE)
r.font.name = "Times New Roman"

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_before = Pt(18)
r = p.add_run("从代码助手到代码守卫：面向 CI/CD 流水线的 AI 生成代码幻觉实时检测")
r.font.size = Pt(14)
set_east_asia(r, "黑体")

doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run("项目研究论文（Word 稿）")
r.font.size = Pt(12)
r.font.color.rgb = RGBColor.from_string(GREY)
set_east_asia(r, "宋体")

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_before = Pt(10)
r = p.add_run("版本：2026-12-19  |  项目仓库：E:/vscode_py/nlp")
r.font.size = Pt(10)
r.font.color.rgb = RGBColor.from_string(GREY)

doc.add_paragraph()
add_table(
    doc,
    ["论文信息", "内容"],
    [
        ["研究对象", "AI 生成 Python 代码的执行型幻觉检测"],
        ["核心方法", "语法门、静态分析、环境解析、一致性路由、分级沙箱执行"],
        ["主数据集", "CodeHaluEval 真实 LLM 候选解 4458 条，其中幻觉 671 条"],
        ["补充数据集", "人工注入并校验样本 130 条；黄金样本 10 条"],
        ["附录", "A：OpenI 实验项目链接（待填）；B：实验结果复现步骤"],
    ],
    widths=[3.5, 11.5],
    font_size=9.5,
)
doc.add_page_break()

# ---------------- Abstract ----------------
add_heading(doc, "摘要", 1)
add_body(doc, "随着大语言模型（Large Language Model, LLM）深度参与软件生产，代码助手输出的正确性已成为持续集成与持续交付（Continuous Integration/Continuous Delivery, CI/CD）流水线中的新型质量门禁问题。代码幻觉是指模型生成的代码在语法上合法、表面上合理，但在执行时产生错误结果、破坏依赖约定或违反资源与安全约束的现象。与自然语言事实性幻觉相比，代码幻觉可由可执行测试、异常类型和运行时行为直接证伪，但现有工程实践往往依赖人工审阅或代价较高的全量动态执行，缺乏可在合并前实时运行的轻量级验证机制。")
add_body(doc, "本文提出 Code Guardian：一种面向 CI/CD 的多层级代码幻觉检测原型。系统将验证过程划分为五个成本递增的阶段：语法门、基于抽象语法树（Abstract Syntax Tree, AST）与编译器符号表的静态分析、基于 importlib 的环境解析、仅作路由的一致性自检，以及采用单进程多用例批量执行的分级沙箱。系统将静态发现严格区分为“可独立定罪（decisive）”与“仅可用于路由（routing）”两类，避免可疑但合法的代码被直接拒绝。")
add_body(doc, "实验以 CodeHaluEval 的真实 LLM 候选解为主数据集，共 4458 条样本、671 条幻觉，并以 130 条人工注入且经过执行校验的样本作为对照。全量静态复核显示，语法门、分析器与环境层合计定罪 86 条幻觉，精确率为 1.0000，召回率仅为 0.1282；在 800 条分层真实子集上，最终级联达到精确率 1.0000、召回率 1.0000、沙箱调用率 0.9700、平均执行用例数 2.41，且无无法判定样本。预算实验进一步表明：注入集约 70% 沙箱预算即可追平纯动态 F1，而真实集需 98.59%；其差异可由静态盲区比例解释——注入集为 49.2%，真实集为 86.4%。")
add_body(doc, "本文的主要结论并非“级联全面优于动态执行”，而是一条更谨慎的方法论结论：静态分析对语法与名字类错误具有零假阳性的高置信度，却对模型真实会犯的逻辑偏差近乎失明；因此，级联的收益上限由静态可见性决定。在真实数据上，动态执行证据仍是不可替代的主判据，级联的价值主要体现为少量免执行样本、更明确的责任归因以及可执行预算的可证伪分配。本文同时报告路由信号无法预测晚失败、静态免责不可用、共享进程与共享命名空间破坏判定一致性等负面结果，为后续研究划定了边界。")

p = doc.add_paragraph()
p.paragraph_format.space_before = Pt(8)
r = p.add_run("关键词：")
r.bold = True
set_east_asia(r, "黑体")
r.font.size = Pt(10.5)
r = p.add_run("代码幻觉；AI 生成代码；CI/CD；静态分析；动态沙箱；级联验证；预算前沿")
r.font.size = Pt(10.5)
set_east_asia(r, "宋体")

add_heading(doc, "Abstract", 1)
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
p.paragraph_format.line_spacing = 1.45
r = p.add_run(
    "As large language models become routine contributors to production software, the correctness of generated code has become a release-gating problem. Code hallucination denotes code that is syntactically valid and superficially plausible but fails at execution, violates dependency contracts, or breaks resource constraints. We present Code Guardian, a lightweight multi-tier verifier for CI/CD pipelines. It combines a syntax gate, AST and compiler-symbol-table analysis, environment-level import resolution, routing-only consistency checks, and graded sandbox execution with batched test cases. Static findings are separated into decisive evidence, which may convict without execution, and routing evidence, which may only allocate verification budget. On 4458 real LLM-generated samples from CodeHaluEval, the analyzed static tiers convict 86 defects at precision 1.0000 but recall 0.1282. On an 800-sample stratified subset, the final cascade reaches precision 1.0000, recall 1.0000, sandbox rate 0.9700, and 2.41 executed cases per sample with no inconclusive verdicts. Budget-frontier results show that synthetic defects and real model outputs induce radically different cost-quality curves. We conclude that static visibility, not the nominal budget, bounds the benefit of cascading, and that execution evidence remains indispensable for real code hallucinations."
)
r.font.size = Pt(10.5)
r.font.name = "Times New Roman"
p = doc.add_paragraph()
r = p.add_run("Keywords: ")
r.bold = True
r.font.size = Pt(10.5)
r = p.add_run("code hallucination; AI-generated code; CI/CD; static analysis; dynamic sandbox; cascaded verification; budget frontier")
r.font.size = Pt(10.5)
doc.add_page_break()

# ---------------- 1 Introduction ----------------
add_heading(doc, "1 引言", 1)
add_heading(doc, "1.1 背景与问题定义", 2)
add_body(doc, "AI 编码助手已从补全工具演变为能够修改仓库、调用工具并执行部署操作的智能体。伴随能力增长，其输出不再只是“看起来是否正确”的文本问题，而是会进入构建、测试与生产环境的代码 artifact。2026 年 3 月，Amazon 在一次官方说明中确认，其零售基础设施的一组高严重性事件中，仅有一件涉及 AI 辅助工具：一名工程师采纳了 AI 工具基于过时内部 wiki 推断出的不准确建议；Amazon 同时明确说明这些事件均不涉及 AI 编写的代码 [1]。这一案例仍具有工程启示：当自动化建议以高置信度呈现但未经验证即进入关键变更路径时，系统需要一个独立于生成器的验证门禁。本文并不将事故直接归因于 AI 生成代码，而是以此说明“可信外观不等于执行正确性”。")
add_body(doc, "本文将代码幻觉界定为：给定任务规格 T 与候选程序 P，若 P 在语法、标识符、依赖、资源、类型或逻辑层面构造了一个看似合理但与 T 或运行环境不一致的断言，并在执行验证中表现为异常、错误输出、卡死或兼容性失败，则称 P 为幻觉样本。该定义继承 CodeHalu/CodeHaluEval 的执行验证思想 [2]，但本研究关注检测机制而非幻觉生成模型本身。典型形态包括：调用不存在的 API、使用当前环境已移除的标准库符号、比较符方向写反、边界输入未处理、资源未释放以及死循环等。")
add_body(doc, "CI/CD 门禁带来的核心约束是延迟。若每个 AI 提交都启动完整解释器、逐个执行全部测试，验证本身会成为流水线瓶颈；若只做轻量静态检查，又会漏掉最常见、也是危害最大的逻辑偏差。因此本文研究的问题是：如何在合并前以可控成本获得尽可能高的幻觉检出率，并使静态与动态证据的边界可解释、可审计。")

add_heading(doc, "1.2 研究问题", 2)
add_number(doc, "RQ1：静态分析能否在不执行代码的前提下可靠定罪，其覆盖率与假阳性边界在哪里？")
add_number(doc, "RQ2：静态—动态级联能否减少沙箱调用，同时保持与纯动态执行相当的精确率与召回率？")
add_number(doc, "RQ3：以人工注入缺陷评测所得结论，能否外推到真实 LLM 输出？")
add_number(doc, "RQ4：静态信号能否预测测试用法的晚失败，从而支持自适应预算？如果不能，哪些优化仍然安全有效？")
add_number(doc, "RQ5：如何把验证结果以结构化反馈接入 CI/CD，使开发者既能看到判决，也能看到证据来源与建议动作？")

add_heading(doc, "1.3 贡献", 2)
add_bullet(doc, "提出一个面向 CI/CD 的五层级联验证架构，将语法门、语法级静态分析、环境解析、一致性路由和分级沙箱按证据强度与成本组织；其中一致性层被严格限制为路由层，不参与定罪。")
add_bullet(doc, "建立静态信号的二类语义：decisive 表示可独立定罪，routing 仅表示应增加验证预算。该区分解决了早期方案中“可疑即判错”导致的级联劣于纯动态的问题。")
add_bullet(doc, "系统比较人工注入集与真实 LLM 输出集，量化静态召回从 0.5077 到 0.0939 的塌陷，并用 86.4% 的真实集静态盲区解释预算前沿形状差异。")
add_bullet(doc, "报告一组经测量支持的负面结果：路由不能预测晚失败、输出邻近度无信号、静态免责不可用、跨样本共享进程与跨用例共享命名空间会破坏判定一致性。")
add_bullet(doc, "提供完整复现链条，包括标签映射、数据清洗、主实验、预算前沿、因果切分、全量静态召回复核和宽松超时消融。")

# ---------------- 2 Related Work ----------------
add_heading(doc, "2 相关工作", 1)
add_heading(doc, "2.1 代码幻觉与分类体系", 2)
add_body(doc, "Tian 等 [2] 提出 CodeHalu，将代码幻觉归纳为 mapping、naming、resource、logic 四类，并进一步细分为八个子类别；其 CodeHaluEval 基准包含 699 个任务与 8883 个样本。该工作表明代码幻觉可由执行状态、异常类型与输出偏离进行统计归纳。本工作复用其八类子类别及官方异常签名映射，但研究目标从“量化模型幻觉发生率”转向“在 CI/CD 约束下检测候选是否幻觉”。")
add_body(doc, "需要强调，benchmark 中的 halu_type 是任务级诱导类别，而不是样本级标签；样本级标签需执行推导。Code Guardian 将 CodeHalu 官方 programming_halus 异常映射逐字实现于 src/codehalu_labels.py，避免自造类别导致的循环论证。该体系也有固有局限：logic_deviation 与 logic_breakdown 都表现为“运行完成但输出错误”，仅凭异常无法区分。")

add_heading(doc, "2.2 静态分析与动态验证", 2)
add_body(doc, "静态分析具有毫秒级延迟，可发现语法错误、未定义名字、缺失模块和部分危险结构；但其本质限制是无法观察运行时输入与数据形态。动态执行通过 oracle 比对能发现逻辑偏差，但需要进程启动、依赖准备、超时诊断与资源隔离。本文并不提出新的通用程序分析理论，而是研究两类证据在预算受限场景下的组合策略，并特别关注真实模型输出中的合法但潦草写法如何造成静态误报。")

add_heading(doc, "2.3 CI/CD 中的质量门禁与结构化反馈", 2)
add_body(doc, "传统 CI 质量门禁以单元测试、linter 与 SAST 为主，通常假设代码由人编写且缺陷分布相对稳定。AI 生成代码引入了新特征：错误可能表面高度连贯、缺陷集中在逻辑层、同一任务多个候选之间存在同源变体。本文将验证结果统一为结构化字段，包括 predicted、decision、used_sandbox、cases_run、cases_planned、error_rate、inconclusive、category、rules 与 detail，使 CI 可按阈值策略分别处理“拒绝”“需人工复核”“证据不足”三类结果。")

# ---------------- 3 Taxonomy ----------------
add_heading(doc, "3 代码幻觉分类体系", 1)
add_body(doc, "本文采用 CodeHaluEval 的八类执行型分类作为基础，并补充工程可检测性视角。表 1 给出类别、典型证据与主要检测阶段。")
add_table(
    doc,
    ["类别", "典型表现", "主要证据", "主要检测阶段"],
    [
        ["identification", "未定义标识符、错误属性、旧版 API 名", "NameError / AttributeError", "静态名字解析、环境解析、沙箱"],
        ["external_source", "缺失模块或不可用外部依赖", "ImportError / ModuleNotFoundError", "环境解析、沙箱"],
        ["structural_access", "越界索引、错误键访问", "IndexError / KeyError", "静态规则、沙箱"],
        ["physical_constraint", "无界递归、死循环、资源耗尽", "RecursionError / MemoryError / hang", "沙箱与超时诊断"],
        ["calculate_boundary", "数值溢出、迭代终止异常", "OverflowError / StopIteration", "静态保守规则、沙箱"],
        ["data_compliance", "类型不兼容、非法值、除零", "TypeError / ValueError / ZeroDivisionError", "沙箱为主"],
        ["logic_deviation", "可运行但答案错误", "输出与期望不一致", "沙箱 oracle"],
        ["logic_breakdown", "整体逻辑崩溃但异常签名不可分", "输出错误或无官方专属异常", "沙箱 oracle；标签层面有限"],
    ],
    widths=[3.2, 5.5, 4.1, 4.2],
    font_size=8.5,
)
add_caption(doc, "表 1  代码幻觉分类、证据与检测阶段（依据 CodeHalu 官方异常映射与本项目实现）")
add_body(doc, "从工程角度可进一步分为三类可见性。第一类是语法可见：解析失败或不满足语言基本约束；第二类是环境可见：当前解释器与依赖环境明确无法提供请求的模块或名字；第三类是执行可见：只有运行候选并比对输出才能发现。真实 LLM 数据的主要挑战在于第三类占绝大多数，因而静态层即便零假阳性，也不可能成为主判据。")

# ---------------- 4 Method ----------------
add_heading(doc, "4 方法", 1)
add_heading(doc, "4.1 系统总览", 2)
add_body(doc, "图 1 给出系统数据流。输入为单位候选样本，包含源码、执行模式、测试用例、任务级诱导类别与标签来源。输出为结构化判定及证据。五层按“证明成本递增、证明能力递减”的顺序排列：越早的层越便宜，但能证明的错误类型越窄；越晚的层越昂贵，但能覆盖逻辑偏差。")
add_figure_placeholder(doc, "图 1  Code Guardian 五层级联架构", "图注：候选代码依次经过语法门、静态分析、环境解析、一致性路由与分级沙箱；前三层可定罪，一致性层只路由，沙箱给出最终执行证据。")
add_code(doc, "输入样本\n  → [L1 语法门]             解析失败 ⇒ syntax_decisive\n  → [L2 静态分析]           decisive_score ≥ 0.80 ⇒ static_decisive\n  → [L3 环境解析]           模块/名字在当前环境不存在 ⇒ env_decisive\n  → [L4 一致性自检]          routing_score 只影响预算，永不定罪\n  → [L5 分级沙箱]           单进程多用例、安全早停、统计判决\n  → 结构化结果 + CI 反馈")

add_heading(doc, "4.2 第一层：语法门", 2)
add_body(doc, "语法门只执行一次 ast.parse。解析失败意味着对任何输入都不可能产生预期输出，因而是完备且可靠的错误证明；解析成功则一律弃权，即使源码中可能存在运行时错误。该层被置于静态分析之前，原因是分析器本身也先解析源码，若后置则解析失败总会被分析器吞掉，无法形成独立归因。设 P 为候选程序，G(P)=1 表示解析失败，则判决为 G(P) ⇒ hallucination，且该蕴含不依赖测试用例。")

add_heading(doc, "4.3 第二层：语法级静态分析", 2)
add_body(doc, "静态分析使用 ast 规则与 Python 编译器 symtable 进行名字解析。symtable 直接利用编译器作用域规则，正确处理推导式变量、match 捕获、global/nonlocal、嵌套闭包等形态；早期手写作用域访问器在 CodeHalu 参考解上产生约 34% 假阳性。规则被严格分为 decisive 与 uncertain。decisive 包括 syntax_error（1.00）、undefined_name（0.95）、module_not_found（0.92）、empty_list_index（0.92）、div_by_zero（0.92）等；uncertain 包括 third_party_import、bare_except、mutable_default、open_without_with、unbounded_recursion 与 while_true_no_break 等。uncertain 使用 noisy-OR 聚合：s = 1 − Π(1 − sᵢ)，并封顶 0.60，以防单一弱信号拉满总分。")
add_body(doc, "真实模型输出暴露了七类静态假阳性形态，包括受保护的 import、从未调用的函数中的名字、跨作用域赋值、死分支、object.__new__ 间接引用类、作为哨兵的除零以及只出现在类型注解中的名字。系统为每种形态加入窄范围弃权逻辑。该过程说明：判决性规则必须在真实输出上体检，否则一条误报就会让 CI 拒绝正确提交。")

add_heading(doc, "4.4 第三层：环境解析", 2)
add_body(doc, "环境解析层使用 importlib.util.find_spec 与 importlib.import_module 回答两个无需执行候选即可判定的问题：模块是否已安装，以及 from-import 的名字是否存在。例如 Python 3.9 移除 fractions.gcd 后，from fractions import gcd 可由环境直接证伪。为保证可靠性，该层对以下情况弃权：受 try/if/loop/with 保护的 import、星号导入、相对导入、平台或进程相关模块、候选自己定义的名字。该层在 800 条子集上单独触发 7 条幻觉、0 条正确样本，精度 1.0000；在完整级联中贡献 6 次额外定罪。")

add_heading(doc, "4.5 第四层：一致性路由", 2)
add_body(doc, "一致性自检检测“逻辑偏差可能留下的形状”：未使用参数、分支返回值类型不一致、末尾可能落到 None、对疑似实数使用整除、循环变量被重新赋值、对参数首元素无守卫访问等。这些规则在正确代码中也会触发，因此绝不定罪，只产生 routing_score 并影响测试用例预算。早期实验表明， routing_score 对“晚失败”无预测力：9 个晚失败中 8 个分数为 0，而触发规则的样本中仅 1.1% 是晚失败。因此 v3 将该层降级为平局裁决与诊断辅助，而不是自适应预算的主依据。")

add_heading(doc, "4.6 第五层：分级沙箱与批量执行", 2)
add_body(doc, "沙箱为每个样本创建独立子进程，并支持两类 oracle：call 模式通过 getattr 调用目标方法并序列化返回值；stdio 模式将输入写入真实文件描述符并通过 src.compare.stdout_matches 比对输出，浮点结果采用 rel_tol=1e−6。模型生成的 stdio 代码常把 return 写在循环内部，系统复用 benchmark 的 stdio→函数重写策略，避免把 harness 限制误判为候选缺陷。")
add_body(doc, "超时语义被拆分为 hang 与 inconclusive。若加长预算重跑后仍在用户代码中卡死，则判为 physical_constraint；若只是机器负载导致慢，则判为无法判定。并发诊断使用 _ExclusiveGate 阻止新的 worker 在诊断期间启动，避免“慢但正确”的样本在 12 并发下被误判。")
add_body(doc, "成本优化集中在进程而非用例数。实测显示一次执行约 54.6 ms，其中解释器启动约 33.2 ms，占 61%；因此 batch_runner 将同一样本的多个用例放入一个进程，每用例使用全新命名空间、重定向真实 fd 0/1 与 sys.__stdout__，并在用例结束时立即执行 atexit 处理器。200 条对照中批量与逐进程判定一致率为 200/200，三用例样本从约 514 ms 降至约 171 ms。安全早停仅在“剩余预算即使全部通过也无法改变定罪”时启用。")

add_heading(doc, "4.7 资源限制与跨平台实现", 2)
add_body(doc, "Unix 路径由子进程在用户代码执行前调用 resource.setrlimit，限制地址空间、CPU 时间、进程数与文件大小，并禁用 core dump。Windows 路径由父进程创建 Job Object，施加内存与活动进程数上限，并在超时时关闭 job 以杀掉整棵进程树。由于 Windows 在进程已属于 job 时会拒绝 JOB_OBJECT_LIMIT_PROCESS_TIME，CPU 时间由墙钟超时和 kill-on-close 兜底；Windows Job Object 也不提供文件大小限制。实现细节在 describe() 中如实报告，不声称超过平台实际能力。")

add_heading(doc, "4.8 CI/CD 集成与结构化反馈", 2)
add_body(doc, "系统输出包含决策路径与规则名，可映射为三类 CI 动作：static_decisive/env_decisive/syntax_decisive 直接阻断并提示证据行号；graded_sandbox 且失败时阻断并附首个失败用例、异常名与类别；inconclusive 或 undetermined 转入人工复核或扩大预算重跑。建议以 check 模式运行：普通 PR 使用 3 用例与 6 秒名义超时；release 分支可扩大 cases-file 到任务全量用例；高负载 runner 应降低并发或启用诊断闸门。一键修正建议应只针对规则可定位的类别生成，例如旧版 API 名替换、缺失 import 补全与资源作用域改写；对逻辑偏差不应自动生成“看似确定”的修复。")

# ---------------- 5 Experimental Setup ----------------
add_heading(doc, "5 实验设置", 1)
add_heading(doc, "5.1 数据集", 2)
add_table(
    doc,
    ["数据集", "规模", "幻觉数", "标签来源", "用途"],
    [
        ["golden", "10", "4", "手写", "冒烟与行为回归"],
        ["注入（已校验）", "130", "65", "参考解 + 类型注入 + 执行校验", "受控对照，配对平衡"],
        ["真实 LLM 全量", "4458", "671", "执行推导", "主结果、全量静态复核"],
        ["真实 LLM 子集", "800", "120", "分层抽样", "级联版本演进、预算消融"],
    ],
    widths=[3.5, 2.0, 2.0, 5.0, 5.0],
    font_size=8.8,
)
add_caption(doc, "表 2  实验数据集概览")
add_body(doc, "真实 LLM 集来自 CodeHaluEval 中 448 个任务的 solutions[1:] 候选解，共 4459 条候选；经打标与清洗后实验集为 4458 条。测试用例按任务单独存储，避免把每个用例复制到每个样本导致文件膨胀。真实集中 logic_deviation 为 516 条，占幻觉的 76.9%；注入集则按八类近似均匀分布，幻觉率为 50.0%。两者不可互换结论。")

add_heading(doc, "5.2 比较策略与指标", 2)
add_bullet(doc, "static：仅使用静态分析器；不进入沙箱。")
add_bullet(doc, "dynamic：每个样本进入沙箱；以全用例或标注用例执行。")
add_bullet(doc, "cascade v1：decisive 定罪，其余进沙箱。")
add_bullet(doc, "cascade v2：加入一致性路由与分级预算，批量执行。")
add_bullet(doc, "cascade v3/v3.1：语法门前置、环境解析层加入、路由降级、安全早停与归因修正。")
add_body(doc, "指标包括 precision、recall、F1、p50/p95 延迟、沙箱调用率、平均用例数、inconclusive 数量以及按类别分解的 tp/fp/fn/tn。预算前沿以沙箱调用率为横轴，而非超时时间；早期 timeout 网格因解释器启动成本约为 30 ms 而产生伪曲线，已弃用。")

add_heading(doc, "5.3 标签可靠性与一致性检查", 2)
add_body(doc, "打标与实验必须使用同一套 stdio 重写与 oracle；早期因为打标重写而实验不重写，造成 288 个 “return outside function” 假阳性。修复后 check_label_runner_agreement 在 300 条样本上达到 300/300 一致。用最多 20 个用例复核 300 条正确样本，0 条翻转；用最多 30 个用例复核 680 条子集正确样本，同样 0 条翻转。")

# ---------------- 6 Results ----------------
add_heading(doc, "6 实验结果", 1)
add_heading(doc, "6.1 主结果：真实 LLM 全量与子集", 2)
add_body(doc, "全量性能表来自早期 runner 口径（4468 条，含 golden；timeout=5s）。该口径下静态、动态与 v1 级联的 precision 均为 1.000，静态 recall 为 0.146，动态与级联 recall 均为 1.000；但动态有 12 条、级联有 21 条 inconclusive。后续批量执行版本消除了这些无法判定样本，并在 800 条分层子集上给出更稳定的最终 v3 结果。两类数字必须分开引用。")
add_table(
    doc,
    ["策略", "数据规模", "Precision", "Recall", "F1", "p50", "沙箱率", "无法判定"],
    [
        ["static", "4468（早期）", "1.000", "0.146", "0.255", "3.8 ms", "0%", "0"],
        ["dynamic", "4468（早期）", "1.000", "1.000", "1.000", "415 ms", "100%", "12"],
        ["cascade v1", "4468（早期）", "1.000", "1.000", "1.000", "550 ms", "97.25%", "21"],
        ["cascade v3", "800（最终）", "1.000", "1.000", "1.000", "—", "97.00%", "0"],
    ],
    widths=[2.2, 2.7, 2.0, 1.8, 1.5, 1.8, 2.0, 2.2],
    font_size=8.3,
)
add_caption(doc, "表 3  真实 LLM 数据上的策略对比。注意 4468 条早期口径与 800 条最终 v3 口径不可直接逐格比较。")
add_body(doc, "在最终 v3 子集中，归因计数为：syntax_decisive 15、static_decisive 3、env_decisive 6、graded_sandbox 776。静态合计免跑 24/800 个样本，沙箱调用率由 1.0000 降至 0.9700；平均计划用例数 2.60，早停后实际执行 2.41，减少约 7.3%。v2 相比纯动态把无法判定从 12 降为 0，这是其严格增益；v3 继承该性质并保持 P/R/F1=1.0000。")

add_heading(doc, "6.2 注入集与真实集的对照", 2)
add_table(
    doc,
    ["策略", "注入集 P", "注入集 R", "注入集 F1", "真实集 P", "真实集 R", "真实集 F1"],
    [
        ["static", "1.000", "0.508", "0.674", "1.000", "0.094", "0.172"],
        ["dynamic", "1.000", "0.985", "0.992", "1.000", "1.000", "1.000"],
        ["cascade", "1.000", "1.000", "1.000", "1.000", "1.000", "1.000"],
    ],
    widths=[2.6, 2.3, 2.3, 2.3, 2.3, 2.3, 2.3],
    font_size=8.5,
)
add_caption(doc, "表 4  注入集（130）与真实集（4458）对照。真实集静态召回采用 dataset_comparison 的 0.0939 口径；全量静态层复核见 6.4 节。")
add_body(doc, "静态召回从 0.5077 降至 0.0939，约 5.4 倍差距。原因是注入缺陷按静态可判定形态挑选，而真实幻觉中 76.9% 是可运行但答案错误的 logic_deviation。任何只报告合成缺陷检出率的检测工作，都会系统性高估静态分析价值。")

add_heading(doc, "6.3 静态层全量复核与规则价值", 2)
add_body(doc, "本次重新运行 scripts/measure_static_recall_full.py 得到：4458 条样本、671 条幻觉、3787 条正确；三层并集定罪 86 条幻觉、0 条正确样本，precision=1.0000，union recall=0.1282。按层计数为 environment 24、syntax_gate 48、analyzer 63（存在重叠）；规则计数为 syntax_error 48、undefined_name 14、module_not_found 1。按任务诱导类别看，identification 54/352、external_source 11/23、calculate_boundary 3/7，而 logic_deviation 仅 4/52。该结果支持“静态层对看得见的错误完全正确，对模型真正会犯的错误几乎失明”的结论。")

add_heading(doc, "6.4 预算前沿与因果检验", 2)
add_table(
    doc,
    ["数据集", "静态可证", "仅可疑", "完全盲区", "追平基线预算", "基线 F1"],
    [
        ["注入集（130）", "33 (50.8%)", "0 (0.0%)", "32 (49.2%)", "70.00%", "0.9922"],
        ["真实集（4458）", "63 (9.4%)", "28 (4.2%)", "580 (86.4%)", "98.59%", "1.0000"],
    ],
    widths=[3.2, 3.0, 2.8, 3.0, 3.0, 2.4],
    font_size=8.7,
)
add_caption(doc, "表 5  静态可见性与预算前沿。预算定义为按静态风险排序后实际执行的样本比例。")
add_body(doc, "数据集内部切分提供了更干净的因果证据：注入集 visible 半区在 0% 预算即达 F1=1.000，blind 半区需 100%；真实集 visible 半区在 10.01% 预算达 F1=1.000，blind 半区需 100%。因此前沿形状由静态可见性决定，而不是预算大小或类别分布差异造成的伪相关。整个前沿上 precision 保持 1.000，说明削减预算只导致漏检，不导致误伤。")

add_heading(doc, "6.5 成本消融与负面结果", 2)
add_body(doc, "用例预算方面，原始顺序下 120 个缺陷中 111 个在 case 0 暴露，7 个在 case 1，2 个在 case 2；1 用例漏 7.5%，2 用例漏 1.7%，3 用例不漏。因此 3 用例是必要预算，扩展更多用例未带来标签翻转。单个进程服务多个样本的方案在 80 条样本上产生 19/80 判定不一致且更慢，原因是递归上限、atexit 与猴子补丁等进程级状态污染；每用例共享命名空间在 200 条中造成 42 条翻转。两项优化均被否决。")
add_body(doc, "本次新增的宽松超时消融在 40 条带用例样本上运行 measure_generous_timeout.py，比较 generous_factor=4.0 与 1.0：两次判定记录完全相同，0 条差异；耗时为 6.1s 与 5.8s。由于该消融只测 40 条且串行执行，不能据此删除宽松超时；它说明在当前样本上 generosity 未改变 verdict，但删除后仍需更大样本验证。")
add_bullet(doc, "路由预测晚失败：9 个晚失败中 8 个 routing=0；规则触发样本中仅 1.1% 为晚失败。")
add_bullet(doc, "输出邻近度：9 个静默缺陷的首个用例输出全部 closeness=1.00。")
add_bullet(doc, "静态免责：表面可清 300 条正确样本的规则同时清掉 17 条缺陷；加严后命中降到 0 或 1。")
add_bullet(doc, "干净兄弟反推注入点：差异多为整段重写，无法定位局部注入。")
add_bullet(doc, "输出形状规则：34 个可静态确定样本中只抓到 2 个。")
add_bullet(doc, "low 阈值：有 routing 信号与无 oracle 的样本集合不相交，是死参数。")

# ---------------- 7 Discussion ----------------
add_heading(doc, "7 讨论", 1)
add_heading(doc, "7.1 为什么静态精确而低覆盖", 2)
add_body(doc, "语法错误、未定义名字和缺失依赖具有可判定性，因此静态层可以做到零假阳性；但真实模型的主要错误是“跑得通但算错”。这类错误依赖输入、数据流和程序语义，不执行就没有观测。静态层的价值不是替代动态验证，而是以近乎零成本移除少量确定错误并提供责任归因。")

add_heading(doc, "7.2 静态精度是级联收益的前置条件", 2)
add_body(doc, "早期静态阶段 precision 为 0.803 时，级联 F1 为 0.981，反而低于纯动态；修复到 1.000 后级联才与纯动态持平并节省约 2% 沙箱。因此“静态+动态”不是天然增益结构。若静态误报会直接定罪，任何一条误报都会污染最终结果；保守弃权比激进覆盖更重要。")

add_heading(doc, "7.3 正确性优先于加速", 2)
add_body(doc, "多次优化尝试都改变了判定：批处理只重定向 sys.stdin 会让 open(0).read() 样本误判；共享命名空间会让有状态候选将上一用例副作用带入下一用例；并发超时诊断会在高负载下把慢程序误判为死循环。最终设计选择保留进程隔离与每用例命名空间，只做被 200/200 一致性验证的批处理。对 CI 而言，误拒正确提交的代价通常高于多花几百毫秒。")

add_heading(doc, "7.4 威胁效度", 2)
add_bullet(doc, "内部效度：标签由执行与官方异常映射推导，与判决同源；通过 20/30 用例复核与 stdio 一致性检查缓解，但不能覆盖无限输入空间。")
add_bullet(doc, "外部效度：实验限定 Python 与 CodeHaluEval 任务分布，未覆盖多语言、企业私有 API 与真实 CI 依赖矩阵。")
add_bullet(doc, "构造效度：沙箱能限制资源，但尚未实现完整文件系统与网络隔离；不适合直接执行不可信任意代码。")
add_bullet(doc, "可靠性：墙钟延迟受机器负载影响；本文更多报告用例数、沙箱率与 decision 计数，而不把单次墙钟加速作为强结论。")
add_bullet(doc, "事件背景效度：Amazon 官方明确声明其相关事件不涉及 AI 编写代码，本文仅将其作为自动建议需独立验证的动机，不作为 AI 代码导致事故的直接证据。")

# ---------------- 8 Conclusion ----------------
add_heading(doc, "8 结论与未来工作", 1)
add_body(doc, "本文提出并评估了 Code Guardian，一个面向 CI/CD 的多层级 AI 生成代码幻觉检测器。实验表明：静态层可以零假阳性定罪语法与名字类错误，但在真实 LLM 输出上召回仅 0.1282；最终级联在 800 条子集上达到 P/R/F1=1.0000、沙箱率 0.9700、平均执行 2.41 个用例且无无法判定样本；预算前沿的陡峭程度由静态可见性决定，而非单纯由预算大小决定。对真实代码幻觉而言，执行证据不是昂贵的补充，而是不可替代的主证据。")
add_body(doc, "未来工作包括：实现文件系统与网络隔离；扩展到多语言与多 Python 版本；引入符号执行、不变量推断或规格相似度作为新信号；在固定硬件上进行配对墙钟基准；以及在真实 PR 流量中评估误拒率、开发者接受率与一键修复质量。")

# ---------------- References ----------------
add_heading(doc, "参考文献", 1)
refs = [
    "[1] Amazon Staff. Correcting the Financial Times report about recent Amazon.com service incidents and AI. 2026-03-11. https://www.aboutamazon.com/news/company-news/amazon-outage-ai-financial-times-correction",
    "[2] Yuchen Tian, Weixiang Yan, Qian Yang, Xuandong Zhao, Qian Chen, Wen Wang, Ziyang Luo, Lei Ma, Dawn Song. CodeHalu: Investigating Code Hallucinations in LLMs via Execution-based Verification. arXiv:2405.00253, 2024. https://arxiv.org/abs/2405.00253",
    "[3] Yuchen Tian et al. CodeHaluEval benchmark and official evaluation scripts. https://github.com/yuchen814/CodeHalu",
    "[4] Mark Chen et al. Evaluating Large Language Models Trained on Code. arXiv:2107.03374, 2021.",
    "[5] Dan Hendrycks et al. Measuring Coding Challenge Competence With APPS. NeurIPS Datasets and Benchmarks, 2021.",
    "[6] Carlos E. Jimenez et al. SWE-bench: Can Language Models Resolve Real-World GitHub Issues? ICLR, 2024.",
    "[7] Ziqi Zhang et al. Siren's Song in the AI Ocean: A Survey on Hallucination in Large Language Models. arXiv:2309.01219, 2023.",
    "[8] Xiaocheng Ji et al. Survey of Hallucination in Natural Language Generation. ACM Computing Surveys, 2023.",
]
for ref in refs:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.75)
    p.paragraph_format.first_line_indent = Cm(-0.75)
    p.paragraph_format.line_spacing = 1.3
    r = p.add_run(ref)
    r.font.size = Pt(9.5)
    r.font.name = "Times New Roman"
    set_east_asia(r, "宋体")
doc.add_page_break()

# ---------------- Appendix A ----------------
add_heading(doc, "附录 A  实验项目与数据链接", 1)
add_body(doc, "OpenI 实验项目链接：待填写。", first_indent=False)
add_body(doc, "第三方基准仓库：https://github.com/yuchen814/CodeHalu", first_indent=False)
add_body(doc, "CodeHalu 论文：https://arxiv.org/abs/2405.00253", first_indent=False)
add_body(doc, "本地项目根目录：E:/vscode_py/nlp", first_indent=False)
add_body(doc, "说明：OpenI 链接在提交平台后直接替换本附录第一行的“待填写”即可；论文正文无需改动。")

# ---------------- Appendix B ----------------
add_heading(doc, "附录 B  实验结果复现步骤", 1)
add_heading(doc, "B.1 环境与数据准备", 2)
add_number(doc, "使用 Python 3.12（其他 3.10+ 版本原则上可用，但资源限制与 symtable 行为可能有差异）。")
add_number(doc, "进入项目根目录：cd E:\\vscode_py\\nlp")
add_number(doc, "创建并激活虚拟环境：python -m venv .venv; .\\.venv\\Scripts\\activate")
add_number(doc, "安装依赖：pip install -r requirements.txt；如需生成 Word，另安装 python-docx。")
add_number(doc, "若 third_party/CodeHalu/benchmarks 缺失，运行：python scripts\\download_data.py 重新浅克隆基准仓库。")
add_number(doc, "确认关键数据文件存在：data/processed/preexp_verified.jsonl、data/processed/realllm_labeled.jsonl、data/processed/realllm_subset.jsonl、data/processed/realllm_candidates_cases.json。")

add_heading(doc, "B.2 快速验证", 2)
add_code(doc, "python scripts\\check_payload_safe.py --scan-all\npython -m pytest tests/ -q\npython scripts\\check_golden.py\npython scripts\\check_timeout_diagnosis.py\npython scripts\\check_label_runner_agreement.py --input data\\processed\\realllm_labeled.jsonl --limit 300 --workers 12")
add_body(doc, "若 pytest 在当前机器挂起，可分批运行 tests/test_static.py、tests/test_syntax_gate.py、tests/test_env_resolve.py、tests/test_cascade_v3.py 等文件；本论文的数字不依赖现场重跑测试，而依赖已落盘结果及本附录列出的实验脚本。")

add_heading(doc, "B.3 重建真实 LLM 标签（可选，耗时较长）", 2)
add_code(doc, "python scripts\\prepare_realllm_dataset.py --max-candidates 12\npython scripts\\label_realllm.py `\n  --input data\\processed\\realllm_candidates.jsonl `\n  --cases data\\processed\\realllm_candidates_cases.json `\n  --output data\\processed\\realllm_labeled.jsonl `\n  --timeout 5.0 --max-cases 3 --workers 12")
add_body(doc, "已有 realllm_labeled.jsonl 时可跳过。注意打标与实验必须使用同一套 wrap_stdio 提示与 oracle，否则会产生大量假阳性。")

add_heading(doc, "B.4 主结果实验", 2)
add_code(doc, "python experiments\\run_dataset_comparison.py --timeout 5.0 --workers 12\npython experiments\\run_pre_experiment.py --dataset data\\processed\\realllm_labeled.jsonl --timeout 5.0 --workers 12\npython -u scripts\\evaluate_cascade_v2.py --dataset data\\processed\\realllm_subset.jsonl --workers 6 --timeout 6 --strategies static,dynamic,cascade,cascade_v2,cascade_v3 --out data\\processed\\eval_cascade_v3.json")
add_body(doc, "表 4 对应 run_dataset_comparison.py 输出的 results/dataset_comparison.json；表 3 早期口径对应 results/preexp_summary.json；最终 v3 计数对应 data/processed/eval_cascade_v3.json。")

add_heading(doc, "B.5 全量静态召回复核", 2)
add_code(doc, "python scripts\\measure_static_recall_full.py --input data\\processed\\realllm_labeled.jsonl")
add_body(doc, "预期输出：samples=4458、defects=671、correct=3787、convicted defects=86、convicted clean=0、precision=1.0000、recall(union)=0.1282；分层为 environment=24、syntax_gate=48、analyzer=63。运行过程中会出现候选代码自身的 SyntaxWarning，不影响统计。")

add_heading(doc, "B.6 预算前沿与因果检验", 2)
add_code(doc, "python experiments\\run_budget_frontier.py\npython experiments\\explain_frontier_shape.py\npython experiments\\test_frontier_explanation.py")
add_body(doc, "表 5 来自 results/frontier_explanation.json 与 results/frontier_split_test*.json；前沿曲线文件为 results/budget_frontier_{realllm,injected}.{csv,json,svg}。真实曲线在报告示意图中为趋势表达，正式引用应使用 CSV/JSON 原始点。")

add_heading(doc, "B.7 成本与消融实验", 2)
add_code(doc, "python scripts\\analyse_cascade_value.py --mode both --limit 300 --max-cases 20 --workers 12\npython scripts\\verify_batch_runner.py\npython scripts\\measure_budget_frontier_v3.py\npython scripts\\measure_generous_timeout.py --limit 40 --timeout 6 --factors 4,1")
add_body(doc, "宽松超时消融本次实测输出：factor 4.0 耗时 6.1s，factor 1.0 耗时 5.8s，0 条判定差异。该命令完整数据上的运行时间显著更长，应在负载稳定环境下重复。")

add_heading(doc, "B.8 结果文件索引", 2)
add_table(
    doc,
    ["文件", "对应论文内容"],
    [
        ["results/dataset_comparison.json", "表 4：注入集与真实集对照"],
        ["results/preexp_summary.json", "表 3：4468 条早期三策略性能"],
        ["data/processed/eval_cascade_v3.json", "表 3：800 条 v3 最终计数"],
        ["results/frontier_explanation.json", "表 5：静态可见性归因"],
        ["results/frontier_split_test*.json", "6.4 节 visible/blind 因果切分"],
        ["results/budget_frontier_*.csv/json/svg", "预算前沿原始数据与图"],
        ["results/routing_vs_late_failure.json", "6.5 节路由负面结果"],
        ["results/sound_exoneration.json", "6.5 节静态免责负面结果"],
        ["results/batch_verification.txt", "批量执行一致性 200/200"],
        ["data/processed/budget_frontier_v3.json", "用例预算消融"],
    ],
    widths=[7.5, 9.5],
    font_size=8.8,
)

# Final page number note
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_before = Pt(18)
r = p.add_run("— 论文正文结束 —")
r.font.color.rgb = RGBColor.from_string(GREY)
r.font.size = Pt(9)
set_east_asia(r, "宋体")

doc.core_properties.title = "From Code Assistants to Code Guardians: Real-Time Hallucination Detection for AI-Generated Code in CI/CD Pipelines"
doc.core_properties.subject = "Code Guardian project paper"
doc.core_properties.author = "Code Guardian Team"
doc.core_properties.keywords = "code hallucination; CI/CD; static analysis; dynamic sandbox"

doc.save(OUT)
print(OUT)
