"""Notion 劃線頁的現況：同步時用來決定要不要重建、可以刪哪些區塊。"""
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class HighlightPage:
    """一本書的劃線頁。"""
    page_id: str
    exported: bool
    synced_count: Optional[int]  # 上次完整上傳的劃線數；None＝沒記錄過，負數＝重建到一半


@dataclass(frozen=True)
class PageBlock:
    """頁面上的一個區塊，以及是不是由同步程式（這個 integration）建立與最後編輯。"""
    id: str
    type: str
    text: str
    created_by_sync: bool
    edited_by_sync: bool
    children: Tuple["PageBlock", ...] = ()
