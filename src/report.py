"""报告生成：把 Report 渲染成可读的 Markdown 报告。"""
from __future__ import annotations

from .models import AnalyzedPost, Report

_LEVEL_BADGE = {
    "safe": "🟢 情绪向好",
    "watch": "🟡 观望 / 分歧",
    "warning": "🔴 预警 / 承压",
    "neutral": "⚪ 中性 / 平静",
}


def _bar(value: float, lo: float = -1.0, hi: float = 1.0, width: int = 20) -> str:
    """把 -1~1 的数值渲染成文本条，便于终端 / Markdown 阅读。"""
    ratio = (value - lo) / (hi - lo) if hi > lo else 0.5
    ratio = max(0.0, min(1.0, ratio))
    filled = round(ratio * width)
    return "▕" + "█" * filled + "░" * (width - filled) + "▏"


def _post_line(a: AnalyzedPost) -> str:
    p = a.post
    if a.direction_unclear:
        tag = "❔"
    else:
        tag = "🟢" if a.sentiment >= 0.25 else ("🔴" if a.sentiment <= -0.25 else "⚪")
    src = f"[{p.platform}]" if p.platform else ""
    snippet = p.content.strip().replace("\n", " ")
    if len(snippet) > 80:
        snippet = snippet[:80] + "…"
    meta = f"{p.author} · {p.timestamp[:10]} · 👍{p.likes}/💬{p.comments}"
    line = f"{tag} {src} {snippet}\n  └ {meta} · 情绪 {a.sentiment:+.2f}\n  └ 判断依据：{a.rationale or '—'}"
    if p.url:
        line += f"\n  └ 原文：{p.url}"
    return line


