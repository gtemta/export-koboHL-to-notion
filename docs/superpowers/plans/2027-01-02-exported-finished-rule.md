# Exported＝讀完過且劃線已匯出 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 由程式依 Kobo 紀錄決定 `Exported`，並以「已同步劃線數」決定要不要重建劃線，讓同步不再重複、不漏新劃線、不刪使用者內容。

**Architecture:** 「讀完過」是 `Book` 的屬性；「要不要重建、可以刪哪些區塊」是 domain 純函式；`NotionApiRepository` 負責讀頁面、建欄位、照規則刪除與上傳；`SyncBooksUseCase` 只串流程。`check_book_exists` 由回傳整頁狀態的 `find_highlight_page` 取代。

**Tech Stack:** Python（CI 3.8）、notion-client 2.2.1、sqlite3、unittest／pytest、ruff。

**Spec:** `docs/superpowers/specs/2027-01-02-exported-finished-rule-design.md`

## Global Constraints

- 欄位名一字不差：`Exported`（checkbox）、`已同步劃線數`（number，程式自動建立）。
- 「讀完過」＝ `ReadStatus == 2`、`LastTimeFinishedReading` 有值、`Event.EventType = 5`，任一項即可；**不看百分比**。
- `Exported` 只勾、不取消。
- 劃線數＝有文字的劃線數（`h.text` 為真），和實際上傳的 quote 數一致。
- domain 不得有 IO；語法相容 Python 3.8（不用 `X | None`、`list[str]`）。
- 基準：944 passed、ruff 乾淨。每個 task 結束都要全綠：`python -m pytest -q`、`python -m ruff check .`。
- **Task 5 完成前不要跑 `main.py`**（Task 4 之後、Task 5 之前，舊流程不會勾 `Exported`）。
- Commit：gitmoji＋type、中文、一個 commit 一個意圖，結尾加 `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`。不要 `git add` `docs/KNOWLEDGE_SYSTEM_GAPS.md`。

## Review Focus

1. **另一台電腦拿舊書庫來跑，劃線比 Notion 少** → 不重建、不刪，記 WARNING。（Task 5 `test_older_library_never_rebuilds`）
2. **刪到一半或上傳到一半斷線** → 下次執行會再重建，不會停在半套。（Task 4 `test_count_is_cleared_before_deleting_and_written_last`）
3. **Notion 查詢暫時失敗** → 這本書記為失敗，不另建一頁。（Task 5 `test_lookup_failure_does_not_create_a_page`）
4. **同名劃線頁有兩個，其中一個是空的**（《如何讓人聽你的》現況）→ 每次都選到同一個有內容的頁。（Task 4 `test_same_titled_pages_pick_the_synced_one`）
5. **換過 Notion integration，舊區塊的建立者不是現在這個** → 跳過並提醒，不疊第二份。（Task 3 `test_sync_content_from_another_account_blocks_the_rebuild`）

---

### Task 1: 從 Kobo 判斷「讀完過」

**Files:**
- Modify: `src/domain/entities/book.py`、`src/infrastructure/persistence/kobo_sqlite_repository.py`（`_BOOK_QUERY`、`get_all_books`）
- Modify: `tests/unit/test_highlight_filter.py`（`_create_db` 的 content 表加 `ReadStatus INTEGER`）
- Test: `tests/unit/test_book_finished.py`（新增）

**Interfaces:**
- Produces: `Book.read_status: Optional[int] = None`、`Book.has_finished_event: bool = False`、唯讀屬性 `Book.is_finished -> bool`；`get_all_books()` 會填這兩個欄位。

- [ ] **Step 1: 寫失敗的測試**

