"""retry_with_backoff 的暫時性網路錯誤重試。

2026-07-28 實跑事故：api.notion.com 的 DNS 解析失敗約兩秒（getaddrinfo failed），
期間還夾雜 `Server disconnected without sending a response.`。這兩種都不是
`APIResponseError`，直接穿過原本只認 409/429/404 的 except，5 本書當場判死、
不重試。本檔鎖住「暫時性傳輸錯誤要退避重試」這個行為。
"""
import unittest
from unittest.mock import patch

import httpx
from notion_client.errors import APIResponseError, RequestTimeoutError

from src.infrastructure.notion.retry_policy import retry_with_backoff


class _NoWaitLimiter:
    """retry_with_backoff 只需要 .wait()；這裡不真的睡。"""

    def __init__(self):
        self.waits = 0

    def wait(self):
        self.waits += 1


# Notion 實際回傳的錯誤訊息——都不含狀態碼數字。測試必須用真的訊息：舊測試自己在
# 訊息裡塞數字，才讓「用字串找 429」的 bug 一直沒被抓到。
_RATE_LIMITED = "You have been rate limited. Please try again later."
_CONFLICT = "Conflict occurred while saving. Please try again."
_NOT_FOUND = (
    "Could not find database with ID: 11111111-2222-3333-4444-555555555555. "
    "Make sure the relevant pages and databases are shared with your integration."
)


def _api_error(status: int, message: str = "something went wrong", headers=None) -> APIResponseError:
    """造一個 Notion API 錯誤；狀態碼只在 `.status`，不在訊息裡。"""
    response = httpx.Response(
        status,
        headers=headers,
        request=httpx.Request("POST", "https://api.notion.com/v1/pages"),
    )
    return APIResponseError(response, message, "error")


class RetryTransientNetworkErrorTest(unittest.TestCase):
    """事故重現：連線類錯誤必須重試，而不是第一次就放棄。"""

    def setUp(self):
        # 這些測試只驗證重試次數與最終結果，不需要真的等退避時間。
        patcher = patch("src.infrastructure.notion.retry_policy.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.limiter = _NoWaitLimiter()

    def test_connect_error_then_success(self):
        """DNS 掛掉兩次後恢復 → 應該拿到結果，而不是拋錯。"""
        calls = []

        def fn():
            calls.append(1)
            if len(calls) < 3:
                raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")
            return "ok"

        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")
        self.assertEqual(len(calls), 3)

    def test_remote_protocol_error_then_success(self):
        """`Server disconnected without sending a response.` 同樣要重試。"""
        calls = []

        def fn():
            calls.append(1)
            if len(calls) < 2:
                raise httpx.RemoteProtocolError(
                    "Server disconnected without sending a response."
                )
            return "ok"

        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")
        self.assertEqual(len(calls), 2)

    def test_persistent_connect_error_eventually_raises(self):
        """網路真的斷了就該在耗盡重試後拋出，不能無限重試或吞掉錯誤。"""

        def fn():
            raise httpx.ConnectError("[Errno 11001] getaddrinfo failed")

        with self.assertRaises(httpx.ConnectError):
            retry_with_backoff(fn, self.limiter, max_retries=3)

    def test_backoff_is_exponential(self):
        """退避要拉開，避免 DNS 還沒恢復就把重試打光。"""

        def fn():
            raise httpx.ConnectError("boom")

        with self.assertRaises(httpx.ConnectError):
            retry_with_backoff(fn, self.limiter, max_retries=3, base_delay=1.0)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [1.0, 2.0])