def _accuracy_lines(basis: dict) -> list[str]:
    """渲染「情绪识别准确率依据」小节：把"为什么准"量化并公开可核对。"""
    if not basis:
        return ["_本次未附带准确率依据。_"]
    size = basis.get("size", 0)
    acc = basis.get("sign_accuracy", 0.0)
    f1 = basis.get("macro_f1", 0.0)
    correct = round(acc * size)
    lines: list[str] = []
    lines.append("> 下列指标是**内部自建语料评测结果**，用于比较版本与发现错误；不能解释为真实互联网语料上的准确率保证。")
    lines.append("")
    lines.append(f"> 基准集：**{basis.get('benchmark', '—')}**，共 **{size}** 条"
                 f"（覆盖正面/中性/负面，并含否定、转折、反讽等难例）。")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 方向准确率 | **{acc:.1%}**（{correct}/{size}） |")
    lines.append(f"| 宏平均 F1 | **{f1:.3f}** |")
    lines.append("")
    ho = basis.get("holdout") or {}
    if ho:
        ho_size = ho.get("size", 0)
        ho_acc = ho.get("sign_accuracy", 0.0)
        ho_correct = ho.get("correct", round(ho_acc * ho_size))
        lines.append(f"> **内部留出集（未参与调优，样本量有限）：**方向准确率 "
                     f"**{ho_acc:.1%}**（{ho_correct}/{ho_size}），"
                     f"宏平均 F1 **{ho.get('macro_f1', 0):.3f}**。"
                     "该结果只说明在这批内部留出样本上的表现，不能外推到所有行业、平台或真实生产数据。")
        lines.append("")
    base = basis.get("baseline") or {}
    if base.get("gold"):
        bg = base["gold"]
        bh = base.get("holdout") or {}
        self_gold = f"{acc:.1%}（{correct}/{size}）"
        self_ho = f"{ho.get('sign_accuracy', 0):.1%}（{ho.get('correct', 0)}/{ho.get('size', 0)}）" if ho else "—"
        base_gold = f"{bg.get('sign_accuracy', 0):.1%}（{bg.get('correct', 0)}/{bg.get('size', 0)}）"
        base_ho = (f"{bh.get('sign_accuracy', 0):.1%}（{bh.get('correct', 0)}/{bh.get('size', 0)}）"
                   if bh else "—")
        lines.append(f"> **第三方对照基线（{base.get('name', 'SnowNLP')}）**：SnowNLP 是 GitHub 上星标最高的"
                     "中文情感库之一，已整包内置；但其模型基于**电商评论语料**训练，未覆盖"
                     "金融/行业语境（政策解读、资本动作、反讽、权威接触等），因此在同一基准集上明显落后——"
                     "这正是本项目「内置对照基线 + 自研可解释引擎」的核心理由。")
        lines.append("")
        lines.append("| 引擎 | 基准集方向准确率 | 留出集方向准确率 |")
        lines.append("| --- | --- | --- |")
        lines.append(f"| **自研规则引擎（本项目）** | **{self_gold}** | **{self_ho}** |")
        lines.append(f"| {base.get('name', 'SnowNLP')} | {base_gold} | {base_ho} |")
        lines.append("")
    per_class = basis.get("per_class") or {}
    if per_class:
        lines.append("| 类别 | 精确率 | 召回率 | F1 | 样本数 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for lb in ("pos", "neu", "neg"):
            pc = per_class.get(lb)
            if not pc:
                continue
            lines.append(
                f"| {pc.get('name', lb)} | {pc.get('precision', 0):.1%} "
                f"| {pc.get('recall', 0):.1%} | {pc.get('f1', 0):.3f} "
                f"| {pc.get('support', 0)} |")
        lines.append("")
    conf = basis.get("confusion") or {}
    matrix = conf.get("matrix") or []
    label_cn = conf.get("label_cn") or ["正面", "中性", "负面"]
    if matrix:
        lines.append("**混淆矩阵**（行 = 人工标注，列 = 引擎判定）：")
        lines.append("")
        lines.append("| 标注 \\ 预测 | " + " | ".join(label_cn) + " |")
        lines.append("| --- | " + " | ".join("---" for _ in label_cn) + " |")
        for i, row in enumerate(matrix):
            lines.append(f"| {label_cn[i]} | " + " | ".join(str(v) for v in row) + " |")
        lines.append("")
    if basis.get("method"):
        lines.append(f"**评测方法：**{basis['method']}")
        lines.append("")
    errors = basis.get("errors") or []
    if errors:
        lines.append(f"**当前未命中示例（共 {basis.get('error_count', len(errors))} 条，"
                     "列出便于持续改进，朝向更准迭代）：**")
        lines.append("")
        for e in errors[:6]:
            lines.append(f"- `{e.get('gold')}→{e.get('pred')}`（情绪 {e.get('sentiment'):+.2f}）"
                         f" {e.get('text', '')[:48]}"
                         f"（{e.get('note', '')}）")
        lines.append("")
    if basis.get("note"):
        lines.append(f"_说明：{basis['note']}_")
    return lines


def render_markdown(report: Report) -> str:
    r = report
    lines: list[str] = []
    lines.append(f"# 行业情绪尽调报告 · {r.entity}")
    lines.append("")
    src = r.source if not r.source_detail else f"{r.source}（{r.source_detail}）"
    lines.append(f"> 生成时间：{r.generated_at}　|　数据来源：{src}　|　样本量：{r.post_count} 条讨论")
    if r.engine:
        mode = ("离线规则库（本地计算，未调用外部 LLM API）" if r.engine == "rule"
                else "LLM 语义增强")
        lines.append(f"> 分析口径：从公开渠道采集数据，{mode}")
    lines.append("")
    lines.append("## 一、尽调结论")
    lines.append("")
    lines.append(f"**{_LEVEL_BADGE.get(r.verdict_level, r.verdict_level)}　{r.verdict}**")
    lines.append("")
    lines.append(f"- 情绪指数：**{r.sentiment_index:+.2f}**（区间 -1 ~ +1）　{_bar(r.sentiment_index)}")
    lines.append(f"- 方向共识度：**{r.consensus:.0%}**（仅在近期明确表达正负立场的讨论中计算；立场样本不足时记为0）")
    lines.append(f"- 证据充分度评分：**{r.confidence:.0%}**（启发式评分，非统计置信度）")
    if r.evidence_quality_note:
        lines.append(f"- 评分口径：{r.evidence_quality_note}")
    audit = r.source_audit or {}
    if audit:
        lines.append("- 来源平台样本：" + "、".join(f"{k} {v}条" for k, v in sorted((audit.get('platform_counts') or {}).items())))
        lines.append("- 讨论类型：" + "、".join(f"{k} {v}条" for k, v in sorted((audit.get('evidence_type_counts') or {}).items())))
        lines.append(f"- 明确表达正负立场：{audit.get('directional_count', 0)}条（{audit.get('directional_share', 0):.0%}）")
        if audit.get("raw_count") is not None:
            lines.append(f"- 原始采集量：{audit.get('raw_count')}条；跨源重复剔除：{audit.get('duplicates_removed', 0)}条")
        if audit.get("source_counts"):
            lines.append("- 子来源采集量：" + "、".join(f"{k} {v}条" for k, v in sorted(audit["source_counts"].items())))
        if audit.get("failed_sources"):
            lines.append("- 失败来源：" + "、".join(f"{k}（{v}）" for k, v in sorted(audit["failed_sources"].items())))
        lines.append("- 注意：不同平台的样本不是统计意义上的独立样本；平台数量不能直接等同于独立证据数量。")
    conc = r.concentration or {}
    if conc.get("concentrated"):
        lines.append(
            f"- ⚠️ 样本集中度：样本集中于 {conc['window'][0]} ~ {conc['window'][-1]}"
            f"（{conc['window_count']}/{conc['total']}，{conc['window_share']:.0%}），"
            f"详见「五、讨论集中度核查」")
    lines.append("")

    lines.append("## 二、情绪结构")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("| --- | --- |")
    lines.append(f"| 正面言论占比 | {r.positive_ratio:.1%} |")
    lines.append(f"| 中性言论占比 | {r.neutral_ratio:.1%} |")
    lines.append(f"| 负面言论占比 | {r.negative_ratio:.1%} |")
    if r.direction_unclear_ratio > 0:
        lines.append(f"| 方向不明占比 | {r.direction_unclear_ratio:.1%}（疑问/持仓进出意愿，不计入倾向） |")
    lines.append("")

    lines.append("## 三、信号维度（本智能体的核心洞察）")
    lines.append("")
    if r.signals:
        lines.append("| 信号 | 强度 | 覆盖条数 | 平均情绪 | 说明 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for s in r.signals:
            lines.append(
                f"| {s.name} | {s.strength:.2f} {_bar(s.strength, 0, 1, 10)} "
                f"| {s.post_count} | {s.avg_sentiment:+.2f} | {s.description[:24]}… |"
            )
    else:
        lines.append("_未识别到显著信号维度。_")
    lines.append("")

    lines.append("## 四、舆情时间趋势")
    lines.append("")
    days_with_data = [row for row in r.timeline if row.get("count")]
    if days_with_data:
        lines.append("| 日期 | 讨论量 | 情绪 |")
        lines.append("| --- | --- | --- |")
        for row in days_with_data:
            lines.append(f"| {row['date']} | {row['count']} | {row['sentiment']:+.2f} {_bar(row['sentiment'])} |")
    else:
        lines.append("_无时间信息。_")
    lines.append("")

    lines.append("## 五、讨论集中度核查")
    lines.append("")
    conc = r.concentration or {}
    if conc.get("concentrated"):
        lines.append("> ⚠️ 讨论在时间上高度集中，其代表性需结合下列核查判断，"
                     "避免把「采集偏向近期」误读为「热度上升」。")
        lines.append("")
        lines.append(
            f"- 集中窗口：**{conc['window'][0]} ~ {conc['window'][-1]}**，"
            f"共 **{conc['window_count']}/{conc['total']}** 条（{conc['window_share']:.0%}）")
        topics = conc.get("topics") or []
        if topics:
            lines.append("- 集中议题：" + "、".join(topics))
        plats = conc.get("platforms") or []
        if plats:
            lines.append(f"- 来源平台：{'、'.join(plats)}（独立证据来自 {len(plats)} 个平台）")
        if conc.get("relay_suspect"):
            lines.append(f"- ⚠️ 同源/转述核查：{conc.get('relay_note', '')}")
        else:
            lines.append("- 同源/转述核查：未发现大规模高度雷同的转述。")
        single = conc.get("single_source_topics") or []
        if single:
            lines.append("- 暂无法独立核实（仅见于单一平台）：" + "、".join(single))
        lines.append("")
        lines.append(f"**核查小结：**{conc.get('summary', '')}")
    else:
        lines.append("_讨论在时间上分布相对均匀，未发现明显集中，无需触发同源核查。_")
    lines.append("")

    lines.append("## 六、关键证据链")
    lines.append("")
    for a in r.evidence:
        lines.append("- " + _post_line(a))
    lines.append("")

    lines.append("## 七、情绪识别准确率依据（为什么准）")
    lines.append("")
    lines.extend(_accuracy_lines(r.accuracy_basis))
    lines.append("")

    lines.append("## 八、风险提示")
    lines.append("")
    for risk in r.risks:
        lines.append(f"- {risk}")
    lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(f"_免责声明：{r.notes}_")
    lines.append("")
    return "\n".join(lines)
