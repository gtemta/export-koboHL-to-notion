"""劃線頁重建規則：什麼時候重建、可以刪哪些區塊、什麼時候整本跳過。"""
import unittest

from src.domain.entities.highlight import Highlight
from src.domain.entities.highlight_page import PageBlock
from src.domain.services.highlight_sync_rules import (
    REBUILD_IN_PROGRESS,
    RebuildPlan,
    needs_rebuild,
    plan_rebuild,
    uploadable_count,
)

TITLE = "📌 劃線筆記"


def b(block_id, block_type, text="", created_by_sync=True, edited_by_sync=True, children=()):
    return PageBlock(block_id, block_type, text, created_by_sync, edited_by_sync, tuple(children))


def hl(text):
    return Highlight(text=text, chapter_name="章", chapter_progress=0.0, content_id="c1")


class TestNeedsRebuild(unittest.TestCase):
    def test_rebuild_when_kobo_has_more_or_unknown_or_forced(self):
        self.assertTrue(needs_rebuild(14, None, False))
        self.assertTrue(needs_rebuild(15, 14, False))
        self.assertTrue(needs_rebuild(14, 14, True))
        self.assertFalse(needs_rebuild(14, 14, False))

    def test_interrupted_rebuild_is_rebuilt_again(self):
        self.assertTrue(needs_rebuild(1, REBUILD_IN_PROGRESS, False))

    def test_fewer_highlights_on_kobo_needs_an_explicit_request(self):
        """少掉的劃線可能只剩 Notion 才有（書重新下載後遺失）。"""
        self.assertFalse(needs_rebuild(13, 14, False))
        self.assertTrue(needs_rebuild(13, 14, True))

    def test_blank_highlights_are_not_counted(self):
        self.assertEqual(uploadable_count([hl("有字"), hl(""), hl("也有字")]), 2)


class TestPlanRebuild(unittest.TestCase):
    def test_deletes_only_top_level_sync_blocks(self):
        plan = plan_rebuild([
            b("t", "heading_1", TITLE),
            b("c", "heading_1", "第一章", children=[b("q", "quote", "劃線")]),
            b("o", "bulleted_list_item", "劃線"),
            b("n", "callout", "註記"),
            b("d", "divider"),
            b("img", "image"),
            b("q2", "quote", "自己貼的"),
            b("h2", "heading_2", "小標"),
        ], ["劃線"], TITLE)
        self.assertEqual(plan, RebuildPlan(("t", "c", "o", "n", "d"), None))

    def test_paragraph_is_deleted_only_when_it_repeats_a_highlight(self):
        """《迷因》舊版面把劃線另外寫成段落；空白差異不算不同。"""
        plan = plan_rebuild(
            [b("dup", "paragraph", "一條 劃線"), b("sum", "paragraph", "AI 摘要"),
             b("blank", "paragraph", "")],
            ["一條劃線", ""], TITLE)
        self.assertEqual(plan, RebuildPlan(("dup",), None))

    def test_users_own_top_level_blocks_are_kept(self):
        mine = b("me", "bulleted_list_item", "我的想法",
                 created_by_sync=False, edited_by_sync=False)
        plan = plan_rebuild([b("t", "heading_1", TITLE), mine], ["劃線"], TITLE)
        self.assertEqual(plan, RebuildPlan(("t",), None))

    def test_user_content_inside_a_toggle_blocks_the_rebuild(self):
        """章 → 小節 → 使用者段落：刪掉章 toggle 會連它一起刪掉。"""
        note = b("n", "paragraph", "我的筆記", created_by_sync=False)
        section = b("s", "heading_2", "小節", children=[note])
        plan = plan_rebuild(
            [b("t", "heading_1", TITLE), b("c", "heading_1", "第一章", children=[section])],
            [], TITLE)
        self.assertEqual(plan.delete_ids, ())
        self.assertTrue(plan.blocked_reason)

    def test_user_edit_of_a_sync_block_blocks_the_rebuild(self):
        for page in (
            [b("c", "heading_1", "第一章", edited_by_sync=False)],
            [b("c", "heading_1", "第一章",
               children=[b("q", "quote", "劃線", edited_by_sync=False)])],
        ):
            plan = plan_rebuild(page, [], TITLE)
            self.assertEqual(plan.delete_ids, ())
            self.assertTrue(plan.blocked_reason)

    def test_users_edit_of_a_kept_block_does_not_matter(self):
        """本來就會保留的區塊，使用者改過也不影響重建。"""
        plan = plan_rebuild(
            [b("t", "heading_1", TITLE), b("p", "paragraph", "改過的摘要", edited_by_sync=False)],
            ["劃線"], TITLE)
        self.assertEqual(plan, RebuildPlan(("t",), None))

    def test_sync_content_from_another_account_blocks_the_rebuild(self):
        """換過 integration：舊內容認不出是自己的，照常重建會疊成兩份。"""
        for foreign in (
            b("t", "heading_1", TITLE, created_by_sync=False),
            b("o", "bulleted_list_item", "劃線", created_by_sync=False),
        ):
            plan = plan_rebuild([foreign], ["劃線"], TITLE)
            self.assertEqual(plan.delete_ids, ())
            self.assertTrue(plan.blocked_reason)

    def test_highlight_missing_from_kobo_blocks_the_rebuild(self):
        """書重新下載後劃線遺失、再畫了更多條：數量變多，但舊的只剩 Notion 有。"""
        for page in (
            [b("c", "heading_1", "第一章", children=[
                b("s", "heading_2", "小節", children=[b("q", "quote", "只剩這裡有")])])],
            [b("o", "bulleted_list_item", "只剩這裡有")],
        ):
            plan = plan_rebuild(page, ["新劃線一", "新劃線二"], TITLE)
            self.assertEqual(plan.delete_ids, ())
            self.assertIn("只剩這裡有", plan.blocked_reason)
            self.assertIn("RESYNC_HIGHLIGHTS", plan.blocked_reason)

    def test_explicit_request_may_remove_missing_highlights(self):
        page = [b("c", "heading_1", "第一章", children=[b("q", "quote", "Kobo 上刪掉的")])]
        plan = plan_rebuild(page, ["新劃線"], TITLE, allow_removal=True)
        self.assertEqual(plan, RebuildPlan(("c",), None))

    def test_explicit_request_never_removes_user_content(self):
        note = b("n", "paragraph", "我的筆記", created_by_sync=False)
        page = [b("c", "heading_1", "第一章", children=[note])]
        self.assertTrue(plan_rebuild(page, [], TITLE, allow_removal=True).blocked_reason)

    def test_extended_highlight_does_not_block(self):
        """在 Kobo 把劃線拉長：舊文字整段都還在新的裡面。"""
        page = [b("c", "heading_1", "第一章", children=[b("q", "quote", "中間 一段")])]
        plan = plan_rebuild(page, ["前面中間一段後面"], TITLE)
        self.assertEqual(plan, RebuildPlan(("c",), None))

    def test_blank_page_has_nothing_to_delete(self):
        self.assertEqual(plan_rebuild([], ["劃線"], TITLE), RebuildPlan((), None))


if __name__ == "__main__":
    unittest.main()
