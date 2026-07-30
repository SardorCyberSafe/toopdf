# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in Toopdf, please report it privately by emailing **security@toopdf.dev**. Do **not** open a public GitHub issue.

You should receive an initial response within **48 hours**. We will keep you informed about the progress toward a fix and release.

## Security Measures

Toopdf implements the following security measures:

### Data Handling

| Data | Handling |
|------|----------|
| **Uploaded files** | Sent directly to the processing service over HTTPS. Temporary files are cleaned up after processing. |
| **Cookies** | Encrypted using `cryptography` Fernet (symmetric AES). The encryption key can be set via the `TOOPDF_COOKIE_ENCRYPT_KEY` environment variable. |
| **Logs** | Logged via Loguru. Log files do not contain file contents or credentials by default. Set `TOOPDF_LOG_LEVEL=DEBUG` for verbose output (use with caution). |
| **Environment** | Sensitive configuration (encryption key, base URL) is read from `.env` or environment variables, never hardcoded. |

### Rate Limiting

- Default: **10 requests per minute** per client instance
- Configurable via `TOOPDF_RATE_LIMIT_PER_MINUTE`
- When exceeded, the client raises `RateLimitError` and backs off automatically
- Helps prevent accidental API abuse

### File Upload Security

- **Size limit**: Files larger than `TOOPDF_MAX_FILE_SIZE_MB` (default **50 MB**) are rejected locally before any upload attempt
- **Path traversal protection**: Upload paths containing `..` or other traversal patterns are rejected
- **File existence check**: Non-existent files raise `FileNotFoundError` before any network request
- **Tool validation**: Unknown tool names are rejected with `InvalidToolError`
- **Language validation**: Unsupported language codes are rejected with `InvalidLanguageError`

### Input Validation Rules

| Input | Rule |
|-------|------|
| File paths | Must exist, must be within allowed size, no path traversal |
| Tool names | Must match a known tool from `list_tools()` |
| Language codes | Must be non-empty strings matching supported language codes |
| URLs | Base URL must be a valid HTTPS URL; enforced at config time |
| CSRF token | Must be present on the page; absence raises `CSRFNotFoundError` |

### Network Security

- All HTTP requests use **httpx** with TLS (HTTPS) by default
- Custom headers mimic a real browser to avoid fingerprinting
- Retry logic with exponential backoff for transient failures (5xx)
- Session cookies are persisted and reused across requests

### Logging & Monitoring

- Structured logging via `loguru`
- Log level configurable via `TOOPDF_LOG_LEVEL` (default `INFO`)
- Sensitive data (file contents, credentials) is never written to logs
- Errors include request correlation context where available

## Dependencies

| Dependency | Purpose | Security Notes |
|------------|---------|----------------|
| httpx | HTTP client | TLS by default; supports connection pooling |
| cryptography | Cookie encryption | AES encryption via Fernet |
| pydantic | Configuration | Type validation of config values |
| typer | CLI framework | Input parsing; no remote code execution |
| rich | Terminal output | Safe rendering of formatted text |

## Secure Development

- Dependencies are pinned in `pyproject.toml` with minimum versions
- Regular updates via `dependabot` (or equivalent)
- Static type checking with `mypy` in strict mode
- Linting with `ruff`
- All contributions must pass CI checks before merging

## Supported Versions

| Version | Supported |
|---------|-----------|
| 0.2.x   | ✅ Active development |
| < 0.2   | ❌ No longer supported |
