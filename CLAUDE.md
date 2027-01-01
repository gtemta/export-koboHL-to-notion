# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Commands

### Primary entry (clean architecture)
- **Sync to Notion**: `python main.py`
- **Rebuild existing pages**: `RESYNC_HIGHLIGHTS=書名子字串 python main.py`（或 `all`）—
  劃線數沒變也重建劃線頁，並以 Kobo 為準（改了註記、在 Kobo 刪了劃線）。Kobo 有新劃線時平常的同步就會自動重建，不需要它。
  有使用者內容、或書庫比 Notion 舊的書會跳過；規則見「Exported 與劃線重建」。可先搭 `DRY_RUN=true` 預覽。
- **Complete Reading List pages**: `READING_LIST_PAGES=書名子字串 python main.py`（或 `all`）—
  只處理同步自動建立的 📚 Personal Reading List 頁：空白頁寫入「心得摘錄」六段版面、書封、
  本書卡片看板、書籍種類；只補空白的段落與屬性，重跑冪等。可先搭 `DRY_RUN=true` 預覽。

### Legacy / specialized entries
- **Zettelkasten flow**: `python -m legacy.uploadToNotion`
- **USB auto-sync**: `python checkUSBandUpload.py` (delegates to `main.main()`)
- **Card backfill**: `python backfill_zettelkasten.py` — one-shot repair for 卡片盒
  cards missing 來源/Tags (resolves books via 來源劃線ID → KoboReader.sqlite /
  cards_output JSON, auto-creates Reading List pages, re-runs Tags classification).
  Supports `DRY_RUN=true`.

### Maintenance tools (`tools/`)
- **Re-split glued tags**: `python tools/fix_card_tags.py --dry-run`（預覽「原標籤 →
  新標籤」）／不帶 `--dry-run` 正式寫回。掃 `cards_output/*.json`（`--dir` 可換），
  用 `_split_tags` 重切每張卡的 `tags`，其餘欄位一字不動；原子寫檔、重跑冪等。
  只改本地 JSON——Notion 上既有卡片的 `Key Word` 要靠 backfill 才會更新。
- **Backfill card visuals**: `python tools/backfill_card_visuals.py --dry-run`（預覽
  「卡片 → cover/icon」）／不帶 `--dry-run` 正式寫回。為卡片盒既有卡片補上 cover
  （依 Tags 純規則）、page icon（標題＋Key Word 批次送 Ollama 挑 emoji）與
  `加工狀態=🌱未加工`。**已有值一律不覆蓋** → 重跑冪等，也不會蓋掉手動換過的圖。
  Ollama 不可用時只補 cover，icon 留待下次重跑。**順序要求**：若卡片盒裡還有
  卡片缺 來源/Tags，先跑 `backfill_zettelkasten.py` 補齊分類，**再**跑這支工具
  ——cover 依 Tags 挑色且已有 cover 不覆蓋，若順序反過來，沒 Tags 的卡先拿到
  預設米色 cover，之後 Tags 補上了也不會回頭補色（不寫覆蓋邏輯是刻意的，避免
  蓋掉使用者手動換過的圖）。
- **Backfill Reading List covers**: `python tools/backfill_reading_list_covers.py --dry-run`
  （預覽）／不帶 `--dry-run` 正式寫入；`--only "書名,書名"` 只處理部分書。為 Books DB 裡**沒有
  cover** 的書頁（含手動建立的頁）補書封，**只寫 cover**，已有 cover 的頁一律不動，重跑冪等。
  壞掉的 Kobo 圖床舊封面不歸它管，由 `READING_LIST_PAGES=all python main.py` 修。
- **Card infographics**: `python tools/make_card_infographic.py --dry-run`（只列出會處理
  哪些卡）／不帶則產出。處理卡片盒裡**勾選「做圖」**的卡，每張產一個 HTML 到
  `infographics_out/<書名>/<卡片標題>.html`，再用 Figma `html.to.design` 外掛匯入成可編輯
  圖層；詳見「卡片概念圖卡」。已產生過的卡略過，`--force` 重做。需要地端 Ollama。
- **Card role board**: `python tools/build_card_board.py --dry-run`（列出每本書會怎樣）／不帶則執行；
  `--book 書名子字串` 只處理部分書。為卡片盒補 `角色`／`閱讀順序`／`相關卡片`，並把同步建立的書頁
  「筆記圖」換成依角色分欄的看板。只填空白、重跑冪等；詳見「卡片角色看板」。需要地端 Ollama（12B）。
- **Remove 📖 callouts**: `python tools/remove_card_chapter_callouts.py --dry-run`（列出會刪哪些）／
  不帶則刪除。清掉既有卡片的「📖 章名＋進度」那行；底下有子內容的（使用者加過東西）不列也不刪。
- **Card revision**: `python tools/revise_cards.py --dry-run`（只列出每張卡會怎樣）／不帶則執行。
  處理卡片盒裡 `加工狀態` 標 **🔧待修正** 的卡：審核目前版本，內文有「待修正的點」就再重產候選版，
  結果寫到頁尾、**內文不動**；詳見「卡片重審」。需要地端 Ollama。

### Quality gates
- **Lint**: `python -m ruff check .` (config in `pyproject.toml`; `legacy/` + `analysis/` excluded)
- **Tests**: `python -m pytest` (all green, no external resources needed)
- **Dry-run verify**: `DRY_RUN=true python main.py` — full flow, reads only, writes logged as `[DRY RUN]`
- CI (`.github/workflows/ci.yml`) runs ruff + pytest on every push/PR.

## Engineering Standards（開發基礎規範）

所有開發（人或 AI agent）必須遵守本節。守門靠自動化與文件，不靠模型的聰明程度或當下記憶。

### 1. 硬基礎（一次性建設，已完成 2026-07-07）

- [x] `pyproject.toml` 集中工具設定：`ruff`（lint）＋ `pytest`。（`src/domain/` 型別檢查可日後漸進加上。）
- [x] 依賴鎖定：`requirements.txt`（執行）＋ `requirements-dev.txt`（pytest、ruff）。Ollama 用 `requests` 直打 REST，無額外 SDK 依賴。
- [x] GitHub Actions 最小 CI：`ruff check` ＋ `pytest tests`（`.github/workflows/ci.yml`）。
- **不准留「已知是壞的」測試**：壞掉的測試要嘛修、要嘛刪。紅燈常駐會讓人和 AI 都學會忽略紅燈，比沒測試更糟。
- 秘密與資料檔邊界：`.env`、`KoboReader.sqlite`、`cards_output/`、`logs/` 永不進版控；`.env.example` 是唯一進版控的設定樣板。

### 2. Definition of Done（每次改動，四條同時滿足才算完成）

1. **分支開工**：`main` 永遠可跑，改動走 feature branch。
2. **domain 層改動必附單元測試**；infrastructure 層（Notion API）不強求測試，但改動需可用 dry-run 驗證：`DRY_RUN=true python main.py` 讀取照常、寫入只印 log（`DryRunNotionRepository`），卡片流程整個跳過（避免打 Ollama 及汙染 `cards_output/` 續傳狀態）。
3. **跑過真實流程再收工**：不是「測試過了」，而是 `python main.py` 對至少一本書實際跑通、在 Notion 上看到預期結果。
4. **Commit 慣例**：gitmoji + type（維持現有風格），一個 commit 一個意圖。

### 3. Loop Engineer 規範（與 AI 協作的迭代紀律)

