"""劃線頁的讀取、欄位與安全重建（假 client；呼叫順序記在 client.calls）。"""
import unittest
from types import SimpleNamespace

import httpx

from src.domain.entities.highlight import Highlight
from src.domain.entities.highlight_page import HighlightPage
from src.infrastructure.notion.highlight_page_blocks import PAGE_TITLE
from src.infrastructure.notion.notion_api_repository import NotionApiRepository

COUNT = "已同步劃線數"
ME, USER = "sync-bot", "user-1"


class _NoWaitLimiter:
    def wait(self):
        pass


def raw(block_id, block_type, text="", by=ME, edited_by=None, has_children=False):
    return {
        "id": block_id, "type": block_type, "has_children": has_children,
        "created_by": {"id": by}, "last_edited_by": {"id": edited_by or by},
        block_type: {"rich_text": [{"plain_text": text}]},
    }


def page(page_id, exported=False, count=None, created="2026-01-01T00:00:00.000Z"):
    return {
        "id": page_id, "created_time": created,
        "properties": {"Exported": {"checkbox": exported}, COUNT: {"number": count}},
    }


class _FakeClient:
    def __init__(self, blocks=None, pages=(), query_results=None, schema=None,
                 page_size=100, fail_on_delete=None, lose_reply_of_append=None):
        self.calls = []
        self._blocks = blocks or {}
        self._pages = {p["id"]: p for p in pages}
        self._query_results = list(pages) if query_results is None else query_results
        self._schema = schema if schema is not None else {}
        self._page_size = page_size
        self._fail_on_delete = fail_on_delete
        self._lose_reply_of_append = lose_reply_of_append
        self._new_ids = 0
        self.users = SimpleNamespace(me=lambda: {"id": ME})
        self.databases = SimpleNamespace(
            query=self._query, retrieve=lambda database_id: {"properties": self._schema},
            update=lambda **kw: self._record("schema", kw["properties"]))
        self.pages = SimpleNamespace(
            retrieve=lambda page_id: self._pages[page_id],
            update=lambda page_id, properties: self._record("props", properties),
            create=self._create_page)
        self.blocks = SimpleNamespace(
            delete=self._delete,
            children=SimpleNamespace(list=self._list, append=self._append))

    def _record(self, *call):
        self.calls.append(call)
        return {}

    def _query(self, **kwargs):
        self._record("query", kwargs["filter"])
        if isinstance(self._query_results, Exception):
            raise self._query_results
        return {"results": self._query_results}

    def _list(self, block_id, page_size, start_cursor=None):
        self._record("list", block_id)
        start = int(start_cursor or 0)
        items = self._blocks.get(block_id, [])
        end = start + self._page_size
        return {"results": items[start:end], "has_more": end < len(items),
                "next_cursor": str(end)}

    def _append(self, block_id, children):
        self._record("append", block_id)
        if len(self.kinds("append")) == self._lose_reply_of_append:
            raise httpx.ReadTimeout("Notion 存下來了，但回覆遺失")
        results = []
        for _ in children:
            self._new_ids += 1
            results.append({"id": f"new-{self._new_ids}"})
        return {"results": results}

    def _create_page(self, parent, properties):
        self._record("create")
        raise httpx.ReadTimeout("Notion 建好了，但回覆遺失")

    def _delete(self, block_id):
        if block_id == self._fail_on_delete:
            raise ConnectionError("斷線")
        return self._record("delete", block_id)

    def kinds(self, *wanted):
        return [c for c in self.calls if c[0] in wanted]


def _repo(client):
    repo = NotionApiRepository.__new__(NotionApiRepository)
    repo._client = client
    repo._rate_limiter = _NoWaitLimiter()
    repo._database_id = "db"
    return repo


def hl(text):
    return Highlight(text=text, chapter_name="第一章", chapter_progress=0.0, content_id="c1")


