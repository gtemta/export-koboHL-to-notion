"""DryRunNotionRepository：讀委派、寫只記 log、假 page_id 讓流程走通。"""
import unittest
from types import SimpleNamespace

from src.domain.entities.highlight_page import HighlightPage
from src.infrastructure.notion.dry_run_notion_repository import DryRunNotionRepository


class FakeNotionRepository:
    """記錄呼叫的假 repo：寫入呼叫都留下足跡。"""

    def __init__(self):
        self.write_calls = []
        self.reason_lookups = []
        self.blocked_reason = None
        self.page = HighlightPage("page-1", True, 3)
        self.newer = False

    def prepare_highlight_sync(self):
        self.write_calls.append(("prepare",))

    def find_highlight_page(self, title):
        return self.page

    def create_book_entry(self, title):
        self.write_calls.append(("create", title))
        return "real-page"

    def sync_book_highlights(self, page_id, highlights, finished=False):
        self.write_calls.append(("sync", page_id))

    def replace_book_highlights(self, page_id, highlights, finished=False,
                                allow_removal=False):
        self.write_calls.append(("replace", page_id))

    def mark_exported(self, page_id):
        self.write_calls.append(("mark", page_id))

    def rebuild_blocked_reason(self, page_id, highlights, allow_removal=False):
        self.reason_lookups.append((page_id, allow_removal))
        return self.blocked_reason

    def has_newer_reading_progress(self, page_id, book):
        return self.newer

    def update_book_metadata(self, page_id, book):
        self.write_calls.append(("metadata", page_id))

    def add_book_cover(self, page_id, book):
        self.write_calls.append(("cover", page_id))


class TestDryRunNotionRepository(unittest.TestCase):
    def setUp(self):
        self.inner = FakeNotionRepository()
        self.repo = DryRunNotionRepository(self.inner)

    def test_dry_run_never_writes(self):
        book = SimpleNamespace(title="測試書")
        highlight = SimpleNamespace(
            chapter_name="第一章", toc_chapter=None, toc_section=None)
        self.repo.prepare_highlight_sync()
        self.repo.create_book_entry("測試書")
        self.repo.sync_book_highlights("page-1", [highlight], finished=True)
        self.assertIsNone(
            self.repo.replace_book_highlights("page-1", [highlight], finished=True))
        self.repo.mark_exported("page-1")
        self.repo.update_book_metadata("page-1", book)
        self.repo.add_book_cover("page-1", book)
        self.assertEqual(self.inner.write_calls, [])

    def test_dry_run_create_returns_fake_id(self):
        first, second = (self.repo.create_book_entry(t) for t in ("甲", "乙"))
        self.assertTrue(first.startswith("dry-run-page-"))
        self.assertNotEqual(first, second)

    def test_dry_run_reports_skipped_rebuild(self):
        self.inner.blocked_reason = "裡面有使用者的內容"
        with self.assertLogs("src.infrastructure.notion.dry_run_notion_repository",
                             "INFO") as logs:
            reason = self.repo.replace_book_highlights("page-1", [], allow_removal=True)
        self.assertEqual(reason, "裡面有使用者的內容")
        self.assertIn("將跳過重建", logs.output[0])
        self.assertEqual(self.inner.reason_lookups, [("page-1", True)])

    def test_fake_page_is_never_looked_up(self):
        self.repo.replace_book_highlights("dry-run-page-1", [])
        self.assertEqual(self.inner.reason_lookups, [])

    def test_finished_decides_whether_exported_is_previewed(self):
        for finished in (True, False):
            with self.assertLogs("src.infrastructure.notion.dry_run_notion_repository",
                                 "INFO") as logs:
                self.repo.sync_book_highlights("page-1", [], finished=finished)
                self.repo.replace_book_highlights("page-1", [], finished=finished)
            for line in logs.output:
                self.assertEqual("勾選 Exported" in line, finished)

    def test_lookups_are_delegated(self):
        """預覽要和正式執行做同樣的判斷，否則會把該跳過的書報成要重建。"""
        self.assertEqual(self.repo.find_highlight_page("測試書"), self.inner.page)
        self.inner.newer = True
        self.assertTrue(self.repo.has_newer_reading_progress("page-1", object()))


if __name__ == "__main__":
    unittest.main()
