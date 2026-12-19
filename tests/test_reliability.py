"""Regression tests for evidence semantics and autonomous investigation planning."""
import unittest

from src.agent import plan_queries
from src.models import AnalyzedPost, Post
from src.scorer import _compose_verdict, _consensus
from src.pipeline import normalize_engagement


def item(text: str, score: float, signals=None, platform="tieba", day="2026-12-18") -> AnalyzedPost:
    post = Post(id=text, platform=platform, author="tester", content=text,
                timestamp=day + "T10:00:00")
    return AnalyzedPost(post=post, sentiment=score, intensity=abs(score),
                        signals=list(signals or []), matched_keywords=[])


class EvidenceSemanticsTests(unittest.TestCase):
    def test_neutral_posts_do_not_create_false_disagreement(self):
        rows = [item("客观信息", 0.0) for _ in range(10)]
        self.assertEqual(_consensus(rows), 0.0)
        verdict = _compose_verdict(0.0, 0.0, [], 0.0, 0.0)
        self.assertNotIn("看法不一", verdict)

    def test_neutral_posts_do_not_dilute_directional_consensus(self):
        rows = [item("客观信息", 0.0, day="2026-12-10") for _ in range(8)]
        rows += [item("看好", 0.6, day="2026-12-18"), item("继续看好", 0.7, day="2026-12-19")]
        self.assertEqual(_consensus(rows), 1.0)

    def test_opposing_views_are_measured_only_among_directional_posts(self):
        rows = [item("客观信息", 0.0, day="2026-12-10") for _ in range(8)]
        rows += [item("看好", 0.6, day="2026-12-18"), item("看空", -0.6, day="2026-12-19")]
        self.assertEqual(_consensus(rows), 0.5)

    def test_weibo_heat_index_is_not_engagement_weight(self):
        post = Post(id="hot", platform="weibo", author="热搜", content="行业热搜",
                    timestamp="2026-12-18T10:00:00", heat_index=999999)
        self.assertEqual(post.engagement, 0)
        self.assertEqual(post.evidence_type, "trend")
        self.assertEqual(post.engagement_kind, "none")

    def test_engagement_is_normalized_within_each_platform(self):
        posts = [
            Post(id="a", platform="guba", author="", content="a", timestamp="", likes=10),
            Post(id="b", platform="guba", author="", content="b", timestamp="", likes=100),
            Post(id="c", platform="guba", author="", content="c", timestamp="", likes=1000),
            Post(id="m", platform="news", author="", content="media", timestamp="", likes=500000),
        ]
        normalize_engagement(posts)
        self.assertEqual([p.engagement_score for p in posts[:3]], [0.0, 0.5, 1.0])
        self.assertEqual(posts[3].engagement_score, 0.5)

    def test_media_and_community_evidence_are_separated(self):
        media = Post(id="n", platform="news", author="媒体", content="报道", timestamp="")
        community = Post(id="c", platform="tieba", author="用户", content="讨论", timestamp="")
        professional = Post(id="p", platform="juejin", author="开发者", content="文章", timestamp="")
        self.assertEqual(media.evidence_type, "media")
        self.assertEqual(community.evidence_type, "user_discussion")
        self.assertEqual(professional.evidence_type, "professional_discussion")


class InvestigationPlanningTests(unittest.TestCase):
    def test_plan_is_bounded_and_uses_observed_topics(self):
        rows = [
            item("半导体订单增长明显", 0.4, ["capital_action"]),
            item("半导体订单增长稳定", 0.3, ["capital_action"]),
            item("半导体订单出现取消", -0.5, ["risk_hedge"]),
            item("半导体订单延期", -0.4, ["risk_hedge"]),
        ]
        plan = plan_queries(rows, max_queries=2)
        self.assertLessEqual(len(plan), 2)
        self.assertTrue(all(x["topic"] for x in plan))
        self.assertTrue(all("question" in x for x in plan))


if __name__ == "__main__":
    unittest.main()