```python
def test_any_finished_record_counts():
    assert Book("b", "書", read_status=2).is_finished
    assert Book("b", "書", last_time_finished_reading="2024-12-21T04:06:11Z").is_finished
    assert Book("b", "書", has_finished_event=True).is_finished

def test_reopened_book_stays_finished():          # 《主控力》：重讀後 0%，讀完日期還在
    assert Book("b", "書", read_status=1, percent_read=0,
                last_time_finished_reading="2024-12-21T04:06:11Z").is_finished

def test_percent_alone_is_not_finished():
    assert not Book("b", "書", read_status=1, percent_read=100).is_finished
```

  另外用暫存 sqlite（做法同 `test_highlight_filter.py`）測 `get_all_books()`：
  - `test_reads_status_and_finish_event`：`Event` 有 `(ContentID=書, EventType=5)` 的書 `has_finished_event` 為 True；只有 `EventType=3` 的為 False；`ReadStatus=2` 讀進 `read_status`。
  - `test_library_without_event_table_still_loads`：沒有 `Event` 表時照常回傳所有書，`has_finished_event` 全為 False。

- [ ] **Step 2: 跑測試確認失敗**：`python -m pytest tests/unit/test_book_finished.py -q` → FAIL（`unexpected keyword argument 'read_status'`）
- [ ] **Step 3: 實作。** `Event` 用獨立查詢 `SELECT DISTINCT ContentID FROM Event WHERE EventType = 5` 取成 set，只接 `sqlite3.OperationalError`（記 WARNING、視為空集合）；常數 `_FINISHED_EVENT_TYPE = 5` 旁註明這是推測及依據（29/32 本日期吻合）。
- [ ] **Step 4: 全部測試與 ruff 通過。**
- [ ] **Step 5: 用真實書庫核對**：印出 `is_finished` 為 False 的書 → 正好 6 本：拐點、開創心態、大威脅、靈魂之書、如何讓人聽你的、迷因。
- [ ] **Step 6: Commit** `✨ feat: 依 Kobo 紀錄判斷書是否讀完過，不看百分比`

### Task 2: 新書頁的 Status 改用同一個規則

**Files:**
- Modify: `src/infrastructure/notion/reading_list_repository.py`、`src/infrastructure/notion/zettelkasten_card_repository.py`、`src/application/use_cases/generate_book_cards_use_case.py`、`backfill_zettelkasten.py`
- Test: `tests/unit/test_book_page_autocreate.py`、`tests/unit/test_card_store.py`

**Interfaces:**
- Consumes: `Book.is_finished`
- Produces: 下列函式的參數 `percent_read: Optional[float] = None` 一律換成 `finished: bool = False`（位置不變）：`ReadingListRepository.resolve_or_create`、`_find_book_page`、`_create_book_page`、`_book_status_name`；`ZettelkastenCardRepository.upload_cards`、`resolve_book_page`、`_find_book_page`。`backfill_zettelkasten.lookup_percent_by_title` 換成 `lookup_finished_by_title(kobo_db: str, title: str) -> bool`。

- [ ] **Step 1: 改測試**：`_book_status_name(True) == "🔖閱讀完畢"`、`_book_status_name(False) == "📖 閱讀中"`（刪掉 99／42／None 三個百分比案例）；其餘呼叫的 `100` → `True`、`50` → `False`。`test_card_store.py` 的假書改成 `is_finished = True`，並斷言 `upload_cards` 收到的第四個參數是 `True`。新增 `test_lookup_finished_by_title`（暫存 sqlite：讀完、沒讀完、查無此書、檔案不存在 → True、False、False、False）。
- [ ] **Step 2: 跑這兩個檔確認失敗。**
- [ ] **Step 3: 實作。** 刪掉 `_BOOK_DONE_PERCENT` 與 `_PERCENT_BY_TITLE_SQL`。`lookup_finished_by_title` 用 `KoboSqliteRepository.get_all_books()` 比對完整書名；檔案不存在時不可讓 sqlite 建出空檔，先檢查路徑。
- [ ] **Step 4: 全綠，且 `git grep -n percent_read -- src backfill_zettelkasten.py` 只剩 `book.py`、`kobo_sqlite_repository.py`、`notion_api_repository.py`（寫 `PercentageRead`）。**
- [ ] **Step 5: Commit** `♻️ refactor: 新書頁的 Status 改看是否讀完過`