1. **一圈一意圖**：每個 session 只推進一件事。任務必須有可驗證的結束條件（「上傳後 Notion 欄位 X 有值」），沒有結束條件的任務不開工。
2. **以觀察收尾，不以宣稱收尾**：AI 說「完成了」不算數；每圈結束前必須有可觀察證據 — 測試輸出、實際執行 log、Notion 上的真實頁面。
3. **每圈更新地圖**：架構或慣例改變時，同一圈內更新 CLAUDE.md，不留到「之後整理」。CLAUDE.md 是下一個 session 的全部世界觀，過期等於下一圈從錯誤地圖出發。
4. **計畫文件有生命週期**：`docs/*_PLAN.md` 執行完 48 小時內，有價值的決策濃縮進 CLAUDE.md 或 `docs/DECISIONS.md`（輕量 ADR：日期／決定了什麼／為什麼），其餘刪除。一次性 SUMMARY 文件同樣適用——過期文件會污染未來 AI 的檢索。
5. **技術債登記制**：新增債務必登記在下方 Known Cleanup Debt；每完成幾個功能就消一筆。債只進不出，AI 每次修改的成本會單調上升。
6. **換模型不換規範**：所有規則活在 repo 裡（本節、pyproject、CI、DECISIONS.md），不活在任何模型的記憶或單次對話裡。規範的目標是讓較弱的模型也能安全做事。

## Project Architecture

Kobo e-reader highlight sync to Notion databases. The codebase was refactored from a monolithic Python script into clean architecture. Monolithic files remain in `legacy/` for features not yet ported (Zettelkasten card generation, USB automation).

### Layered structure (`src/`)

```
src/
├── config/settings.py                   — Settings.from_env() loads .env
├── domain/                              — Pure: no IO, no external deps
│   ├── entities/                        — Book, Chapter, Highlight, BookCard dataclasses
│   ├── repositories/                    — BookRepository, NotionRepository (ABCs)
│   ├── services/chapter_extractor.py    — Strategy-based chapter name fallback
│   ├── services/reading_list_rules.py   — 卡片 Tags 多數決 → 書籍種類（純函式）
│   ├── entities/infographic_spec.py     — InfographicSpec / Node / Neighbor / MapEntry / MarkedCard
│   ├── services/infographic_rules.py    — 模型原始 JSON → 可信規格／全書地圖（純函式）
│   ├── entities/card_revision.py        — CardBlock / CardBody / Verdict / Candidate
│   ├── entities/board_card.py           — BoardCard / CardUpdate / MapRun
│   ├── services/reading_progress_rules.py — 本機閱讀紀錄是否比 Notion 舊（純函式）
│   ├── entities/highlight_page.py       — HighlightPage / PageBlock（劃線頁現況）
│   ├── services/highlight_sync_rules.py — 何時重建劃線頁、可以刪哪些區塊（純函式）
│   ├── services/card_board_rules.py     — 閱讀順序、兩次回應取交集、只填空白的寫入計畫（純函式）
│   └── services/card_revision_rules.py  — 讀懂卡片頁、版本指紋、組重審結果（純函式）
├── application/
│   ├── use_cases/sync_books_use_case.py — SyncBooksUseCase.execute()
│   ├── use_cases/generate_book_cards_use_case.py — Zettelkasten card post-sync step
│   ├── use_cases/complete_reading_list_page_use_case.py — Reading List 書頁補完（M1）
│   ├── use_cases/make_card_infographic_use_case.py — 勾選的卡 → 概念圖卡 HTML
│   ├── use_cases/build_card_board_use_case.py — 卡片角色看板（手動工具，不接進 main.py）
│   ├── use_cases/revise_cards_use_case.py — 標 🔧待修正 的卡 → 重審結果寫到頁尾
│   └── dtos/sync_result.py
└── infrastructure/                      — Adapters for external systems
    ├── persistence/
    │   ├── kobo_sqlite_repository.py    — implements BookRepository
    │   ├── toc_chapter_resolver.py      — deterministic chapter mapping from Kobo TOC
    │   ├── chapter_title_heuristics.py  — regex title guessing (fallback only)
    │   ├── highlight_organizer.py       — progress-based grouping (fallback only)
    │   ├── card_store.py                — local JSON persistence / resume for cards；
    │   │                                  `saved_cards()`/`find_by_source_id()` 唯讀查找（含已上傳批次）
    │   ├── kobo_book_positions.py       — 來源劃線ID → 書中位置（spine, ChapterProgress）
    │   └── book_map_store.py            — 全書概念地圖快取（cards_output/maps/）
    ├── infographic/                     — 概念圖卡：spec_generator（Ollama）、html_renderer、
    │                                      icon_library＋icons/（Lucide，固定版本）、llm_json
    ├── notion/
    │   ├── notion_api_repository.py     — implements NotionRepository (API orchestration)
    │   ├── highlight_page_blocks.py     — pure block builders: 劃線頁 v2 兩層 toggle 版面
    │   ├── dry_run_notion_repository.py — DRY_RUN decorator: reads delegate, writes log-only
    │   ├── zettelkasten_card_repository.py — uploads cards to 卡片盒 DB (per-highlight dedup;
    │   │                                     刻意不寫任何審核痕跡，見「卡片審核閘門」)
    │   ├── reading_list_repository.py   — Books DB：來源解析／自動建頁＋書頁讀寫
    │   ├── reading_list_page_blocks.py  — pure block builders: Reading List 書頁六段版面、段落定位
    │   ├── notion_views_client.py       — 唯一使用新版 API（2026-03-11）：建卡片看板、換掉舊 gallery
    │   ├── dry_run_reading_list_repository.py — 書頁補完的 DRY_RUN decorator
    │   ├── cover_uploader.py            — CoverUploader：書封上傳到 Notion（File Upload API）
    │   ├── text_utils.py                — clean_html
    │   ├── rate_limiter.py              — thread-safe ~3 req/s limiter
    │   └── retry_policy.py              — 409/429/404 exponential backoff
    ├── external/cover_fetcher.py        — CoverFinder：Kobo 圖床 → Google Books → Open Library
    │                                      （ISBN → 書名搜尋），逐張驗證並交出圖片本身
    └── container.py                     — composition root (build_use_case)
```

Card generation (`zettelkasten_generator.py`, still at project root) is wired in as
an optional post-sync step: `GenerateBookCardsUseCase` bridges `Highlight` entities
to the generator, persists the batch via `CardStore`, then uploads through
`ZettelkastenCardRepository`. Enabled by `ENABLE_ZETTELKASTEN_CARDS=true`.

### 卡片審核閘門（2026-07-28）

產卡與上傳之間有一道**地端交叉審核**：產卡用 `OLLAMA_MODEL`，審核用
**另一個**模型 `OLLAMA_REVIEW_MODEL`（預設 `qwen3:8b`）——同一個模型改自己的考卷
只會重新發現自己的盲點。實作全在 `zettelkasten_generator.py`（`CardReview`、
`CardReviewer`、`GenerationResult`、`generate_cards_with_review`）。

- **兩階段**：先 `summarize_book()` 一次呼叫抽出全書主軸，再逐卡 `review()`，
  把「原文劃線＋卡片＋全書主軸＋同書其他卡標題」一起送審。全書脈絡是為了讓
  `一致性` 能判斷離題與重複，不只是卡內矛盾。
- **四面向各 1–5 分**（`consistency`/`correctness`/`shareability`/`atomicity`），
  **全部 ≥ `ZETTELKASTEN_REVIEW_MIN_SCORE`（預設 4）才通過**——不用平均，否則
  「寫得漂亮但塞了三個概念」會被高分項救回來。
