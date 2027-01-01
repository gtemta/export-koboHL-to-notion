from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from ..entities.book import Book
from ..entities.highlight import Highlight
from ..entities.highlight_page import HighlightPage


class NotionRepository(ABC):
    """Notion 資料庫接口"""
    
    @abstractmethod
    def check_book_exists(self, title: str, is_exported: bool = True) -> Dict[str, Any]:
        """檢查書籍是否存在於Notion資料庫"""
        pass
    
    @abstractmethod
    def find_highlight_page(self, title: str) -> Optional[HighlightPage]:
        """書名完全相同的劃線頁；沒有則 None。查詢失敗會拋出，不可當成「沒有」而另建一頁"""
        pass

    @abstractmethod
    def create_book_entry(self, title: str) -> Optional[str]:
        """創建新的書籍條目，回傳頁面 id；失敗回傳 None"""
        pass

    def prepare_highlight_sync(self) -> None:
        """同步開始前的準備（例如建立缺少的欄位）；每輪呼叫一次"""
        return None
    
    @abstractmethod
    def sync_book_highlights(self, page_id: str, highlights: List[Highlight],
                             finished: bool = False) -> None:
        """上傳劃線並記錄劃線數；`finished`（讀完過）時一併勾選 Exported"""
        pass
    
    @abstractmethod
    def replace_book_highlights(self, page_id: str, highlights: List[Highlight],
                                finished: bool = False) -> bool:
        """重建頁面劃線：刪除同步產生的 block 後重新上傳。會刪到使用者內容時整頁不動，回傳 False"""
        pass

    @abstractmethod
    def mark_exported(self, page_id: str) -> None:
        """勾選 Exported（讀完過且劃線已是最新）；沒有對應的取消操作"""
        pass

    def rebuild_blocked_reason(self, page_id: str,
                               highlights: List[Highlight]) -> Optional[str]:
        """現在重建會被跳過的原因；None＝可以重建。只讀取"""
        return None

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