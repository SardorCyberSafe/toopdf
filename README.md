# Toopdf CLI

**To'liq CLI** PDF bilan ishlash vositasi — brauzer, server yoki qo'shimcha ilovasiz. Terminal va Telegram orqali PDF tarjima, konvertatsiya va boshqa amallar.

> 💡 **Barcha vositalar bepul!** Hech qanday to'lov yoki obuna talab qilinmaydi. PDF bilan bog'liq barcha amallarni tekin bajaring.
>
> ⚠️ Streamlit web interfeysi butunlay olib tashlandi — loyiha endi **faqat CLI** sifatida ishlaydi.

## 🚀 Tez o'rnatish va ishga tushirish (Linux / macOS / Windows)

Talab: **Python 3.10+** (`python3 --version` bilan tekshiring). Quyidagi 3 usuldan birini tanlang — uddasi ham bir xil `toopdf` buyrug'ini beradi.

### Usul 1 — GitHub'dan `git clone` qilib (eng batafsil yo'l, barcha OS lar)

**1-qadam. Repo'ni klonlang:**
```bash
git clone https://github.com/toopdf/toopdf.git
cd toopdf
```
> Git o'rnatilmagan bo'lsa: [git-scm.com/downloads](https://git-scm.com/downloads) — yoki GitHub sahifasida green **"Code" → "Download ZIP"** tugmasini bosib, ZIP ni ochib, papkaga `cd` qiling.

**2-qadam. Virtual muhit yarating (tavsiya, majburiy emas):**
```bash
# Linux / macOS
python3 -m venv .venv && source .venv/bin/activate

# Windows (CMD)
py -m venv .venv && .venv\Scripts\activate.bat

# Windows (PowerShell)
py -m venv .venv && .venv\Scripts\Activate.ps1
```

**3-qadam. O'rnating:**
```bash
pip install -e .
```

**4-qadam. Ishga tushiring:**
```bash
toopdf --help                              # yordam
toopdf list-tools                          # mavjud vositalar ro'yxati
toopdf translate hujjat.pdf --from en --to uz   # birinchi tarjima!
```

> O'rnatmasdan ham ishga tushirish mumkin (repo papkasida turganda):
> ```bash
> pip install -r requirements.txt
> python -m toopdf --help
> ```

Agar `toopdf: command not found` chiqsa — 2-qadamdagi virtual muhit faollashmagan, uni qayta aktivlashtiring yoki `python -m toopdf --help` deb ishlatib ko'ring.

### Usul 2 — PyPI dan pip/pipx orqali (eng tez)

```bash
pipx install toopdf        # eng toza usul (tizimni ifloslamaydi)
# yoki
pip install toopdf         # oddiy pip
```

### Usul 3 — Bir qatorli skript (repo klonlangan holda, hamma narsani avtomat qiladi)

```bash
# Linux / macOS
bash install.sh

# Windows (PowerShell)
powershell -ExecutionPolicy Bypass -File install.ps1
```

Skript avtomatik: Python versiyasini tekshiradi → virtualenv yaratadi → `toopdf` ni PATH'ga qo'yadi. Tizimga hech narsa zarar yetkazmaydi.

### ✅ O'rnatish to'g'ri bo'lganini tekshirish

```bash
toopdf --version    # toopdf version 0.4.x chiqishi kerak
which toopdf        # Linux/macOS — yo'lni ko'rsatadi
where toopdf        # Windows — yo'lni ko'rsatadi
```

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
toopdf list-tools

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
│       ├── __main__.py       # python -m toopdf (o'rnatmasdan ishga tushirish)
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
