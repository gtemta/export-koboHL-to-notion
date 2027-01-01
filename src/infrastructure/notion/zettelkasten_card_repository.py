"""Notion repository for Zettelkasten cards.

Schema (卡片盒): 標題 (title) is mandatory. The repository auto-creates the
optional columns below on first upload (see _ensure_schema) and only writes a
property if the DB has it (see _wants):
  - 來源 (relation → Books DB / Personal Reading List)
  - Key Word (rich_text)   — free concept tags, joined by 、
  - Tags (multi_select)    — fixed-category classification
  - 來源劃線ID (rich_text)  — source-highlight id, enables per-highlight dedup
  - 加工狀態 (select)      — revisit stage, seeded 🌱未加工 on every new card
  - 建立日期 (created_time) — set by Notion itself, so existing cards get a
                             value with no backfill needed
  - 上次回顧 (date)         — manual, not written on create; user fills it in
Every card also gets a page `cover` (Notion built-in gradient, keyed off the
card's first category — see card_visuals.cover_url_for) and, when the card has
one, an `icon` (single emoji from zettelkasten_generator's palette).
Card content / source highlight / chapter reference go into the page body
as blocks.

Review scores are deliberately NOT written to Notion. The review gate
(`CardReviewer`) decides whether a card gets here at all; every card in the DB
has already passed, so a score column would be noise. The scores live in
`cards_output/*.json` and the run log. The one exception is a card the user
marked 🔧待修正: tools/revise_cards.py appends its result there, on request, as a
block the user deletes after reading.
"""
import logging
import re
from typing import Iterator, List, Optional, Set, Tuple

from notion_client import Client

# zettelkasten_generator lives at project root (not yet ported into src/)
from zettelkasten_generator import ZettelkastenCard

from ...domain.entities.board_card import BoardCard, CardUpdate
from ...domain.entities.book_card import BookCard
from ...domain.entities.card_revision import CardBlock
from ...domain.entities.infographic_spec import MarkedCard
from ...domain.services.card_revision_rules import is_result_heading
from ..persistence.card_store import card_source_id
from .card_visuals import cover_url_for
from .highlight_page_blocks import split_rich_text
from .rate_limiter import NotionRateLimiter
from .reading_list_repository import ReadingListRepository
from .retry_policy import retry_with_backoff

logger = logging.getLogger(__name__)

_RICH_TEXT_LIMIT = 2000
# rich_text property on the 卡片盒 DB that records which source highlight a card
# came from, so we can dedup at highlight granularity (not whole-book).
_SOURCE_ID_PROPERTY = "來源劃線ID"
# rich_text holding free concept tags (、-joined); multi_select for fixed categories.
_KEYWORD_PROPERTY = "Key Word"
_TAGS_PROPERTY = "Tags"
# 使用者勾選「要做概念圖」的 checkbox；只由 tools/make_card_infographic.py 建立。
_INFOGRAPHIC_PROPERTY = "做圖"

# 書頁看板用的欄位；只由 ensure_card_board_columns() 建立，不進一般同步的 schema。
_ROLE_PROPERTY = "角色"
_ROLE_OPTIONS = ("主軸", "支柱", "案例")
_ORDER_PROPERTY = "閱讀順序"
_RELATED_PROPERTY = "相關卡片"

# 回訪機制用的欄位。加工狀態刻意不叫「狀態」——審核年代那個已退役的 `狀態` 欄
# 語意完全不同（見 docs/NOTION_OUTPUT_IMPROVEMENTS.md），同名會混淆。
_STAGE_PROPERTY = "加工狀態"
_STAGE_UNPROCESSED = "🌱未加工"
_STAGE_NEEDS_FIX = "🔧待修正"   # 使用者標記：請 tools/revise_cards.py 重審
_STAGE_REWRITTEN = "🌿已重寫"
_STAGE_PERMANENT = "🌳永久筆記"
_STAGE_DISCARDED = "🗑️淘汰"    # 不要這張，但別刪：頁面留著，查重才不會讓它之後長回來
# 建立日期用 Notion 的 created_time 型別：值由 Notion 自己算，舊卡也立即有值。
_CREATED_PROPERTY = "建立日期"
_REVIEWED_PROPERTY = "上次回顧"

