"""HTTP 存取：重試、節流、編碼判斷。測試時可換成假的 client。"""
from __future__ import annotations

import json
import logging
import time
from urllib.parse import quote

import requests

log = logging.getLogger(__name__)

USER_AGENT = "ur-directory/1.0 (+https://github.com/Chienfu168/ur-directory)"


class FetchError(RuntimeError):
    pass


def decode_bytes(data: bytes, encoding: str | None = None) -> str:
    """依指定或自動判斷（UTF-8 → cp950）解碼。"""
    if encoding and encoding != "auto":
        return data.decode(encoding, errors="replace").lstrip("﻿")
    for enc in ("utf-8-sig", "cp950"):
        try:
            return data.decode(enc).lstrip("﻿")
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace").lstrip("﻿")


def build_query(params: dict[str, str | int]) -> str:
    """GCIS 的參數名有 $，值要完整編碼（空白→%20）。"""
    return "&".join(f"{k}={quote(str(v), safe='')}" for k, v in params.items())


class HttpClient:
    def __init__(self, throttle: float = 0.0, timeout: int = 90, retries: int = 4):
        self.throttle = throttle
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last = 0.0

    def _wait(self):
        if self.throttle:
            gap = time.monotonic() - self._last
            if gap < self.throttle:
                time.sleep(self.throttle - gap)
        self._last = time.monotonic()

    def get_bytes(self, url: str, params: dict | None = None) -> bytes:
        full = f"{url}{'&' if '?' in url else '?'}{build_query(params)}" if params else url
        err: Exception | None = None
        for attempt in range(self.retries):
            self._wait()
            try:
                r = self.session.get(full, timeout=self.timeout)
                if r.status_code >= 500 or r.status_code == 429:
                    raise FetchError(f"HTTP {r.status_code}")
                r.raise_for_status()
                return r.content
            except (requests.RequestException, FetchError) as e:
                err = e
                wait = 2 ** attempt
                log.warning("連線失敗（第 %d 次）%s：%s，%d 秒後重試", attempt + 1, url, e, wait)
                time.sleep(wait)
        raise FetchError(f"無法取得 {url}：{err}")

    def get_json(self, url: str, params: dict | None = None):
        """GCIS：無資料回空字串→[]；回 HTML（系統忙碌、未授權）時重試後報錯。"""
        err = ""
        for attempt in range(self.retries):
            text = decode_bytes(self.get_bytes(url, params)).strip()
            if not text:
                return []
            if text[0] in "[{":
                return json.loads(text)
            err = text[:120]
            if "非授權" in text:
                break
            time.sleep(2 ** attempt)
        raise FetchError(f"回應不是 JSON：{err}")