### Task 3: 重建規則（純函式）

**Files:**
- Create: `src/domain/entities/highlight_page.py`、`src/domain/services/highlight_sync_rules.py`
- Test: `tests/unit/test_highlight_sync_rules.py`

**Interfaces:**
- Produces:

```python
# entities/highlight_page.py
@dataclass(frozen=True)
class HighlightPage:
    page_id: str
    exported: bool
    synced_count: Optional[int]      # None＝沒記錄過，或上次沒跑完

@dataclass(frozen=True)
class PageBlock:
    id: str
    type: str
    text: str
    created_by_sync: bool
    edited_by_sync: bool
    children: Tuple["PageBlock", ...] = ()

# services/highlight_sync_rules.py
def uploadable_count(highlights: Sequence[Highlight]) -> int
def needs_rebuild(kobo_count: int, synced_count: Optional[int], forced: bool) -> bool

@dataclass(frozen=True)
class RebuildPlan:
    delete_ids: Tuple[str, ...]
    blocked_reason: Optional[str]    # 有值＝整本跳過，delete_ids 必為空

def plan_rebuild(blocks: Sequence[PageBlock], highlight_texts: Iterable[str], page_title: str) -> RebuildPlan
```

- [ ] **Step 1: 寫失敗的測試**（`b(...)` 是建 `PageBlock` 的測試輔助函式，預設由同步建立與編輯；`TITLE = "📌 劃線筆記"`）

```python
def test_rebuild_when_kobo_has_more_or_unknown_or_forced():
    assert needs_rebuild(14, None, False)
    assert needs_rebuild(15, 14, False)
    assert needs_rebuild(14, 14, True)
    assert not needs_rebuild(14, 14, False)

def test_fewer_highlights_on_kobo_needs_an_explicit_request():     # 可能只剩 Notion 才有
    assert not needs_rebuild(13, 14, False)
    assert needs_rebuild(13, 14, True)

def test_blank_highlights_are_not_counted():
    assert uploadable_count([hl("有字"), hl(""), hl("也有字")]) == 2

def test_deletes_only_top_level_sync_blocks():
    plan = plan_rebuild([b("t", "heading_1", TITLE), b("c", "heading_1", "第一章", children=(b("q", "quote", "劃線"),)),
                         b("o", "bulleted_list_item", "劃線"), b("d", "divider"),
                         b("img", "image"), b("q2", "quote", "自己貼的"), b("h2", "heading_2", "小標")], ["劃線"], TITLE)
    assert plan == RebuildPlan(("t", "c", "o", "d"), None)

def test_paragraph_is_deleted_only_when_it_repeats_a_highlight():   # 《迷因》：空白差異不算不同
    plan = plan_rebuild([b("dup", "paragraph", "一條 劃線"), b("sum", "paragraph", "AI 摘要")], ["一條劃線"], TITLE)
    assert plan == RebuildPlan(("dup",), None)

def test_users_own_top_level_blocks_are_kept():
    mine = b("me", "bulleted_list_item", "我的想法", created_by_sync=False, edited_by_sync=False)
    assert plan_rebuild([b("t", "heading_1", TITLE), mine], ["劃線"], TITLE) == RebuildPlan(("t",), None)

def test_user_content_inside_a_toggle_blocks_the_rebuild():          # 兩層深：章 → 小節 → 使用者段落
    note = b("n", "paragraph", "我的筆記", created_by_sync=False)
    page = [b("c", "heading_1", "第一章", children=(b("s", "heading_2", "小節", children=(note,)),))]
    plan = plan_rebuild(page, [], TITLE)
    assert plan.delete_ids == () and plan.blocked_reason

def test_user_edit_of_a_sync_block_blocks_the_rebuild():             # 改字、上色都算
    plan = plan_rebuild([b("c", "heading_1", "第一章", edited_by_sync=False)], [], TITLE)
    assert plan.delete_ids == () and plan.blocked_reason

def test_sync_content_from_another_account_blocks_the_rebuild():
    for foreign in (b("t", "heading_1", TITLE, created_by_sync=False),
                    b("o", "bulleted_list_item", "劃線", created_by_sync=False)):
        assert plan_rebuild([foreign], ["劃線"], TITLE).blocked_reason

def test_blank_page_has_nothing_to_delete():
    assert plan_rebuild([], ["劃線"], TITLE) == RebuildPlan((), None)
```

