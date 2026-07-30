"""Telegram bot for Toopdf — PDF processing via Telegram.

Usage:
    export TOOPDF_BOT_TOKEN="your:bot_token"
    toopdf-bot

Or:
    python -m toopdf.bot
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

from loguru import logger

from toopdf.client import Toopdf

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

BOT_TOKEN: str = os.getenv("TOOPDF_BOT_TOKEN", "")
ALLOWED_USERS: list[int] = [
    int(x) for x in os.getenv("TOOPDF_BOT_ALLOWED_USERS", "").split(",") if x
]
MAX_FILE_SIZE_MB: int = int(os.getenv("TOOPDF_MAX_FILE_SIZE_MB", "50"))

# ---------------------------------------------------------------------------
# Fallback: if python-telegram-bot not installed, show helpful message
# ---------------------------------------------------------------------------

try:
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
    from telegram.ext import (
        Application,
        ApplicationBuilder,
        CallbackQueryHandler,
        CommandHandler,
        ContextTypes,
        MessageHandler,
        filters,
    )
except ImportError:
    msg = (
        "python-telegram-bot is not installed.\n"
        "Install it with: pip install toopdf[bot]\n"
        "Or: pip install python-telegram-bot>=20.0"
    )
    raise ImportError(msg)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

WELCOME_TEXT = (
    "🤖 <b>Toopdf Bot</b>\n\n"
    "PDF bilan ishlashning eng oson usuli.\n"
    "Menga PDF fayl yuboring yoki quyidagi buyruqlardan foydalaning:\n\n"
    "/list — barcha vositalar ro'yxati\n"
    "/help — yordam\n"
    "/cancel — bekor qilish"
)

HELP_TEXT = (
    "<b>Qanday ishlaydi?</b>\n\n"
    "1️⃣ Menga PDF fayl yuboring\n"
    "2️⃣ Qaysi vositani ishlatishni tanlang\n"
    "3️⃣ Natijani qabul qiling\n\n"
    "<b>Mavjud buyruqlar:</b>\n"
    "/list — vositalar ro'yxati\n"
    "/translate_en — ingliz tilidan tarjima\n"
    "/translate_uz — o'zbek tiliga tarjima\n"
    "/help — yordam\n"
    "/cancel — bekor qilish\n\n"
    f"<b>Cheklovlar:</b>\n"
    f"• Maksimal fayl hajmi: {MAX_FILE_SIZE_MB} MB\n"
    "• Qo'llab-quvvatlanadigan format: PDF"
)

TOOL_CATEGORIES: dict[str, list[str]] = {
    "🔄 Konvertatsiya": [
        "pdf-to-word", "pdf-to-jpg", "pdf-to-excel",
        "pdf-to-ppt", "pdf-to-image", "word-to-pdf",
        "jpg-to-pdf", "html-to-pdf",
    ],
    "🌐 Tarjima": ["translate"],
    "✂️ Tahrirlash": [
        "merge-pdf", "split-pdf", "compress-pdf",
        "rotate-pdf-pages", "delete-pdf-pages",
        "extract-pdf-pages", "crop-pdf", "resize-pdf",
    ],
    "🛡️ Himoya": [
        "encrypt-pdf", "unlock-pdf", "watermark-pdf",
        "redact-pdf",
    ],
    "🔍 Boshqa": [
        "ocr-pdf", "repair-pdf", "grayscale-pdf",
        "extract-text-from-pdf", "extract-images-from-pdf",
        "chat-with-pdf",
    ],
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _build_tools_keyboard() -> InlineKeyboardMarkup:
    """Build an inline keyboard with tool categories."""
    buttons = []
    for category, tools in TOOL_CATEGORIES.items():
        buttons.append([InlineKeyboardButton(
            category, callback_data=f"cat_{category}"
        )])
        row = []
        for tool in tools:
            label = tool.replace("-", " ").title()
            if len(label) > 20:
                label = label[:18] + "…"
            row.append(InlineKeyboardButton(
                label, callback_data=f"tool_{tool}"
            ))
        # Split into rows of 2
        for i in range(0, len(row), 2):
            buttons.append(row[i:i + 2])
    buttons.append([InlineKeyboardButton("❌ Bekor qilish", callback_data="cancel")])
    return InlineKeyboardMarkup(buttons)


def _build_category_keyboard(category: str) -> InlineKeyboardMarkup:
    """Build inline keyboard for tools in a specific category."""
    tools = TOOL_CATEGORIES.get(category, [])
    buttons = []
    for tool in tools:
        label = tool.replace("-", " ").title()
        buttons.append([InlineKeyboardButton(label, callback_data=f"tool_{tool}")])
    buttons.append([InlineKeyboardButton("⬅️ Orqaga", callback_data="back_to_tools")])
    return InlineKeyboardMarkup(buttons)


def _format_size(size_bytes: int) -> str:
    for unit in ("B", "KB", "MB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} GB"


async def _check_access(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Check if user is allowed to use the bot."""
    if not ALLOWED_USERS:
        return True  # No restriction
    user_id = update.effective_user.id if update.effective_user else 0
    if user_id in ALLOWED_USERS:
        return True
    await update.message.reply_text("❌ Sizga ruxsat berilmagan.")
    return False


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /start command."""
    if not await _check_access(update, context):
        return
    await update.message.reply_html(WELCOME_TEXT)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /help command."""
    if not await _check_access(update, context):
        return
    await update.message.reply_html(HELP_TEXT)


