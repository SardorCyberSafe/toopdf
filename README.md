# Toopdf CLI

**To'liq CLI** PDF bilan ishlash vositasi — brauzer, server yoki qo'shimcha ilovasiz. Terminal va Telegram orqali PDF tarjima, konvertatsiya va boshqa amallar.

> 💡 **Barcha vositalar bepul!** Hech qanday to'lov yoki obuna talab qilinmaydi. PDF bilan bog'liq barcha amallarni tekin bajaring.
>
> ⚠️ Streamlit web interfeysi butunlay olib tashlandi — loyiha endi **faqat CLI** sifatida ishlaydi.

## 🚀 Tez o'rnatish (Linux / macOS / Windows)

### Usul 1 — pip (barcha OS lar uchun, tavsiya etiladi)

```bash
# Python 3.10+ kerak
pipx install toopdf        # eng toza usul (tizemni ifloslamaydi)
# yoki
pip install toopdf         # oddiy pip
# yoki lokaldagi koddan
git clone https://github.com/toopdf/toopdf && cd toopdf
pip install -e .
```

O'rnatgach, hamma joyda bitta buyruq ishlaydi:

```bash
toopdf --help
toopdf translate hujjat.pdf --from en --to uz
```

### Usul 2 — bir qatorli skript (repo klonlangan holda)

```bash
# Linux / macOS
bash install.sh

# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File install.ps1
```

Skript avtomatik: Python versiyasini tekshiradi → virtualenv yaratadi → `toopdf` ni PATH'ga qo'yadi. Tizimga hech narsa zarar yetkazmaydi.

## Imkoniyatlar

- **30+ PDF vosita** — tarjima, konvertatsiya, merge, split, OCR, watermark, encrypt/unlock
- **Batch ishlov** — bir necha faylni birdaniga qayta ishlash
- **Telegram bot** — mobil orqali PDF ishlash
- **Chiroyli CLI** — progress bar, rangli output, avtoto'ldirish
- **Stealth** — brauzerdek soxta headerlar, delay, cookie saqlash
- **Xavfsiz** — input validatsiya, rate limiting, shifrlangan cookie'lar

## O'rnatish (batafsil)

```bash
# CLI uchun (Linux, macOS, Windows — bir xil)
pip install toopdf          # yoki: pipx install toopdf

# Telegram bot bilan
pip install "toopdf[bot]"

# Kod tahlildan (repo ichida)
pip install -e ".[dev]"
```

`pyproject.toml` da `[project.scripts]` orqali `toopdf` va `toopdf-bot` buyruqlari avtomatik yaratiladi — bu kod bitta joyda ishga tushsa, u hamma OS da (Linux/macOS/Windows) bir xil ishlaydi.

## Ishlatish

### 1. 📋 CLI orqali (asosiy interfeys)

```bash
# Vositalar ro'yxati
toopdf list

# PDF tarjima (en → uz)
toopdf translate test.pdf --from en --to uz

# PDF konvertatsiya
toopdf convert pdf-to-word test.pdf
toopdf convert pdf-to-jpg test.pdf

# PDF yuklash (qayta ishlashsiz)
toopdf upload test.pdf

# Batch ishlov (bir necha faylni birdan)
toopdf batch *.pdf --tool pdf-to-word

# Konfiguratsiya
toopdf config

# Yordam
toopdf --help
toopdf translate --help
```

#### 👨‍💻 Programmistlar uchun rejimlar (v0.4.3+)

```bash
# Mashina-o'qiydigan JSON (skriptlar / jq uchun)
toopdf --json translate test.pdf -o out.pdf | jq -r .output
toopdf --json list-tools | jq '.tools[]'

# CI/CD va skriptlar: hech qanday savol, hech qanday bezak
toopdf --yes batch *.pdf --tool pdf-to-word -j 4 --quiet

# Unix pipe'lar: stdin/stdout
cat doc.pdf | toopdf translate - -o - > translated.pdf
toopdf convert pdf-to-text doc.pdf -o - | grep -i "keyword"

# Muhit o'zgaruvchilari bayroqlar o'rniga ishlaydi
TOOPDF_JSON=1 TOOPDF_YES=1 toopdf batch *.pdf -t compress-pdf

# Chiqish kodlari: 0 = OK, 1 = xato, 2 = noto'g'ri ishlatish, 130 = Ctrl+C
```

