"""有界自主调查器：从初步情绪结果提取议题，选择数据源并搜集支持/反证。"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from .analyzer import LLMAnalyzer, build_analyzer
from .collectors import build_collector
from .models import AnalyzedPost, Post
from .pipeline import clean_posts, filter_noise, filter_recent, filter_topic, normalize_engagement
from .scorer import build_report, _dominant_terms

_PLATFORM_SOURCE = {
    "guba": "guba", "tieba": "tieba", "v2ex": "v2ex",
    "juejin": "juejin", "csdn": "csdn", "hn": "hn",
    "news": "news", "bing": "bing", "web": "web", "ths": "ths",
    "weibo": "weibo",
}
_STOP = {"公司", "行业", "目前", "相关", "表示", "市场", "方面", "情况", "发展", "影响", "用户", "产品"}


def plan_queries(analyzed: list[AnalyzedPost], max_queries: int = 3) -> list[dict[str, str]]:
    """根据实际样本中的高频议题和风险信号，自动生成有限的下一轮核查问题。"""
    signal_counts = Counter(k for item in analyzed for k in item.signals)
    terms = _dominant_terms(analyzed, k=12, min_df=2)
    candidates: list[str] = []
    for row in terms:
        term = str(row.get("term", "")).strip()
        if len(term) >= 2 and term not in _STOP and term not in candidates:
            candidates.append(term)
    signal_hints = {
        "risk_hedge": "风险 违约 亏损",
        "policy_reading": "政策 监管 补贴",
        "capital_action": "投资 并购 增持",
        "sentiment_turn": "舆情变化 预期反转",
        "authority_contact": "监管 政策 机构",
    }
    for key, _ in signal_counts.most_common():
        hint = signal_hints.get(key, "")
        for term in hint.split():
            if term not in candidates:
                candidates.append(term)
    if not candidates:
        candidates = ["经营风险", "订单需求", "政策变化"]
    queries = []
    for term in candidates[:max_queries]:
        queries.append({
            "topic": term,
            "question": f"核查“{term}”是否有独立来源支持，并寻找相反证据。",
            "reason": "由本轮样本中的高频议题或显著信号自动触发；不是预设行业结论。",
        })
    return queries


def _choose_sources(source: str, analyzed: list[AnalyzedPost], config: dict[str, Any]) -> list[str]:
    if source != "all":
        return [source]
    counts = Counter(a.post.platform for a in analyzed if a.post.platform in _PLATFORM_SOURCE)
    ranked = [_PLATFORM_SOURCE[p] for p, _ in counts.most_common() if p != "weibo"]
    # 避免把媒体转载当作唯一核查；尽量优先不同社区类型，再补充媒体。
    chosen: list[str] = []
    for src in ranked:
        if src not in chosen:
            chosen.append(src)
        if len(chosen) >= 3:
            break
    if not chosen:
        chosen = ["tieba", "web", "news"]
    return chosen


def run_investigation(
    entity: str,
    analyzed: list[AnalyzedPost],
    source: str = "all",
    config: dict[str, Any] | None = None,
    recent_days: int = 30,
    max_queries: int = 3,
) -> dict[str, Any]:
    """最多执行 max_queries × 3 次定向采集；逐个议题报告支持证据与反证，不强行下结论。"""
    config = config or {}
    plan = plan_queries(analyzed, max_queries=max_queries)
    sources = _choose_sources(source, analyzed, config)
    analyzer = build_analyzer(config)
    results: list[dict[str, Any]] = []
    for item in plan:
        topic = item["topic"]
        collected: list[Post] = []
        failures: dict[str, str] = {}
        seen: set[str] = set()
        for src in sources:
            try:
                _, raw = build_collector(src, config).fetch(f"{entity} {topic}")
                posts = filter_recent(filter_noise(clean_posts(raw), entity), recent_days)
                posts = filter_topic(posts, topic)
                for post in posts:
                    fingerprint = re.sub(r"[^\w\u4e00-\u9fff]+", "", post.content.lower())
                    if fingerprint and fingerprint not in seen:
                        seen.add(fingerprint)
                        collected.append(post)
            except Exception as exc:  # one source failure must not abort the investigation
                failures[src] = str(exc)[:160]
        normalize_engagement(collected)
        if not collected:
            results.append({
                **item, "sample_count": 0, "sentiment_index": None,
                "positive_count": 0, "negative_count": 0, "neutral_count": 0,
                "sources": [], "supporting_evidence": [], "counter_evidence": [],
                "failed_sources": failures, "status": "insufficient_evidence",
            })
            continue
        if isinstance(analyzer, LLMAnalyzer):
            judged = analyzer.analyze(collected, entity)
        else:
            judged = analyzer.analyze(collected)
        report = build_report(f"{entity} · {topic}", "+".join(sources), judged,
                              recent_days=recent_days, engine=analyzer.name)
        def evidence_rows(rows: list[AnalyzedPost]) -> list[dict[str, Any]]:
            return [{
                "platform": a.post.platform, "content": a.post.content[:240],
                "sentiment": a.sentiment, "rationale": a.rationale, "url": a.post.url,
            } for a in rows[:3]]
        positive = sorted((a for a in judged if a.sentiment >= 0.25),
                          key=lambda a: a.post.engagement_score, reverse=True)
        negative = sorted((a for a in judged if a.sentiment <= -0.25),
                          key=lambda a: a.post.engagement_score, reverse=True)
        neutral = sum(1 for a in judged if -0.25 < a.sentiment < 0.25)
        results.append({
            **item,
            "sample_count": len(judged),
            "sentiment_index": report.sentiment_index,
            "positive_count": len(positive),
            "negative_count": len(negative),
            "neutral_count": neutral,
            "sources": sorted({a.post.platform for a in judged}),
            "supporting_evidence": evidence_rows(negative if signal_counts_risk(analyzed) else positive),
            "counter_evidence": evidence_rows(positive if signal_counts_risk(analyzed) else negative),
            "balanced_positive_evidence": evidence_rows(positive),
            "balanced_negative_evidence": evidence_rows(negative),
            "failed_sources": failures,
            "status": "reviewed",
        })
    total = sum(r["sample_count"] for r in results)
    enough = sum(1 for r in results if r["sample_count"] > 0)
    return {
        "entity": entity,
        "mode": "bounded_tool_investigation",
        "planned_queries": plan,
        "selected_sources": sources,
        "completed_queries": enough,
        "total_queries": len(plan),
        "total_followup_samples": total,
        "results": results,
        "conclusion": (
            f"自主调查完成：计划核查 {len(plan)} 个议题，成功获得可分析样本的议题 {enough} 个，"
            f"新增讨论 {total} 条。报告同时列出正反证据；这些公开讨论只能形成调查线索，"
            "不能单独证明产业事实或投资结论。"
        ),
        "limitations": [
            "调查计划由规则根据初始样本中的高频议题和信号生成，不是无限自主推理。",
            "数据源搜索结果可能有覆盖偏差、转载和时间缺口；平台不同不等于证据独立。",
            "支持证据与反证均来自公开讨论，重要事实仍需核对公司公告、监管文件和原始数据。",
        ],
    }


def signal_counts_risk(analyzed: list[AnalyzedPost]) -> bool:
    return sum(1 for a in analyzed if "risk_hedge" in a.signals) >= sum(
        1 for a in analyzed if "policy_reading" in a.signals
    )