class TestCountColumn(unittest.TestCase):
    def test_creates_the_count_column_once(self):
        client = _FakeClient(schema={"Title": {"type": "title"}})
        _repo(client).prepare_highlight_sync()
        self.assertEqual(client.calls, [("schema", {COUNT: {"number": {}}})])

    def test_existing_column_is_left_alone(self):
        client = _FakeClient(schema={COUNT: {"type": "number"}})
        _repo(client).prepare_highlight_sync()
        self.assertEqual(client.calls, [])

    def test_column_of_another_type_is_reported(self):
        client = _FakeClient(schema={COUNT: {"type": "rich_text"}})
        with self.assertRaisesRegex(RuntimeError, COUNT):
            _repo(client).prepare_highlight_sync()
        self.assertEqual(client.calls, [])


class TestFindHighlightPage(unittest.TestCase):
    def test_finds_page_by_exact_title(self):
        client = _FakeClient(pages=[page("p1", exported=True, count=14)])
        found = _repo(client).find_highlight_page("拐點：站在AI顛覆世界的前夜")
        self.assertEqual(found, HighlightPage("p1", True, 14))
        self.assertEqual(client.calls, [
            ("query", {"property": "Title", "title": {"equals": "拐點：站在AI顛覆世界的前夜"}})])

    def test_page_without_the_column_has_unknown_count(self):
        bare = {"id": "p1", "created_time": "2026-01-01T00:00:00.000Z",
                "properties": {"Exported": {"checkbox": True}}}
        found = _repo(_FakeClient(pages=[bare])).find_highlight_page("書")
        self.assertEqual(found, HighlightPage("p1", True, None))

    def test_missing_book_returns_none(self):
        self.assertIsNone(_repo(_FakeClient()).find_highlight_page("書"))

    def test_page_state_comes_from_the_page_not_the_query(self):
        """查詢索引會延遲約 2 分鐘，剛跑完馬上再跑會拿到舊值。"""
        client = _FakeClient(pages=[page("p1", exported=True, count=14)],
                             query_results=[page("p1", exported=False, count=None)])
        self.assertEqual(
            _repo(client).find_highlight_page("書"), HighlightPage("p1", True, 14))

    def test_same_titled_pages_pick_the_synced_one(self):
        """《如何讓人聽你的》有兩個同名頁，每次都要選到同一個有內容的。"""
        counted = page("counted", count=5, created="2026-04-23T00:00:00.000Z")
        ticked = page("ticked", exported=True, created="2026-04-22T00:00:00.000Z")
        older = page("older", created="2026-04-19T00:00:00.000Z")
        newer = page("newer", created="2026-04-20T00:00:00.000Z")
        for group, expected in (
            ([counted, ticked, older], "counted"),
            ([ticked, older, newer], "ticked"),
            ([older, newer], "older"),
        ):
            for order in (group, group[::-1]):
                found = _repo(_FakeClient(pages=order)).find_highlight_page("書")
                self.assertEqual(found.page_id, expected)

    def test_interrupted_page_beats_an_older_empty_one(self):
        """重建中斷的頁要接著修，不能換到比較早建立的空白頁；查詢結果也可能是舊的。"""
        empty = page("empty", created="2026-04-19T00:00:00.000Z")
        broken = page("broken", count=-1, created="2026-04-23T00:00:00.000Z")
        stale = page("broken", count=None, created="2026-04-23T00:00:00.000Z")
        client = _FakeClient(pages=[empty, broken], query_results=[empty, stale])
        self.assertEqual(
            _repo(client).find_highlight_page("書"), HighlightPage("broken", False, -1))

    def test_lookup_error_is_raised(self):
        """吞掉錯誤會被當成「沒有這本書」而另建一頁。"""
        client = _FakeClient(query_results=ConnectionError("斷線"))
        with self.assertRaises(ConnectionError):
            _repo(client).find_highlight_page("書")


class TestUploadState(unittest.TestCase):
    def test_upload_writes_count_and_exported_only_when_finished(self):
        for finished, expected in (
            (True, {COUNT: {"number": 2}, "Exported": {"checkbox": True}}),
            (False, {COUNT: {"number": 2}}),
        ):
            client = _FakeClient()
            _repo(client).sync_book_highlights(
                "p1", [hl("一"), hl(""), hl("二")], finished=finished)
            self.assertEqual(client.calls[-1], ("props", expected))
            self.assertEqual(len(client.kinds("props")), 1)

    def test_mark_exported_only_ticks(self):
        client = _FakeClient()
        _repo(client).mark_exported("p1")
        self.assertEqual(client.calls, [("props", {"Exported": {"checkbox": True}})])


