"""同步流程：依劃線數決定不動、重建或補勾 Exported（假 repo 記錄呼叫）。"""
import unittest

from src.application.use_cases.sync_books_use_case import SyncBooksUseCase
from src.domain.entities.book import Book
from src.domain.entities.highlight import Highlight
from src.domain.entities.highlight_page import HighlightPage
from src.domain.services.chapter_extractor import ChapterExtractor

LOGGER = "src.application.use_cases.sync_books_use_case"


class _BookRepo:
    def __init__(self, books, count):
        self._books = books
        self._count = count

    def get_all_books(self):
        return list(self._books)

    def get_highlights_with_chapters(self, book_id):
        return [Highlight(text=f"劃線{i}", chapter_name="導讀", chapter_progress=0.1,
                          content_id="c1") for i in range(self._count)]


class _NotionRepo:
    def __init__(self, pages=None, newer_on_notion=False, blocked_reason=None,
                 prepare_error=None, lookup_error_for=None):
        self.calls = []
        self._pages = pages or {}
        self._newer = newer_on_notion
        self._blocked_reason = blocked_reason
        self.allowed_removal = []
        self._prepare_error = prepare_error
        self._lookup_error_for = lookup_error_for

    def prepare_highlight_sync(self):
        self.calls.append(("prepare",))
        if self._prepare_error:
            raise self._prepare_error

    def find_highlight_page(self, title):
        self.calls.append(("find", title))
        if title == self._lookup_error_for:
            raise ConnectionError("斷線")
        return self._pages.get(title)

    def create_book_entry(self, title):
        self.calls.append(("create", title))
        return "p9"

    def sync_book_highlights(self, page_id, highlights, finished=False):
        self.calls.append(("sync", page_id, len(highlights), finished))

    def replace_book_highlights(self, page_id, highlights, finished=False,
                                allow_removal=False):
        self.calls.append(("replace", page_id, len(highlights), finished))
        self.allowed_removal.append(allow_removal)
        return self._blocked_reason

    def mark_exported(self, page_id):
        self.calls.append(("mark", page_id))

    def has_newer_reading_progress(self, page_id, book):
        return self._newer

    def update_book_metadata(self, page_id, book):
        self.calls.append(("metadata", page_id))

    def add_book_cover(self, page_id, book):
        self.calls.append(("cover", page_id))

    def highlight_writes(self):
        return [c for c in self.calls if c[0] in ("create", "sync", "replace", "mark")]


def _book(title="書", finished=False):
    return Book(id=f"id-{title}", title=title, read_status=2 if finished else 1)


def _run(repo, kobo_count, books=None, should_resync=None):
    return SyncBooksUseCase(
        book_repo=_BookRepo(books or [_book()], kobo_count), notion_repo=repo,
        chapter_extractor=ChapterExtractor(), max_workers=1,
        should_resync=should_resync,
    ).execute()


