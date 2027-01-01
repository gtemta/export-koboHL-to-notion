"""本機的閱讀紀錄是不是比 Notion 上的舊（純函式）。

兩台電腦各有一份 KoboReader.sqlite 時，在書庫較舊的那台同步，會把 Notion 上已讀完的書改回 0%。
"""
from datetime import datetime, timezone
from typing import Optional


def is_older_reading_record(local: Optional[str], notion: Optional[str]) -> bool:
    """`local`（Kobo 的 DateLastRead）是否早於 `notion`（LastReadDate）。

    Notion 沒有日期 → False（沒有東西可保護）；本機沒有日期但 Notion 有 → True（這份書庫還沒讀過）。
    日期看不懂時回 False，維持原本的「照常更新」。Notion 會捨去秒數，所以同一分鐘不會被判成較舊。"""
    if not notion:
        return False
    if not local:
        return True
    local_time, notion_time = _parse(str(local)), _parse(str(notion))
    if local_time is None or notion_time is None:
        return False
    return local_time < notion_time


def _parse(value: str) -> Optional[datetime]:
    # Python 3.8 的 fromisoformat 不認得 "Z"
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    # Kobo 有時不寫時區，實際上是 UTC
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