# sentinel: schema not yet fetched (distinct from "fetched, empty/unreadable").
_UNSET = object()


class ZettelkastenCardRepository:
    """Uploads Zettelkasten cards to the Notion 卡片盒 database.

    The `來源` relation targets the Books DB (Personal Reading List), not the
    Kobo highlights DB. Resolving it (reverse lookup → title match →
    auto-create) is delegated to ReadingListRepository; only if that fails too
    is the card left unlinked.
    """

    def __init__(
        self,
        token: str,
        database_id: str,
        books_database_id: Optional[str] = None,
        rate_limiter: Optional[NotionRateLimiter] = None,
        tag_categories: Optional[List[str]] = None,
        reading_list: Optional[ReadingListRepository] = None,
    ):
        self._database_id = database_id
        self._books_database_id = books_database_id
        self._client = Client(auth=token)
        self._rate_limiter = rate_limiter or NotionRateLimiter()
        # fixed Tags classification list (DI from settings); [] → don't seed/filter
        self._tag_categories = list(tag_categories or [])
        # cached card-DB property names; _UNSET until first fetched, None if unreadable
        self._schema_props = _UNSET
        # E1 auto-create-columns runs once per process
        self._schema_ensured = False
        # Books DB（Personal Reading List）的查找／自動建頁交給 ReadingListRepository；
        # 沒注入時自建一個，共用本 repo 的 client 與限速器。
        if reading_list is None and books_database_id:
            reading_list = ReadingListRepository(
                token=token,
                database_id=books_database_id,
                rate_limiter=self._rate_limiter,
                client=self._client,
            )
        self._reading_list = reading_list

    def upload_cards(
        self,
        cards: List[ZettelkastenCard],
        book_title: str,
        source_page_id: Optional[str] = None,
        percent_read: Optional[float] = None,
    ) -> int:
        if not cards:
            return 0

        self._ensure_schema()

        books_page_id = self._find_book_page(book_title, source_page_id, percent_read)
        if self._books_database_id and books_page_id is None:
            logger.warning(
                f"Books DB 找不到也建不了 '{book_title}'，卡片會建立但不會連結「來源」"
            )

        if books_page_id:
            done_ids, existing_count = self._existing_source_ids(books_page_id)
            # 已有卡片、但沒有任何來源劃線ID → 卡片盒尚未加該屬性，退回「整本略過」
            # 以免每次重跑都重複建立卡片。（E1 自動建欄後，此路徑僅在 schema 讀取失敗時觸發。）
            if existing_count > 0 and not done_ids:
                logger.info(
                    f"卡片盒已有 '{book_title}' 的卡片但無「{_SOURCE_ID_PROPERTY}」屬性，"
                    f"沿用整本略過（在卡片盒新增此 rich_text 屬性即可支援增量補卡）"
                )
                return 0
            pending = self._filter_new_cards(cards, done_ids)
        else:
            # E5: 無「來源」relation 可用 → 逐卡以「來源劃線ID」查重（單書 ≤ 16 張，成本可接受）
            pending = self._filter_new_cards_by_query(cards)

        skipped = len(cards) - len(pending)
        if skipped:
            logger.info(f"'{book_title}' 已有 {skipped} 張卡片，僅需上傳 {len(pending)} 張新卡")
        if not pending:
            logger.info(f"'{book_title}' 無新卡片需要上傳")
            return 0

        success_count = 0
        for i, card in enumerate(pending, 1):
            try:
                properties = self._build_properties(card, books_page_id)
                children = self._build_children(card)
                visuals = self._build_visuals(card)
                retry_with_backoff(
                    lambda p=properties, c=children, v=visuals: (
                        self._client.pages.create(
                            parent={"database_id": self._database_id},
                            properties=p,
                            children=c,
                            **v,
                        )
                    ),
                    self._rate_limiter,
                )
                success_count += 1
                logger.info(f"建立卡片 {i}/{len(pending)}: {card.title}")
            except Exception as e:
                logger.error(f"卡片 '{card.title}' 建立失敗: {e}")

        logger.info(f"卡片盒同步完成: {success_count}/{len(pending)}")
        return success_count

    def resolve_book_page(
        self,
        book_title: str,
        source_page_id: Optional[str] = None,
        percent_read: Optional[float] = None,
    ) -> Optional[str]:
        """Public entry for backfill tooling: Books-DB page id for a title,
        auto-creating the page when the book isn't listed yet."""
        return self._find_book_page(book_title, source_page_id, percent_read)

    def ensure_schema(self) -> None:
        """Public entry for backfill tooling: create the optional 卡片盒
        columns (加工狀態/建立日期/上次回顧/來源劃線ID) and seed Tags options
        if missing. Idempotent — safe to call even if a sync already has.

        Writes to the database schema, so callers must not invoke this from a
        read-only / dry-run path (see has_property for the read-only check).
        """
        self._ensure_schema()

    def has_property(self, prop_name: str) -> bool:
        """Public entry for backfill tooling: whether the 卡片盒 DB currently
        has a given property. Read-only (only triggers a schema fetch, never
        a write) — safe to call from a dry-run path.

        Mirrors _wants's fallback: True also when the schema couldn't be
        read, so callers don't second-guess a property that might exist.
        """
        return self._wants(prop_name)

    def list_book_cards(self, books_page_id: str) -> List[BookCard]:
        """Cards whose 來源 relation points at a Books-DB page (properties only),
        minus the ones the user marked 🗑️淘汰.

        Read-only; used by Reading List page completion to derive 書籍種類 and by
        card revision for the same-book context. Dedup must not use this: it has
        to keep seeing discarded cards (see `_existing_source_ids`).
        """
        try:
            return [self._to_book_card(p) for p in self._cards_linked_to(books_page_id)
                    if not self._is_discarded(p)]
        except Exception as e:
            logger.warning(f"讀取書頁 {books_page_id} 的卡片失敗: {e}")
            return []

    def ensure_infographic_column(self) -> bool:
        """Create the 做圖 checkbox column if the 卡片盒 lacks it; True only when
        this call created it.

        Deliberately not part of `_ensure_schema`: that runs on every sync, and
        this column only matters to tools/make_card_infographic.py. When the
        schema can't be read we don't write blind (returns False).
        """
        known = self._known_properties()
        if known is None or _INFOGRAPHIC_PROPERTY in known:
            return False
        retry_with_backoff(
            lambda: self._client.databases.update(
                database_id=self._database_id,
                properties={_INFOGRAPHIC_PROPERTY: {"checkbox": {}}},
            ),
            self._rate_limiter,
        )
        self._schema_props = self._fetch_property_names()
        logger.info(f"卡片盒補上「{_INFOGRAPHIC_PROPERTY}」勾選欄")
        return True

    def list_cards_marked_for_infographic(self) -> List[MarkedCard]:
        """Cards whose 做圖 box is ticked. Read-only.

        A 卡片盒 without the column has nothing marked (returns []) — querying a
        property that does not exist is a 400. When the schema can't be read we
        just try the query. API failures propagate.
        """
        known = self._known_properties()
        if known is not None and _INFOGRAPHIC_PROPERTY not in known:
            logger.info(f"卡片盒沒有「{_INFOGRAPHIC_PROPERTY}」欄，視為沒有勾選的卡")
            return []
        pages = self._query_all(
            {"property": _INFOGRAPHIC_PROPERTY, "checkbox": {"equals": True}}
        )
        return [
            MarkedCard(
                page_id=page.get("id", ""),
                title=self._plain_title(page),
                source_id=self._read_source_id_property(page),
            )
            for page in pages
        ]

    def ensure_card_board_columns(self) -> List[str]:
        """Create whichever of 角色/閱讀順序/相關卡片 the 卡片盒 lacks; returns the
        names created by this call.

        Like `ensure_infographic_column`, deliberately not part of
        `_ensure_schema`: only the book-board flow needs these. When the schema
        can't be read we don't write blind (returns []).
        """
        known = self._known_properties()
        if known is None:
            return []
        wanted = {
            _ROLE_PROPERTY: {"select": {"options": [{"name": n} for n in _ROLE_OPTIONS]}},
            _ORDER_PROPERTY: {"number": {}},
            # 單向關聯：只會建出這一欄（雙向的 dual_property 會多生一個反向欄）。
            _RELATED_PROPERTY: {"relation": {
                "database_id": self._database_id,
                "type": "single_property",
                "single_property": {},
            }},
        }
        missing = {name: body for name, body in wanted.items() if name not in known}
        if not missing:
            return []
        retry_with_backoff(
            lambda: self._client.databases.update(
                database_id=self._database_id, properties=missing,
            ),
            self._rate_limiter,
        )
        self._schema_props = self._fetch_property_names()
        logger.info(f"卡片盒補上看板欄位：{'、'.join(missing)}")
        return list(missing)

    def list_board_cards(self) -> List[BoardCard]:
        """Every titled card with its board fields (properties only), minus the
        ones the user marked 🗑️淘汰.

        Columns the DB lacks read as blank. API failures propagate on purpose:
        the caller must not mistake a failed read for "no cards".
        """
        pages = self._query_all({"property": "標題", "title": {"is_not_empty": True}})
        return [self._to_board_card(page) for page in pages if not self._is_discarded(page)]

    def card_text(self, page_id: str) -> str:
        """Top-level paragraph text of a card page, space-joined. One page of
        blocks is enough for a card. API failures propagate."""
        result = retry_with_backoff(
            lambda: self._client.blocks.children.list(block_id=page_id, page_size=100),
            self._rate_limiter,
        ) or {}
        texts = []
        for block in result.get("results", []):
            if block.get("type") != "paragraph":
                continue
            rich = (block.get("paragraph") or {}).get("rich_text") or []
            text = "".join(p.get("plain_text", "") for p in rich).strip()
            if text:
                texts.append(text)
        return " ".join(texts)

    def list_cards_marked_for_revision(self) -> List[BoardCard]:
        """Cards the user marked 🔧待修正. Read-only.

        A 卡片盒 without the column has nothing marked (returns []) — querying a
        property that does not exist is a 400. API failures propagate.
        """
        known = self._known_properties()
        if known is not None and _STAGE_PROPERTY not in known:
            logger.info(f"卡片盒沒有「{_STAGE_PROPERTY}」欄，視為沒有標記的卡")
            return []
        pages = self._query_all(
            {"property": _STAGE_PROPERTY, "select": {"equals": _STAGE_NEEDS_FIX}}
        )
        return [self._to_board_card(page) for page in pages]

    def read_card_blocks(self, page_id: str) -> List[CardBlock]:
        """A card page in reading order, nested blocks flattened in place.

        Unlike `card_text` this keeps every block type, because hand-edited cards
        use lists and quotes. The old 📖 callout is metadata, not content, and an
        earlier review result is not read into. One page of blocks per level is
        enough for a card. API failures propagate.
        """
        blocks: List[CardBlock] = []
        result = retry_with_backoff(
            lambda: self._client.blocks.children.list(block_id=page_id, page_size=100),
            self._rate_limiter,
        ) or {}
        for block in result.get("results", []):
            if is_chapter_callout(block):
                continue
            kind = block.get("type", "")
            rich = (block.get(kind) or {}).get("rich_text") or []
            text = "".join(p.get("plain_text", "") for p in rich)
            blocks.append(CardBlock(kind, text))
            if block.get("has_children") and not is_result_heading(kind, text.strip()):
                blocks.extend(self.read_card_blocks(block.get("id", "")))
        return blocks

    def append_revision_result(self, page_id: str, heading: str, lines: List[str]) -> None:
        """Append one collapsed review result to the end of a card page. The
        card's own text is never touched. API failures propagate."""
        toggle = {
            "object": "block",
            "type": "toggle",
            "toggle": {
                "rich_text": split_rich_text(heading),
                "children": [
                    {
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {"rich_text": split_rich_text(line)},
                    }
                    for line in lines
                ],
            },
        }
        retry_with_backoff(
            lambda: self._client.blocks.children.append(block_id=page_id, children=[toggle]),
            self._rate_limiter,
        )

    def book_title(self, book_page_id: str) -> str:
        """Title of a Books-DB page. API failures propagate."""
        page = retry_with_backoff(
            lambda: self._client.pages.retrieve(page_id=book_page_id),
            self._rate_limiter,
        ) or {}
        return ReadingListRepository.page_title(page)

    def list_chapter_callouts(self) -> List[Tuple[str, str, str]]:
        """(card title, block id, text) of every top-level 📖 chapter callout in
        the card box. One page of blocks per card is enough. API failures
        propagate on purpose: a failed read must never look like "nothing to
        clean"."""
        found: List[Tuple[str, str, str]] = []
        for page in self._query_all({"property": "標題", "title": {"is_not_empty": True}}):
            page_id = page.get("id", "")
            result = retry_with_backoff(
                lambda pid=page_id: self._client.blocks.children.list(
                    block_id=pid, page_size=100
                ),
                self._rate_limiter,
            ) or {}
            for block in result.get("results", []):
                if not is_chapter_callout(block):
                    continue
                rich = (block.get("callout") or {}).get("rich_text") or []
                text = "".join(p.get("plain_text", "") for p in rich).strip()
                found.append((self._plain_title(page), block.get("id", ""), text))
        return found

    def delete_block(self, block_id: str) -> None:
        """Archive one block. API failures propagate."""
        retry_with_backoff(
            lambda: self._client.blocks.delete(block_id=block_id),
            self._rate_limiter,
        )

    def update_board_fields(self, update: CardUpdate) -> None:
        """Write the non-None board fields of one card in a single call;
        nothing to write → no API call. API failures propagate."""
        props: dict = {}
        if update.role is not None:
            props[_ROLE_PROPERTY] = {"select": {"name": update.role}}
        if update.reading_order is not None:
            props[_ORDER_PROPERTY] = {"number": update.reading_order}
        if update.related_ids is not None:
            props[_RELATED_PROPERTY] = {"relation": [{"id": i} for i in update.related_ids]}
        if not props:
            return
        retry_with_backoff(
            lambda: self._client.pages.update(page_id=update.page_id, properties=props),
            self._rate_limiter,
        )

    @classmethod
    def _to_board_card(cls, page: dict) -> BoardCard:
        props = (page or {}).get("properties") or {}
        sources = (props.get("來源") or {}).get("relation") or []
        related = props.get(_RELATED_PROPERTY) or {}
        return BoardCard(
            page_id=page.get("id", ""),
            book_page_id=(sources[0].get("id", "") if sources else ""),
            title=cls._plain_title(page),
            source_id=cls._read_source_id_property(page),
            created_time=page.get("created_time", ""),
            role=((props.get(_ROLE_PROPERTY) or {}).get("select") or {}).get("name", ""),
            reading_order=(props.get(_ORDER_PROPERTY) or {}).get("number"),
            related_ids=tuple(r.get("id", "") for r in related.get("relation") or []),
            related_complete=not related.get("has_more"),
        )

    @staticmethod
    def _is_discarded(page: dict) -> bool:
        stage = ((page or {}).get("properties") or {}).get(_STAGE_PROPERTY) or {}
        return (stage.get("select") or {}).get("name") == _STAGE_DISCARDED

    @staticmethod
    def _plain_title(page: dict) -> str:
        prop = ((page or {}).get("properties") or {}).get("標題") or {}
        return "".join(p.get("plain_text", "") for p in prop.get("title") or []).strip()

    @staticmethod
    def _to_book_card(page: dict) -> BookCard:
        props = (page or {}).get("properties") or {}

        def _plain(prop_name: str, kind: str) -> str:
            parts = (props.get(prop_name) or {}).get(kind) or []
            return "".join(p.get("plain_text", "") for p in parts).strip()

        tags = [
            o.get("name", "")
            for o in (props.get(_TAGS_PROPERTY) or {}).get("multi_select") or []
            if o.get("name")
        ]
        keywords = [
            k.strip() for k in re.split(r"[、・]", _plain(_KEYWORD_PROPERTY, "rich_text"))
            if k.strip()
        ]
        return BookCard(
            page_id=page.get("id", ""),
            title=_plain("標題", "title"),
            tags=tags,
            keywords=keywords,
        )

    # ----- Internals -----

    def _ensure_schema(self) -> None:
        """E1: create the optional 卡片盒 columns / seed Tags options if missing.

        Runs once per process. If the schema can't be read we leave the DB as-is
        (write-all fallback in _wants stays in effect).
        """
        if self._schema_ensured:
            return
        self._schema_ensured = True

        try:
            db = retry_with_backoff(
                lambda: self._client.databases.retrieve(self._database_id),
                self._rate_limiter,
            ) or {}
        except Exception as e:
            logger.warning(f"讀取卡片盒 schema 失敗，跳過自動建欄: {e}")
            return

        existing = db.get("properties") or {}
        # prime the _wants() cache with the freshly-read names
        self._schema_props = set(existing.keys())

        to_add: dict = {}
        if _SOURCE_ID_PROPERTY not in existing:
            to_add[_SOURCE_ID_PROPERTY] = {"rich_text": {}}

        tags_update = self._tags_options_update(existing.get(_TAGS_PROPERTY))
        if tags_update is not None:
            to_add[_TAGS_PROPERTY] = tags_update

        to_add.update(self._schema_additions(existing))

        if not to_add:
            return
        try:
            retry_with_backoff(
                lambda: self._client.databases.update(
                    database_id=self._database_id, properties=to_add
                ),
                self._rate_limiter,
            )
            logger.info(f"卡片盒補上缺失欄位/選項: {list(to_add.keys())}")
            # refresh cache so _wants() sees the new columns within this run
            self._schema_props = self._fetch_property_names()
        except Exception as e:
            logger.warning(f"卡片盒 schema 自動建欄失敗: {e}")

    def _tags_options_update(self, tags_prop: Optional[dict]) -> Optional[dict]:
        """E3: multi_select update body that adds missing category options to Tags.

        Returns None when nothing needs adding (or Tags is absent / not a
        multi_select). Existing options are preserved (Notion merges by name).
        """
        if not self._tag_categories:
            return None
        if not tags_prop or tags_prop.get("type") != "multi_select":
            return None
        current = {
            o.get("name")
            for o in (tags_prop.get("multi_select") or {}).get("options", [])
        }
        missing = [c for c in self._tag_categories if c not in current]
        if not missing:
            return None
        merged = [{"name": n} for n in current if n] + [{"name": c} for c in missing]
        return {"multi_select": {"options": merged}}

    @staticmethod
    def _schema_additions(existing: dict) -> dict:
        """回訪欄位中，卡片盒還缺的那些的 databases.update body（純函式）。"""
        to_add: dict = {}
        if _STAGE_PROPERTY not in (existing or {}):
            to_add[_STAGE_PROPERTY] = {
                "select": {
                    "options": [
                        {"name": _STAGE_UNPROCESSED},
                        {"name": _STAGE_NEEDS_FIX},
                        {"name": _STAGE_REWRITTEN},
                        {"name": _STAGE_PERMANENT},
                        {"name": _STAGE_DISCARDED},
                    ]
                }
            }
        if _CREATED_PROPERTY not in (existing or {}):
            to_add[_CREATED_PROPERTY] = {"created_time": {}}
        if _REVIEWED_PROPERTY not in (existing or {}):
            to_add[_REVIEWED_PROPERTY] = {"date": {}}
        return to_add

    @staticmethod
    def _build_visuals(card: ZettelkastenCard) -> dict:
        """pages.create 的 icon / cover kwargs。

        cover 永遠有值（無分類也有預設色）；icon 為空時整個 key 不送 ——
        Notion 收到 icon=None 會拒收整張卡。
        """
        visuals: dict = {
            "cover": {
                "type": "external",
                "external": {
                    "url": cover_url_for(getattr(card, "categories", None))
                },
            }
        }
        icon = (getattr(card, "icon", "") or "").strip()
        if icon:
            visuals["icon"] = {"type": "emoji", "emoji": icon}
        return visuals

    def _find_book_page(
        self,
        book_title: str,
        source_page_id: Optional[str] = None,
        percent_read: Optional[float] = None,
    ) -> Optional[str]:
        """E4: Books-DB page for a card's 來源 relation — reverse lookup → title
        match → auto-create, implemented in ReadingListRepository."""
        if self._reading_list is None:
            return None
        return self._reading_list.resolve_or_create(
            book_title, source_page_id, percent_read
        )

    def _cards_linked_to(self, books_page_id: str) -> Iterator[dict]:
        """Every 卡片盒 page whose 來源 relation contains `books_page_id`, all
        pages of results. Raises on API failure — callers decide how to degrade.
        """
        yield from self._query_all(
            {"property": "來源", "relation": {"contains": books_page_id}}
        )

    def _query_all(self, filter_: dict) -> Iterator[dict]:
        """Every 卡片盒 page matching `filter_`, all pages of results.
        Raises on API failure — callers decide how to degrade."""
        cursor: Optional[str] = None
        while True:
            kwargs = {
                "database_id": self._database_id,
                "filter": filter_,
                "page_size": 100,
            }
            if cursor:
                kwargs["start_cursor"] = cursor
            result = retry_with_backoff(
                lambda k=kwargs: self._client.databases.query(**k),
                self._rate_limiter,
            ) or {}
            yield from result.get("results", [])
            if not result.get("has_more"):
                break
            cursor = result.get("next_cursor")

    def _existing_source_ids(
        self, books_page_id: Optional[str]
    ) -> Tuple[Set[str], int]:
        """Collect the source-highlight IDs already recorded for this book.

        Returns (set_of_source_ids, total_existing_cards). Paginates through all
        cards whose 來源 relation points at this book so a partially-failed prior
        run can be resumed rather than skipped wholesale.
        """
        if not books_page_id:
            return set(), 0

        ids: Set[str] = set()
        total = 0
        try:
            for page in self._cards_linked_to(books_page_id):
                total += 1
                sid = self._read_source_id_property(page)
                if sid:
                    ids.add(sid)
        except Exception as e:
            logger.warning(f"卡片盒去重查詢失敗 ({books_page_id}): {e}")
            return set(), 0
        return ids, total

    @staticmethod
    def _read_source_id_property(page: dict) -> str:
        props = (page or {}).get("properties", {})
        prop = props.get(_SOURCE_ID_PROPERTY) or {}
        rich = prop.get("rich_text") or []
        if rich:
            first = rich[0] or {}
            return (first.get("plain_text")
                    or (first.get("text") or {}).get("content")
                    or "").strip()
        return ""

    @staticmethod
    def _card_source_id(card: ZettelkastenCard) -> str:
        """Stable id for the source highlight a card came from (see card_source_id)."""
        return card_source_id(card)

    @classmethod
    def _filter_new_cards(
        cls, cards: List[ZettelkastenCard], done_ids: Set[str]
    ) -> List[ZettelkastenCard]:
        """Cards whose source highlight has no card yet (also dedups within batch)."""
        seen = set(done_ids)
        pending: List[ZettelkastenCard] = []
        for card in cards:
            sid = cls._card_source_id(card)
            if sid in seen:
                continue
            seen.add(sid)
            pending.append(card)
        return pending

    def _filter_new_cards_by_query(
        self, cards: List[ZettelkastenCard]
    ) -> List[ZettelkastenCard]:
        """E5: dedup when no 來源 relation — query each source id against the DB.

        Falls back to within-batch dedup only if the DB has no 來源劃線ID column
        (then we can't check prior runs and just avoid re-creating within a batch).
        """
        if not self._wants(_SOURCE_ID_PROPERTY):
            return self._filter_new_cards(cards, set())

        seen: Set[str] = set()
        pending: List[ZettelkastenCard] = []
        for card in cards:
            sid = self._card_source_id(card)
            if sid in seen:
                continue
            seen.add(sid)
            if self._source_id_exists(sid):
                continue
            pending.append(card)
        return pending

    def _source_id_exists(self, sid: str) -> bool:
        try:
            result = retry_with_backoff(
                lambda: self._client.databases.query(
                    database_id=self._database_id,
                    filter={
                        "property": _SOURCE_ID_PROPERTY,
                        "rich_text": {"equals": sid},
                    },
                    page_size=1,
                ),
                self._rate_limiter,
            ) or {}
            return bool(result.get("results"))
        except Exception as e:
            # on error, don't block the upload (better a possible dup than a miss)
            logger.warning(f"來源劃線ID 去重查詢失敗 ({sid}): {e}")
            return False

    def _build_properties(self, card: ZettelkastenCard,
                          books_page_id: Optional[str]) -> dict:
        # 標題 (title) is mandatory; everything else is optional and only written
        # if the DB actually has that property (see _wants), so a card box that
        # hasn't added the new columns yet still uploads instead of erroring.
        props: dict = {
            "標題": {"title": [{"text": {"content": card.title[:_RICH_TEXT_LIMIT]}}]},
        }
        if self._wants(_SOURCE_ID_PROPERTY):
            props[_SOURCE_ID_PROPERTY] = {
                "rich_text": [{"text": {"content": self._card_source_id(card)}}]
            }
        # E2: free concept tags → Key Word rich_text, joined by 、
        keyword = "、".join(t for t in (getattr(card, "tags", None) or []) if t)
        if keyword and self._wants(_KEYWORD_PROPERTY):
            props[_KEYWORD_PROPERTY] = {
                "rich_text": [{"text": {"content": keyword[:_RICH_TEXT_LIMIT]}}]
            }
        # E3: fixed-category classification → Tags multi_select
        categories = self._allowed_categories(card)
        if categories and self._wants(_TAGS_PROPERTY):
            props[_TAGS_PROPERTY] = {
                "multi_select": [{"name": c} for c in categories]
            }
        if self._wants(_STAGE_PROPERTY):
            props[_STAGE_PROPERTY] = {"select": {"name": _STAGE_UNPROCESSED}}
        if books_page_id and self._wants("來源"):
            props["來源"] = {"relation": [{"id": books_page_id}]}
        return props

    def _wants(self, prop_name: str) -> bool:
        """Whether to write a property: yes if the DB has it, or if the schema
        couldn't be read (then we don't second-guess and write as before)."""
        known = self._known_properties()
        return known is None or prop_name in known

    def _known_properties(self) -> Optional[Set[str]]:
        if self._schema_props is _UNSET:
            self._schema_props = self._fetch_property_names()
        return self._schema_props

    def _fetch_property_names(self) -> Optional[Set[str]]:
        try:
            db = retry_with_backoff(
                lambda: self._client.databases.retrieve(self._database_id),
                self._rate_limiter,
            ) or {}
            return set((db.get("properties") or {}).keys())
        except Exception as e:
            logger.warning(f"讀取卡片盒 schema 失敗，將照舊寫入全部屬性: {e}")
            return None

    def _allowed_categories(self, card: ZettelkastenCard) -> List[str]:
        """Card categories to write to Tags, filtered to the allowed list.

        When the repo has a configured category list, values outside it are
        dropped (Notion multi_select stays clean); when it has none, categories
        pass through de-duped. Commas are stripped (forbidden in option names).
        """
        allowed = set(self._tag_categories) if self._tag_categories else None
        out: List[str] = []
        seen: Set[str] = set()
        for cat in getattr(card, "categories", None) or []:
            name = (cat or "").replace(",", "").replace("，", "").strip()[:100]
            if not name or name in seen:
                continue
            if allowed is not None and name not in allowed:
                continue
            seen.add(name)
            out.append(name)
        return out

    def _build_children(self, card: ZettelkastenCard) -> List[dict]:
        blocks: List[dict] = []

        if card.content:
            blocks.append(_paragraph(card.content[:_RICH_TEXT_LIMIT]))

        if card.source_highlight:
            blocks.append({
                "object": "block",
                "type": "quote",
                "quote": {
                    "rich_text": [{"type": "text", "text": {
                        "content": card.source_highlight[:_RICH_TEXT_LIMIT]
                    }}],
                },
            })

        return blocks


def is_chapter_callout(block: dict) -> bool:
    """True for the 📖 chapter/progress callout old cards carry (icon emoji 📖).

    A callout with children never matches: sync only ever wrote childless ones,
    so one with children was hand-edited, and deleting it would archive the
    nested content too."""
    if (block or {}).get("type") != "callout" or block.get("has_children"):
        return False
    icon = (block.get("callout") or {}).get("icon") or {}
    return icon.get("type") == "emoji" and icon.get("emoji") == "📖"


def _paragraph(text: str) -> dict:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {
            "rich_text": [{"type": "text", "text": {"content": text}}],
        },
    }