class TestExistingPage(unittest.TestCase):
    def _assert_details_updated(self, repo):
        self.assertIn(("metadata", "p1"), repo.calls)
        self.assertIn(("cover", "p1"), repo.calls)

    def test_same_count_leaves_highlights_alone(self):
        repo = _NotionRepo({"書": HighlightPage("p1", True, 14)})
        result = _run(repo, 14, [_book(finished=True)])
        self.assertEqual(result.successful_syncs, 1)
        self.assertEqual(repo.highlight_writes(), [])
        self._assert_details_updated(repo)

    def test_unticked_page_is_not_uploaded_again(self):
        """《拐點》：沒讀完、Exported 沒勾，以前每次同步都會整份再附加一次。"""
        repo = _NotionRepo({"書": HighlightPage("p1", False, 14)})
        _run(repo, 14)
        self.assertEqual(repo.highlight_writes(), [])
        self._assert_details_updated(repo)

    def test_new_highlights_rebuild_an_exported_book(self):
        repo = _NotionRepo({"書": HighlightPage("p1", True, 14)})
        _run(repo, 15, [_book(finished=True)])
        self.assertEqual(repo.highlight_writes(), [("replace", "p1", 15, True)])
        self.assertEqual(repo.allowed_removal, [False])

    def test_page_without_a_recorded_count_is_rebuilt(self):
        repo = _NotionRepo({"書": HighlightPage("p1", False, None)})
        _run(repo, 14)
        self.assertEqual(repo.highlight_writes(), [("replace", "p1", 14, False)])

    def test_resync_rebuilds_even_when_counts_match(self):
        repo = _NotionRepo({"書": HighlightPage("p1", False, 14)})
        _run(repo, 14, should_resync=lambda t: t == "書")
        self.assertEqual(repo.highlight_writes(), [("replace", "p1", 14, False)])
        self.assertEqual(repo.allowed_removal, [True])

    def test_fewer_highlights_on_kobo_warns_instead_of_deleting(self):
        repo = _NotionRepo({"書": HighlightPage("p1", False, 14)})
        with self.assertLogs(LOGGER, "WARNING") as logs:
            _run(repo, 13, [_book(finished=True)])
        self.assertEqual(repo.highlight_writes(), [])
        for expected in ("書", "13", "14"):
            self.assertIn(expected, logs.output[0])
        self._assert_details_updated(repo)

    def test_finished_book_gets_ticked_without_rebuild(self):
        repo = _NotionRepo({"書": HighlightPage("p1", False, 14)})
        _run(repo, 14, [_book(finished=True)])
        self.assertEqual(repo.highlight_writes(), [("mark", "p1")])

    def test_older_library_never_rebuilds(self):
        """另一台電腦拿舊書庫同步：連 RESYNC 也不能用舊劃線蓋掉 Notion。"""
        for resync in (None, lambda t: True):
            repo = _NotionRepo({"書": HighlightPage("p1", True, 14)}, newer_on_notion=True)
            with self.assertLogs(LOGGER, "WARNING") as logs:
                _run(repo, 15, should_resync=resync)
            self.assertEqual(repo.highlight_writes(), [])
            self.assertIn("書", logs.output[0])
            self._assert_details_updated(repo)

    def test_skipped_rebuild_still_updates_metadata(self):
        repo = _NotionRepo({"書": HighlightPage("p1", False, 14)},
                           blocked_reason="裡面有你的筆記")
        result = _run(repo, 15, [_book(finished=True)])
        self.assertEqual(result.successful_syncs, 1)
        self.assertEqual(repo.highlight_writes(), [("replace", "p1", 15, True)])
        self._assert_details_updated(repo)

    def test_every_skipped_book_is_listed_at_the_end(self):
        """一行警告會淹沒在上千行紀錄裡；最後要一次列出哪些書沒更新、為什麼。"""
        for repo, kobo_count, why in (
            (_NotionRepo({"書": HighlightPage("p1", True, 14)},
                         blocked_reason="裡面有你的筆記"), 15, "裡面有你的筆記"),
            (_NotionRepo({"書": HighlightPage("p1", True, 14)}, newer_on_notion=True),
             15, "比這份書庫新"),
            (_NotionRepo({"書": HighlightPage("p1", True, 14)}), 13, "RESYNC_HIGHLIGHTS"),
        ):
            with self.assertLogs(LOGGER, "WARNING") as logs:
                result = _run(repo, kobo_count)
            self.assertEqual(len(result.skipped_highlights), 1)
            self.assertIn("書", result.skipped_highlights[0])
            self.assertIn(why, result.skipped_highlights[0])
            self.assertIn(result.skipped_highlights[0], logs.output[-1])

    def test_nothing_is_listed_when_nothing_was_skipped(self):
        repo = _NotionRepo({"書": HighlightPage("p1", True, 14)})
        self.assertEqual(_run(repo, 15).skipped_highlights, [])


class TestSameTitledBooks(unittest.TestCase):
    def test_books_sharing_a_page_title_are_not_touched(self):
        """頁名只取冒號前：「系列:一」和「系列:二」會共用一頁，互相蓋掉劃線。"""
        repo = _NotionRepo({"系列": HighlightPage("p1", True, 1)})
        books = [_book("系列:一"), _book("系列:二"), _book("別的書")]
        result = _run(repo, 3, books)
        self.assertEqual(result.total_books, 3)
        self.assertEqual(result.successful_syncs, 1)
        self.assertEqual(result.failed_syncs, 2)
        for title in ("系列:一", "系列:二"):
            self.assertTrue(any(title in e for e in result.errors), title)
        self.assertEqual({c[1] for c in repo.calls if c[0] == "find"}, {"別的書"})


class TestNewPage(unittest.TestCase):
    def test_finished_flag_is_passed_through(self):
        for finished in (True, False):
            repo = _NotionRepo()
            _run(repo, 3, [_book(finished=finished)])
            self.assertEqual(
                repo.highlight_writes(), [("create", "書"), ("sync", "p9", 3, finished)])

    def test_new_page_uses_returned_id(self):
        """不再用書名重查：剛建立的頁，查詢可能還找不到。"""
        repo = _NotionRepo()
        _run(repo, 3)
        self.assertEqual([c for c in repo.calls if c[0] == "find"], [("find", "書")])
        self.assertIn(("metadata", "p9"), repo.calls)
        self.assertIn(("cover", "p9"), repo.calls)

    def test_lookup_failure_does_not_create_a_page(self):
        repo = _NotionRepo(lookup_error_for="壞")
        with self.assertLogs(LOGGER, "ERROR"):
            result = _run(repo, 3, [_book("壞"), _book("好")])
        self.assertEqual(result.successful_syncs, 1)
        self.assertEqual(result.failed_syncs, 1)
        self.assertNotIn(("create", "壞"), repo.calls)
        self.assertIn(("create", "好"), repo.calls)


class TestPreparation(unittest.TestCase):
    def test_column_is_prepared_before_any_book(self):
        repo = _NotionRepo()
        _run(repo, 1, [_book("甲"), _book("乙")])
        self.assertEqual(repo.calls[0], ("prepare",))
        self.assertEqual(repo.calls.count(("prepare",)), 1)

    def test_failed_preparation_stops_the_run(self):
        repo = _NotionRepo(prepare_error=RuntimeError("欄位型別不對"))
        with self.assertRaises(RuntimeError):
            _run(repo, 1)
        self.assertEqual(repo.calls, [("prepare",)])


if __name__ == "__main__":
    unittest.main()