- [ ] **Step 2: 跑測試確認失敗（ModuleNotFoundError）。**
- [ ] **Step 3: 實作。** 比對文字前先去掉所有空白字元；可刪類型為 `heading_1`、`bulleted_list_item`、`callout`、`divider`，加上符合條件的 `paragraph`。
- [ ] **Step 4: 全綠。**
- [ ] **Step 5: Commit** `✨ feat: 劃線頁重建規則——Kobo 較多才重建，有使用者內容就跳過`

### Task 4: Notion 端讀頁、建欄位、安全重建

**Files:**
- Modify: `src/domain/repositories/notion_repository.py`、`src/infrastructure/notion/notion_api_repository.py`、`src/infrastructure/notion/dry_run_notion_repository.py`
- Modify: `tests/unit/test_dry_run_repository.py`、`tests/unit/test_notion_upload_batching.py`、`tests/unit/test_resync.py`（刪 `TestSyncGeneratedBlockFilter`，規則已由 Task 3 測）
- Test: `tests/unit/test_highlight_page_repository.py`（新增，假 client 沿用 `test_notion_upload_batching.py` 的做法）

**Interfaces:**
- Consumes: Task 3 全部。
- Produces（`NotionRepository`；`check_book_exists` 先留著，Task 5 刪）:

```python
def prepare_highlight_sync(self) -> None                               # 非抽象，預設不做事
def find_highlight_page(self, title: str) -> Optional[HighlightPage]   # 抽象；查詢失敗直接拋出
def create_book_entry(self, title: str) -> Optional[str]               # 改回傳 page id
def sync_book_highlights(self, page_id: str, highlights: List[Highlight], finished: bool = False) -> None
def replace_book_highlights(self, page_id: str, highlights: List[Highlight], finished: bool = False) -> bool  # False＝跳過
def mark_exported(self, page_id: str) -> None                          # 抽象
def rebuild_blocked_reason(self, page_id: str, highlights: List[Highlight]) -> Optional[str]  # 非抽象，預設 None；唯讀
```

- [ ] **Step 1: 寫失敗的測試**
  - `test_creates_the_count_column_once`：schema 沒有 `已同步劃線數` → `databases.update` 一次，內容 `{"已同步劃線數": {"number": {}}}`；已有 number 欄 → 不呼叫；已有但不是 number → `RuntimeError`，訊息含欄名。
  - `test_finds_page_by_exact_title`：查詢條件為 `{"property": "Title", "title": {"equals": 書名}}`；頁面沒有 `已同步劃線數` 欄 → `synced_count is None`；沒有結果 → `None`。
  - `test_page_state_comes_from_the_page_not_the_query`：查詢結果是舊的（沒勾、沒數字），`pages.retrieve` 是已勾、14 → 回傳已勾、14（查詢索引會延遲約 2 分鐘）。
  - `test_same_titled_pages_pick_the_synced_one`：優先序為有數字 > 已勾 `Exported` > `created_time` 最早；傳入順序顛倒，結果不變。
  - `test_lookup_error_is_raised`：client 拋錯 → 往外拋，不回傳 `None`。
  - `test_upload_writes_count_and_exported_only_when_finished`：3 條劃線（1 條空白），最後一次 `pages.update` 在 `finished=True` 時為 `{"已同步劃線數": {"number": 2}, "Exported": {"checkbox": True}}`，`False` 時只有數字、沒有 `Exported` 鍵。
  - `test_count_is_cleared_before_deleting_and_written_last`：呼叫順序為 `pages.update({"已同步劃線數": {"number": None}})` → 各 `blocks.delete` → append → 寫回數字；第二次 delete 拋錯時，數字停在 `None`。
  - `test_blocked_page_is_not_touched`：章 toggle 內有別人建立的段落 → 回傳 `False`，`update`／`delete`／`append` 都是 0 次，WARNING 含原因。
  - `test_reads_blocks_below_sync_toggles_only`：只對「同步建立且 `has_children`」的區塊往下讀；分頁（`has_more`）有跟完。
  - Dry-run：`test_dry_run_never_writes`（上列寫入方法都不會碰到 inner）；`test_dry_run_reports_skipped_rebuild`（inner 的 `rebuild_blocked_reason` 有值 → log 含「將跳過重建」與原因，回傳 `False`；假頁 id 不查 inner）；`test_dry_run_create_returns_fake_id`（`dry-run-page-` 開頭）。
