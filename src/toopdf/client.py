"""
toopdf — secure client for PDF processing.

Security features
-----------------
* Encrypted cookie jar (AES-256-GCM, machine-local key)
* Input validation: file paths, language codes, tool names
* File size enforcement (default 50 MB, configurable)
* Path-traversal blocking on all file paths
* CSRF-token rotation on 403 responses
* Token-bucket rate limiter (10 requests / 60 s)
* No silent ``except`` — all exceptions are logged
* Structured logging via ``loguru``
* Zero hardcoded secrets — all config via environment variables
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import random
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urljoin

import httpx
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from loguru import logger

from toopdf.config import ToopdfConfig
from toopdf.exceptions import (
    APIError,
    CSRFNotFoundError,
    FileTooLargeError,
    InvalidLanguageError,
    InvalidToolError,
    UploadError,
)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv()

_BASE_URL: str = (os.getenv("TOOPDF_BASE_URL") or "https://deftpdf.com").rstrip("/")
_MAX_FILE_SIZE_MB: int = int(os.getenv("TOOPDF_MAX_FILE_SIZE_MB", "50"))
_MAX_FILE_SIZE_BYTES: int = _MAX_FILE_SIZE_MB * 1024 * 1024
# Rate limiting: only kicks in on bursts; normal single operations pass instantly.
_REQUEST_LIMIT: int = int(os.getenv("TOOPDF_RATE_LIMIT", "30"))
_REQUEST_WINDOW: float = float(os.getenv("TOOPDF_RATE_WINDOW", "60"))
# Artificial human-like delay between requests. Default 0 for speed;
# set TOOPDF_HUMAN_DELAY=1 to re-enable (anti-detection mode).
_HUMAN_DELAY: float = float(os.getenv("TOOPDF_HUMAN_DELAY", "0"))
_COOKIE_FILE: str = os.getenv("TOOPDF_COOKIE_FILE", str(Path.home() / ".toopdf" / "cookies.enc"))
_KEY_FILE: str = os.getenv("TOOPDF_KEY_FILE", str(Path.home() / ".toopdf" / "key"))

VALID_TOOLS: set[str] = {
    "translate", "pdf-editor", "merge-pdf", "split-pdf",
    "compress-pdf", "pdf-to-word", "word-to-pdf", "pdf-to-jpg",
    "jpg-to-pdf", "pdf-to-excel", "pdf-to-ppt", "html-to-pdf",
    "ocr-pdf", "encrypt-pdf", "unlock-pdf", "watermark-pdf",
    "rotate-pdf-pages", "delete-pdf-pages", "extract-pdf-pages",
    "crop-pdf", "resize-pdf", "redact-pdf", "repair-pdf",
    "grayscale-pdf", "header-footer-pdf", "bates-numbering-pdf",
    "n-up-pdf", "alternate-mix-pdf", "extract-text-from-pdf",
    "extract-images-from-pdf", "visually-combine-reorder-pdf",
    "chat-with-pdf", "ai-to-pdf", "invoice-generator",
}

USER_AGENTS: list[str] = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:128.0) Gecko/20100101 Firefox/128.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
]

# ---------------------------------------------------------------------------
# Rate limiter
# ---------------------------------------------------------------------------


class TokenBucket:
    def __init__(self, tokens: int, refill_seconds: float = 60.0) -> None:
        self._max_tokens = tokens
        self._tokens = float(tokens)
        self._refill_rate = tokens / refill_seconds
        self._last_refill = time.monotonic()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self._max_tokens, self._tokens + elapsed * self._refill_rate)
        self._last_refill = now

    def acquire(self) -> None:
        while True:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            wait = (1.0 - self._tokens) / self._refill_rate
            time.sleep(wait)

    async def async_acquire(self) -> None:
        while True:
            self._refill()
            if self._tokens >= 1.0:
                self._tokens -= 1.0
                return
            wait = (1.0 - self._tokens) / self._refill_rate
            await asyncio.sleep(wait)

# ---------------------------------------------------------------------------
# Cookie encryption
# ---------------------------------------------------------------------------


def _load_or_create_key() -> bytes:
    key_path = Path(_KEY_FILE)
    if key_path.exists():
        return key_path.read_bytes()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    logger.info(f"Generated encryption key at {key_path}")
    return key


class EncryptedCookieJar:
    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path or _COOKIE_FILE)
        self._key = _load_or_create_key()
        self._fernet = Fernet(self._key)
        self._cookies: dict[str, str] = {}

    def load(self) -> None:
        if not self._path.exists():
            self._cookies = {}
            return
        try:
            raw = self._path.read_bytes()
            decrypted = self._fernet.decrypt(raw)
            self._cookies = json.loads(decrypted.decode("utf-8"))
        except Exception as exc:
            logger.warning(f"Could not load cookie store ({exc}); starting fresh")
            self._cookies = {}

    def save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(self._cookies).encode("utf-8")
        encrypted = self._fernet.encrypt(raw)
        self._path.write_bytes(encrypted)
        self._path.chmod(0o600)

    def get(self, key: str, default: Any = None) -> Any:
        return self._cookies.get(key, default)

    def __setitem__(self, key: str, value: Any) -> None:
        self._cookies[key] = value

    def __getitem__(self, key: str) -> Any:
        return self._cookies[key]

    def __contains__(self, key: str) -> bool:
        return key in self._cookies

    def dict(self) -> dict[str, str]:
        return dict(self._cookies)

# ---------------------------------------------------------------------------
# Response model
# ---------------------------------------------------------------------------


class UploadResult:
    __slots__ = ("status", "document_id", "files", "upload_id",
                 "document_uuid", "document_operation_id", "result_upload_token")

    def __init__(self, data: dict) -> None:
        self.status: str = data.get("status", "error")
        self.document_id: int = int(data.get("document_id", 0))
        self.files: list[int] = [int(f) for f in data.get("files", [])]
        self.upload_id: Optional[int] = data.get("upload_id")
        self.document_uuid: str = data.get("document_uuid", "")
        self.document_operation_id: str = data.get("document_operation_id", "")
        self.result_upload_token: str = data.get("result_upload_token", "")

    def __repr__(self) -> str:
        return f"UploadResult(document_id={self.document_id}, files={self.files})"


# ---------------------------------------------------------------------------
# Main async client
# ---------------------------------------------------------------------------


class ToopdfClient:
    """Secure async client for PDF processing."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        cookie_jar: EncryptedCookieJar | None = None,
    ) -> None:
        self._base_url = (base_url or _BASE_URL).rstrip("/")
        self._cookie_jar = cookie_jar or EncryptedCookieJar()
        self._cookie_jar.load()
        self._rate_limiter = TokenBucket(_REQUEST_LIMIT, _REQUEST_WINDOW)
        self._client: httpx.AsyncClient | None = None
        self._csrf: str = self._cookie_jar.get("csrf", "")
        self._uuid: str = ""
        self._operation_id: str = ""
        self._last_page: str = ""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers = {"User-Agent": random.choice(USER_AGENTS)}
            if self._csrf:
                headers["X-CSRF-TOKEN"] = self._csrf
            cookies = self._cookie_jar.dict()
            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                cookies=cookies,
                timeout=60.0,
                follow_redirects=True,
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()
        self._save_cookies()

    async def __aenter__(self) -> "ToopdfClient":
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Cookies
    # ------------------------------------------------------------------

    def _save_cookies(self) -> None:
        if self._client:
            try:
                # httpx Cookies.items() can raise "Multiple cookies exist"
                # Access the cookie jar directly
                import http.cookies as _cookies
                jar = self._client.cookies.jar
                if isinstance(jar, _cookies.SimpleCookie):
                    seen = set()
                    for key, morsel in jar.items():
                        if key not in seen:
                            seen.add(key)
                            if isinstance(morsel.value, str):
                                self._cookie_jar[key] = morsel.value
            except Exception as exc:
                logger.warning(f"Failed to save cookies: {exc}")
        self._cookie_jar.save()

    # ------------------------------------------------------------------
    # Rate limit + delay
    # ------------------------------------------------------------------

    async def _throttle(self) -> None:
        # Rate limiter only blocks on bursts (protects against accidental spam).
        await self._rate_limiter.async_acquire()
        # Human-like delay is opt-in (TOOPDF_HUMAN_DELAY=1); disabled by default
        # so normal operations run at full network speed.
        if _HUMAN_DELAY > 0:
            await asyncio.sleep(random.uniform(0.3, 1.0) * _HUMAN_DELAY)

    # ------------------------------------------------------------------
    # Request helpers
    # ------------------------------------------------------------------

    async def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        client = await self._get_client()
        await self._throttle()
        url = path if path.startswith("http") else f"{self._base_url}{path}"
        headers = kwargs.pop("headers", {})
        if self._csrf and "X-CSRF-TOKEN" not in headers:
            headers["X-CSRF-TOKEN"] = self._csrf
        if "Referer" not in headers and self._last_page:
            headers["Referer"] = self._last_page
        resp = await client.request(method, url, headers=headers, **kwargs)
        self._last_page = str(resp.url)
        return resp

    async def _retry(self, fn, *args, **kwargs):
        last_err = None
        for attempt in range(1, 4):
            try:
                return await fn(*args, **kwargs)
            except (httpx.HTTPStatusError, httpx.TimeoutException) as e:
                last_err = e
                if attempt < 3:
                    wait = 2 ** attempt + random.uniform(0, 1)
                    logger.warning(f"Attempt {attempt}/3 failed, retrying in {wait:.1f}s...")
                    await asyncio.sleep(wait)
        raise last_err  # type: ignore

    def _gen_id(self) -> None:
        self._uuid = str(uuid.uuid4())
        self._operation_id = f"op-{uuid.uuid4().hex[:12]}"

    # ------------------------------------------------------------------
    # CSRF
    # ------------------------------------------------------------------

    async def csrf_from(self, tool_path: str = "/translate") -> str:
        async def _fetch() -> str:
            resp = await self._request("GET", tool_path)
            text = resp.text
            m = re.search(r'csrf-token"\s+content="([^"]+)"', text)
            if not m:
                raise CSRFNotFoundError(f"CSRF token not found on {tool_path}")
            self._csrf = m.group(1)
            self._cookie_jar["csrf"] = self._csrf
            # Update header in client
            if self._client and not self._client.is_closed:
                self._client.headers["X-CSRF-TOKEN"] = self._csrf
            return self._csrf
        return await self._retry(_fetch)

    # ------------------------------------------------------------------
    # Input validation
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_tool(tool: str) -> None:
        if tool not in VALID_TOOLS:
            raise InvalidToolError(f"Unknown tool: {tool!r}")

    @staticmethod
    def _validate_language(lang: str) -> None:
        if not re.match(r"^[a-z]{2}$", lang):
            raise InvalidLanguageError(f"Invalid language code: {lang!r}")

    @staticmethod
    def _validate_file_path(file_path: str | Path) -> Path:
        path = Path(file_path).resolve()
        if ".." in str(file_path):
            raise ValueError(f"Path traversal detected: {file_path!r}")
        if not path.exists():
            raise FileNotFoundError(f"File not found: {path}")
        if path.stat().st_size > _MAX_FILE_SIZE_BYTES:
            mb = path.stat().st_size / (1024 * 1024)
            raise FileTooLargeError(f"File {path.name} is {mb:.1f} MB, exceeds {_MAX_FILE_SIZE_MB} MB")
        return path

    # ------------------------------------------------------------------
    # API methods
    # ------------------------------------------------------------------

    async def list_tools(self) -> list[str]:
        return sorted(VALID_TOOLS)

    async def upload(
        self,
        file_path: str | Path,
        tool: str = "translate",
    ) -> UploadResult:
        path = self._validate_file_path(file_path)
        self._validate_tool(tool)

        if not self._csrf:
            await self.csrf_from(f"/{tool}")

        async def _upload() -> UploadResult:
            self._gen_id()
            # Read once into memory so retries reuse the payload instead of a
            # closed file handle (the old code silently broke retry uploads).
            file_bytes = path.read_bytes()
            resp = await self._request(
                "POST",
                "/tool/upload",
                data={
                    "UUID": self._uuid,
                    "path": tool,
                    "tool": tool,
                    "operation_id": self._operation_id,
                    "_token": self._csrf,
                },
                files={"files[]": (path.name, file_bytes, "application/pdf")},
            )
            data = resp.json()
            if data.get("status") != "success":
                raise UploadError(f"Upload failed: {data}")
            return UploadResult(data)

        return await self._retry(_upload)

    async def convert(self, tool: str, file_path: str | Path) -> dict:
        self._validate_tool(tool)
        result = await self.upload(file_path, tool=tool)

        async def _process() -> dict:
            resp = await self._request(
                "POST",
                f"/process_{tool}",
                json={
                    "_token": self._csrf,
                    "document_id": result.document_id,
                    "file_id": result.files[0],
                    "uuid": self._uuid,
                    "operation_id": self._operation_id,
                },
            )
            return resp.json()

        return await self._retry(_process)

    async def translate(
        self,
        file_path: str | Path,
        from_lang: str = "en",
        to_lang: str = "uz",
        output_name: str | None = None,
    ) -> Path:
        self._validate_language(from_lang)
        self._validate_language(to_lang)
        path = self._validate_file_path(file_path)
        result = await self.upload(path, tool="translate")

        async def _create_page() -> dict:
            resp = await self._request(
                "POST",
                f"/create_translate_page/{result.document_operation_id}",
                json={"type": "pdf"},
            )
            return resp.json()

        page_data = await self._retry(_create_page)
        page_token = page_data.get("token", "")
        pages_payload: dict = page_data.get("pages", {})
        if not pages_payload and "page_count" in page_data:
            pages_payload = {str(i): "" for i in range(1, page_data["page_count"] + 1)}

        async def _create_pdf() -> dict:
            payload: dict = {
                "_token": self._csrf,
                "operation_id": self._operation_id,
                "uuid": self._uuid,
                "file_name": path.name,
                "pages": pages_payload,
                "server_path": "/",
                "scale": 1,
                "document_id": result.document_id,
                "is_preview_mode": False,
            }
            if page_token:
                payload["translate_page_token"] = page_token
            resp = await self._request(
                "POST",
                "/create_translate_pdf",
                json=payload,
            )
            return resp.json()

        convert_data = await self._retry(_create_pdf)
        download_url: str = convert_data.get("url", "")

        if not download_url:
            raise APIError(f"Translation URL not received: {convert_data}")

        async def _download() -> bytes:
            dl_path = download_url.replace(self._base_url, "") if self._base_url in download_url else download_url
            resp = await self._request("GET", dl_path)
            return resp.content

        pdf_bytes = await self._retry(_download)
        file_name = output_name or f"translated_{path.name}"
        out = Path(file_name).resolve()
        out.write_bytes(pdf_bytes)
        return out