- **沒過**：帶審核意見（`revision_hint`）重產一次，再不過就丟棄，不上傳。
- **審核不可用**（Ollama 沒開／模型沒 pull／回應解析不出 JSON）→ 該本書
  **一張卡都不上傳**，log ERROR。`CardReviewer.is_available()` 會檢查模型是否
  真的 pull 過，才能區分「服務沒開」與「模型沒下載」。
- **Notion 不留任何審核痕跡**：沒有品質分數欄、沒有狀態欄、沒有審稿 toggle
  （唯一例外是使用者主動要求重審的卡，見「卡片重審」）。分數只在 `cards_output/*.json`（`review_scores`/`review_status`/`review_model`/
  `regenerated`）與 log 裡。被退的卡存進同一份 JSON 的 `rejected` 頂層鍵，
  `CardStore.load_pending` 只讀 `cards`，所以續傳絕不會誤傳被退的卡。
- **並行安全**：書籍走 `ThreadPoolExecutor` 且共用同一個 generator 實例，審核狀態
  一律走參數與回傳值，不放實例屬性。
- `_ollama_generate()` 是產卡／分類／審核共用的串流 POST helper（`think: false`
  ＋ 400 退回重試、in-stream error、`done_reason=length` 空輸出警告、timeout 撿殘句）。
- **DRY_RUN 驗不到這個功能**（`container.py` 在 dry-run 一律跳過卡片流程），
  必須真跑。
- **並行與模型換入換出**：書籍走 `ThreadPoolExecutor`，A 書產卡時 B 書可能正在
  審核，兩個模型會在 Ollama 互相擠掉（實測 VRAM 只放得下一個）。真跑很慢時先看
  log 時間戳，再考慮設 `OLLAMA_MAX_LOADED_MODELS=2` 或調低 `MAX_WORKERS`。

**標籤分隔（Phase 2 T1/T2，2026-07-28）**：模型幾乎不照 prompt 用頓號，實測會用
全形冒號／破折號／中點／句號／連字號把標籤串成一整條。`_TAG_SPLIT` 因此涵蓋
全部這些分隔符，切完再修邊（去 `#`、括號、引號）、丟棄空值與 >15 字的句子、
去重。兩處 prompt 也加了負面規則。切分規則抽在
`ZettelkastenLLMEnhancer._split_tags()`，`_extract_tags` 與 `tools/fix_card_tags.py`
共用同一份，避免兩邊漂移。既有 JSON 用該工具重切（T2）；**已上傳 Notion 的卡片
`Key Word` 欄仍是舊值**，要等 backfill 才會更新。

### 卡片視覺與回訪（2026-08-05）

卡片牆的辨識度靠兩層：**cover 分領域、icon 分卡片**。
- **cover**：`src/infrastructure/notion/card_visuals.py`（純函式）把分類對到 Notion
  內建 cover URL。這是全 repo 唯一知道 cover URL 長相的地方，repository 與回填工具
  共用。未在對照表內的自訂分類走 **sha1** 穩定雜湊挑色——**不可用內建 `hash()`**，
  字串 hash 每 process 有隨機 salt，會讓同一張卡每次跑換色。
  `gradients_10.png` 與 woodblocks 系列已下架（404），不得使用。
- **icon**：`zettelkasten_generator.py` 的 `_ICON_PALETTE`（40 個 emoji）。模型只能
  「從清單裡挑」而非自由生成，因此不需要 codepoint 驗證，也不會送出 Notion 拒收的
  畸形 ZWJ 序列。調色盤有兩條由測試把關的不變條件：**單一 codepoint**、且**與分類
  自帶的 emoji 零交集**（後者讓 parser「行內出現的調色盤 emoji 必為 icon」這條規則
  嚴格成立）。
- **搭便車**：icon 由既有的批次分類呼叫 `classify_cards` 順便產出（格式
  `CARD_i：分類｜emoji`），**不動產卡與審核 prompt**，也不多一輪 LLM。
  `classify_cards` 回傳 bool 表示「回應是否可解析」，讓回填工具能區分「模型沒挑
  這張」與「整批呼叫失敗」。
- **`_fallback_icon` 是保底不是裝飾**：扛「同書 16 張卡可辨」的是 icon，而 icon 來自
  本地小模型；模型沒挑或挑了清單外的值時由關鍵字表／分類預設遞補，保證
  `main.py`／`GenerateBookCardsUseCase` 這條路徑產的卡永不空白。**這個保證不涵蓋
  `legacy/uploadToNotion.py`**：該路徑的 `ZettelkastenCardGenerator(...)` 建構時
  不帶 `tag_categories`，`generate_cards_with_review` 只在 `self.tag_categories`
  非空時才呼叫 `classify_cards`（icon 由它搭便車產生），所以 legacy 產的卡
  `icon` 全空；`sync_zettelkasten_cards()` 的 `pages.create` 也完全沒有
  `cover`/`icon`/`加工狀態` 三個 kwargs（甚至 properties 欄名都跟新 schema 不同，
  如 `Title` 而非 `標題`）。經 legacy 入口建立的卡片一律沒有 cover/icon/加工狀態，
  要靠 `tools/backfill_card_visuals.py` 事後補齊。
- **`classify_cards(..., apply_icon_fallback=False)`**：預設 `True` 時保底邏輯內建
  在 `classify_cards` 裡執行；回填工具傳 `False` 跳過它，只拿模型的原始挑選結果
  （可能是空字串），再自己對照卡片在 Notion 上**真實**的 Tags 補保底——因為
  `classify_cards` 同時會用模型當下解析出的（可能是幻覺）分類覆寫
  `card.categories`，內建保底若在那之後就地執行，吃到的會是這份幻覺分類而非
  卡片的真實分類。

### 卡片標題與章節參照（2026-08-30）

- **標題是主張句**：兩支產卡 prompt（`_build_prompt` 與 `_build_batch_prompt`）都要求
  5-20 字的獨立論斷，**兩處必須同步改**——`main.py` 實際走的是批次那支。原文只是定義或
  描述時退回精準的概念陳述句，不得自行推論；這是為了與審核 `correctness` 面向
  （禁止加入原文沒說的結論）共存，**審核 prompt 因此一字未動**。
- **章名消毒**：`_clean_chapter_reference(raw, *, from_toc)` 在**建卡當下**套用於兩個
  `chapter_reference=` 賦值點，讓 `cards_output/*.json` 落地的就是可信值（不在 Notion
  層 render 時才清——那樣 JSON 會留髒值，續傳與未來取材都會吃到）。
  `from_toc` 由 `GenerateBookCardsUseCase._to_dict()` 從
  `bool(Highlight.toc_chapter or Highlight.toc_section)` 帶入（非單純 `is not None`——
  TOC 條目標題可能是空字串，此時目錄沒給到真實章名，落回不信任），**缺鍵預設
  False**（legacy 入口走保守路線）。污染唯一來源是
  `chapter_title_heuristics.extract_real_chapter_title()`——它拿劃線正文猜章名、容忍到
  150 字；該檔案刻意未收緊，收緊它會連帶改變無 TOC 書籍的劃線頁分章。
- **新卡不再寫 📖 那行（2026-11-03）**：章名＋進度對讀者沒有用處，閱讀順序改由 `閱讀順序` 欄表達。
  既有卡片的 📖 由 `tools/remove_card_chapter_callouts.py` 清除。消毒過的章名仍留在 `cards_output/*.json`。

### Reading List 書頁補完（2026-09-29，M1）

設計：`docs/superpowers/specs/2026-09-28-reading-list-book-pages-design.md`。