- [ ] **Step 2: 跑測試確認失敗。**
- [ ] **Step 3: 實作。** 自己的身分取 `users.me()["id"]`，快取在實例上，失敗就拋出。讀區塊用既有的 `_list_page_blocks`（每層一次、走 `retry_with_backoff`）。刪除 `_SYNC_GENERATED_BLOCK_TYPES`、`_is_sync_generated`、`_delete_sync_generated_blocks`。
- [ ] **Step 4: 全綠。**
- [ ] **Step 5: Commit** `✨ feat: 劃線頁記錄已同步劃線數，重建前確認沒有使用者內容`

### Task 5: 同步流程改用新規則

**Files:**
- Modify: `src/application/use_cases/sync_books_use_case.py`、`src/infrastructure/container.py`（RESYNC 提示文字拿掉「已匯出」）
- Modify: `notion_repository.py`、`notion_api_repository.py`、`dry_run_notion_repository.py`（刪除 `check_book_exists`）
- Modify: `tests/unit/test_resync.py`、`tests/unit/test_reading_list_sync_wiring.py`、`tests/unit/test_dry_run_repository.py`（假 repo 換成新介面）
- Test: `tests/unit/test_highlight_sync_flow.py`（新增，會記錄呼叫的假 repo）

**Interfaces:**
- Consumes: Task 1 `is_finished`、Task 3 `needs_rebuild`／`uploadable_count`、Task 4 全部、既有的 `has_newer_reading_progress(page_id, book) -> bool`。

- [ ] **Step 1: 寫失敗的測試**

| 測試 | 頁面狀態 → 預期 |
|---|---|
| `test_same_count_leaves_highlights_alone` | 數字＝Kobo、已勾 → 不 sync、不 replace、不 mark；中繼資料與封面照常更新 |
| `test_unticked_page_is_not_uploaded_again` | 數字＝Kobo、沒勾、沒讀完 → 同上（《拐點》原本會重複的情況） |
| `test_new_highlights_rebuild_an_exported_book` | 數字 14、Kobo 15、已勾 → replace 一次 |
| `test_fewer_highlights_on_kobo_warns_instead_of_deleting` | 數字 14、Kobo 13、讀完過、沒勾 → 不 replace、不 mark，WARNING 含書名與兩個數字 |
| `test_finished_book_gets_ticked_without_rebuild` | 數字＝Kobo、沒勾、讀完過 → 只有 `mark_exported` |
| `test_finished_flag_is_passed_through` | 新書：`sync_book_highlights(..., finished=book.is_finished)`，讀完與沒讀完各一 |
| `test_older_library_never_rebuilds` | `has_newer_reading_progress` 為 True、Kobo 較多，且 RESYNC 命中 → 不 replace，WARNING 含書名 |
| `test_skipped_rebuild_still_updates_metadata` | replace 回 `False` → 中繼資料、封面照做，不 mark，這本仍算成功 |
| `test_lookup_failure_does_not_create_a_page` | `find_highlight_page` 拋錯 → 不 create，這本記為失敗，其他書照跑 |
| `test_new_page_uses_returned_id` | create 回傳 `p9` → 上傳到 `p9`，不再查一次 |
| `test_column_is_prepared_before_any_book` | `prepare_highlight_sync` 先於所有 `find_highlight_page`，只呼叫一次；它拋錯 → `execute()` 拋錯、沒有任何寫入 |

