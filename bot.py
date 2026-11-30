import io
import logging
import os
import re
import sys
import time
import traceback

import qrcode
from dotenv import load_dotenv
from PIL import Image, ImageOps
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest, InvalidToken, NetworkError
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

URL_RE = re.compile(r"https?://\S+")
BARE_DOMAIN_RE = re.compile(r"(?:^|\s)(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?", re.I)
LOGO_RATIO = 0.2
MAX_CAPTION = 1024
MAX_QR_BYTES = 1200
RATE_WINDOW = 10
RATE_MAX = 5
# shortcut: rate limit disimpan di memori, hilang saat restart; pakai Redis/DB jika multi-instance.
_requests = {}
log = logging.getLogger(__name__)
WELCOME_TEXT = (
    "Selamat datang di Bot QR!\n\n"
    "Aku bisa:\n"
    "- Membuat QR dari link http:// atau https://\n"
    "- Membuat QR dengan foto/logo di tengah (foto + caption link)\n"
    "- Menyimpan hasil QR lewat tombol Unduh\n\n"
    "Pilih menu di bawah atau kirim link langsung.\n\n"
    "Dibuat oleh catranolanhkm."
)
GUIDE_TEXT = (
    "Cara pakai:\n"
    "1. Kirim link http:// atau https:// -> QR biasa\n"
    "2. Kirim foto dengan caption link -> QR dengan foto di tengah\n"
    "3. Pakai /qr <link> untuk QR cepat\n\n"
    "Tombol Unduh ada di bawah setiap QR."
)
PROMPT_TEXT = "Kirim link http:// atau https:// yang mau dijadikan QR."
SCHEME_HINT = "Link harus diawali http:// atau https://. Contoh: https://contoh.com"
MENU_KEYBOARD = InlineKeyboardMarkup([[
    InlineKeyboardButton("Buat QR", callback_data="buat_qr"),
    InlineKeyboardButton("Bantuan", callback_data="bantuan"),
    InlineKeyboardButton("Hapus QR", callback_data="hapus_qr"),
]])
BACK_KEYBOARD = InlineKeyboardMarkup([[
    InlineKeyboardButton("Kembali", callback_data="kembali"),
]])
PROMPT_KEYBOARD = InlineKeyboardMarkup([[
    InlineKeyboardButton("Bantuan", callback_data="bantuan"),
    InlineKeyboardButton("Kembali", callback_data="kembali"),
]])
GUIDE_KEYBOARD = InlineKeyboardMarkup([[
    InlineKeyboardButton("Buat QR", callback_data="buat_qr"),
    InlineKeyboardButton("Kembali", callback_data="kembali"),
]])
QR_KEYBOARD = InlineKeyboardMarkup([[
    InlineKeyboardButton("Unduh", callback_data="unduh"),
    InlineKeyboardButton("Kembali", callback_data="kembali"),
]])
MENU_ID = "menu_id"
MENU_TEXT = "menu_text"
QR_IDS = "qr_ids"


async def show_menu(context, chat_id, text, keyboard=MENU_KEYBOARD):
    if context.user_data.get(MENU_ID) and context.user_data.get(MENU_TEXT) == text:
        return
    message_id = context.user_data.get(MENU_ID)
    if message_id:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text, reply_markup=keyboard
            )
            context.user_data[MENU_TEXT] = text
            return
        except BadRequest:
            pass
    message = await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=keyboard)
    context.user_data[MENU_ID] = message.message_id
    context.user_data[MENU_TEXT] = text


async def clear_menu(context, chat_id):
    message_id = context.user_data.pop(MENU_ID, None)
    context.user_data.pop(MENU_TEXT, None)
    if message_id:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
        except BadRequest:
            pass


async def clear_qr(context, chat_id):
    removed = 0
    for message_id in context.user_data.pop(QR_IDS, []):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
            removed += 1
        except BadRequest:
            pass
    return removed


