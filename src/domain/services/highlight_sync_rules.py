"""劃線頁什麼時候重建、重建時可以刪哪些區塊（純函式）。

重建＝刪掉同步產生的區塊再整份重傳。刪除無法逐條確認，所以這裡寧可跳過整本，也不刪使用者寫的東西。
"""
from dataclasses import dataclass
from typing import Iterable, Iterator, List, Optional, Sequence, Set, Tuple

from ..entities.highlight import Highlight
from ..entities.highlight_page import PageBlock

# 同步會寫在頁面最上層的區塊類型。現行版面的 quote、小節 heading_2 都在章 toggle（heading_1）裡，
# 會隨父區塊一起刪除；bulleted_list_item、divider 來自舊版面。
_SYNC_BLOCK_TYPES = frozenset({"heading_1", "bulleted_list_item", "callout", "divider"})

# 重建開始時寫進「已同步劃線數」，全部上傳完才換成真正的數字；中斷就停在這裡，下次會再重建。
# 不用空白：同名頁有兩個時，要分得出哪一個是正在修的，不能換到另一個空白頁。
REBUILD_IN_PROGRESS = -1

# 會帶著劃線文字的區塊：現行版面是 quote，舊版面是 bulleted_list_item
_HIGHLIGHT_BLOCK_TYPES = frozenset({"quote", "bulleted_list_item"})

_USER_CONTENT = "劃線區塊裡有使用者加入或改過的內容"
_FOREIGN_CONTENT = "頁面上的劃線是由別的帳號建立的（換過 integration？），重建會變成兩份"


def uploadable_count(highlights: Sequence[Highlight]) -> int:
    """會實際上傳的劃線數：沒有文字的劃線不會產生 quote。"""
    return sum(1 for h in highlights if h.text)


def needs_rebuild(kobo_count: int, synced_count: Optional[int], forced: bool) -> bool:
    """Kobo 比較少時不自動重建：少掉的劃線可能只剩 Notion 才有（例如書重新下載後遺失）。"""
    return forced or synced_count is None or kobo_count > synced_count


@dataclass(frozen=True)
class RebuildPlan:
    delete_ids: Tuple[str, ...]
    blocked_reason: Optional[str]  # 有值＝整本跳過，delete_ids 必為空


def plan_rebuild(blocks: Sequence[PageBlock], highlight_texts: Iterable[str],
                 page_title: str, allow_removal: bool = False) -> RebuildPlan:
    """`blocks` 是頁面最上層的區塊；`page_title` 是同步寫在頁首的標題。

    `allow_removal`：使用者指定以 Kobo 為準（RESYNC_HIGHLIGHTS），可以刪掉 Kobo 已經沒有的劃線。"""
    highlights = {_squash(text) for text in highlight_texts} - {""}
    if any(_is_foreign_copy(block, highlights, _squash(page_title)) for block in blocks):
        return RebuildPlan((), _FOREIGN_CONTENT)
    ours = [block for block in blocks if _is_deletable(block, highlights)]
    if not all(_untouched(block) for block in ours):
        return RebuildPlan((), _USER_CONTENT)
    missing = [] if allow_removal else _missing_from_kobo(ours, highlights)
    if missing:
        return RebuildPlan((), (
            f"Notion 上有 {len(missing)} 條劃線在 Kobo 找不到（例如「{missing[0][:20]}」），重建會弄丟；"
            "確認要以 Kobo 為準時用 RESYNC_HIGHLIGHTS"))
    return RebuildPlan(tuple(block.id for block in ours), None)


def _squash(text: str) -> str:
    return "".join(text.split())


def _is_deletable(block: PageBlock, highlights: Set[str]) -> bool:
    if not block.created_by_sync:
        return False
    if block.type == "paragraph":  # 舊版面把劃線另外寫成段落；其他段落（摘要等）要保留
        return _squash(block.text) in highlights
    return block.type in _SYNC_BLOCK_TYPES


def _is_foreign_copy(block: PageBlock, highlights: Set[str], page_title: str) -> bool:
    if block.created_by_sync:
        return False
    text = _squash(block.text)
    return (
        (block.type == "heading_1" and text == page_title)
        or (block.type == "bulleted_list_item" and text in highlights)
    )


def _missing_from_kobo(blocks: Iterable[PageBlock], highlights: Set[str]) -> List[str]:
    """劃線在 Kobo 拉長後，舊文字仍整段包含在新的裡面，不算遺失。"""
    texts = (_squash(b.text) for b in _walk(blocks) if b.type in _HIGHLIGHT_BLOCK_TYPES)
    return [
        text for text in texts
        if text and text not in highlights and not any(text in h for h in highlights)
    ]


def _walk(blocks: Iterable[PageBlock]) -> Iterator[PageBlock]:
    for block in blocks:
        yield block
        yield from _walk(block.children)


def _untouched(block: PageBlock) -> bool:
    return (
        block.created_by_sync
        and block.edited_by_sync
        and all(_untouched(child) for child in block.children)
    )
