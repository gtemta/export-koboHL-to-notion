import logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable, List, Optional, Tuple

from ...domain.entities.book import Book
from ...domain.entities.highlight import Highlight
from ...domain.entities.highlight_page import HighlightPage
from ...domain.repositories.book_repository import BookRepository
from ...domain.repositories.notion_repository import NotionRepository
from ...domain.services.chapter_extractor import ChapterExtractor
from ...domain.services.highlight_sync_rules import needs_rebuild, uploadable_count
from ..dtos.sync_result import SyncResult
from .complete_reading_list_page_use_case import CompleteReadingListPageUseCase
from .generate_book_cards_use_case import GenerateBookCardsUseCase


class SyncBooksUseCase:
    """同步書籍用例"""

    def __init__(self,
                 book_repo: BookRepository,
                 notion_repo: NotionRepository,
                 chapter_extractor: ChapterExtractor,
                 max_workers: int = 5,
                 card_use_case: Optional[GenerateBookCardsUseCase] = None,
                 should_resync: Optional[Callable[[str], bool]] = None,
                 page_use_case: Optional[CompleteReadingListPageUseCase] = None,
                 should_complete_page: Optional[Callable[[str], bool]] = None):
        self.book_repo = book_repo
        self.notion_repo = notion_repo
        self.chapter_extractor = chapter_extractor
        self.max_workers = max_workers
        self.card_use_case = card_use_case
        # 書名 → 劃線數沒變也要重建（RESYNC_HIGHLIGHTS）
        self.should_resync = should_resync or (lambda _title: False)
        # 同步後補完 Reading List 書頁（READING_LIST_PAGES）；None = 功能關閉
        self.page_use_case = page_use_case
        self.should_complete_page = should_complete_page or (lambda _title: False)
        self.logger = logging.getLogger(__name__)

    def execute(self) -> SyncResult:
        """執行同步流程"""
        self.logger.info("開始同步書籍到Notion")

        books = self.book_repo.get_all_books()
        self.logger.info(f"找到 {len(books)} 本書籍待處理")

        if not books:
            return SyncResult(total_books=0, successful_syncs=0)

        # 失敗就整輪停下：沒有記錄劃線數的欄位，就無法判斷要不要重建
        self.notion_repo.prepare_highlight_sync()

        result = SyncResult(total_books=len(books), successful_syncs=0)
        # (書, 劃線頁 id)：as_completed 迴圈跑在主執行緒，append 不需要鎖
        synced: List[Tuple[Book, str]] = []

        books = self._without_shared_titles(books, result)
        # 使用線程池並行處理
        with ThreadPoolExecutor(max_workers=max(1, min(self.max_workers, len(books)))) as executor:
            future_to_book = {
                executor.submit(self._process_single_book, book, result): book
                for book in books
            }

            for future in as_completed(future_to_book):
                book = future_to_book[future]
                try:
                    page_id = future.result()
                    if page_id:
                        result.successful_syncs += 1
                        synced.append((book, page_id))
                        self.logger.info(f"成功處理書籍: {book.title}")
                    else:
                        result.add_error(f"處理失敗: {book.title}")
                except Exception as e:
                    error_msg = f"處理書籍 {book.title} 時發生錯誤: {str(e)}"
                    result.add_error(error_msg)
                    self.logger.error(error_msg, exc_info=True)

        self._complete_reading_list_pages(synced, result)

        if result.skipped_highlights:
            self.logger.warning(
                f"{len(result.skipped_highlights)} 本書這次沒有更新劃線：\n  "
                + "\n  ".join(result.skipped_highlights))
        self.logger.info(
            f"同步完成。成功: {result.successful_syncs}/{result.total_books} "
            f"({result.success_rate:.1f}%)")
        return result

    def _without_shared_titles(self, books: List[Book], result: SyncResult) -> List[Book]:
        """劃線頁的標題只取冒號前；兩本書共用一頁會互相蓋掉劃線，所以都不處理。"""
        counts = Counter(book.get_clean_title() for book in books)
        unique: List[Book] = []
        for book in books:
            title = book.get_clean_title()
            if counts[title] == 1:
                unique.append(book)
                continue
            error_msg = f"有 {counts[title]} 本書的劃線頁都叫「{title}」，為免互相覆蓋而不處理: {book.title}"
            result.add_error(error_msg)
            self.logger.error(error_msg)
        return unique

    def _complete_reading_list_pages(self, synced: List[Tuple[Book, str]],
                                     result: SyncResult) -> None:
        """執行緒池結束後，依書名順序逐本補 Reading List 書頁。

        刻意不並行：M2 會用地端 LLM，VRAM 一次只放得下一個模型；依序也讓 log 可讀。
        單本失敗只記進錯誤清單，不算劃線同步失敗、不影響 exit code。
        """
        if self.page_use_case is None:
            return
        for book, page_id in sorted(synced, key=lambda pair: pair[0].title):
            if not self.should_complete_page(book.title):
                continue
            try:
                self.page_use_case.execute(book, page_id)
            except Exception as e:
                error_msg = f"補頁失敗: {book.title}: {e}"
                result.add_error(error_msg)
                self.logger.error(error_msg, exc_info=True)

    def _process_single_book(self, book: Book, result: SyncResult) -> Optional[str]:
        """處理單本書籍；成功回傳劃線頁 id，失敗回傳 None"""
        try:
            title = book.get_clean_title()
            highlights = self._load_highlights(book)

            page = self.notion_repo.find_highlight_page(title)
            if page is None:
                self.logger.info(f"創建新書籍條目: {title}")
                page_id = self.notion_repo.create_book_entry(title)
                if not page_id:
                    return None
                self.notion_repo.sync_book_highlights(
                    page_id, highlights, finished=book.is_finished)
            else:
                page_id = page.page_id
                skip_reason = self._refresh_highlights(book, title, page, highlights)
                if skip_reason:
                    result.skipped_highlights.append(f"{title}：{skip_reason}")

            # 產生 Zettelkasten 卡片並上傳卡片盒（若已啟用）；已有的卡由 repo 內 dedup 擋下
            if self.card_use_case is not None:
                self.card_use_case.execute(book, highlights, source_page_id=page_id)

            self.notion_repo.update_book_metadata(page_id, book)
            self.notion_repo.add_book_cover(page_id, book)
            return page_id

        except Exception as e:
            self.logger.error(f"處理書籍 {book.title} 時發生錯誤: {str(e)}", exc_info=True)
            return None

    def _load_highlights(self, book: Book) -> List[Highlight]:
        highlights = self.book_repo.get_highlights_with_chapters(book.id)
        # Repo 已做完整章節提取;extractor 僅在章節名稱仍為預設值時作 fallback
        for highlight in highlights:
            if highlight.chapter_name in (None, '', '未知章節', '未知章节'):
                highlight.chapter_name = self.chapter_extractor.extract_chapter_name({
                    'text': highlight.text,
                    'content_id': highlight.content_id,
                    'start_container_path': highlight.start_container_path,
                })
        return highlights

    def _refresh_highlights(self, book: Book, title: str, page: HighlightPage,
                            highlights: List[Highlight]) -> Optional[str]:
        """既有的劃線頁：需要時整份重建，絕不附加；是否重建看劃線數，不看 Exported。
        該更新卻沒更新時回傳原因。"""
        forced = self.should_resync(title)
        kobo_count = uploadable_count(highlights)
        if needs_rebuild(kobo_count, page.synced_count, forced):
            if self.notion_repo.has_newer_reading_progress(page.page_id, book):
                return "Notion 的閱讀紀錄比這份書庫新，請換上最新的 KoboReader.sqlite"
            self.logger.info(f"{title}: 重建劃線（Kobo {kobo_count} 條）")
            return self.notion_repo.replace_book_highlights(
                page.page_id, highlights, finished=book.is_finished, allow_removal=forced)
        if kobo_count != page.synced_count:
            return (f"Kobo 的劃線（{kobo_count} 條）比 Notion 上的（{page.synced_count} 條）少，不自動刪除；"
                    "確認要以 Kobo 為準時用 RESYNC_HIGHLIGHTS")
        if book.is_finished and not page.exported:
            self.logger.info(f"{title}: 讀完過且劃線已是最新，勾選 Exported")
            self.notion_repo.mark_exported(page.page_id)
        return None
