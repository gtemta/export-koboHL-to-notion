"""「讀完過」依 Kobo 紀錄判斷，不看閱讀百分比（重讀會從 1% 重新開始）。"""
import os
import sqlite3
import tempfile
import unittest

from backfill_zettelkasten import lookup_finished_by_title
from src.domain.entities.book import Book
from src.infrastructure.persistence.kobo_sqlite_repository import KoboSqliteRepository


class TestIsFinished(unittest.TestCase):
    def test_any_finished_record_counts(self):
        self.assertTrue(Book("b", "書", read_status=2).is_finished)
        self.assertTrue(
            Book("b", "書", last_time_finished_reading="2024-12-21T04:06:11Z").is_finished)
        self.assertTrue(Book("b", "書", has_finished_event=True).is_finished)

    def test_reopened_book_stays_finished(self):
        """《主控力》：重讀後進度 0%、狀態變回閱讀中，但讀完日期還在。"""
        book = Book("b", "書", read_status=1, percent_read=0,
                    last_time_finished_reading="2024-12-21T04:06:11Z")
        self.assertTrue(book.is_finished)

    def test_percent_alone_is_not_finished(self):
        self.assertFalse(Book("b", "書", read_status=1, percent_read=100).is_finished)

    def test_no_records_is_not_finished(self):
        self.assertFalse(Book("b", "書").is_finished)


class TestReadingFinishedRecords(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.execute(
            "CREATE TABLE content (ContentID TEXT, Title TEXT, Subtitle TEXT, "
            "Attribution TEXT, DateLastRead TEXT, TimeSpentReading INTEGER, "
            "Description TEXT, Publisher TEXT, ___PercentRead INTEGER, "
            "LastTimeFinishedReading TEXT, ISBN TEXT, ImageId TEXT, "
            "ReadStatus INTEGER, ContentType INTEGER)")
        self.conn.execute(
            "CREATE TABLE Bookmark (BookmarkID TEXT, VolumeID TEXT, Text TEXT, "
            "Type TEXT, Hidden)")
        for cid, status in (("done", 2), ("event", 1), ("reading", 1)):
            self.conn.execute(
                "INSERT INTO content (ContentID, Title, ReadStatus, ContentType) "
                "VALUES (?, ?, ?, 6)", (cid, cid, status))
            self.conn.execute(
                "INSERT INTO Bookmark VALUES (?, ?, '劃線', 'highlight', NULL)",
                (f"bm-{cid}", cid))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        os.remove(self.db_path)

    def _books(self):
        return {b.id: b for b in KoboSqliteRepository(self.db_path).get_all_books()}

    def test_reads_status_and_finish_event(self):
        self.conn.execute("CREATE TABLE Event (ContentID TEXT, EventType INTEGER)")
        self.conn.executemany(
            "INSERT INTO Event VALUES (?, ?)", [("event", 5), ("event", 3), ("reading", 3)])
        self.conn.commit()
        books = self._books()
        self.assertEqual(books["done"].read_status, 2)
        self.assertEqual(
            {cid: b.has_finished_event for cid, b in books.items()},
            {"done": False, "event": True, "reading": False})
        self.assertEqual(
            {cid: b.is_finished for cid, b in books.items()},
            {"done": True, "event": True, "reading": False})

    def test_library_without_event_table_still_loads(self):
        books = self._books()
        self.assertEqual(set(books), {"done", "event", "reading"})
        self.assertFalse(any(b.has_finished_event for b in books.values()))

    def test_lookup_finished_by_title(self):
        self.assertTrue(lookup_finished_by_title(self.db_path, "done"))
        self.assertFalse(lookup_finished_by_title(self.db_path, "reading"))
        self.assertFalse(lookup_finished_by_title(self.db_path, "沒有這本書"))

    def test_lookup_without_a_library_file(self):
        """sqlite 連到不存在的路徑會建出空檔；之後會被誤認成書庫。"""
        missing = self.db_path + ".missing"
        self.assertFalse(lookup_finished_by_title(missing, "done"))
        self.assertFalse(os.path.exists(missing))


if __name__ == "__main__":
    unittest.main()