- **只補同步建的頁**：`page.created_by.id == users.me().id` 才處理（查不到自己的身分時一律不處理）；
  使用者手動建的頁完全不碰。版面只寫在空白頁，每一段、每個屬性都只在空白時寫——重跑是 no-op，
  所以**不需要回填工具**，開啟後跑一次同步就會補完既有頁。
- **書頁由卡片流程建立**：Reading List 頁只由卡片流程（`ENABLE_ZETTELKASTEN_CARDS=true` 且劃線數
  ≥ `ZETTELKASTEN_MIN_HIGHLIGHTS`）自動建立；卡片關閉或劃線太少的新書沒有書頁，補頁步驟只記
  DEBUG 並跳過（`find_page` 永不建頁）。
- **`find_page` 如何分辨書**：先以 `Kobo EReader` relation 反查；反查不到才用書名比對，且書名
  命中的頁若已關聯到**別的**劃線頁就視為別本書、不處理（relation 空白的頁照收）。
- **流程**：`SyncBooksUseCase` 執行緒池結束後，依書名順序逐本呼叫 `CompleteReadingListPageUseCase`
  （只對 `READING_LIST_PAGES` 命中的書）。刻意不並行：M2 會用地端 LLM。單本失敗只記進錯誤清單，
  不影響 exit code。
- **版面**：六段 `heading_2`（書籍資料／筆記圖／概要／實際執行／心得／金句摘錄）一次寫入；
  本書卡片用 Views API 的 `create_database.position = after_block` 插在「筆記圖」標題後；M1 時是
  gallery，2026-11 起改為依角色分欄的看板（見「卡片角色看板」）。建失敗時段落留白，下次同步自動重試（不改放靜態清單——那會讓段落變非空白、永遠升級不了）。
- **新版 API 只在一個檔案**：`notion_views_client.py` 固定 Notion-Version `2026-03-11` 並走
  `Client.request()`；notion-client 2.2.1 的 `pages.create`／`pages.update` 會靜默丟掉不認得的參數。