### 2. 🤖 Telegram Bot orqali

```bash
# Botni ishga tushirish
export TOOPDF_BOT_TOKEN="your:bot_token"
toopdf-bot
```

**Bot qanday ishlaydi:**
1. Botga `/start` yuboring
2. PDF fayl yuboring
3. Kategoriya va vositani tanlang (inline tugmalar)
4. Natijani oling

**Bot buyruqlari:**
- `/start` — ishga tushirish
- `/list` — vositalar ro'yxati
- `/help` — yordam
- `/cancel` — bekor qilish

**Bot sozlamalari:**
```env
TOOPDF_BOT_TOKEN=123456:ABCdef     # @BotFather dan oling
TOOPDF_BOT_ALLOWED_USERS=123,456   # Kim foydalanishi mumkin (bo'sh = hamma)
```

### 3. 🐍 Python API orqali

```python
# Sync usul (oddiy skriptlar uchun)
from toopdf import Toopdf

with Toopdf() as api:
    # Vositlarni ro'yxat qilish
    tools = api.list_tools()
    print(tools)

    # Tarjima qilish
    result = api.translate("document.pdf", from_lang="en", to_lang="uz")
    print(f"Natija: {result}")

    # Konvertatsiya qilish
    result = api.convert("pdf-to-word", "document.pdf")
    print(f"Natija: {result}")
```

```python
# Async usul (yuqori samaradorlik)
from toopdf import ToopdfClient
import asyncio

async def main():
    async with ToopdfClient(api_key="your-key") as api:
        tools = await api.list_tools()
        print(f"{len(tools)} ta vosita topildi")

        # Yuklash va konvertatsiya
        upload = await api.upload("document.pdf")
        result = await api.convert(upload.file_id, "pdf-to-word")
        await api.download(result.download_url, "result.docx")

asyncio.run(main())
```

## Xavfsizlik

| Xususiyat | Tavsif |
|-----------|--------|
| Input validatsiya | Fayl yo'li, til kodi, vosita nomi tekshiriladi |
| File size limit | Katta fayllar rad etiladi (sozlash mumkin) |
| Path traversal | `../` bloklanadi |
| Rate limiting | So'rovlar soni cheklangan (sozlash mumkin) |
| Encrypted cookies | Shifrlangan cookie saqlash |
| Logging | Barcha hodisalar yoziladi |

## Konfiguratsiya

`.env` fayl orqali yoki environment variable'lar bilan:

```env
TOOPDF_MAX_FILE_SIZE_MB=50
TOOPDF_RATE_LIMIT_PER_MINUTE=10
TOOPDF_LOG_LEVEL=INFO
TOOPDF_BOT_TOKEN=your:bot_token
TOOPDF_BOT_ALLOWED_USERS=123456789
```

## Loyiha tuzilmasi

```
toopdf/
├── src/
│   └── toopdf/
│       ├── __init__.py      # Paket init
│       ├── bot.py            # Telegram bot (ixtiyoriy)
│       ├── cli.py            # CLI interfeys (typer) — ASOSIY KIRISH NOKTI
│       ├── client.py         # Asosiy kutubxona (httpx)
│       ├── config.py         # Konfiguratsiya
│       └── exceptions.py     # Xatolik klasslari
├── tests/
│   ├── conftest.py           # Pytest fixture'lar
│   ├── test_client.py        # Client testlari
│   └── test_cli.py           # CLI testlari
├── install.sh                # Linux/macOS bir qatorli o'rnatuvchi
├── install.ps1               # Windows bir qatorli o'rnatuvchi
├── pyproject.toml            # [project.scripts] → toopdf, toopdf-bot
└── README.md
```

Eslatma: avvalgi `app.py` (Streamlit) va `.streamlit/` o'chirildi — loyiha endi sof CLI.

## Testlar

```bash
pip install -e ".[dev]"
pytest
```

## Litsenziya

MIT