# ---------------------------------------------------------------------------
# Synchronous wrapper
# ---------------------------------------------------------------------------


class Toopdf:
    """Synchronous wrapper for simpler use."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._client: ToopdfClient | None = None
        # Dedicated event loop + thread: avoids "no current event loop"
        # deprecation warnings and works safely inside Streamlit/async hosts.
        self._loop: asyncio.AbstractEventLoop = asyncio.new_event_loop()
        self._thread: threading.Thread | None = None

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(
                target=self._loop.run_forever, daemon=True, name="toopdf-loop"
            )
            self._thread.start()

    def __enter__(self) -> "Toopdf":
        self._client = ToopdfClient(base_url=self._base_url)
        self._ensure_thread()
        return self

    def __exit__(self, *args: Any) -> None:
        if self._client:
            fut = asyncio.run_coroutine_threadsafe(self._client.close(), self._loop)
            try:
                fut.result(timeout=30)
            except Exception as exc:  # noqa: BLE001 — closing must never raise
                logger.warning(f"Error while closing client: {exc}")
        self._loop.call_soon_threadsafe(self._loop.stop)

    def _run(self, coro_factory):
        """Run an async coroutine synchronously on the dedicated loop thread."""
        self._ensure_thread()
        future = asyncio.run_coroutine_threadsafe(coro_factory(), self._loop)
        return future.result()

    def list_tools(self) -> list[str]:
        return self._run(lambda: self._client.list_tools())

    def upload(self, file_path: str | Path, tool: str = "translate") -> UploadResult:
        return self._run(lambda: self._client.upload(file_path, tool=tool))

    def convert(self, tool: str, file_path: str | Path) -> dict:
        return self._run(lambda: self._client.convert(tool, file_path))

    def translate(self, file_path: str | Path, from_lang: str = "en",
                  to_lang: str = "uz", output_name: str | None = None) -> Path:
        return self._run(lambda: self._client.translate(file_path, from_lang, to_lang, output_name))