- **書封**：`CoverFinder` 依序試 Kobo 圖床（`content.ImageId` → `cdn.kobo.com/book-images/…`，
  2026-09-28 實測 35/35）→ Google Books（真 ISBN-13、書名比對；`GOOGLE_BOOKS_API_KEY` 選填）→
  Open Library（ISBN，`?default=false`；再來是書名搜尋，同名不同書時不猜），每張都下載驗證
  （200、image/*、>2 KB）。劃線頁的 `add_book_cover` 共用它，並會重驗舊的 Open Library 網址——
  那批 1×1 透明圖（20/26）因此被換掉。
- **書封一律上傳到 Notion，不寫外部網址**：Notion 的伺服器會自己去抓外部圖片，而 Kobo 圖床會擋它，
  結果顯示「Permission denied」（從本機下載卻正常，所以驗證都過）。`CoverUploader` 每本書每輪只上傳
  一次，cover／icon／圖片 block 共用。既有的 Kobo 圖床網址視為壞圖並換掉，使用者自己設的圖不碰；
  上傳失敗時空白頁整本跳過，下次同步重試。
- **書籍種類**：卡片 Tags 多數決（每張卡對每種類一票、同票依對照表順序、第二名需達第一名一半），
  對照表為 `settings.DEFAULT_BOOK_TYPE_MAPPING`；種類庫與其 title 欄都從 Books DB schema 動態取得。
  **種類庫必須分享給 integration**：Notion API 不回傳「目標 DB 未分享給 integration」的 relation 欄；
  此時整輪只記一次 WARNING（附分享提示）並跳過書籍種類（2026-10-01 實測：「Dante 閱讀標籤分類庫」
  未分享 → 26 本都沒填）。
- **永不寫入**：`推薦分數/5`、`Status`、`Done Date`、`Blog Link`、`slug`。
- **M2（未做）**：讀完才寫的 🤖 AI 剖析。心得段原定放 Kobo 打字註記，但使用者的打字註記是 0 筆、
  手寫 markup 有 121 筆——M2 計畫前需重議。
  M2 注意：`find_section` 不看 toggle heading 內的內容、`is_blank_page` 不看 `has_children`
  ——M1 只在自己建的頁做附加寫入所以無害，M2 判斷「概要」是否空白前要先補。

### 卡片概念圖卡（2026-10-23）

目標：挑選要發文的卡，各出一張「≤3 行文字＋3–4 個圖示」的概念圖，可在 Figma 直接改字改版面，
並標出這張卡在全書的位置與前後關係。只做被挑的卡，不批次全做。

- **流程**：Notion 卡片盒勾「做圖」→ `tools/make_card_infographic.py` → HTML →
  Figma `html.to.design` 外掛（Code 分頁，免費版可貼／傳單檔）→ Notion 卡片頁 `/embed` 貼 Figma
  連結（Figma 官方說嵌入會同步更新，且只在**瀏覽器版** Notion 有效）。不寫自動貼嵌入的工具。
  放棄 Canva：免費版沒有 API，Autofill 另需 Enterprise。
- **卡片內容來源是本地 `cards_output/*.json`，不是 Notion**：`CardStore.saved_cards()` 讀所有批次
  （含已上傳的——要做圖的卡早就上傳了），以 `來源劃線ID`（`card_source_id()`，與寫進 Notion 的是
  同一個值）對回。這台機器沒有那張卡的 JSON 就略過並說明原因。
- **兩種 LLM 呼叫**：每本書一次「全書概念地圖」（每張卡的角色 主軸/支柱/案例＋前提/導向/對照關係，
  模型用**編號**指卡而非複誦標題，因小模型會改寫標題）；每張勾選的卡一次單卡規格
  （lines/nodes/layout）。**角色與鄰居一律取自全書地圖**，單卡呼叫自報的會被覆蓋——它看不到整本書。
  全書地圖快取在 `cards_output/maps/<書>.json`（獨立子資料夾，不塞進批次 JSON：一本書可能有多份
  批次；也讓 `load_pending`、`fix_card_tags.py` 的 `cards_output/*.json` 掃描碰不到它）；卡片集合
  變了才重做。地圖失敗時降級（預設角色「案例」、無前後關係）照常出圖，且不把失敗結果存成快取。
- **一律走 JSON 模式**：`_ollama_generate(json_mode=True)` 送 `format: "json"`。實測 qwen3:4b 不加
  時會先寫一大段推理直到 `num_predict` 用完（25 秒、無 JSON），加了 6.7 秒、合法 JSON。
  `llm_json.parse_json_object` 取最左邊能完整解析的物件——**不要換成** `CardReviewer._loads_json`，
  它先取最內層大括號，遇到巢狀 JSON 只會拿到內層小物件。
- **模型選擇**：`OLLAMA_INFOGRAPHIC_MODEL`（沒設沿用 `OLLAMA_MODEL`）。2026-10-23 同一組合成資料
  實測：qwen3:4b 16 秒但 6 張卡全標「支柱」、前後關係亂串、編造 1 行卡片沒說的內容；
  gemma4:12b 236 秒（含載入），角色有區分、版面貼合內容（cause/contrast/cycle）、沒有編造。
  做圖只處理少數勾選的卡，建議用大模型。
- **規格不可信、全在 domain 收斂**：`normalize_spec` 限 3 行／每行 22 字（優先斷在標點，否則硬切補
  「…」）、標籤 ≤8 字、圖示限 28 個 Lucide 白名單（去重、3–4 個、不足用預設遞補且無標籤）、
  版面／角色不合法退回 `flow`／`案例`、鄰居卡必須在同書且不是自己。圖示 SVG 固定
  `lucide-static@0.469.0`（ISC），`icon_inner_svg` 只認白名單名稱（名字會組成檔案路徑）。
  每個白名單名稱必須有對應 SVG（`test_icon_library.py` 把關）。
- **渲染器的限制是為了 Figma 匯入**：1080×1350（IG 4:5）、只用 flex、行內 SVG、實色，避免絕對定位／
  濾鏡／CSS 變數這類匯入時容易走樣的東西；所有文字一律 `html.escape`。五種版面：flow／cause／
  contrast／hierarchy／cycle。
- **畫布高度是固定的、不會自動縮放，版面要自己守預算**：獨立測試用無頭 Edge 量過
  （`scrollHeight`）——原本 `contrast`／`hierarchy` 在標題與三行文字都滿、有三個鄰居時會比 1350px
  高 100–260px，底部「全書位置」小地圖被切掉。現在這兩種版面的節點改成「圖示在左、標籤在右」的
  橫排、縮小圖示，`.visual`／`.lines` 的上邊距也收緊；鄰居卡標題在小地圖下方最多顯示 14 字。
  30 種組合（5 版面 × 3/4 節點 × 3 組內容量，含 20 字標題＋70 字書名＋16 張卡）全部放得下。
  **改 CSS 尺寸後要重量**，不能只靠單元測試（字串測不到高度）。
- **檔名不能信任**：`book_slug`（書名、卡片標題共用）去掉前後的 `.`／空白（`..` 會跳出資料夾，
  Windows 還會默默吃掉結尾的點與空白，寫出的檔不是你要的那個；80 字截斷後要再清一次），
  並替 `CON`／`NUL`／`COM1`／`CON.txt` 這類 Windows 保留名加底線。同書內「slug 會撞名」的卡
  （標題相同、`a/b` 與 `a:b`、只差大小寫）一律加上來源劃線ID後綴；判斷依據是整本書的卡而非
  這次勾選的卡，所以同一張卡跨次執行檔名不變。
- **全書地圖格式不對 ≠ 成功**：`normalize_book_map` 定位到的卡不到八成（`MIN_MAP_COVERAGE`）就回傳
  None（合法 JSON 但形狀不對是小模型最常見的失敗）。否則「全部案例、沒有前後關係」的地圖會被快取，
  永久壓平整本書。模型寫的「支撐」視為「支柱」。
- **手動改壞的 JSON 只害到自己**：`saved_cards()` 對整檔與單張卡各自略過並記 warning；
  `RecursionError`（深層巢狀）在 `saved_cards`／`BookMapStore.load`／`parse_json_object` 都有接，
  後者另限制最多嘗試 50 個 `{`，避免失控回應造成二次方時間。
- **`做圖` 欄只由做圖工具建立**（`ensure_infographic_column()`），刻意不放進一般同步的
  `_ensure_schema`／`_schema_additions`——否則每次同步都會多建一個與同步無關的欄位，並牴觸既有
  「回訪欄位冪等」測試。第一次正式執行會建欄並提示再勾選後重跑；`--dry-run` 保證唯讀（不建欄、
  不打 LLM、不建地圖、不寫檔）。
- **尚未驗證**：Figma 匯入實測只做過手寫的 flow 版 HTML；`contrast`／`cause`／`hierarchy`／`cycle`
  四種版面匯入後的圖層品質還沒看過。本機沒有 `cards_output/`，真實卡片的端到端沒跑過（只用合成卡片
  ＋真 Ollama 驗證過流程與版面截圖）。

### 卡片角色看板（2026-11-03）

設計：`docs/superpowers/specs/2026-11-03-card-role-board-design.md`；API 實測結果在同名計畫的「實測結果」。

目標：書頁的「筆記圖」一眼看出哪些卡是主軸、哪些是支撐，依書中順序讀，相關的卡互相連得到。

- **三個欄位**：`角色`（select：主軸／支柱／案例）、`閱讀順序`（number，10、20、30…，留空隙方便手動插隊）、
  `相關卡片`（self relation）。由 `ensure_card_board_columns()` 建立，刻意不放進一般同步的 `_ensure_schema`。
- **手動工具，不接進 `main.py`**：新書的卡上傳後要自己跑一次 `tools/build_card_board.py`。同步時的書頁補完
  只負責在空白的「筆記圖」放上看板（此時卡片還沒有角色）；舊 gallery 由這支工具換掉。
- **每本書問模型兩次，連結只取交集**：一次照書中順序、一次用 sha1 固定種子洗牌。單次回應的連結很多是清單
  順序帶出來的（《主控力》18 張卡：17 條與 12 條，共同的只有 5 條）。兩次角色不同時取較低的
  （主軸 > 支柱 > 案例）。每次詢問最多試 2 次，仍失敗就整本書不寫、也不動書頁。
- **只填空白**：以 `角色` 空白代表新卡。每張卡都有角色的書不寫任何卡片欄位（空白的 `閱讀順序` 也不補，可能是
  使用者故意清的），但看板照樣檢查。連結只在至少一端是新卡時加，兩端都寫——單向 relation 只寫一邊時，
  另一邊讀不到。要重跑一本書，先把那本書的 `角色`、`閱讀順序` 清空。
- **閱讀順序來自 `KoboReader.sqlite`**（以 `來源劃線ID` 查位置）：查不到的卡排最後並記 WARNING，
  所以書庫要夠新，否則新書的順序會錯。
- **🗑️淘汰 的卡不進看板**：不送模型、不填角色，view 也篩掉；書籍種類投票與重審的同書脈絡同樣不算它。查重
  （`_existing_source_ids`）**必須**仍看得到它，否則會再產出同一張卡。《主控力》的看板建於加篩選之前，沒有這個條件。
- **手動建立的書頁只補卡片欄位**，不動看板；「筆記圖」段有使用者內容時也不動。
- **Views API 的坑**：`group_by`／`configuration.properties` 只收欄位 id，且要用 API 回傳的編碼原樣（給名稱
  回 400）；`filter`／`sorts` 收欄位名。資料庫至少要有一個 view，所以先加看板再刪 gallery。看板欄的左右
  順序 API 讀不到，只能目視。
- **模型**：`OLLAMA_CARD_MAP_MODEL`（預設 `gemma4:12b`，刻意不退回 `OLLAMA_MODEL`）、
  `OLLAMA_CARD_MAP_TIMEOUT_SECONDS`（預設 600）。
- **驗證狀態（2027-01-01）**：《主控力》真跑過，18 張都有角色與順序，工具寫的 6 條連結兩端都在。
  〈危機處理應對〉→〈50%法則〉是 API 實測留下的單向測試連結，不是工具寫的。其餘 41 本還沒跑。

### 卡片重審（2026-11-06）

使用者手動改過或不滿意的卡，要再審或重產就走 `tools/revise_cards.py`。實作：
`revise_cards_use_case.py`（流程）、`card_revision_rules.py`（純規則）。

- **`加工狀態` 是唯一的狀態欄**：🌱未加工（程式預設）→ 🔧待修正（請工具重審）→ 🌿已重寫 → 🌳永久筆記，
  另有 🗑️淘汰。「看過、沒問題、也沒改」就填 `上次回顧`，卡片會離開「待處理項目」view。
  舊的 `狀態`、`品質分數` 沒有任何程式讀寫，view 也不再使用。
- **觸發**：標 🔧。內文有以「待修正的點」開頭的段落（可以接清單、可以多段）→ 模型依此重產候選版，兩版都審；
  沒有 → 只審目前版本。一個狀態、由有沒有寫指示決定行為；`--dry-run` 會逐張列出。
- **模型只給意見，內文永遠不動**：結果是頁尾一個 toggle（`🤖 重審結果 日期｜…〔指紋〕`）。要用候選版本由使用者
  自己複製，狀態也由使用者改，工具都不碰。
- **審核是參考，不是閘門**：閘門的 prompt 沒改，`correctness` 會扣「原文沒寫」的內容，而使用者自己加的想法正是
  永久筆記該有的，所以低分不會刪卡或擋下結果，只附一句提醒。
- **內容從 Notion 讀，不靠 `cards_output/`**：本地 JSON 是手改之前的舊版，也不一定在這台機器上。本文＝第一個
  quote 以外的所有文字（含清單、巢狀 block）；第一個 quote＝原文劃線，沒有就略過，無從對照。2024–2025 的手作卡
  多半是圖片加清單，沒有 quote。重產只看頁面，所以不會帶入 Kobo 的讀者註記。
- **明確標記，不自動偵測手改**：`Last edited time` 改屬性或跑腳本也會變，分不出內容有沒有動過。
- **重跑冪等靠指紋**：sha1(標題＋本文＋原文＋待修正的點) 放在 toggle 標題，只讀頂層 block 就能判斷，這個版本審過
  就不花模型時間。刪掉結果區塊或改內容就會再審（舊區塊不自動刪，要使用者自己清）。任何一步失敗都不寫入，重跑會再試。
- **為什麼不用留言**：integration 沒有留言權限（`comments.list` 實測 403，2026-11-06），也不值得為此多開權限。
- **不要用「刪卡再同步」來重產，淘汰也不要刪卡**：查重看的是 Notion 上現存的 `來源劃線ID`，而選劃線的規則是固定的，
  刪掉的卡下次開卡片流程同步時很可能長回來。要淘汰就標 🗑️，頁面留著查重才擋得住。
- **驗證狀態（2026-11-06）**：Notion 讀寫以暫時測試卡＋假模型實測過（結果區塊、超過 2000 字的段落、重跑略過、內文與
  指紋不變）；**真實模型的端到端還沒跑成**，當時連 2.4 GB 的模型都載不起來，原因見下一點。
- **`cudaMalloc failed: out of memory` 不一定是顯存不足**：Windows 配置顯存也要系統提交額度。當時 GPU 空閒 6.7 GB，
  但提交額度 63.9 GB 只剩 2 GB，換小模型、`num_gpu: 0` 全部失敗。先看
  `(Get-CimInstance Win32_OperatingSystem).FreeVirtualMemory`，再懷疑模型或顯卡。

### Entry point flow

`main.py` → `Settings.from_env()` → `container.build_use_case(settings)` → `SyncBooksUseCase.execute()`.

Inside the use case: ensure the `已同步劃線數` column → for each book, read highlights (chapter extraction already done by the repo) → find its page by exact title → create and upload, or rebuild when Kobo has more highlights (see 「Exported 與劃線重建」) → cards → update metadata → attach cover.

**劃線頁版面（v2, 2026-07-14）**：頁首「📌 劃線筆記」＋兩層巢狀 toggle——章
（toggle heading_1）→ 小節（toggle heading_2）→ 劃線 `quote`；💭 註記 callout 是
quote 的 child。純 block 建構在 `highlight_page_blocks.py`（rich_text >2000 字無損
拆段、小節 >90 條拆「(續)」toggle、`chapter_tree` 依 `toc_chapter/toc_section` 分組），
`NotionApiRepository.sync_book_highlights` 先 append 章 toggle 取 id、再對每章 append
巢狀 children（以 toggle 為單位切批，不拆散單一 toggle）。重建時刪哪些區塊見下一節。

**Exported 與劃線重建（2027-01-02）**：設計見
`docs/superpowers/specs/2027-01-02-exported-finished-rule-design.md`。

- **`Exported`＝讀完過，且劃線已匯出**。程式只勾、不取消，使用者可以自己補勾。**不要再加會改 `Exported` 的 Notion
  自動化**：以前有一條在沒讀完時取消勾選，舊程式看到沒勾就整份再附加一次，劃線因此重複。
- **讀完過**（`Book.is_finished`）＝ `ReadStatus = 2`、有 `LastTimeFinishedReading`、或 `Event.EventType = 5`，任一即可。
  **不看百分比**：重新打開讀完的書會從 1% 重來。EventType 5 沒有官方說明，是依日期吻合（29/32 本）推測的。
- **要不要重建只看 `已同步劃線數`**（程式自動建立的數字欄），不看 `Exported`：Kobo 比較多、或欄位空白 → 整份重建；
  相同 → 不動；Kobo 比較少 → 只記 WARNING，因為少掉的可能只剩 Notion 才有。重建期間這個數字是 `-1`，全部上傳完才
  換成真正的數字，中途斷掉下次會再重建；不用空白，是為了同名頁有兩個時分得出正在修的那一頁。**絕不附加**。
- **重建只刪自己建立的**：最上層、由這個 integration 建立的 heading_1／bulleted_list_item／callout／divider，以及文字
  等於劃線的 paragraph（舊版面的重複）。要刪的區塊裡有別人建立或編輯過的內容、或劃線是別的 integration 建的 →
  整本跳過並記 WARNING。頂層 quote／heading_2／image 等一律保留，勿加入刪除清單。
- **Notion 上有 Kobo 找不到的劃線也整本跳過**：書重新下載後舊劃線會消失，只比數量看不出來。劃線拉長（舊文字整段還在
  新的裡面）不算。在 Kobo 刪掉或縮短劃線之後，要用 `RESYNC_HIGHLIGHTS` 指定那本書，才會以 Kobo 為準。
- **跳過的書在同步最後集中列出**（`SyncResult.skipped_highlights`），不算失敗，所以 43/43 不代表每本都更新了劃線。
- **兩本書的頁名相同**（頁名只取冒號前）→ 兩本都不處理並記為錯誤，否則會共用一頁、互相蓋掉劃線。
- **Notion 留言會隨重建消失**，integration 沒有讀留言的權限，偵測不到。
- **認頁面要書名完全相同**，狀態以 `pages.retrieve` 為準（query 索引會延遲約 2 分鐘）。查詢失敗就讓那本書失敗，
  不可當成「沒有這本書」而另建一頁。
- `DRY_RUN=true` 會照樣讀區塊判斷，所以預覽看得到哪些書會重建、哪些會跳過。
- **驗證狀態（2027-01-02）**：真跑過，重建 24 本後 43 本都和 Kobo 逐條一致；立刻重跑沒有任何重建、附加或刪除；
  取消三本沒讀完的 `Exported` 後再跑也不會勾回。重建中斷與回覆遺失只有單元測試與模擬，沒有在真實頁面上發生過。

### Legacy code (`legacy/`)

- `legacy/uploadToNotion.py` (1070 lines): original monolithic sync. Integrates with `zettelkasten_generator.py` at root. Card generation is now also available in `src/` (see below); this legacy entry is kept for its USB-automation glue.
- `legacy/DBReader.py` (662 lines): original SQLite reader. Still imported by `summarize_with_gemma.py`, `tests/`, and `analysis/` scripts — those modules haven't been migrated.

Run legacy via `python -m legacy.uploadToNotion` (the module adjusts `sys.path` to locate root-level siblings).

### Chapter Extraction Logic (Key Innovation)

**Deterministic since 2026-07-10**: KoboReader.sqlite contains each book's real TOC —
`content.ContentType=899` are TOC entries (real `Title`, `VolumeIndex` order,
`Depth` 1–4), `ContentType=9` is the spine (file reading order). See
`docs/superpowers/specs/2026-07-10-toc-chapter-extraction-design.md`.

1. **TOC resolution** (`toc_chapter_resolver.TocChapterResolver`, pure logic + unit
   tests): a bookmark's file is located in the spine; its chapter = nearest preceding
   TOC entry ("spine interval" method — handles chapters spanning multiple xhtml
   files). `resolve_parts()` returns structured `(章, 小節)` (untruncated, drives the
   two-level toggle layout via `Highlight.toc_chapter/toc_section`); `resolve()` is a
   thin wrapper returning the joined `章 › 小節` label (60-char cap, feeds
   `chapter_name` for cards/fallback). Same-file anchored entries are ambiguous only
   when the file has multiple TOC entries; then the resolver falls back to the nearest
   strictly-shallower certain entry, or chapter level.
2. **Sorting** is `(spine_position, ChapterProgress)` — ChapterProgress is per-file,
   NOT globally monotonic; sorting by it alone interleaves chapters (old bug).
3. **Fallbacks** (books without TOC data, e.g. sideloads): per-highlight
   `_initial_chapter_name` heuristics + `organize_by_progress` clustering, and the
   domain `ChapterExtractor` when a chapter name is still missing.

### Configuration Requirements

- **.env file** with:
  - `NOTION_TOKEN`: Notion integration token (required)
  - `NOTION_DATABASE_ID`: Target database identifier (required)
  - `KOBO_DB_PATH`: default `KoboReader.sqlite`
  - `MAX_WORKERS`: thread pool size, default `5`
  - `LOG_LEVEL`: default `INFO`
  - `DRY_RUN`: `true` = reads as normal, Notion writes logged only, card flow skipped (default `false`)
  - `RESYNC_HIGHLIGHTS`: empty = off; `all` or comma-separated title substrings —
    rebuild matching books even when the highlight count is unchanged (page id/relations stable;
    allows removing highlights Kobo no longer has; still skipped when it would delete user content or
    the local library is older than Notion)
  - `READING_LIST_PAGES`: empty = off; `all` or comma-separated title substrings — complete
    sync-created 📚 Personal Reading List pages (layout, cover, card board, 書籍種類; only
    empty parts are written). Needs `NOTION_BOOKS_DATABASE_ID`; board + 書籍種類 also need
    `NOTION_ZETTELKASTEN_DATABASE_ID`.
    書籍種類 also needs the type DB (「Dante 閱讀標籤分類庫」) shared with the integration —
    the API omits relation properties whose target DB is not shared.
  - `GOOGLE_BOOKS_API_KEY`: optional; only for books without a Kobo `ImageId`.
  - Card role board (`tools/build_card_board.py`): `OLLAMA_CARD_MAP_MODEL` (default `gemma4:12b`, never
    falls back to `OLLAMA_MODEL`), `OLLAMA_CARD_MAP_TIMEOUT_SECONDS` (default `600`).
  - Card infographics (`tools/make_card_infographic.py`): `INFOGRAPHICS_OUTPUT_DIR`
    (default `infographics_out`, gitignored), `OLLAMA_INFOGRAPHIC_MODEL` (optional; falls back
    to `OLLAMA_MODEL` — a larger model such as `gemma4:12b` is recommended).
  - Zettelkasten card generation (used by both `main.py` and the legacy path):
    - `ENABLE_ZETTELKASTEN_CARDS`: `true`/`false` (default `false`)
    - `NOTION_ZETTELKASTEN_DATABASE_ID`: target 卡片盒 database (required when enabled)
    - `NOTION_BOOKS_DATABASE_ID`: Books DB the card `來源` relation points at (optional)
    - `ZETTELKASTEN_MIN_HIGHLIGHTS` (default `10`), `ZETTELKASTEN_MAX_CARDS` (default `16`)
    - `ZETTELKASTEN_TAG_CATEGORIES`: comma-separated fixed Tags list (default in `settings.DEFAULT_TAG_CATEGORIES`). LLM classifies each card into 1-2 of these; missing options are auto-seeded into the 卡片盒 Tags column on first upload.
    - `ZETTELKASTEN_CARDS_OUTPUT_DIR`: local card JSON dir (default `cards_output`, gitignored)
    - Review gate: `OLLAMA_REVIEW_MODEL` (default `qwen3:8b`, must differ from
      `OLLAMA_MODEL`), `OLLAMA_REVIEW_TIMEOUT_SECONDS`, `ZETTELKASTEN_REVIEW_MIN_SCORE`
      (default `4`), `ZETTELKASTEN_REVIEW_MAX_REGEN` (default `1`)
    - Other Ollama vars (`OLLAMA_*`): see `.env.example`
- **KoboReader.sqlite**: Copy from Kobo device to project root (or set `KOBO_DB_PATH`)
- **Notion database** must have: Title (text), Exported (checkbox). `已同步劃線數` (number) is created automatically; an existing column of another type stops the run. Optional fields: Author, Publisher, Subtitle, Description, ISBN, SpendReadingTime, LastReadDate, LastFinishedReadTime, PercentageRead.
- **Notion 卡片盒 database** (when cards enabled): 標題 (title) is required. The
  repository reads the DB schema first and **auto-creates** the missing optional
  column `來源劃線ID` + seeds missing `Tags` options on the first upload
  (`_ensure_schema`). Columns written when present:
  `來源` (relation → Books DB), `Key Word` (rich_text — free concept tags, 、-joined),
  `Tags` (multi_select — fixed-category classification, only values in the allowed
  list), `來源劃線ID` (rich_text, enables per-highlight dedup). The old `主題`,
  `品質分數` and `狀態` columns are no longer written — review results stay local
  (see 卡片審核閘門). Existing columns in the user's DB are left alone, just unused.
  看板欄位 `角色`／`閱讀順序`／`相關卡片` 由看板流程建立（見「卡片角色看板」），`做圖` 由做圖工具建立。
  回訪／視覺欄位（同樣由 `_ensure_schema` 自動建立，**刪了下次卡片同步會建回來**）：
  `加工狀態` (select：🌱未加工/🔧待修正/🌿已重寫/🌳永久筆記/🗑️淘汰，建卡時一律寫 🌱，見「卡片重審」)、
  `建立日期` (created_time，值由 Notion 自算)、`上次回顧` (date，純手動)。每張卡另有 page **cover**（依 Tags 分類
  對應 Notion 內建漸層，`card_visuals.cover_url_for`）與 page **icon**（emoji）。
  ⚠️ **gallery view 需手動把 Card preview 設為 Page cover**，色卡才會顯示 ——
  Notion API 無法修改 view 設定。
- **Notion DB 三層關係**: 卡片盒 `來源` relation → 📚 Personal Reading List (Books
  DB, title 欄叫 `Name`)，Reading List 的 `Kobo EReader` relation → Kobo highlights
  DB。書不在 Reading List 時 repository **自動建頁**（Name=完整書名、Kobo EReader
  relation、Status 依是否讀完過（`Book.is_finished`）：`🔖閱讀完畢`，否則 `📖 閱讀中`——注意
  option 名稱須與 DB 完全一致，📖 後有空格）；名稱比對命中但 relation 空時會順手
  補上，讓下次反查直接命中。
- **Tags 分類比對是 emoji-insensitive**：分類選項帶 emoji 前綴（`💞心理學`），但
  本地 LLM 幾乎不會照抄 emoji，故 prompt 給純文字名、parser 以 text core
  （只留字母/數字/CJK）比回 canonical 名稱寫入 Notion。改分類清單時維持這個約定。
  另外分類呼叫帶 `think: false`——gemma4:e4b 這類 thinking model 否則會把
  `num_predict` 全部燒在隱藏推理上（done_reason=length、輸出空字串）；400 時
  自動退回不帶參數重試。

### Key Database Schema

- **content table**: rows are typed by `ContentType`:
  - `6` = books (Title, Author, ISBN, reading progress)
  - `9` = spine — epub file reading order (`VolumeIndex`)
  - `899` = TOC entries — real chapter titles + `Depth` (used by TocChapterResolver)
- **Bookmark table**: Highlights with chapter references
  - `Text`: the highlighted content
  - `Annotation`: the reader's own handwritten note (exported as a 💭 callout)
  - `BookmarkID`: stable id used for per-highlight card dedup
  - `ContentID`: file the highlight lives in (`{book}!{prefix}!{file}`)
  - `ChapterProgress`: position within the file (per-file, not global)
  - `Type`: `highlight` / `dogear` / `markup` — currently NOT filtered (see debt)
  - Unexported extras: `DateCreated`, `Color`; also Shelf/Reviews/Event tables

### Error Handling Patterns

- Logging: `src/infrastructure/container.setup_file_and_console_logging()` configures a rotating file handler (`logs/kobo_notion_sync.log`, 2MB × 3) plus console output.
- Thread-safety: SQLite connections opened per call via context manager; Notion rate limiter uses a Lock.
- Retry: 404/409/429 get exponential backoff in `retry_with_backoff` (429 also honours `Retry-After`). Other Notion errors bubble up.
  新增類的寫入（append、建頁）要帶 `idempotent=False`：回覆遺失時不重送，因為 Notion 可能已經存下來，重送會多一份。
  判斷一律看 `e.status`，**不可在訊息裡找數字**：Notion 的訊息不含狀態碼，2027-01-01 前因此從未真的重試過限流。
- 限速器只管單一 process：**不要同時跑兩支會讀寫 Notion 的工具**，合計會超過約 3 req/s 而被限流。
- 閱讀進度不倒退：`update_book_metadata` 先比 Notion 的 `LastReadDate`，本機書庫較舊（或讀不到頁面）就不寫
  `PercentageRead`／`LastReadDate`／`LastFinishedReadTime`／`SpendReadingTime`，其他欄位照常更新並記 WARNING
  （`reading_progress_rules.py`）。兩台電腦各有一份 `KoboReader.sqlite` 時靠這個防呆。
- Failure isolation: per-book failures are caught in the use case and recorded in `SyncResult.errors`; sync continues.

### Known Cleanup Debt

- **卡片流程先跑模型才查重**：`ENABLE_ZETTELKASTEN_CARDS=true` 時，每次同步每本已匯出的書都會先跑完整輪產卡與
  審核（`generate_book_cards_use_case.py`），上傳時才用 `來源劃線ID` 丟掉已有的卡。卡片不會重複，但模型時間白花。
- **🗑️淘汰 的卡仍會進概念圖卡的全書地圖**：那份地圖讀本地 `cards_output/*.json`，看不到 Notion 的狀態。
- `tests/` still has overlapping `test_chapter_extraction.py` at root-level and in `tests/unit/` (both green and importing `src.*` since d998391) — merge into one. `tests/integration/` is empty.
- `analysis/` contains one-shot debug scripts; candidates for deletion. (Excluded from ruff along with `legacy/`.)
- `docs/` is full of past refactor plans (REFACTOR_PLAN.md etc.) that could be archived.
- `summarize_with_gemma.py` still depends on legacy.DBReader — port or retire later.
- Zettelkasten card generation is now ported into `src/` (use case + repository +
  card store, wired in `container.build_use_case`). `zettelkasten_generator.py`
  still lives at project root and the `legacy/` copy remains for the legacy entry —
  the legacy version can be retired once no longer used.
- See `docs/ZETTELKASTEN_IMPROVEMENTS.md` for the remaining roadmap (cross-card
  linking: #3-2 same-book links done via 卡片角色看板; #3-3 cross-book not yet done).
- ~~**資料純度**~~：已解（2026-07-14，劃線頁 v2 第 1 批）——`_BOOKMARK_FILTER` 過濾
  `Bookmark.Type='highlight'` 與 `Hidden`，130 筆空白 dogear/markup 不再混入。
- **Kobo 未匯出資訊**：完整盤點見 spec `2026-09-28-reading-list-book-pages-design.md` 的附錄
  （原文書名 `Subtitle`、書系 `Series`、Kobo 讀完時間、劃線 `DateCreated` 時間戳、Wishlist…）。
  更正：`Reviews` 表是**其他讀者**的商店書評，不是使用者自己的書評。使用者的 121 筆手寫
  `markup` 目前被 `_BOOKMARK_FILTER` 當空白排除，圖檔在裝置 `.kobo/markups/`（未驗證）。
- ~~**劃線頁重複上傳的競態**~~：已解（2027-01-02）——不再依 `Exported` 附加，改依 `已同步劃線數` 重建，狀態直接讀頁。
  仍存在：新頁建立後幾秒內再跑一次，query 可能還找不到它而多建一頁。
- **Reading List 相關重複碼**（M1 刻意保留）：文字核心正規化 helper 三份、Notion 分頁迴圈 3–4 份
  （`list_blocks`、`_query_all`、`_cards_linked_to` 等）、`_RICH_TEXT_LIMIT` 定義三次。
- **卡片流程的書名比對沒有「別本書」防護**：`ReadingListRepository.resolve_or_create` 的書名
  比對仍會接受已關聯到其他劃線頁的頁（`find_page` 已加防護，見上）；目前 35 本書名無互相包含，
  尚未發生。
- **概念圖卡的小債**（2026-10-23）：(1) `spec_generator` 從根目錄 `zettelkasten_generator` 匯入私有的
  `_ollama_generate`（跨層，與 `ZettelkastenCard` 同一種暫時狀態，隨 generator 移進 `src/` 一併解）；
  (2) 同書兩張卡標題相同時，全書地圖以標題為鍵會共用同一筆 entry、小地圖位置取第一張；
  (3)「主軸最多 3 張」只靠提示詞，沒有程式把關；(4) `做圖` 勾選後不會自動取消，重跑靠「HTML 已存在
  即略過」避免重複花 LLM；(5) 兩本書的書名前 80 字相同會共用同一個輸出資料夾（`book_slug` 截斷），
  同名檔案以來源劃線ID區分的機制只在「同書」內生效；(6) `find_by_source_id`／`book_cards` 每次呼叫
  都重讀全部 `cards_output/*.json`，勾選的卡多時會變慢（目前量級可忽略）；(7) 卡片盒若已存在一個
  **非 checkbox 型別**的「做圖」欄，查詢用的 checkbox 篩選會 400（未驗證，也沒有型別檢查）。
- **非冪等寫入的重試**：劃線頁已解（`idempotent=False`）；書頁版面、卡片、`POST /views` 仍會在逾時後重送，若第一次
  其實已成功會重複寫入（看板至多重複一次：下次同步「筆記圖」段已非空白）。
- **Notion 回 5xx 不重試**：一次 502 就讓那本書失敗，下次同步才補上。
- **書庫讀不到時看板順序會錯**：`KoboBookPositions` 打不開 `KoboReader.sqlite` 只記 WARNING，卡片改依建立時間編號；
  工具只填空白，之後不會自己更正。跑 `tools/build_card_board.py` 前先確認書庫在。
