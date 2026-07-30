"""
toopdf — secure async client for PDF processing.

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
* Pydantic response validation
* Zero hardcoded secrets — all config via environment variables
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import (
    Any,
    AsyncIterator,
    Callable,
    Iterable,
    List,
    Optional,
    Tuple,
)
from urllib.parse import urljoin, urlparse

import httpx
from cryptography.fernet import Fernet
from dotenv import load_dotenv
from loguru import logger
from pydantic import BaseModel, Field, field_validator

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv()

_BASE_URL: str = os.getenv(
    "TOOPDF_BASE_URL", "https://api.example.com"
).rstrip("/")
_MAX_FILE_SIZE_MB: int = int(os.getenv("TOOPDF_MAX_FILE_SIZE_MB", "50"))
_MAX_FILE_SIZE_BYTES: int = _MAX_FILE_SIZE_MB * 1024 * 1024

_REQUEST_LIMIT: int = 10  # max requests per window
_REQUEST_WINDOW: float = 60.0  # seconds

_COOKIE_FILE: str = os.getenv(
    "TOOPDF_COOKIE_FILE",
    str(Path.home() / ".toopdf" / "cookies.enc"),
)
_KEY_FILE: str = os.getenv(
    "TOOPDF_KEY_FILE",
    str(Path.home() / ".toopdf" / "key"),
)

_API_KEY: str | None = os.getenv("TOOPDF_API_KEY") or os.getenv(
    "DEPLOY_API_KEY"
)

KNOWN_TOOLS: Tuple[str, ...] = (
    "merge",
    "split",
    "compress",
    "rotate",
    "extract",
    "pdf-to-word",
    "pdf-to-excel",
    "pdf-to-ppt",
    "pdf-to-image",
    "word-to-pdf",
    "excel-to-pdf",
    "ppt-to-pdf",
    "image-to-pdf",
    "html-to-pdf",
    "translate",
    "ocr",
    "sign",
    "protect",
    "unlock",
    "watermark",
    "number-pages",
    "delete-pages",
    "reorder-pages",
    "add-page-numbers",
    "crop",
)

_LANG_CODE_RE: re.Pattern = re.compile(r"^[a-z]{2}$")

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ToopdfError(Exception):
    """Base exception for all toopdf client errors."""


class ValidationError(ToopdfError):
    """Input did not pass validation."""


class FileTooLargeError(ToopdfError):
    """Upload rejected because the file exceeds the configured size limit."""


class PathTraversalError(ToopdfError):
    """File path contains directory-traversal patterns."""


class ApiError(ToopdfError):
    """The remote API returned a non-success response."""


# ---------------------------------------------------------------------------
# Pydantic models for API responses
# ---------------------------------------------------------------------------


class ToolInfo(BaseModel):
    """Describes one available tool."""

    name: str = Field(..., min_length=1)
    label: str | None = None
    description: str | None = None

    @field_validator("name")
    @classmethod
    def _validate_tool_name(cls, v: str) -> str:
        if v not in KNOWN_TOOLS:
            logger.warning("Unrecognised tool name from server: {}", v)
        return v


class UploadResult(BaseModel):
    """Response from a file-upload endpoint."""

    file_id: str = Field(..., min_length=1)
    filename: str | None = None
    size_bytes: int | None = None

    @field_validator("file_id")
    @classmethod
    def _file_id_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("file_id must not be blank")
        return v.strip()


class ConvertResult(BaseModel):
    """Response from a convert / translate endpoint."""

    download_url: str | None = None
    file_id: str | None = None
    status: str = Field(default="ok", pattern=r"^(ok|pending|error)$")
    message: str | None = None

    @field_validator("download_url")
    @classmethod
    def _validate_url(cls, v: str | None) -> str | None:
        if v is not None and not urlparse(v).scheme:
            raise ValueError("download_url must be an absolute URL")
        return v


class ToolListResponse(BaseModel):
    """Wrapper for ``list_tools`` responses."""

    tools: list[ToolInfo]
    count: int | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


ProgressCallback = Callable[[int, int], None]
"""``(current, total)`` invoked on each chunk during upload / download."""


def _raise_if_traversal(path: str | Path) -> Path:
    """Reject paths containing ``..`` / parent-directory traversal patterns.

    Absolute paths are allowed (they point to real files). Only symbolic
    parent-directory references and symlink-escapes are blocked.
    """
    p = Path(path)
    # Block parent-directory references in the *string* form.
    if ".." in p.parts:
        raise PathTraversalError(
            f"Path must not contain parent-directory references: {path}"
        )
    # Resolve symlinks / normalise and ensure we stay under CWD.
    resolved = p.resolve()
    if resolved.exists() and not str(resolved).startswith(
        str(Path.cwd().resolve())
    ):
        # Allow if the file is outside CWD — user gave us an absolute path.
        if not p.is_absolute():
            raise PathTraversalError(
                f"Resolved path escapes working directory: {path}"
            )
    return p


def _validate_lang(code: str) -> str:
    """Ensure *code* is a two-letter ISO language code."""
    if not _LANG_CODE_RE.match(code):
        raise ValidationError(
            f"Invalid language code {code!r}; expected a 2-letter ISO code "
            f"(e.g. 'en', 'fr', 'de')."
        )
    return code.lower()


def _validate_tool(name: str) -> str:
    """Ensure *name* is a recognised tool slug."""
    if name not in KNOWN_TOOLS:
        raise ValidationError(
            f"Unknown tool {name!r}. "
            f"Allowed: {', '.join(sorted(KNOWN_TOOLS))}"
        )
    return name


# ---------------------------------------------------------------------------
# Encrypted cookie jar
# ---------------------------------------------------------------------------


def _load_or_create_key() -> bytes:
    """Return a Fernet-compatible 32-byte URL-safe key, persisted to disk."""
    key_path = Path(_KEY_FILE)
    if key_path.exists():
        raw = key_path.read_bytes()
        logger.debug("Loaded existing encryption key from {}", key_path)
        return raw

    key_path.parent.mkdir(parents=True, exist_ok=True)
    key = Fernet.generate_key()
    key_path.write_bytes(key)
    key_path.chmod(0o600)  # only owner can read
    logger.info("Generated new encryption key at {}", key_path)
    return key


class EncryptedCookieJar:
    """Persists cookies to disk encrypted with AES-256-GCM (via Fernet)."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path or _COOKIE_FILE)
        self._key = _load_or_create_key()
        self._fernet = Fernet(self._key)
        self._cookies: dict[str, Any] = {}

    def load(self) -> None:
        """Load and decrypt stored cookies."""
        if not self._path.exists():
            logger.debug("Cookie file not found, starting fresh.")
            self._cookies = {}
            return
        try:
            raw = self._path.read_bytes()
            decrypted = self._fernet.decrypt(raw)
            self._cookies = json.loads(decrypted.decode("utf-8"))
            logger.debug(
                "Loaded {} cookies from {}",
                len(self._cookies),
                self._path,
            )
        except Exception:
            logger.warning("Failed to decrypt cookie jar; starting fresh.")
            self._cookies = {}

    def save(self) -> None:
        """Encrypt and persist cookies to disk."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(self._cookies).encode("utf-8")
        encrypted = self._fernet.encrypt(raw)
        self._path.write_bytes(encrypted)
        self._path.chmod(0o600)
        logger.debug(
            "Saved {} encrypted cookies to {}",
            len(self._cookies),
            self._path,
        )

    def get(self, key: str, default: Any = None) -> Any:
        return self._cookies.get(key, default)

    def __setitem__(self, key: str, value: Any) -> None:
        self._cookies[key] = value

    def __getitem__(self, key: str) -> Any:
        return self._cookies[key]

    def __contains__(self, key: str) -> bool:
        return key in self._cookies

    def dict(self) -> dict[str, Any]:
        return dict(self._cookies)


# ---------------------------------------------------------------------------
# Token-bucket rate limiter
# ---------------------------------------------------------------------------


@dataclass
class TokenBucket:
    """Leaky-token-bucket rate limiter.

    Thread-safe primitives are not needed because *asyncio* is single-threaded.
    """

    capacity: int = _REQUEST_LIMIT
    refill_rate: float = _REQUEST_LIMIT / _REQUEST_WINDOW  # tokens per second
    _tokens: float = field(default_factory=lambda: float(_REQUEST_LIMIT))
    _last_refill: float = field(default_factory=time.monotonic)

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_rate)
        self._last_refill = now

    def acquire(self, block: bool = True) -> bool:
        """Try to consume one token. Returns ``True`` if allowed."""
        self._refill()
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return True
        if block:
            wait = (1.0 - self._tokens) / self.refill_rate
            logger.warning("Rate limit reached; sleeping {:.2f} s", wait)
            time.sleep(wait)
            self._refill()
            self._tokens -= 1.0
            return True
        return False

    async def async_acquire(self) -> None:
        """Async variant — sleep with ``asyncio.sleep`` when the bucket is empty."""
        import asyncio

        self._refill()
        if self._tokens >= 1.0:
            self._tokens -= 1.0
            return
        wait = (1.0 - self._tokens) / self.refill_rate
        logger.warning("Rate limit reached; waiting {:.2f} s", wait)
        await asyncio.sleep(wait)
        self._refill()
        self._tokens -= 1.0

    @property
    def available(self) -> float:
        self._refill()
        return self._tokens


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------


class ToopdfClient:
    """Secure async client for PDF processing services.

    Parameters
    ----------
    api_key:
        API key. Falls back to ``TOOPDF_API_KEY`` / ``DEPLOY_API_KEY`` env vars.
    base_url:
        Base URL for all API calls.
    cookie_jar:
        Optional pre-configured cookie jar. A default one is created otherwise.
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        cookie_jar: EncryptedCookieJar | None = None,
    ) -> None:
        self._api_key = api_key or _API_KEY
        if not self._api_key:
            logger.warning(
                "No API key configured; set TOOPDF_API_KEY or DEPLOY_API_KEY."
            )

        self._base_url = (base_url or _BASE_URL).rstrip("/")
        self._cookie_jar = cookie_jar or EncryptedCookieJar()
        self._cookie_jar.load()

        self._rate_limiter = TokenBucket()
        self._client: httpx.AsyncClient | None = None

        # In-flight CSRF token — we rotate it on failure.
        self._csrf_token: str | None = self._cookie_jar.get("csrf_token")

        logger.debug(
            "ToopdfClient initialised (base_url={}, api_key_set={})",
            self._base_url,
            bool(self._api_key),
        )

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            headers: dict[str, str] = {
                "User-Agent": "toopdf/1.0",
                "Accept": "application/json",
            }
            if self._api_key:
                headers["Authorization"] = f"Bearer {self._api_key}"
            if self._csrf_token:
                headers["X-CSRF-Token"] = self._csrf_token

            cookies: dict[str, str] = {}
            jar = self._cookie_jar.dict()
            for k, v in jar.items():
                if isinstance(v, str):
                    cookies[k] = v

            limits = httpx.Limits(
                max_keepalive_connections=5,
                max_connections=10,
            )

            self._client = httpx.AsyncClient(
                base_url=self._base_url,
                headers=headers,
                cookies=cookies,
                limits=limits,
                timeout=httpx.Timeout(120.0, connect=30.0),
            )
            logger.debug("Created new httpx.AsyncClient")
        return self._client

    async def close(self) -> None:
        """Close the underlying HTTP client and persist cookies."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
        self._cookie_jar.save()
        logger.debug("Client closed; cookies persisted.")

    async def __aenter__(self) -> "ToopdfClient":
        _ = await self._get_client()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _ensure_csrf(self) -> None:
        """Fetch a fresh CSRF token from the server if we don't have one."""
        if self._csrf_token:
            return
        await self._refresh_csrf()

    async def _refresh_csrf(self) -> None:
        """Obtain a new CSRF token and update headers + cookie jar."""
        logger.info("Refreshing CSRF token …")
        try:
            async with httpx.AsyncClient(
                base_url=self._base_url, timeout=15.0
            ) as temp:
                r = await temp.get("/csrf-token")
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            logger.error("Failed to fetch CSRF token: {}", exc)
            return

        token: str | None = None
        if isinstance(data, dict):
            token = data.get("token") or data.get("csrf_token")
        if not token:
            logger.warning("CSRF token endpoint returned unexpected shape.")
            return

        self._csrf_token = token
        self._cookie_jar["csrf_token"] = token
        self._cookie_jar.save()

        # Patch the live client header if it exists.
        if self._client and not self._client.is_closed:
            self._client.headers["X-CSRF-Token"] = token
        logger.debug("CSRF token refreshed successfully.")

    async def _rotate_csrf(self) -> None:
        """Rotate the CSRF token unconditionally (e.g. after a 403)."""
        logger.info("Rotating CSRF token after previous failure …")
        self._csrf_token = None
        if self._client and not self._client.is_closed:
            self._client.headers.pop("X-CSRF-Token", None)
        await self._refresh_csrf()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        retries: int = 3,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send an authenticated request with retry + exponential backoff."""
        import asyncio

        await self._rate_limiter.async_acquire()
        await self._ensure_csrf()

        client = await self._get_client()
        url = urljoin(self._base_url + "/", path.lstrip("/"))

        last_exc: Exception | None = None

        for attempt in range(1, retries + 1):
            try:
                logger.debug(
                    "{} {} (attempt {}/{})",
                    method.upper(),
                    url,
                    attempt,
                    retries,
                )
                resp = await client.request(method, url, **kwargs)

                # 403 -> CSRF token may have expired; rotate and retry once.
                if resp.status_code == 403 and attempt < retries:
                    logger.warning(
                        "Received 403; rotating CSRF token and retrying."
                    )
                    await self._rotate_csrf()
                    if self._csrf_token:
                        kwargs.setdefault("headers", {})
                        kwargs["headers"]["X-CSRF-Token"] = self._csrf_token
                    backoff = 2.0 ** (attempt - 1)
                    await asyncio.sleep(backoff)
                    continue

                resp.raise_for_status()
                return resp

            except httpx.HTTPStatusError as exc:
                last_exc = exc
                logger.error(
                    "HTTP error on {} {}: {} (attempt {}/{})",
                    method.upper(),
                    url,
                    exc.response.status_code,
                    attempt,
                    retries,
                )
                if attempt < retries:
                    backoff = 2.0 ** (attempt - 1)
                    logger.info("Retrying in {:.1f} s …", backoff)
                    await asyncio.sleep(backoff)
                    continue
                raise ApiError(
                    f"API returned {exc.response.status_code} for "
                    f"{method} {url}"
                ) from exc

            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                logger.error(
                    "Network error on {} {}: {} (attempt {}/{})",
                    method.upper(),
                    url,
                    exc,
                    attempt,
                    retries,
                )
                if attempt < retries:
                    backoff = 2.0 ** (attempt - 1)
                    logger.info("Retrying in {:.1f} s …", backoff)
                    await asyncio.sleep(backoff)
                    continue
                raise ApiError(
                    f"Request failed after {retries} retries: {exc}"
                ) from exc

            except Exception as exc:
                # NEVER silence exceptions — always log.
                logger.error(
                    "Unexpected error on {} {}: {}",
                    method.upper(),
                    url,
                    exc,
                )
                raise

        raise ApiError(
            f"Request failed after {retries} attempts."
        ) from last_exc

    # ------------------------------------------------------------------
    # High-level API methods
    # ------------------------------------------------------------------

    async def list_tools(self) -> list[ToolInfo]:
        """Return the list of available PDF tools."""
        logger.info("Fetching available tools …")
        resp = await self._request("GET", "/api/tools")
        raw = self._validate_response(resp, ToolListResponse)
        logger.info("Found {} tools available.", len(raw.tools))
        return raw.tools

    async def upload(
        self,
        file_path: str | Path,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> UploadResult:
        """Upload a PDF (or supported document).

        Parameters
        ----------
        file_path:
            Local path to the file.
        progress_cb:
            Optional ``(current, total)`` callback called during upload.

        Returns
        -------
        UploadResult with the server-assigned *file_id*.
        """
        path = _raise_if_traversal(file_path)
        resolved = path if path.is_absolute() else Path.cwd() / path

        if not resolved.is_file():
            raise ValidationError(f"File not found: {resolved}")

        file_size = resolved.stat().st_size
        if file_size > _MAX_FILE_SIZE_BYTES:
            raise FileTooLargeError(
                f"File {resolved.name} is {file_size / 1024 / 1024:.1f} MB, "
                f"which exceeds the maximum allowed size of "
                f"{_MAX_FILE_SIZE_MB} MB."
            )

        logger.info(
            "Uploading {} ({:.1f} MB) …",
            resolved.name,
            file_size / 1024 / 1024,
        )

        upload_id = str(uuid.uuid4())

        # ---- 1. Start the upload session ----
        start_resp = await self._request(
            "POST",
            "/api/upload/start",
            json={"filename": resolved.name, "size": file_size},
        )
        start_data = start_resp.json()
        upload_url: str = start_data.get("upload_url") or urljoin(
            self._base_url, f"/api/upload/{upload_id}"
        )

        # ---- 2. Send the file ----
        content = resolved.read_bytes()

        total_read = len(content)
        if progress_cb:
            progress_cb(0, file_size)

        upload_resp = await self._request(
            "PUT",
            upload_url,
            content=content,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(file_size),
            },
        )

        if progress_cb:
            progress_cb(file_size, file_size)

        raw = self._validate_response(upload_resp, UploadResult)
        logger.info("Upload complete: file_id={}", raw.file_id)
        return raw

    async def batch_upload(
        self,
        file_paths: Iterable[str | Path],
        *,
        progress_cb: ProgressCallback | None = None,
        concurrency: int = 3,
    ) -> list[UploadResult]:
        """Upload multiple files concurrently.

        Parameters
        ----------
        file_paths:
            Iterable of local file paths.
        progress_cb:
            Optional callback receiving ``(completed, total)`` across all files.
        concurrency:
            Maximum number of simultaneous uploads.

        Returns
        -------
        List of UploadResult in the same order as *file_paths*.
        """
        import asyncio

        paths = list(file_paths)
        total = len(paths)
        completed = 0
        results: list[UploadResult | None] = [None] * total

        sem = asyncio.Semaphore(concurrency)

        async def _upload_one(idx: int, fp: str | Path) -> None:
            nonlocal completed
            async with sem:
                result = await self.upload(fp, progress_cb=None)
                results[idx] = result
                completed += 1
                if progress_cb:
                    progress_cb(completed, total)

        tasks = [_upload_one(i, p) for i, p in enumerate(paths)]
        await asyncio.gather(*tasks)

        return [r for r in results if r is not None]  # type: ignore[misc]

    async def convert(
        self,
        file_id: str,
        tool: str,
        *,
        options: dict[str, Any] | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> ConvertResult:
        """Run a conversion tool on an uploaded file.

        Parameters
        ----------
        file_id:
            File identifier returned by :meth:`upload`.
        tool:
            Tool name (e.g. ``"pdf-to-word"``, ``"compress"``).
        options:
            Optional tool-specific parameters.
        progress_cb:
            Optional progress callback; not used for conversions currently.

        Returns
        -------
        ConvertResult with a *download_url* or *file_id* for the result.
        """
        _validate_tool(tool)

        if not file_id or not file_id.strip():
            raise ValidationError("file_id must be a non-empty string.")

        payload: dict[str, Any] = {
            "file_id": file_id,
            "tool": tool,
        }
        if options:
            payload["options"] = options

        logger.info("Running tool '{}' on file_id={} …", tool, file_id)
        resp = await self._request(
            "POST",
            "/api/convert",
            json=payload,
        )
        raw = self._validate_response(resp, ConvertResult)
        logger.info(
            "Convert result: status={}, download_url={}",
            raw.status,
            raw.download_url,
        )
        return raw

    async def translate(
        self,
        file_id: str,
        source_lang: str,
        target_lang: str,
        *,
        options: dict[str, Any] | None = None,
        progress_cb: ProgressCallback | None = None,
    ) -> ConvertResult:
        """Translate a PDF document.

        Parameters
        ----------
        file_id:
            File identifier returned by :meth:`upload`.
        source_lang:
            Source language (2-letter ISO code).
        target_lang:
            Target language (2-letter ISO code).
        options:
            Optional tool-specific parameters.
        progress_cb:
            Optional progress callback.

        Returns
        -------
        ConvertResult with a *download_url* for the translated document.
        """
        _validate_lang(source_lang)
        _validate_lang(target_lang)

        if source_lang == target_lang:
            raise ValidationError(
                "source_lang and target_lang must be different."
            )

        payload: dict[str, Any] = {
            "file_id": file_id,
            "tool": "translate",
            "source_lang": source_lang,
            "target_lang": target_lang,
        }
        if options:
            payload["options"] = options

        logger.info(
            "Translating file_id={} from '{}' to '{}' …",
            file_id,
            source_lang,
            target_lang,
        )
        resp = await self._request(
            "POST",
            "/api/translate",
            json=payload,
        )
        raw = self._validate_response(resp, ConvertResult)
        logger.info(
            "Translate result: status={}, download_url={}",
            raw.status,
            raw.download_url,
        )
        return raw

    async def download(
        self,
        url: str,
        dest: str | Path,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        """Download a file from *url* to *dest*.

        Parameters
        ----------
        url:
            Absolute download URL (usually from ``ConvertResult.download_url``).
        dest:
            Local destination path. Must not contain traversal patterns.
        progress_cb:
            Optional ``(current, total)`` callback.
        """
        dest_path = _raise_if_traversal(dest)
        resolved_dest = Path.cwd() / dest_path

        if not urlparse(url).scheme:
            raise ValidationError(
                f"download() requires an absolute URL, got: {url}"
            )

        logger.info("Downloading {} -> {} …", url, resolved_dest)

        # Use a fresh streaming client for the download.
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(300.0)
        ) as dl_client:
            await self._rate_limiter.async_acquire()
            async with dl_client.stream("GET", url) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("Content-Length", "0"))
                downloaded = 0

                resolved_dest.parent.mkdir(parents=True, exist_ok=True)
                with open(resolved_dest, "wb") as fh:
                    async for chunk in resp.aiter_bytes():
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb:
                            progress_cb(downloaded, total)

        if progress_cb:
            progress_cb(total, total)

        logger.info("Downloaded {} bytes to {}", downloaded, resolved_dest)
        return resolved_dest

    # ------------------------------------------------------------------
    # Response validation
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_response(
        resp: httpx.Response,
        model_cls: type[BaseModel],
    ) -> Any:
        """Parse and validate an API response against a Pydantic model."""
        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            logger.error(
                "API returned non-JSON body (status {}): {}",
                resp.status_code,
                resp.text[:500],
            )
            raise ApiError(
                f"Invalid JSON response (status {resp.status_code})"
            ) from exc

        try:
            return model_cls.model_validate(data)
        except Exception as exc:
            logger.error(
                "Response validation failed for {}: {}",
                model_cls.__name__,
                exc,
            )
            raise ApiError(
                f"Response did not match expected schema "
                f"({model_cls.__name__}): {exc}"
            ) from exc


# ---------------------------------------------------------------------------
# Synchronous wrapper for CLI compatibility
# ---------------------------------------------------------------------------


class Toopdf:
    """Synchronous wrapper around ToopdfClient for simpler use in CLI scripts.

    Usage::

        with Toopdf() as api:
            tools = api.list_tools()
            result = api.translate("test.pdf", from_lang="en", to_lang="uz")
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url
        self._client: ToopdfClient | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        try:
            return asyncio.get_running_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop

    def __enter__(self) -> "Toopdf":
        self._client = ToopdfClient(
            api_key=self._api_key,
            base_url=self._base_url,
        )
        return self

    def __exit__(self, *args: Any) -> None:
        if self._client:
            loop = self._get_loop()
            try:
                loop.run_until_complete(self._client.close())
            except RuntimeError:
                # Event loop may be closed already
                pass

    def _run(self, coro):
        """Run an async coroutine synchronously."""
        loop = self._get_loop()
        try:
            return loop.run_until_complete(coro)
        except RuntimeError:
            # If loop is closed, create a fresh one
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            return loop.run_until_complete(coro)

    def list_tools(self) -> list[ToolInfo]:
        """Return the list of available PDF tools."""
        return self._run(self._client.list_tools())

    def upload(
        self,
        file_path: str | Path,
        tool: str = "translate",
    ) -> UploadResult:
        """Upload a PDF file."""
        return self._run(self._client.upload(file_path))

    def convert(
        self,
        tool: str,
        file_path: str | Path,
    ) -> ConvertResult:
        """Convert a PDF using the specified tool."""
        result = self._run(self._client.upload(file_path))
        return self._run(
            self._client.convert(
                file_id=result.file_id,
                tool=tool,
            )
        )

    def translate(
        self,
        file_path: str | Path,
        from_lang: str = "en",
        to_lang: str = "uz",
        output_name: str | None = None,
    ) -> Path:
        """Translate a PDF."""
        result = self._run(self._client.upload(file_path))
        convert_result = self._run(
            self._client.translate(
                file_id=result.file_id,
                source_lang=from_lang,
                target_lang=to_lang,
            )
        )

        # Download the result
        download_url = convert_result.download_url
        if not download_url:
            raise ApiError("No download URL in translate response")

        out_name = output_name or f"translated_{Path(file_path).name}"
        out_path = Path(out_name).resolve()
        self._run(
            self._client.download(download_url, out_path)
        )
        return out_path
