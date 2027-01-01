from abc import ABC, abstractmethod
from typing import Any, Dict, List

from ..entities.book import Book
from ..entities.highlight import Highlight


class NotionRepository(ABC):
    """Notion 資料庫接口"""
    
    @abstractmethod
    def check_book_exists(self, title: str, is_exported: bool = True) -> Dict[str, Any]:
        """檢查書籍是否存在於Notion資料庫"""
        pass
    
    @abstractmethod
    def create_book_entry(self, title: str) -> bool:
        """創建新的書籍條目"""
        pass
    
    @abstractmethod
    def sync_book_highlights(self, page_id: str, highlights: List[Highlight]) -> None:
        """同步書籍高亮到Notion頁面"""
        pass
    
    @abstractmethod
    def replace_book_highlights(self, page_id: str, highlights: List[Highlight]) -> None:
        """重建頁面劃線：刪除同步產生的 block 後重新上傳（使用者手動內容保留）"""
        pass

    @abstractmethod
    def update_book_metadata(self, page_id: str, book: Book) -> None:
        """更新書籍元數據"""
        pass
    
    def has_newer_reading_progress(self, page_id: str, book: Book) -> bool:
        """Notion 上的閱讀進度是否比這份書庫新（是的話 update_book_metadata 不會蓋掉它）"""
        return False

    @abstractmethod
    def add_book_cover(self, page_id: str, book: Book) -> None:
        """補上書籍封面（icon＋cover）；無效的舊 Open Library 封面會被替換或清除"""
        pass