- [ ] **Step 2: 跑測試確認失敗。**
- [ ] **Step 3: 實作。** `_process_single_book` 改成：讀劃線（章名 fallback 一律套用）→ 找頁 → 沒有就建頁並上傳；有就依 `needs_rebuild` 決定重建、跳過或補勾（數字相同才補勾） → 卡片 → 中繼資料 → 封面。
- [ ] **Step 4: 全綠，且 `git grep -n check_book_exists -- src tests` 沒有結果。**
- [ ] **Step 5: Commit** `🐛 fix: 沒勾 Exported 不再重複附加劃線，改依劃線數決定重建`

### Task 6: 文件

**Files:** Modify `CLAUDE.md`、`.env.example`

- [ ] **Step 1:** `CLAUDE.md`：
  - RESYNC 說明（開頭指令區與環境變數區）改為「不限已匯出；有使用者內容或書庫較舊時跳過」。
  - 新增「Exported 與重建規則」一節：讀完的三個訊號與 EventType 5 是推測、只勾不取消、`已同步劃線數` 的意義、先清空再寫回、什麼會跳過、留言會消失、**不要再加會改 `Exported` 的 Notion 自動化**。
  - 更新劃線頁版面段落的刪除清單、Notion database 欄位清單、新建書頁 `Status` 的說明（原本寫 ≥99%）、檔案樹兩個新檔。
  - 「劃線頁重複上傳的競態」改為已解決並註明日期。
- [ ] **Step 2:** `.env.example` 的 RESYNC 註解同步更新。
- [ ] **Step 3: Commit** `📝 docs: Exported 與劃線重建的新規則`

### Task 7: 一次性調整與真實執行（會寫入 Notion）

執行期間不可同時跑其他會碰 Notion 的工具，另一台電腦也不要同步。腳本放 scratchpad，不進 repo。

- [ ] **Step 1: 填數字。** 呼叫 `prepare_highlight_sync()` 建欄位；對「quote 文字與 Kobo 劃線**逐條一致**（含重複次數，不能只比數量）、沒有殘留項目符號」的新版面頁寫入 `已同步劃線數`。寫入前重新比對，不沿用舊盤點；預期 19 本。
- [ ] **Step 2: 備份** 其餘 24 頁的完整區塊到 `logs/backup/`（gitignored），確認每個檔的區塊數與 Notion 相同。
- [ ] **Step 3: 預覽** `DRY_RUN=true READING_LIST_PAGES=all python main.py`。預期：要重建的正好是 Step 1 沒填數字的 24 本、0 本新建、0 本跳過。不符就停下來查。
- [ ] **Step 4: 正式執行** `READING_LIST_PAGES=all python main.py`，結束碼 0、43/43。
- [ ] **Step 5: 直接讀 Notion 核對**：43 本的 quote 與 Kobo 逐條一致，`已同步劃線數` 也相符；沒有殘留的舊項目符號；《主控力》的圖片、《多巴胺國度》的段落還在；《拐點》《開創心態》仍沒勾；其餘原本有勾的都還勾著。
- [ ] **Step 6: 立刻再跑一次**，驗證原本會重複的情況：0 次重建、0 次附加。
- [ ] **Step 7:** 取消《大威脅》《靈魂之書》《如何讓人聽你的》的 `Exported`，再跑一次，確認沒有被勾回、劃線也沒有重複。
- [ ] **Step 8:** push，更新 PR #10 的說明與實跑結果，確認 CI 通過。