async def list_tools(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /list command — show tool categories."""
    if not await _check_access(update, context):
        return
    keyboard = _build_tools_keyboard()
    await update.message.reply_text(
        "📋 <b>Mavjud vositalar:</b>\nKategoriyani tanlang:",
        reply_markup=keyboard,
        parse_mode="HTML",
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle /cancel command."""
    context.user_data.clear()
    await update.message.reply_text("✅ Bekor qilindi.", reply_markup=None)


# ---------------------------------------------------------------------------
# Callback query handler
# ---------------------------------------------------------------------------


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle inline keyboard button presses."""
    query = update.callback_query
    await query.answer()

    data = query.data

    if data == "cancel":
        context.user_data.clear()
        await query.edit_message_text("✅ Bekor qilindi.")
        return

    if data == "back_to_tools":
        keyboard = _build_tools_keyboard()
        await query.edit_message_text(
            "📋 <b>Mavjud vositalar:</b>\nKategoriyani tanlang:",
            reply_markup=keyboard,
            parse_mode="HTML",
        )
        return

    if data.startswith("cat_"):
        category = data[4:]
        keyboard = _build_category_keyboard(category)
        await query.edit_message_text(
            f"📂 <b>{category}</b>\nVositani tanlang:",
            reply_markup=keyboard,
            parse_mode="HTML",
        )
        return

    if data.startswith("tool_"):
        tool = data[5:]
        context.user_data["selected_tool"] = tool
        await query.edit_message_text(
            f"✅ <b>{tool.replace('-', ' ').title()}</b> tanlandi.\n\n"
            f"Endi menga PDF fayl yuboring.",
            parse_mode="HTML",
        )
        return


# ---------------------------------------------------------------------------
# File handler
# ---------------------------------------------------------------------------


async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle PDF file upload."""
    if not await _check_access(update, context):
        return

    doc = update.message.document
    if not doc:
        return

    # Check file extension
    if not doc.file_name or not doc.file_name.lower().endswith(".pdf"):
        await update.message.reply_text(
            "❌ Iltimos, faqat PDF fayl yuboring."
        )
        return

    # Check file size
    if doc.file_size and doc.file_size > MAX_FILE_SIZE_MB * 1024 * 1024:
        await update.message.reply_text(
            f"❌ Fayl juda katta. Maksimal: {MAX_FILE_SIZE_MB} MB."
        )
        return

    # Get selected tool
    tool = context.user_data.get("selected_tool", "translate")

    # Download file
    status_msg = await update.message.reply_text("⏳ Yuklab olinmoqda...")

    try:
        file = await doc.get_file()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
            await file.download_to_drive(tmp.name)
            tmp_path = Path(tmp.name)

        file_size = tmp_path.stat().st_size
        await status_msg.edit_text(
            f"✅ Fayl yuklandi: {doc.file_name} ({_format_size(file_size)})\n"
            f"🔄 <b>{tool.replace('-', ' ').title()}</b> ishlatilmoqda...",
            parse_mode="HTML",
        )

        # Process with Toopdf
        with Toopdf() as api:
            if tool == "translate":
                result_path = api.translate(
                    tmp_path,
                    from_lang=context.user_data.get("from_lang", "en"),
                    to_lang=context.user_data.get("to_lang", "uz"),
                )
            else:
                result = api.convert(tool, tmp_path)
                # For convert, result is ConvertResult with download_url
                # We'd need to download it — but for simplicity, convert returns
                # the API result which may have a download_url
                result_path = None

        if result_path and result_path.exists():
            with open(result_path, "rb") as f:
                await update.message.reply_document(
                    document=f,
                    filename=f"toopdf_{result_path.name}",
                    caption=f"✅ <b>{tool.replace('-', ' ').title()}</b> bajarildi!",
                    parse_mode="HTML",
                )
            result_path.unlink(missing_ok=True)
        else:
            await update.message.reply_text(
                f"✅ <b>{tool.replace('-', ' ').title()}</b> bajarildi!\n"
                f"Natija: {result}",
                parse_mode="HTML",
            )

    except Exception as exc:
        logger.error(f"Bot error: {exc}")
        await update.message.reply_text(
            f"❌ Xatolik yuz berdi: {str(exc)[:200]}"
        )

    finally:
        # Cleanup
        if "tmp_path" in dir():
            tmp_path.unlink(missing_ok=True)
        context.user_data.pop("selected_tool", None)
        try:
            await status_msg.delete()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Error handler
# ---------------------------------------------------------------------------


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors."""
    logger.error(f"Bot error: {context.error}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def run_bot() -> None:
    """Run the Telegram bot (blocking)."""
    if not BOT_TOKEN:
        logger.error(
            "TOOPDF_BOT_TOKEN environment variable is not set.\n"
            "Set it to your Telegram bot token.\n"
            "Get one from https://t.me/botfather"
        )
        return

    app: Application = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .build()
    )

    # Register handlers
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("list", list_tools))
    app.add_handler(CommandHandler("cancel", cancel))
    app.add_handler(CallbackQueryHandler(button_handler))
    app.add_handler(MessageHandler(filters.Document.PDF, handle_document))
    app.add_error_handler(error_handler)

    logger.info("Toopdf bot ishladi...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


def main() -> None:
    """Entry point for the bot."""
    run_bot()


if __name__ == "__main__":
    main()