class RetryApiErrorTest(unittest.TestCase):
    """2027-01-01 事故：兩支工具同時跑時被限流，12 本書第 1 次就判死、完全沒重試。"""

    def setUp(self):
        patcher = patch("src.infrastructure.notion.retry_policy.time.sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)
        self.limiter = _NoWaitLimiter()

    def _fail_once_with(self, error):
        calls = []

        def fn():
            calls.append(1)
            if len(calls) == 1:
                raise error
            return "ok"

        return fn

    def _slept(self):
        return [c.args[0] for c in self.sleep.call_args_list]

    def test_rate_limited_then_success(self):
        fn = self._fail_once_with(_api_error(429, _RATE_LIMITED))
        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")

    def test_rate_limit_waits_as_long_as_notion_asks(self):
        """Retry-After 比自己的退避長時聽 Notion 的，否則重試只是繼續撞牆。"""
        fn = self._fail_once_with(_api_error(429, _RATE_LIMITED, {"Retry-After": "17"}))
        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")
        self.assertEqual(self._slept(), [17.0])

    def test_unreadable_retry_after_falls_back_to_own_backoff(self):
        fn = self._fail_once_with(_api_error(429, _RATE_LIMITED, {"Retry-After": "soon"}))
        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")
        self.assertEqual(self._slept(), [2.0])

    def test_persistent_rate_limit_raises_notion_error(self):
        """耗盡後要拋出 Notion 的錯誤本身，也不在最後一次失敗後白等。"""

        def fn():
            raise _api_error(429, _RATE_LIMITED)

        with self.assertRaises(APIResponseError):
            retry_with_backoff(fn, self.limiter, max_retries=3)
        self.assertEqual(len(self._slept()), 2)

    def test_conflict_then_success(self):
        fn = self._fail_once_with(_api_error(409, _CONFLICT))
        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")

    def test_not_found_then_success(self):
        fn = self._fail_once_with(_api_error(404, _NOT_FOUND))
        self.assertEqual(retry_with_backoff(fn, self.limiter), "ok")


class NonTransientErrorTest(unittest.TestCase):
    """回歸防線：既有的不可重試路徑不能因為新增 except 而被改寫。"""

    def setUp(self):
        patcher = patch("src.infrastructure.notion.retry_policy.time.sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.limiter = _NoWaitLimiter()

    def test_400_raises_immediately(self):
        """400 是我們自己送錯資料，重試沒有意義。"""
        calls = []

        def fn():
            calls.append(1)
            raise _api_error(400)

        with self.assertRaises(APIResponseError):
            retry_with_backoff(fn, self.limiter)
        self.assertEqual(len(calls), 1)

    def test_400_mentioning_an_id_with_429_is_not_retried(self):
        """頁面 ID 剛好含 429 不代表被限流。"""
        calls = []

        def fn():
            calls.append(1)
            raise _api_error(400, "page 34af4298-6b35-81e3-818f-d4dbcaa807f9 is archived")

        with self.assertRaises(APIResponseError):
            retry_with_backoff(fn, self.limiter)
        self.assertEqual(len(calls), 1)

    def test_local_protocol_error_is_not_retried(self):
        """LocalProtocolError 是我們這端組錯請求，重試也不會變好。"""
        calls = []

        def fn():
            calls.append(1)
            raise httpx.LocalProtocolError("bad request built locally")

        with self.assertRaises(httpx.LocalProtocolError):
            retry_with_backoff(fn, self.limiter)
        self.assertEqual(len(calls), 1)


class TestNonIdempotentCalls(unittest.TestCase):
    """新增類的寫入：Notion 可能已經存下來、只是回覆遺失，重送會多一份。"""

    def _run(self, *errors):
        calls = []

        def fn():
            calls.append(1)
            if len(calls) <= len(errors):
                raise errors[len(calls) - 1]
            return "ok"

        with patch("src.infrastructure.notion.retry_policy.time.sleep"):
            try:
                result = retry_with_backoff(fn, _NoWaitLimiter(), idempotent=False)
            except Exception as e:  # noqa: BLE001 — 測試要看是哪一個錯誤
                result = e
        return result, len(calls)

    def test_lost_reply_is_not_resent(self):
        for error in (httpx.ReadTimeout("t"), httpx.ReadError("r"),
                      httpx.RemoteProtocolError("d"), RequestTimeoutError()):
            result, calls = self._run(error)
            self.assertIs(result, error)
            self.assertEqual(calls, 1)

    def test_request_that_never_left_is_resent(self):
        for error in (httpx.ConnectError("dns"), httpx.ConnectTimeout("c"),
                      httpx.PoolTimeout("p")):
            self.assertEqual(self._run(error), ("ok", 2))

    def test_rejected_request_is_resent(self):
        """限流與衝突是 Notion 明確拒絕，沒有存下任何東西。"""
        for error in (_api_error(429, _RATE_LIMITED), _api_error(409, _CONFLICT)):
            self.assertEqual(self._run(error), ("ok", 2))


if __name__ == "__main__":
    unittest.main()
