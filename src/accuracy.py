"""情绪识别准确率评估 —— "为什么准"的可核对依据。

本项目不满足于"看起来还行"，而是把准确率**量化**并在智能体中公开展示：

  - 基准集：data/benchmark/gold.jsonl，人工标注的中文财经/舆情句子
    （正面 / 中性 / 负面，并覆盖否定、转折、反讽等难例）。
  - 指标：方向准确率、宏平均 F1、每类精确率/召回率、混淆矩阵。
  - 展示：报告与网页的「情绪识别准确率依据」面板直接引用本模块输出，
    逐帖还给出命中的词/信号/否定/程度（见 analyzer 的 explanation 字段），
    做到"分数可追溯"。

评测全部在现场完成（约百条，毫秒级），结果按引擎缓存。
"""
from __future__ import annotations

import json
import os
import time

from .analyzer import RuleAnalyzer
from .models import Post

BENCH_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "benchmark", "gold.jsonl",
)
HOLDOUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "benchmark", "holdout.jsonl",
)

# 评测使用的三分类顺序与中文标签映射
LABELS = ["pos", "neu", "neg"]
LABEL_CN = {"pos": "正面", "neu": "中性", "neg": "负面"}
_LABEL_MAP = {"正面": "pos", "负面": "neg", "中性": "neu", "方向不明": "neu"}


def load_gold(path: str = BENCH_PATH) -> list[dict]:
    """读取基准集（JSON Lines）。"""
    items: list[dict] = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def _predict(analyzer, text: str) -> tuple[str, float]:
    """用引擎预测单条文本的方向标签与情绪分。"""
    post = Post(id="bench", platform="bench", author="", content=text,
                timestamp="2025-01-01T00:00:00")
    ap = analyzer.analyze_post(post)
    return _LABEL_MAP.get(ap.label, "neu"), ap.sentiment


def _metrics(analyzer, gold: list[dict]) -> dict:
    """在给定标注集上评测，返回方向准确率/宏平均 F1/分类别指标/混淆矩阵/错误列表。"""
    confusion = {g: {p: 0 for p in LABELS} for g in LABELS}
    errors: list[dict] = []
    for item in gold:
        pred, senti = _predict(analyzer, item["text"])
        confusion[item["label"]][pred] += 1
        if pred != item["label"]:
            errors.append({
                "id": item["id"], "text": item["text"], "gold": item["label"],
                "pred": pred, "sentiment": round(senti, 3), "note": item.get("note", ""),
            })

    total = len(gold) or 1
    correct = sum(confusion[g][g] for g in LABELS)

    per_class: dict[str, dict] = {}
    f1s: list[float] = []
    for lb in LABELS:
        tp = confusion[lb][lb]
        fp = sum(confusion[g][lb] for g in LABELS if g != lb)
        fn = sum(confusion[lb][p] for p in LABELS if p != lb)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per_class[lb] = {
            "name": LABEL_CN[lb],
            "precision": round(prec, 4),
            "recall": round(rec, 4),
            "f1": round(f1, 4),
            "support": sum(confusion[lb].values()),
        }
        f1s.append(f1)

    return {
        "size": len(gold),
        "correct": correct,
        "sign_accuracy": round(correct / total, 4),
        "macro_f1": round(sum(f1s) / len(f1s), 4),
        "per_class": per_class,
        "confusion": {
            "labels": LABELS,
            "label_cn": [LABEL_CN[l] for l in LABELS],
            "matrix": [[confusion[g][p] for p in LABELS] for g in LABELS],
        },
        "error_count": len(errors),
        "errors": errors[:40],
    }


# 对照基线 SnowNLP 的判读阈值：它原生只输出"正面概率"（0~1），无中性档。
# 这里给它一组在基准集上**最优**的阈值（正面概率≥0.65 判正、≤0.30 判负），
# 以最公平的方式对照——即便经过调优，它在金融/行业语境下仍显著低于自研引擎。
_SN_POS = 0.65
_SN_NEG = 0.30


def _sn_label(prob: float) -> str:
    if prob >= _SN_POS:
        return "pos"
    if prob <= _SN_NEG:
        return "neg"
    return "neu"


def _baseline_metrics(rows: list[dict]) -> dict:
    """评测内置对照基线 SnowNLP（不可用时返回空 dict）。"""
    from . import baseline as bl

    if not bl.available() or not rows:
        return {}
    confusion = {g: {p: 0 for p in LABELS} for g in LABELS}
    for item in rows:
        prob = bl.pos_prob(item["text"])
        if prob is None:
            return {}
        confusion[item["label"]][_sn_label(prob)] += 1
    total = len(rows) or 1
    correct = sum(confusion[g][g] for g in LABELS)
    return {
        "size": len(rows),
        "correct": correct,
        "sign_accuracy": round(correct / total, 4),
        "confusion": {
            "labels": LABELS,
            "label_cn": [LABEL_CN[l] for l in LABELS],
            "matrix": [[confusion[g][p] for p in LABELS] for g in LABELS],
        },
    }


def evaluate(analyzer=None, path: str = BENCH_PATH,
             holdout_path: str = HOLDOUT_PATH) -> dict:
    """在基准集 + 留出集上评测分析引擎，并附带第三方对照基线。

    基准集（gold）用于调优/回归；留出集（holdout）在调优过程中**未参与**，
    用于检验泛化能力，避免"只对调优集准"的质疑。对照基线（SnowNLP）用于
    客观证明自研引擎的增益，而非自说自话。
    """
    analyzer = analyzer or RuleAnalyzer()
    tuned = _metrics(analyzer, load_gold(path))

    try:
        holdout_gold = load_gold(holdout_path)
    except OSError:
        holdout_gold = []

    out = {
        "benchmark": "哨兵中文情绪基准集 v1",
        "engine": getattr(analyzer, "name", "rule"),
        "basis_engine": "rule",
        **tuned,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "method": (
            "在自建的中文情绪基准集上评测离线规则引擎：每条帖子独立判定方向，"
            "预测方向与人工标注一致即判为正确；指标含方向准确率、宏平均 F1、"
            "每类精确率/召回率与混淆矩阵。留出集用于检验泛化（未参与调优）；"
            "SnowNLP 作为第三方对照基线，用于证明自研引擎的增益。"
        ),
        "note": (
            "此指标仅用于衡量引擎在本项目内部自建样本上的表现，并非真实互联网生产语料准确率承诺。"
            "留出集规模有限，不能代表所有行业、平台和表达方式。分数可逐帖追溯："
            "报告中每条关键证据都标注了命中的情绪词、信号维度、否定翻转、转折与反讽。"
        ),
    }

    if holdout_gold:
        out["holdout"] = _metrics(analyzer, holdout_gold)

    # 第三方对照基线（内置 SnowNLP）：同样在基准集与留出集上评测
    base_gold = _baseline_metrics(load_gold(path))
    if base_gold:
        baseline = {"name": "SnowNLP（内置对照基线，MIT）", "gold": base_gold}
        if holdout_gold:
            base_ho = _baseline_metrics(holdout_gold)
            if base_ho:
                baseline["holdout"] = base_ho
        out["baseline"] = baseline
    return out


_BASIS_CACHE: dict[str, dict] = {}


def get_basis() -> dict:
    """返回（并缓存）离线规则引擎的准确率依据，供报告与网页展示。

    始终以确定性的离线规则引擎为基准（LLM 为可选增强，不在此重复评测），
    保证"依据"可复现、可核对。
    """
    if "rule" not in _BASIS_CACHE:
        _BASIS_CACHE["rule"] = evaluate()
    return json.loads(json.dumps(_BASIS_CACHE["rule"]))
