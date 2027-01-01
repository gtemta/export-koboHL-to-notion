"""舊書庫不可蓋掉 Notion 上較新的閱讀進度（2027-01-01：兩台電腦各有一份 KoboReader.sqlite）。"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from src.domain.entities.book import Book
from src.domain.services.reading_progress_rules import is_older_reading_record
from src.infrastructure.notion.dry_run_notion_repository import (
    DRY_RUN_PAGE_ID_PREFIX,
    DryRunNotionRepository,
)
from src.infrastructure.notion.notion_api_repository import NotionApiRepository

_LOGGER = "src.infrastructure.notion.notion_api_repository"
_PROGRESS_FIELDS = {"PercentageRead", "LastReadDate", "LastFinishedReadTime", "SpendReadingTime"}


class TestIsOlderReadingRecord(unittest.TestCase):
    def test_local_before_notion_is_older(self):
        self.assertTrue(
            is_older_reading_record("2026-09-07T17:06:02Z", "2026-10-23T17:06:00.000+00:00"))

    def test_local_after_notion_is_not_older(self):
        self.assertFalse(
            is_older_reading_record("2026-11-08T06:56:40Z", "2026-11-07T12:42:00.000+00:00"))

    def test_notion_drops_seconds_so_same_minute_is_not_older(self):
        self.assertFalse(
            is_older_reading_record("2024-05-19T06:55:51Z", "2024-05-19T06:55:00.000+00:00"))

    def test_kobo_time_without_zone_is_utc(self):
        """Kobo 有兩種寫法：帶 Z 與不帶時區，都是 UTC。"""
        notion = "2026-08-11T16:30:00.000+08:00"  # = 08:30 UTC
        self.assertTrue(is_older_reading_record("2026-08-11T08:27:24.577", notion))
        self.assertFalse(is_older_reading_record("2026-08-11T08:31:00.000", notion))

    def test_notion_without_date_is_never_newer(self):
        self.assertFalse(is_older_reading_record("2026-09-07T17:06:02Z", None))

    def test_local_without_date_is_older_than_any_notion_date(self):
        self.assertTrue(is_older_reading_record(None, "2026-10-23T17:06:00.000+00:00"))

    def test_date_only_values_compare(self):
        self.assertTrue(is_older_reading_record("2026-09-07T17:06:02Z", "2026-10-23"))

    def test_unreadable_date_does_not_block_updates(self):
        self.assertFalse(is_older_reading_record("not a date", "2026-10-23"))
        self.assertFalse(is_older_reading_record("2026-09-07T17:06:02Z", "???"))


class _NoWait:
    def wait(self):
        pass


class _FakeClient:
    def __init__(self, last_read=None, error=None):
        self.updates = []
        self._last_read = last_read
        self._error = error
        self.pages = SimpleNamespace(retrieve=self._retrieve, update=self._update)

    def _retrieve(self, page_id):
        if self._error:
            raise self._error
        date = {"start": self._last_read} if self._last_read else None
        return {"id": page_id, "properties": {"LastReadDate": {"type": "date", "date": date}}}

    def _update(self, page_id, properties):
        self.updates.append(properties)


def _repo(client):
    repo = NotionApiRepository(token="t", database_id="db", rate_limiter=_NoWait())
    repo._client = client
    return repo


def _book(**overrides):
    fields = dict(
        id="b1", title="夠好的工作", author="作者", publisher="出版社", percent_read=0,
        date_last_read="2026-09-07T17:06:02Z", time_spent_reading=60,
        last_time_finished_reading="2026-09-07T17:06:02Z")
    fields.update(overrides)
    return Book(**fields)


class TestUpdateBookMetadata(unittest.TestCase):
    def test_stale_library_keeps_notion_progress_but_updates_the_rest(self):
        client = _FakeClient(last_read="2026-10-23T17:06:00.000+00:00")
        with self.assertLogs(_LOGGER, level="WARNING") as logs:
            _repo(client).update_book_metadata("p1", _book())
        self.assertEqual(set(client.updates[0]), {"Author", "Publisher"})
        self.assertIn("夠好的工作", logs.output[0])

    def test_newer_library_updates_progress(self):
        client = _FakeClient(last_read="2026-09-01T00:00:00.000+00:00")
        _repo(client).update_book_metadata("p1", _book(percent_read=49))
        self.assertEqual(client.updates[0]["PercentageRead"], {"number": 49})
        self.assertTrue(_PROGRESS_FIELDS <= set(client.updates[0]))

    def test_new_page_gets_progress(self):
        client = _FakeClient(last_read=None)
        _repo(client).update_book_metadata("p1", _book())
        self.assertTrue(_PROGRESS_FIELDS <= set(client.updates[0]))

    def test_unreadable_page_leaves_progress_alone(self):
        """不知道 Notion 現在是什麼，就不要蓋。"""
        client = _FakeClient(error=RuntimeError("boom"))
        with self.assertLogs(_LOGGER, level="WARNING"):
            _repo(client).update_book_metadata("p1", _book())
        self.assertEqual(set(client.updates[0]), {"Author", "Publisher"})

    def test_nothing_left_to_write_sends_no_update(self):
        client = _FakeClient(last_read="2026-10-23T17:06:00.000+00:00")
        with self.assertLogs(_LOGGER, level="WARNING"):
            _repo(client).update_book_metadata("p1", _book(author=None, publisher=None))
        self.assertEqual(client.updates, [])


class TestDryRunShowsTheGuard(unittest.TestCase):
    def _log(self, page_id, newer):
        inner = mock.Mock()
        inner.has_newer_reading_progress.return_value = newer
        with self.assertLogs(
            "src.infrastructure.notion.dry_run_notion_repository", level=logging.INFO
        ) as logs:
            DryRunNotionRepository(inner).update_book_metadata(page_id, _book())
        inner.update_book_metadata.assert_not_called()
        return inner, logs.output[0]

    def test_preview_says_progress_will_be_kept(self):
        _, line = self._log("p1", newer=True)
        self.assertIn("保留 Notion 較新的閱讀進度", line)

    def test_preview_of_an_ordinary_update_is_unchanged(self):
        _, line = self._log("p1", newer=False)
        self.assertNotIn("保留", line)

    def test_fake_page_id_is_never_looked_up(self):
        inner, _ = self._log(f"{DRY_RUN_PAGE_ID_PREFIX}1", newer=True)
        inner.has_newer_reading_progress.assert_not_called()


if __name__ == "__main__":
    unittest.main()
