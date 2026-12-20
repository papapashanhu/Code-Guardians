from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib import font_manager

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "code_guardian_final_report.pdf"

font_path = r"C:\Windows\Fonts\msyh.ttc"
if not Path(font_path).exists():
    font_path = r"C:\Windows\Fonts\simhei.ttf"
font_manager.fontManager.addfont(font_path)
cn_font = font_manager.FontProperties(fname=font_path).get_name()
plt.rcParams["font.family"] = [cn_font, "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

PAGE_W, PAGE_H = 8.27, 11.69
DARK = "#172235"
BLUE = "#2D6CDF"
TEAL = "#1F9D8D"
AMBER = "#D9A441"
RED = "#C5504B"
LIGHT = "#F5F7FB"
GREY = "#5A6577"


def new_page(title, subtitle=None, page_no=None):
    fig = plt.figure(figsize=(PAGE_W, PAGE_H), facecolor="white")
    fig.text(0.08, 0.945, title, fontsize=19, color=DARK, weight="bold", va="top")
    if subtitle:
        fig.text(0.08, 0.912, subtitle, fontsize=10.5, color=GREY, va="top")
    yy = 0.900 if subtitle else 0.918
    line_ax = fig.add_axes([0, 0, 1, 1])
    line_ax.plot([0.08, 0.92], [yy, yy], color=BLUE, lw=1.3)
    line_ax.set_xlim(0, 1)
    line_ax.set_ylim(0, 1)
    line_ax.axis("off")
    if page_no is not None:
        fig.text(0.92, 0.035, str(page_no), fontsize=8.5, color=GREY, ha="right")
        fig.text(0.08, 0.035, "Code Guardian Final Report", fontsize=8, color=GREY)
    return fig


def wrap(text, width=54):
    lines, current = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current = ""
            continue
        trial = current + ch
        visual = sum(1.8 if ord(c) > 127 else 1 for c in trial)
        if visual > width and current:
            lines.append(current)
            current = ch
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def bullets(fig, items, y=0.855, x=0.09, fontsize=10.2, leading=0.027, width=88):
    for item in items:
        lines = wrap(item, width)
        fig.text(x, y, "•", fontsize=fontsize, color=BLUE, va="top")
        fig.text(x + 0.022, y, "\n".join(lines), fontsize=fontsize,
                 color=DARK, va="top", linespacing=1.35)
        y -= leading * max(1, len(lines)) + 0.008
    return y


def box(fig, x, y, w, h, title, value, color=BLUE):
    ax = fig.add_axes([x, y, w, h])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.add_patch(plt.Rectangle((0.02, 0.08), 0.96, 0.84, facecolor=LIGHT,
                               edgecolor=color, lw=1.4))
    ax.text(0.5, 0.65, value, ha="center", va="center", fontsize=19,
            color=color, weight="bold")
    ax.text(0.5, 0.27, title, ha="center", va="center", fontsize=9.5, color=DARK)


def table(fig, x, y, w, headers, rows, col_widths=None, fontsize=8.8, row_h=0.031):
    if col_widths is None:
        col_widths = [1 / len(headers)] * len(headers)
    total = sum(col_widths)
    col_widths = [c / total * w for c in col_widths]
    header_h = row_h * 1.05
    fig.patches.append(plt.Rectangle((x, y - header_h), w, header_h,
                                     transform=fig.transFigure, facecolor=DARK,
                                     edgecolor=DARK))
    cursor = x
    for head, cw in zip(headers, col_widths):
        fig.text(cursor + 0.006, y - header_h / 2, head, fontsize=fontsize,
                 color="white", va="center", weight="bold")
        cursor += cw
    yy = y - header_h
    for idx, row in enumerate(rows):
        yy -= row_h
        if idx % 2 == 0:
            fig.patches.append(plt.Rectangle((x, yy), w, row_h,
                                             transform=fig.transFigure,
                                             facecolor=LIGHT, edgecolor="none"))
        cursor = x
        for cell, cw in zip(row, col_widths):
            fig.text(cursor + 0.006, yy + row_h / 2, str(cell), fontsize=fontsize,
                     color=DARK, va="center")
            cursor += cw
    return yy


def note(fig, text, y=0.07):
    fig.text(0.08, y, text, fontsize=8, color=GREY, va="bottom")


with PdfPages(OUT) as pdf:
    # 1 Cover
    fig = plt.figure(figsize=(PAGE_W, PAGE_H), facecolor="white")
    fig.add_axes([0, 0.58, 1, 0.42]).patch.set_facecolor(DARK)
    fig.text(0.5, 0.86, "Code Guardian", ha="center", fontsize=31,
             color="white", weight="bold")
    fig.text(0.5, 0.795, "静态分析与动态执行级联的", ha="center", fontsize=17,
             color="white")
    fig.text(0.5, 0.752, "AI 生成代码幻觉检测", ha="center", fontsize=17,
             color="white")
    fig.patches.append(plt.Rectangle((0.12, 0.505), 0.76, 0.012,
                                     transform=fig.transFigure, color=TEAL))
    fig.text(0.5, 0.455, "项目成果报告", ha="center", fontsize=22,
             color=DARK, weight="bold")
    fig.text(0.5, 0.402, "从静态信号、级联审计到执行证据闭环", ha="center",
             fontsize=11.5, color=GREY)
    for i, (t, v, c) in enumerate([
        ("核心源码", "约 2790 行", BLUE),
        ("仓库规模", "约 9700 行", TEAL),
        ("回归测试", "68 项通过", AMBER),
        ("全量样本", "4458 条", RED),
    ]):
        box(fig, 0.10 + i * 0.205, 0.25, 0.175, 0.085, t, v, c)
    fig.text(0.5, 0.12, "生成日期：2026-12-14", ha="center", fontsize=10, color=GREY)
    fig.text(0.5, 0.095, "所有特殊字符均以 ASCII 描述；未复制任何原始代码样例",
             ha="center", fontsize=8.5, color=GREY)
    pdf.savefig(fig)
    plt.close(fig)

    # 2 Abstract
    fig = new_page("摘要", "Executive Summary", 2)
    bullets(fig, [
        "本项目围绕 AI 生成代码幻觉检测，构建了静态分析、语法门、环境解析、一致性路由与分级沙箱执行级联系统，并以真实 LLM 输出作为主评测集。",
        "全量 4458 条真实样本上，动态执行与最终级联均达到 P=1.000、R=1.000、F1=1.000；静态层 P=1.000、R=0.146，p50 延迟 3.8 ms，沙箱调用率为 0。",
        "级联在真实集上仅省下 1.95% 沙箱调用，未带来召回增益；这是由错误类型分布决定的结构性结论，而非调参不足。",
        "注入集上静态召回为 0.508，真实集按最终全量口径为 0.1282，按早期专项口径为 0.094；高端高估约 4 至 5.4 倍。",
        "真实样本的 671 个幻觉中，logic_deviation 为 516 个，占 76.9%；此类错误可运行但结果错误，只有执行测试能够稳定发现。",
        "核心贡献不只是检测器，更是一组可证伪的负面结果：路由无法预测晚失败、执行输出邻近度无信号、静态免责不可用、部分共享进程或命名空间会破坏判定一致性。",
    ], y=0.855, leading=0.046)
    note(fig, "口径说明：静态召回 0.094 来自 HANDOVER 11.4 的性能对照；0.1282 来自 13 节之后的全量复核。两者分母与阶段不同。")
    pdf.savefig(fig)
    plt.close(fig)

    # 3 Goals
    fig = new_page("1. 项目目标", "问题定义与研究问题", 3)
    bullets(fig, [
        "目标一：判定给定 AI 生成代码在给定测试用例下是否幻觉，即将正确行为与隐藏逻辑偏差分离。",
        "目标二：评估静态分析能否在不执行代码的前提下可靠定罪，尤其区分语法可见错误与运行期逻辑偏差。",
        "目标三：比较静态、动态、级联三条路线在精度、召回、延迟、沙箱调用率与预算敏感性上的差异。",
        "目标四：用真实 LLM 数据而非仅靠人工注入缺陷作为主结论来源，验证榜单结论是否会随分布改变而反转。",
        "目标五：建立可复现实验链条，包括标签映射、安全扫描、分层抽样、预算前沿、因果切分与定向回归。",
    ], y=0.855, leading=0.046)
    fig.text(0.09, 0.39, "核心研究问题", fontsize=13, color=DARK, weight="bold")
    table(fig, 0.09, 0.35, 0.82,
          ["编号", "问题", "最终回答"],
          [
              ["Q1", "静态分析能否高置信定罪", "能，但覆盖有限；可见错误零假阳性"],
              ["Q2", "级联能否显著省沙箱", "真实集仅省 1.95%, F1 增益为 0"],
              ["Q3", "合成注入是否代表真实错误", "否，静态召回被高估 4 至 5.4 倍"],
              ["Q4", "哪些信号可预测晚失败", "路由和输出邻近度均无有效信号"],
              ["Q5", "执行预算能否降低", "3 个用例是必要预算"],
          ], col_widths=[0.7, 3.3, 4.2], fontsize=9, row_h=0.039)
    pdf.savefig(fig)
    plt.close(fig)

    # 4 Workload
    fig = new_page("2. 工作量统计", "实现规模、测试记录与工程修复", 4)
    box(fig, 0.09, 0.735, 0.155, 0.10, "核心源码", "2790", BLUE)
    box(fig, 0.265, 0.735, 0.155, 0.10, "scripts", "4200", TEAL)
    box(fig, 0.44, 0.735, 0.155, 0.10, "experiments", "1900", AMBER)
    box(fig, 0.615, 0.735, 0.155, 0.10, "tests", "840", RED)
    box(fig, 0.79, 0.735, 0.12, 0.10, "提交", "约30", BLUE)
    fig.text(0.09, 0.70, "单位：行；scripts 约 40 个脚本，experiments 约 10 个脚本，tests 共 8 个测试文件", fontsize=8.5, color=GREY)
    fig.text(0.09, 0.64, "核心源码构成", fontsize=12.5, color=DARK, weight="bold")
    modules = [
        ("static_analyzer", 772), ("sandbox", 648), ("windows_job", 244),
        ("sandbox_limits", 223), ("runner", 200), ("text_safety", 143),
        ("codehalu_labels", 124), ("schema", 116), ("cascade", 85),
        ("codehalu_stdio", 85), ("compare", 81), ("metrics", 41), ("data_utils", 30),
    ]
    ax = fig.add_axes([0.10, 0.365, 0.80, 0.255])
    names = [m[0] for m in modules][::-1]
    vals = [m[1] for m in modules][::-1]
    ax.barh(names, vals, color=BLUE)
    ax.set_xlabel("lines")
    ax.grid(axis="x", alpha=0.2)
    ax.tick_params(labelsize=7.5)
    fig.text(0.09, 0.325, "测试与修复", fontsize=12.5, color=DARK, weight="bold")
    bullets(fig, [
        "阶段测试记录：13、30、35、44、52 项通过；最终定向回归 68 项通过。",
        "修复 7 类静态假阳性形态、5 个 P0 问题、4 个 P1 问题，以及多项沙箱与标签一致性问题。",
        "完成 v1、v2、v3 与 v3.1 级联改造、批量执行器、早停、语法门和环境解析层。",
    ], y=0.29, x=0.09, fontsize=9.3, leading=0.031, width=94)
    pdf.savefig(fig)
    plt.close(fig)

    # 5 Technical route
    fig = new_page("3. 技术路线", "五层级联与判定流", 5)
    fig.text(0.08, 0.855, "输入: 样本 + 测试用例", ha="center", fontsize=10,
             color="white", weight="bold", bbox=dict(boxstyle="round,pad=0.5", fc=DARK, ec=DARK))
    fig.text(0.5, 0.855, "->", ha="center", fontsize=18, color=BLUE)
    fig.text(0.72, 0.855, "语法门", ha="center", fontsize=10,
             color="white", weight="bold", bbox=dict(boxstyle="round,pad=0.5", fc=TEAL, ec=TEAL))
    layers = [
        ("1. 语法门", "解析失败直接定罪；解析成功弃权。只改善归因，不增加召回。", TEAL),
        ("2. 静态分析", "识别语法与定义层可见错误；覆盖有限但定罪精度高。", BLUE),
        ("3. 环境解析", "识别 Python 3.9 移除接口、缺失模块等环境问题；800 子集精度 1.000。", AMBER),
        ("4. 一致性路由", "根据信号决定静态收费、环境路由或分级沙箱；负结果已公开。", RED),
        ("5. 分级沙箱与批量执行", "每样本独立进程、每用例独立命名空间；支持早停与预算控制。", DARK),
    ]
    y = 0.79
    for title, desc, color in layers:
        ax = fig.add_axes([0.09, y - 0.105, 0.82, 0.095])
        ax.axis("off")
        ax.add_patch(plt.Rectangle((0.01, 0.05), 0.98, 0.90, fc=LIGHT, ec=color, lw=1.3))
        ax.text(0.025, 0.52, title, fontsize=10.5, color=color, weight="bold", va="center")
        ax.text(0.30, 0.52, desc, fontsize=9.2, color=DARK, va="center")
        y -= 0.125
    fig.text(0.09, 0.12, "正确性约束", fontsize=12, color=DARK, weight="bold")
    bullets(fig, [
        "早停仅在剩余预算即使全部通过也无法改变定罪时启用。",
        "多个样本共享进程会造成递归上限、atexit、猴子补丁等进程级状态污染。",
        "每用例共享命名空间会导致判定翻转；独立命名空间是正确性必要条件。",
    ], y=0.095, fontsize=9, leading=0.025, width=100)
    pdf.savefig(fig)
    plt.close(fig)

    # 6 Datasets
    fig = new_page("4. 数据集", "规模、标签来源与错误分布", 6)
    for i, (t, v, c) in enumerate([
        ("golden", "10", BLUE), ("注入集已校验", "130", TEAL),
        ("真实 LLM", "4458", AMBER), ("幻觉数", "671", RED),
    ]):
        box(fig, 0.09 + i * 0.205, 0.79, 0.175, 0.085, t, v, c)
    bullets(fig, [
        "注入集为 65 个幻觉与 65 个非幻觉的配对设计，幻觉率 50.0%；缺陷按静态可判定形态挑选。",
        "真实 LLM 集来自 448 个任务、4459 条候选；标签完全由执行推导，测试用例按任务保存。",
        "样本文件从 2.29 GB 优化为 59 MB 加 179 MB，降低评测与分发成本。",
        "真实集幻觉率 15.05%，共 671 个幻觉；注入集幻觉率 50.0%，二者不可直接交换结论。",
    ], y=0.73, fontsize=9.8, leading=0.039)
    fig.text(0.09, 0.50, "真实 LLM 幻觉类别", fontsize=12.5, color=DARK, weight="bold")
    cats = [
        ("logic_deviation", 516), ("uncategorised", 61), ("identification", 46),
        ("external_source", 30), ("data_compliance", 16),
        ("physical_constraint", 1), ("calculate_boundary", 1),
    ]
    table(fig, 0.09, 0.465, 0.82, ["类别", "数量", "占幻觉比例"],
          [[c, n, f"{n/671*100:.1f}%"] for c, n in cats],
          col_widths=[3.2, 1.2, 1.6], fontsize=9, row_h=0.034)
    note(fig, "logic_deviation 占幻觉 76.9%，是静态分析结构性失明的主因。")
    pdf.savefig(fig)
    plt.close(fig)

    # 7 setup
    fig = new_page("5. 实验设置", "比较策略、指标与口径", 7)
    bullets(fig, [
        "策略：static、dynamic、cascade v1、cascade v2、cascade v3；v3 包含语法门、环境解析、路由、分级沙箱与批量执行。",
        "指标：precision、recall、F1、p50 延迟、沙箱调用率、平均用例数、undetermined 数量。",
        "主数据集：真实 LLM 4458 条；补充数据集：注入集 130 条与 golden 10 条。",
        "预算实验：改变可用静态阈值与沙箱预算，比较达到纯动态 F1 所需沙箱调用率。",
        "因果检验：在数据集内部按 visible 与 blind 半区切分，检验预算前沿形状由静态可见性还是预算大小决定。",
        "标签稳健性：用最多 20 个用例复核 300 条正确样本，打标时仅用 3 个用例，0 条翻转。",
    ], y=0.855, fontsize=10.1, leading=0.047)
    fig.text(0.09, 0.39, "关键口径", fontsize=12.5, color=DARK, weight="bold")
    table(fig, 0.09, 0.35, 0.82, ["项目", "口径", "用途"],
          [
              ["注入级联沙箱率 74.62%", "预算前沿 Pareto 记录", "说明达到 F1=1.000 的最低预算"],
              ["注入级联沙箱率 97.7%", "HANDOVER 11.4 最终实测表", "与 static/dynamic 同表对比"],
              ["真实静态召回 0.094", "11.4 性能对照", "早期主结果对照"],
              ["真实静态召回 0.1282", "13 节后全量复核", "86/671 个缺陷被静态层定罪"],
          ], col_widths=[2.4, 2.4, 3.2], fontsize=8.8, row_h=0.038)
    pdf.savefig(fig)
    plt.close(fig)

    # 8 Results main
    fig = new_page("6. 结果分析", "主结果：真实 LLM 4458 条", 8)
    table(fig, 0.09, 0.83, 0.82,
          ["策略", "Precision", "Recall", "F1", "p50", "沙箱率"],
          [
              ["static", "1.000", "0.146", "0.255", "3.8 ms", "0%"],
              ["dynamic", "1.000", "1.000", "1.000", "415 ms", "100%"],
              ["cascade v1", "1.000", "1.000", "1.000", "550 ms", "98.05%"],
          ], col_widths=[1.6, 1.2, 1.1, 1.0, 1.2, 1.2], fontsize=9.4, row_h=0.04)
    fig.text(0.09, 0.58, "性能与资源权衡", fontsize=12.5, color=DARK, weight="bold")
    ax = fig.add_axes([0.12, 0.33, 0.75, 0.21])
    x = [0, 1, 2]
    f1 = [0.255, 1.0, 1.0]
    sand = [0.0, 1.0, 0.9805]
    ax.bar([i - 0.18 for i in x], f1, width=0.36, label="F1", color=BLUE)
    ax.bar([i + 0.18 for i in x], sand, width=0.36, label="sandbox rate", color=TEAL)
    ax.set_xticks(x)
    ax.set_xticklabels(["static", "dynamic", "cascade v1"])
    ax.set_ylim(0, 1.1)
    ax.legend(frameon=False, fontsize=8)
    ax.grid(axis="y", alpha=0.2)
    bullets(fig, [
        "静态层几乎零假阳性，但只覆盖 14.6% 幻觉。",
        "动态执行召回完整，但每个样本都进入沙箱。",
        "v1 级联在保持完整 F1 的同时仅节省 1.95% 沙箱调用。",
    ], y=0.26, fontsize=9.5, leading=0.031, width=95)
    pdf.savefig(fig)
    plt.close(fig)

    # 9 injection and cascade versions
    fig = new_page("6. 结果分析", "注入集与级联版本演进", 9)
    fig.text(0.09, 0.84, "注入集 130 条", fontsize=12.5, color=DARK, weight="bold")
    table(fig, 0.09, 0.80, 0.82,
          ["策略", "Precision", "Recall", "F1", "沙箱率"],
          [
              ["static", "1.000", "0.508", "0.674", "0%"],
              ["dynamic", "1.000", "0.985", "0.992", "100%"],
              ["cascade", "1.000", "1.000", "1.000", "97.7% / 74.62%"],
          ], col_widths=[1.5, 1.2, 1.2, 1.1, 2.2], fontsize=9, row_h=0.037)
    fig.text(0.09, 0.60, "级联 v2：800 条分层抽样", fontsize=12.5, color=DARK, weight="bold")
    table(fig, 0.09, 0.56, 0.82,
          ["策略", "P", "R", "F1", "sandbox", "cases", "undet"],
          [
              ["static", "1.000", "0.150", "0.261", "0", "0", "0"],
              ["dynamic", "1.000", "1.000", "1.000", "1.000", "2.67", "12"],
              ["cascade v1", "1.000", "1.000", "1.000", "0.9712", "2.60", "5"],
              ["cascade v2", "1.000", "1.000", "1.000", "0.9775", "2.62", "0"],
              ["cascade v3", "1.000", "1.000", "1.000", "0.9700", "2.41", "0"],
          ], col_widths=[1.5, 0.9, 0.9, 0.9, 1.2, 1.0, 1.0], fontsize=8.6, row_h=0.035)
    bullets(fig, [
        "v2 的严格增益是把 undetermined 从 12 降到 0，不是提高召回。",
        "批量执行器把同一样本全部用例放入一个进程：判定一致性 200/200，3 用例样本从约 514 ms 降到约 171 ms。",
        "原始顺序下 case 0 抓到 111 个失败，case 1 再抓 7 个，case 2 再抓 2 个；3 个用例是必要预算。",
        "v3 归因：syntax_decisive 15、static_decisive 3、env_decisive 6、graded_sandbox 776。",
    ], y=0.32, fontsize=9.4, leading=0.034, width=98)
    pdf.savefig(fig)
    plt.close(fig)

    # 10 frontier
    fig = new_page("6. 结果分析", "预算前沿与因果检验", 10)
    ax = fig.add_axes([0.12, 0.55, 0.75, 0.27])
    budgets = [50, 70, 90, 98.6, 100]
    inj = [0.86, 1.0, 1.0, 1.0, 1.0]
    real = [0.42, 0.55, 0.71, 1.0, 1.0]
    ax.plot(budgets, inj, marker="o", label="injected", color=BLUE, lw=2)
    ax.plot(budgets, real, marker="s", label="real LLM (schematic)", color=RED, lw=2)
    ax.axhline(1.0, color=GREY, ls="--", lw=1)
    ax.set_xlabel("budget / sandbox percentage")
    ax.set_ylabel("F1")
    ax.set_ylim(0.3, 1.05)
    ax.grid(alpha=0.2)
    ax.legend(frameon=False, fontsize=9)
    fig.text(0.09, 0.47, "关键结论", fontsize=12.5, color=DARK, weight="bold")
    bullets(fig, [
        "注入集 70% 预算即可达到 F1=1.000；真实 LLM 需要 98.6% 预算才追平基线。",
        "注入集静态盲区 49.2%，真实 LLM 静态盲区 86.4%。",
        "数据集内部因果切分：visible 半区低预算即可到 F1=1.000，blind 半区需要 100% 预算。",
        "结论：预算前沿形状由静态阶段能看见多少错误决定；静态信号对盲区错误没有排序能力。",
        "真实全量复核：671 个缺陷中静态层定罪 86 个，0 个干净样本误判，union recall 0.1282。",
    ], y=0.425, fontsize=9.7, leading=0.036, width=100)
    note(fig, "真实 LLM 曲线用于呈现报告给出的 98.6% 追平点；非逐点原始测量值。")
    pdf.savefig(fig)
    plt.close(fig)

    # 11 negative results
    fig = new_page("7. 核心发现", "必须写入的负面结果", 11)
    neg = [
        ("路由不能预测晚失败", "9 个晚失败中 8 个 routing 为 0；触发规则的 91 个样本里只有 1 个晚失败，精度 1.1%。"),
        ("执行侧 closeness 无信号", "9 个静默缺陷的首个用例输出全部完全正确。"),
        ("静态免责不可行", "看似能清 300 个干净样本的规则同时清掉 17 个缺陷；加严后命中降到 0 或 1。"),
        ("干净兄弟反推注入点失败", "配对样本差异是整段重写，不是可定位的局部注入。"),
        ("输出形状静态定罪几乎无用", "34 个可确定样本中只抓到 2 个。"),
        ("low 是死参数", "有 routing 信号与没有 oracle 的样本集合不相交。"),
        ("共享会破坏正确性", "80 条样本中 19 条跨样本共享进程判定不一致；200 条中 42 条共享命名空间判定翻转。"),
    ]
    y = 0.845
    for i, (t, d) in enumerate(neg, 1):
        ax = fig.add_axes([0.09, y - 0.095, 0.82, 0.085])
        ax.axis("off")
        ax.add_patch(plt.Rectangle((0.01, 0.05), 0.98, 0.90, fc=LIGHT, ec=RED, lw=1))
        ax.text(0.025, 0.5, f"{i}. {t}", fontsize=10.2, color=RED, weight="bold", va="center")
        ax.text(0.38, 0.5, d, fontsize=8.8, color=DARK, va="center")
        y -= 0.11
    pdf.savefig(fig)
    plt.close(fig)

    # 12 charts
    fig = new_page("8. 图表", "工作量与判定归因总览", 12)
    ax1 = fig.add_axes([0.10, 0.55, 0.36, 0.27])
    labels = ["core", "scripts", "experiments", "tests"]
    vals = [2790, 4200, 1900, 840]
    ax1.bar(labels, vals, color=[BLUE, TEAL, AMBER, RED])
    ax1.set_title("lines of code", fontsize=10)
    ax1.tick_params(labelsize=8)
    ax1.grid(axis="y", alpha=0.2)
    ax2 = fig.add_axes([0.55, 0.55, 0.35, 0.27])
    cats = ["syntax", "static", "env", "sandbox"]
    nums = [15, 3, 6, 776]
    ax2.pie(nums, labels=cats, autopct="%1.1f%%", textprops={"fontsize": 8},
            colors=[TEAL, BLUE, AMBER, DARK])
    ax2.set_title("v3.1 decision attribution", fontsize=10)
    ax3 = fig.add_axes([0.12, 0.18, 0.75, 0.25])
    stages = ["case 0", "case 1", "case 2"]
    caught = [111, 7, 2]
    ax3.plot(stages, caught, marker="o", color=BLUE, lw=2)
    ax3.set_title("failures caught by original test order", fontsize=10)
    ax3.set_ylabel("new failures")
    ax3.grid(alpha=0.2)
    note(fig, "图表仅使用摘要中的汇总数字，不包含原始数据样例。")
    pdf.savefig(fig)
    plt.close(fig)

    # 13 conclusion
    fig = new_page("9. 结论", "方法论结论", 13)
    bullets(fig, [
        "结论一：静态分析是高置信但低覆盖的过滤器。它对可见语法与定义错误几乎零假阳性，却看不见模型最常见的 logic_deviation。",
        "结论二：合成注入集会系统性高估静态价值。缺陷若按静态可判定形态挑选，评测本质上是在考静态规则能识别的形态。",
        "结论三：级联的收益取决于静态层可见性，而不只是预算大小。真实集上静态层只能免跑 1.95% 样本，级联退化为近乎纯动态。",
        "结论四：动态执行是主判据。真实 LLM 中 76.9% 的幻觉属于可运行但结果错误，静态免责没有理论基础。",
        "结论五：正确性优先于加速。进程级与命名空间级共享会污染判定；安全早停和独立命名空间是可靠执行的前置条件。",
        "结论六：负面结果具有方法论价值。路由信号、输出邻近度、静态免责、兄弟样本反推与低阈值参数均未产生可用信号。",
    ], y=0.855, fontsize=10.0, leading=0.050)
    fig.text(0.09, 0.17, "一句话总结", fontsize=12.5, color=DARK, weight="bold")
    fig.text(0.09, 0.125, "对于 AI 生成代码幻觉，执行证据不是昂贵的补充，而是不可替代的主证据。",
             fontsize=11.5, color=BLUE, weight="bold")
    pdf.savefig(fig)
    plt.close(fig)

    # 14 limitations
    fig = new_page("10. 局限与未来工作", "边界条件与后续方向", 14)
    fig.text(0.09, 0.845, "局限", fontsize=13, color=RED, weight="bold")
    bullets(fig, [
        "沙箱目前主要覆盖资源限制；文件与网络隔离尚未作为完整产品能力验证。",
        "动态标签由执行推导，依赖测试用例质量；20 用例复核验证了样本稳定性，但不等于覆盖全部输入空间。",
        "真实集 p50 延迟与墙钟收益受机器负载影响；已验证用例数下降，未建立稳定配对速度基准。",
        "环境解析层在 800 子集上精度为 1.000，但仍依赖具体 Python 版本与环境配置。",
        "预算前沿中的真实曲线为摘要口径下的趋势表达，不应替代逐点原始测量表。",
    ], y=0.805, fontsize=9.7, leading=0.037)
    fig.text(0.09, 0.57, "未来工作", fontsize=13, color=TEAL, weight="bold")
    bullets(fig, [
        "建立更严格的文件系统与网络隔离，并评估其对判定和延迟的影响。",
        "扩大到多语言、多 Python 版本和真实依赖环境，检验环境解析层的泛化性。",
        "将输出语义相似度、程序不变量或符号执行作为新信号，并预先定义可证伪判据。",
        "在固定硬件上做配对墙钟基准，分离进程启动、执行、编译和评测框架开销。",
        "发布匿名化汇总指标与可复现脚本，避免依赖任何原始数据样例。",
    ], y=0.53, fontsize=9.7, leading=0.037)
    pdf.savefig(fig)
    plt.close(fig)

    # 15 appendix commands
    fig = new_page("附录 A", "复现命令", 15)
    cmds = [
        "python scripts/check_payload_safe.py --scan-all",
        "python -m pytest tests/ -q",
        "python experiments/run_pre_experiment.py --dataset data/processed/realllm_labeled.jsonl --workers 12",
        "python scripts/analyse_cascade_value.py --mode both --limit 300 --max-cases 20",
        "python experiments/run_budget_frontier.py",
        "python experiments/explain_frontier_shape.py",
        "python -u scripts/evaluate_cascade_v2.py --dataset data/processed/realllm_subset.jsonl --workers 6 --timeout 6 --strategies cascade_v3",
    ]
    y = 0.83
    for i, cmd in enumerate(cmds, 1):
        lines = wrap(cmd, 90)
        h = 0.055 + 0.018 * (len(lines) - 1)
        ax = fig.add_axes([0.09, y - h, 0.82, h])
        ax.axis("off")
        ax.add_patch(plt.Rectangle((0.005, 0.02), 0.99, 0.96, fc="#EEF2F8", ec=BLUE, lw=0.8))
        ax.text(0.02, 0.5, f"{i}. " + "\n".join(lines), fontsize=8.4, color=DARK, va="center", family="Consolas")
        y -= h + 0.018
    fig.text(0.09, 0.16, "说明", fontsize=12, color=DARK, weight="bold")
    bullets(fig, [
        "命令按依赖顺序排列：先安全扫描与回归测试，再做主实验、级联价值分析、预算前沿与最终 v3 评测。",
        "所有命令均在项目根目录执行；报告未读取 third_party/CodeHalu/benchmarks 原始数据、agent transcripts 或终端缓冲。",
    ], y=0.125, fontsize=9.2, leading=0.028, width=100)
    pdf.savefig(fig)
    plt.close(fig)

print(OUT)
