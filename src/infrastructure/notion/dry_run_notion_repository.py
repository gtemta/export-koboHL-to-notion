"""Dry-run decorator for NotionRepository.

DRY_RUN=true 時包住真正的 NotionApiRepository：讀取操作照常委派（查詢書籍
是否存在），寫入操作只記 log 不打 API。本輪「建立」的書籍會拿到假的
page_id，讓 use case 的「建立 → 重查 → 上傳」流程走得下去。
"""
import logging
import threading
from typing import Any, Dict, List

from ...domain.entities.book import Book
from ...domain.entities.highlight import Highlight
from ...domain.repositories.notion_repository import NotionRepository
from .highlight_page_blocks import chapter_tree

logger = logging.getLogger(__name__)

_PREFIX = "[DRY RUN]"
# 本輪 dry-run「建立」書籍時配發的假 page id 前綴。這些 id 只在本輪記憶體內有
# 意義，絕不可當成真實 page id 送進任何反查（見 DryRunReadingListRepository）。
DRY_RUN_PAGE_ID_PREFIX = "dry-run-page-"


class DryRunNotionRepository(NotionRepository):
    """Reads delegate to the wrapped repository; writes are logged only."""

    def __init__(self, inner: NotionRepository):
        self._inner = inner
        self._created: Dict[str, str] = {}
        self._lock = threading.Lock()

    def check_book_exists(self, title: str, is_exported: bool = True) -> Dict[str, Any]:
        result = self._inner.check_book_exists(title, is_exported)
        if result.get("is_target_valid"):
            return result
        # 本輪 dry-run「建立」過的書，回傳假 page_id 讓流程繼續
        with self._lock:
            fake_id = self._created.get(title)
        if fake_id and not is_exported:
            return {"is_target_valid": True, "pageId": fake_id}
        return result

    def create_book_entry(self, title: str) -> bool:
        with self._lock:
            fake_id = f"{DRY_RUN_PAGE_ID_PREFIX}{len(self._created) + 1}"
            self._created[title] = fake_id
        logger.info(f"{_PREFIX} 將建立書籍 '{title}' (模擬 page_id={fake_id})")
        return True

    def sync_book_highlights(self, page_id: str, highlights: List[Highlight]) -> None:
        chapters = chapter_tree(highlights)
        logger.info(
            f"{_PREFIX} 將上傳 {len(highlights)} 個劃線（{len(chapters)} 章）"
            f"到 page {page_id}，並勾選 Exported"
        )

    def replace_book_highlights(self, page_id: str, highlights: List[Highlight]) -> None:
        chapters = chapter_tree(highlights)
        logger.info(
            f"{_PREFIX} 將刪除 page {page_id} 上同步產生的頂層 block，"
            f"並以兩層 toggle 版面重建 {len(highlights)} 個劃線"
            f"（{len(chapters)} 章）"
        )

    def update_book_metadata(self, page_id: str, book: Book) -> None:
        kept = ""
        if not page_id.startswith(DRY_RUN_PAGE_ID_PREFIX) \
                and self._inner.has_newer_reading_progress(page_id, book):
            kept = "（保留 Notion 較新的閱讀進度）"
        logger.info(f"{_PREFIX} 將更新 '{book.title}' 的元數據{kept} (page {page_id})")

    def add_book_cover(self, page_id: str, book: Book) -> None:
        logger.info(f"{_PREFIX} 將檢查並補上 '{book.title}' 的封面 (page {page_id})")
