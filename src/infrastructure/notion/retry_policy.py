"""Retry helper for Notion API — handles 409/429 plus transient network errors."""
import logging
import time
from typing import Callable, TypeVar

import httpx
from notion_client.errors import APIResponseError, RequestTimeoutError

from .rate_limiter import NotionRateLimiter

logger = logging.getLogger(__name__)

T = TypeVar('T')

# 連不上／連到一半斷掉的暫時性錯誤。這些不是 APIResponseError（連 HTTP 回應都沒
# 拿到），2026-07-28 實跑時一段兩秒的 DNS 中斷就這樣讓 5 本書直接失敗。
# 刻意不含 LocalProtocolError / UnsupportedProtocol — 那是我們這端請求組錯，重試
# 只會用同樣的錯誤再撞三次。
_TRANSIENT_NETWORK_ERRORS = (
    httpx.NetworkError,        # ConnectError（含 DNS getaddrinfo 失敗）、ReadError…
    httpx.TimeoutException,    # ConnectTimeout / ReadTimeout / PoolTimeout
    httpx.RemoteProtocolError,  # Server disconnected without sending a response.
    httpx.ProxyError,
    RequestTimeoutError,       # notion_client 自己包的 timeout
)

# 其中只有這些能確定請求還沒送達。其他的（讀取逾時、斷線）Notion 可能已經存下來、
# 只是回覆遺失：重送「新增」類的寫入會多一份。
_REQUEST_NOT_SENT_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)

_RETRYABLE_STATUSES = {
    404: "資料來源暫時無法解析",
    409: "衝突",
    429: "限流",
}


def _retry_after_seconds(error: APIResponseError) -> float:
    """Seconds Notion asks us to wait on a 429; 0 when absent or unreadable."""
    try:
        return float(error.headers.get("Retry-After", 0))
    except ValueError:
        return 0.0


def retry_with_backoff(
    fn: Callable[[], T],
    rate_limiter: NotionRateLimiter,
    max_retries: int = 3,
    base_delay: float = 1.0,
    idempotent: bool = True,
) -> T:
    """Run `fn` respecting the rate limiter, retrying 409/429/網路中斷 with backoff.

    `idempotent=False` 給「新增」類的寫入（append、建頁）：回覆遺失時不重送，直接拋出。"""
    delay = base_delay
    for attempt in range(max_retries):
        try:
            rate_limiter.wait()
            return fn()
        except _TRANSIENT_NETWORK_ERRORS as e:
            if not idempotent and not isinstance(e, _REQUEST_NOT_SENT_ERRORS):
                logger.error(f"寫入的回覆遺失，不重送以免重複（{type(e).__name__}: {e}）")
                raise
            if attempt < max_retries - 1:
                logger.warning(
                    f"網路暫時性錯誤（{type(e).__name__}: {e}），"
                    f"第 {attempt + 1} 次重試，等待 {delay}s"
                )
                time.sleep(delay)
                delay *= 2
            else:
                logger.error(f"網路錯誤，重試 {max_retries} 次仍失敗: {e}")
                raise
        except APIResponseError as e:
            # 看 e.status，不要在訊息裡找數字：Notion 的訊息不含狀態碼（限流是
            # "You have been rate limited…"），而訊息裡的頁面 ID 可能剛好含 "429"。
            if e.status not in _RETRYABLE_STATUSES or attempt == max_retries - 1:
                logger.error(f"Notion API 錯誤 {e.status} ({attempt + 1}/{max_retries}): {e}")
                raise
            wait = max(delay * 2, _retry_after_seconds(e)) if e.status == 429 else delay
            logger.warning(
                f"Notion {e.status}（{_RETRYABLE_STATUSES[e.status]}），"
                f"第 {attempt + 1} 次重試，等待 {wait}s"
            )
            time.sleep(wait)
            delay *= 2
    raise RuntimeError(f"重試 {max_retries} 次仍失敗")