class TestLostReplies(unittest.TestCase):
    """Notion 已經存下來但回覆遺失：重送會多一份，還會被記錄成完整。"""

    def test_lost_append_reply_stops_without_recording_a_count(self):
        for nth in (1, 2):
            client = _FakeClient(lose_reply_of_append=nth)
            with self.assertRaises(httpx.ReadTimeout):
                _repo(client).sync_book_highlights("p1", [hl("一")], finished=True)
            self.assertEqual(len(client.kinds("append")), nth)
            self.assertEqual(client.kinds("props"), [])

    def test_lost_create_reply_does_not_create_a_second_page(self):
        client = _FakeClient()
        self.assertIsNone(_repo(client).create_book_entry("書"))
        self.assertEqual(client.calls, [("create",)])


class TestReplace(unittest.TestCase):
    def _page_blocks(self):
        return {
            "p1": [raw("t", "heading_1", PAGE_TITLE),
                   raw("c", "heading_1", "第一章", has_children=True),
                   raw("mine", "paragraph", "我的筆記", by=USER)],
            "c": [raw("q", "quote", "劃線")],
        }

    def test_page_is_marked_in_progress_before_deleting(self):
        client = _FakeClient(blocks=self._page_blocks())
        self.assertIsNone(
            _repo(client).replace_book_highlights("p1", [hl("劃線"), hl("新劃線")]))
        self.assertEqual(client.kinds("props", "delete", "append"), [
            ("props", {COUNT: {"number": -1}}),
            ("delete", "t"), ("delete", "c"),
            ("append", "p1"), ("append", "new-2"),
            ("props", {COUNT: {"number": 2}}),
        ])

    def test_interrupted_rebuild_stays_marked_in_progress(self):
        client = _FakeClient(blocks=self._page_blocks(), fail_on_delete="c")
        with self.assertRaises(ConnectionError):
            _repo(client).replace_book_highlights("p1", [hl("劃線"), hl("新劃線")])
        self.assertEqual(client.kinds("props"), [("props", {COUNT: {"number": -1}})])

    def test_blocked_page_is_not_touched(self):
        blocks = self._page_blocks()
        blocks["c"].append(raw("n", "paragraph", "寫在章節裡的筆記", by=USER))
        client = _FakeClient(blocks=blocks)
        repo = _repo(client)
        reason = repo.replace_book_highlights("p1", [hl("劃線"), hl("新劃線")])
        self.assertTrue(reason)
        self.assertEqual(
            repo.rebuild_blocked_reason("p1", [hl("劃線"), hl("新劃線")]), reason)
        self.assertEqual(client.kinds("props", "delete", "append"), [])

    def test_removing_missing_highlights_needs_permission(self):
        repo = _repo(_FakeClient(blocks=self._page_blocks()))
        self.assertTrue(repo.rebuild_blocked_reason("p1", [hl("完全不同的一句")]))
        self.assertIsNone(
            repo.rebuild_blocked_reason("p1", [hl("完全不同的一句")], allow_removal=True))
        self.assertTrue(repo.replace_book_highlights("p1", [hl("完全不同的一句")]))
        self.assertIsNone(
            repo.replace_book_highlights("p1", [hl("完全不同的一句")], allow_removal=True))

    def test_reads_blocks_below_sync_toggles_only(self):
        blocks = {
            "p1": [raw("a", "heading_1", "第一章", has_children=True),
                   raw("mine", "toggle", "我的", by=USER, has_children=True),
                   raw("z", "heading_1", "第二章", has_children=True)],
            "a": [raw("s", "heading_2", "小節", has_children=True)],
            "z": [], "mine": [raw("x", "paragraph", "別讀", by=USER)],
            "s": [raw("q1", "quote", "一"), raw("q2", "quote", "二"),
                  raw("n", "paragraph", "最後一頁才有的筆記", by=USER)],
        }
        client = _FakeClient(blocks=blocks, page_size=2)
        self.assertTrue(_repo(client).rebuild_blocked_reason("p1", []))
        self.assertEqual({c[1] for c in client.kinds("list")}, {"p1", "a", "s", "z"})


if __name__ == "__main__":
    unittest.main()