def extract_url(text):
    match = URL_RE.search(text or "")
    return match.group(0).rstrip(".,;:!)]}>\"'") if match else None


def looks_like_bare_domain(text):
    return bool(BARE_DOMAIN_RE.search(text or ""))


def rate_limited(chat_id):
    now = time.monotonic()
    hits = [t for t in _requests.get(chat_id, ()) if now - t < RATE_WINDOW]
    if len(hits) >= RATE_MAX:
        return True
    hits.append(now)
    if len(_requests) > 1000:
        _requests.clear()
    _requests[chat_id] = hits
    return False


def rate_wait(chat_id):
    now = time.monotonic()
    hits = [t for t in _requests.get(chat_id, ()) if now - t < RATE_WINDOW]
    if len(hits) < RATE_MAX:
        return 0
    return int(RATE_WINDOW - (now - hits[0])) + 1


async def rate_check(update, context):
    chat_id = update.effective_chat.id
    if rate_limited(chat_id):
        wait = rate_wait(chat_id)
        log.warning("chat=%s rate-limited wait=%ss", chat_id, wait)
        await show_menu(context, chat_id, f"Terlalu banyak permintaan. Tunggu {wait} detik lagi.")
        return True
    return False


def make_qr(url, logo=None):
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")

    if logo is not None:
        side = int(img.width * LOGO_RATIO)
        thumb = ImageOps.fit(logo.convert("RGB"), (side, side), method=Image.Resampling.LANCZOS)
        thumb = ImageOps.expand(thumb, border=max(2, side // 10), fill="white")
        img.paste(thumb, ((img.width - thumb.width) // 2, (img.height - thumb.height) // 2))

    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


async def reply_qr(update, context, url, logo=None):
    chat_id = update.effective_chat.id
    if len(url.encode("utf-8")) > MAX_QR_BYTES:
        log.warning("chat=%s link terlalu panjang", chat_id)
        await show_menu(context, chat_id, "Link terlalu panjang untuk dibuat QR.", BACK_KEYBOARD)
        return
    try:
        await context.bot.send_chat_action(chat_id=chat_id, action="upload_photo")
    except Exception:
        pass
    try:
        photo = make_qr(url, logo)
    except Exception:
        log.exception("chat=%s gagal membuat QR", chat_id)
        await show_menu(context, chat_id, "Gagal membuat QR dari link itu.", BACK_KEYBOARD)
        return
    await clear_menu(context, chat_id)
    caption = url if len(url) <= MAX_CAPTION else None
    message = await update.message.reply_photo(photo=photo, caption=caption, reply_markup=QR_KEYBOARD)
    log.info("chat=%s qr-created bytes=%s logo=%s", chat_id, len(photo.getvalue()), logo is not None)
    if getattr(message, "message_id", None):
        # shortcut: hanya pesan QR yang dikirim sejak bot hidup; Telegram menolak hapus pesan >48 jam.
        context.user_data.setdefault(QR_IDS, []).append(message.message_id)
    if caption is None:
        await show_menu(context, chat_id, url)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_menu(context, update.effective_chat.id, WELCOME_TEXT, MENU_KEYBOARD)


async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    chat_id = query.message.chat_id
    log.info("chat=%s button=%s", chat_id, query.data)
    if query.data != "unduh" and query.message.message_id != context.user_data.get(MENU_ID):
        try:
            await query.edit_message_reply_markup(reply_markup=None)
        except BadRequest:
            pass
    if query.data == "unduh":
        try:
            file = await query.message.photo[-1].get_file()
            data = bytes(await file.download_as_bytearray())
        except Exception:
            await query.answer("QR tidak bisa diunduh. Kirim ulang link.", show_alert=True)
            return
        await query.message.reply_document(document=io.BytesIO(data), filename="qr.png")
        await query.answer("QR dikirim sebagai qr.png.")
        try:  # tombol unduh dilepas supaya tidak menumpuk dokumen; QR tetap di chat
            await query.edit_message_reply_markup(reply_markup=BACK_KEYBOARD)
        except BadRequest:
            pass
        return
    if query.data == "hapus_qr":
        removed = await clear_qr(context, chat_id)
        await query.answer(f"{removed} QR lama dihapus." if removed else "Tidak ada QR lama.")
        return
    if query.data == "bantuan":
        text, keyboard = GUIDE_TEXT, GUIDE_KEYBOARD
    elif query.data == "kembali":
        text, keyboard = WELCOME_TEXT, MENU_KEYBOARD
    else:
        text, keyboard = PROMPT_TEXT, PROMPT_KEYBOARD
    if context.user_data.get(MENU_TEXT) == text:
        await query.answer(text, show_alert=True)
        return
    await query.answer()
    await show_menu(context, chat_id, text, keyboard)


async def on_error(update, context: ContextTypes.DEFAULT_TYPE):
    chat = getattr(update, "effective_chat", None)
    log.exception("handler error chat=%s", getattr(chat, "id", None))
    with open("bot.log", "a", encoding="utf-8") as log_file:
        traceback.print_exception(type(context.error), context.error, context.error.__traceback__, file=log_file)
    if chat:
        try:
            await context.bot.send_message(chat.id, "Terjadi kesalahan. Coba kirim link lagi.")
        except Exception:
            pass


async def qr_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    log.info("chat=%s request=qr-command", chat_id)
    if await rate_check(update, context):
        return
    args = " ".join(context.args)
    url = extract_url(args)
    if not url:
        text = SCHEME_HINT if looks_like_bare_domain(args) else "Contoh: /qr https://contoh.com"
        await show_menu(context, update.effective_chat.id, text, BACK_KEYBOARD)
        return
    await reply_qr(update, context, url)


async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log.info("chat=%s request=text", update.effective_chat.id)
    if await rate_check(update, context):
        return
    raw = update.message.text or ""
    url = extract_url(raw)
    if not url:
        text = SCHEME_HINT if looks_like_bare_domain(raw) else PROMPT_TEXT
        await show_menu(context, update.effective_chat.id, text, PROMPT_KEYBOARD)
        return
    await reply_qr(update, context, url)


async def photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log.info("chat=%s request=photo", update.effective_chat.id)
    if await rate_check(update, context):
        return
    caption = update.message.caption or ""
    url = extract_url(caption)
    if not url:
        text = SCHEME_HINT if looks_like_bare_domain(caption) else "Tambahkan link pada caption foto, misalnya: https://contoh.com"
        await show_menu(context, update.effective_chat.id, text, BACK_KEYBOARD)
        return
    try:
        file = await update.message.photo[-1].get_file()
        logo = Image.open(io.BytesIO(bytes(await file.download_as_bytearray())))
    except Exception:
        await show_menu(context, update.effective_chat.id, "Foto tidak bisa dibaca. Kirim file PNG/JPG dengan caption link.", BACK_KEYBOARD)
        return
    await reply_qr(update, context, url, logo)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    load_dotenv()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN sebelum menjalankan bot.")

    app = ApplicationBuilder().token(token).build()
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("qr", qr_command))
    app.add_handler(CallbackQueryHandler(button_callback))
    app.add_handler(MessageHandler(filters.PHOTO, photo_message))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_message))
    app.add_error_handler(on_error)
    logging.getLogger("telegram.ext").setLevel(logging.CRITICAL)  # pesan error ditampilkan sendiri di bawah
    logging.getLogger("httpx").setLevel(logging.WARNING)  # jangan cetak URL API yang memuat token
    try:
        app.run_polling()
    except InvalidToken:
        raise SystemExit("Token tidak valid. Periksa TELEGRAM_BOT_TOKEN di .env.")
    except NetworkError as exc:
        raise SystemExit(f"Gagal terhubung ke Telegram: {exc}")
    except KeyboardInterrupt:
        print("Bot dihentikan.")


if __name__ == "__main__":
    main()
