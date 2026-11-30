import asyncio
import os
import tempfile
from types import SimpleNamespace

from PIL import Image

from bot import (
    BACK_KEYBOARD,
    GUIDE_KEYBOARD,
    GUIDE_TEXT,
    MAX_CAPTION,
    MAX_QR_BYTES,
    MENU_ID,
    MENU_KEYBOARD,
    MENU_TEXT,
    PROMPT_KEYBOARD,
    PROMPT_TEXT,
    QR_KEYBOARD,
    QR_IDS,
    RATE_MAX,
    RATE_WINDOW,
    SCHEME_HINT,
    WELCOME_TEXT,
    button_callback,
    clear_menu,
    clear_qr,
    extract_url,
    looks_like_bare_domain,
    make_qr,
    rate_check,
    rate_limited,
    rate_wait,
    reply_qr,
    show_menu,
    start,
    on_error,
    text_message,
)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.edited = []
        self.deleted = []
        self.actions = []
        self.next_id = 1

    async def send_message(self, chat_id, text, reply_markup=None):
        self.sent.append((chat_id, text, reply_markup))
        message = SimpleNamespace(message_id=self.next_id)
        self.next_id += 1
        return message

    async def edit_message_text(self, chat_id, message_id, text, reply_markup=None):
        self.edited.append((chat_id, message_id, text, reply_markup))

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))

    async def send_chat_action(self, chat_id, action=None):
        self.actions.append((chat_id, action))


def make_context(bot):
    return SimpleNamespace(bot=bot, user_data={})


def make_update(message, chat_id=7):
    return SimpleNamespace(message=message, effective_chat=SimpleNamespace(id=chat_id))


def test_extract_url():
    assert extract_url("lihat https://contoh.com/a?b=1 ya") == "https://contoh.com/a?b=1"
    assert extract_url("https://contoh.com.") == "https://contoh.com"
    assert extract_url("bukan link") is None
    assert extract_url(None) is None


def test_looks_like_bare_domain():
    assert looks_like_bare_domain("google.com")
    assert looks_like_bare_domain("www.contoh.co.id/path")
    assert not looks_like_bare_domain("halo")
    assert not looks_like_bare_domain("1.5")
    assert not looks_like_bare_domain("https://contoh.com")


def test_text_message_without_scheme():
    bot = FakeBot()
    asyncio.run(text_message(make_update(SimpleNamespace(text="google.com")), make_context(bot)))
    assert bot.sent == [(7, SCHEME_HINT, PROMPT_KEYBOARD)]

    bot = FakeBot()
    asyncio.run(text_message(make_update(SimpleNamespace(text="halo")), make_context(bot)))
    assert bot.sent == [(7, PROMPT_TEXT, PROMPT_KEYBOARD)]


def test_make_qr():
    plain = make_qr("https://contoh.com")
    assert plain.read(8) == b"\x89PNG\r\n\x1a\n"

    logo = Image.new("RGB", (600, 300), "red")
    with_logo = make_qr("https://contoh.com", logo)
    assert with_logo.read(8) == b"\x89PNG\r\n\x1a\n"
    assert len(with_logo.getvalue()) > 0


def test_start():
    assert "catranolanhkm" in WELCOME_TEXT
    bot = FakeBot()
    asyncio.run(start(make_update(None), make_context(bot)))
    assert bot.sent == [(7, WELCOME_TEXT, MENU_KEYBOARD)]


def test_show_menu():
    bot = FakeBot()
    context = make_context(bot)

    asyncio.run(show_menu(context, 7, WELCOME_TEXT, MENU_KEYBOARD))
    assert bot.sent == [(7, WELCOME_TEXT, MENU_KEYBOARD)]
    assert context.user_data[MENU_ID] == 1

    asyncio.run(show_menu(context, 7, WELCOME_TEXT, MENU_KEYBOARD))
    assert len(bot.sent) == 1
    assert bot.edited == []

    asyncio.run(show_menu(context, 7, PROMPT_TEXT, PROMPT_KEYBOARD))
    assert bot.edited == [(7, 1, PROMPT_TEXT, PROMPT_KEYBOARD)]

    asyncio.run(clear_menu(context, 7))
    assert bot.deleted == [(7, 1)]
    assert context.user_data == {}


class FakeQuery:
    def __init__(self, data, message_id):
        self.data = data
        self.answers = []
        self.removed = False
        self.markups = []
        self.documents = []
        self.message = SimpleNamespace(
            message_id=message_id,
            chat_id=7,
            photo=[SimpleNamespace(get_file=self._get_file)],
            reply_document=self._reply_document,
        )

    async def answer(self, text=None, show_alert=None):
        self.answers.append((text, show_alert))

    async def edit_message_reply_markup(self, reply_markup=None):
        if reply_markup is None:
            self.removed = True
        self.markups.append(reply_markup)

    async def _get_file(self):
        return SimpleNamespace(download_as_bytearray=self._download)

    async def _download(self):
        return bytearray(b"qr-bytes")

    async def _reply_document(self, document=None, filename=None):
        self.documents.append((document.getvalue(), filename))


def test_button_callback():
    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 5
    context.user_data[MENU_TEXT] = WELCOME_TEXT
    query = FakeQuery("buat_qr", 5)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.answers == [(None, None)]
    assert not query.removed
    assert bot.edited == [(7, 5, PROMPT_TEXT, PROMPT_KEYBOARD)]

    bot = FakeBot()
    context = make_context(bot)
    query = FakeQuery("bantuan", 99)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.removed
    assert bot.sent == [(7, GUIDE_TEXT, GUIDE_KEYBOARD)]

    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 5
    context.user_data[MENU_TEXT] = GUIDE_TEXT
    query = FakeQuery("kembali", 99)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.removed
    assert bot.edited == [(7, 5, WELCOME_TEXT, MENU_KEYBOARD)]

    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 5
    context.user_data[MENU_TEXT] = GUIDE_TEXT
    query = FakeQuery("bantuan", 5)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.answers == [(GUIDE_TEXT, True)]
    assert bot.sent == []
    assert bot.edited == []

    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 5
    context.user_data[MENU_TEXT] = WELCOME_TEXT
    query = FakeQuery("kembali", 5)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.answers == [(WELCOME_TEXT, True)]
    assert bot.sent == []
    assert bot.edited == []

    bot = FakeBot()
    context = make_context(bot)
    query = FakeQuery("unduh", 99)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert not query.removed
    assert query.documents == [(b"qr-bytes", "qr.png")]
    assert query.answers == [("QR dikirim sebagai qr.png.", None)]
    assert query.markups == [BACK_KEYBOARD]
    assert bot.sent == []


class FakeMessage:
    def __init__(self):
        self.captions = []
        self.markups = []

    async def reply_photo(self, photo=None, caption=None, reply_markup=None):
        self.captions.append(caption)
        self.markups.append(reply_markup)
        return SimpleNamespace(message_id=42)


def test_clear_qr():
    bot = FakeBot()
    context = make_context(bot)
    context.user_data[QR_IDS] = [4, 5]
    assert asyncio.run(clear_qr(context, 7)) == 2
    assert bot.deleted == [(7, 4), (7, 5)]
    assert QR_IDS not in context.user_data
    assert asyncio.run(clear_qr(context, 7)) == 0


def test_hapus_qr_button():
    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 5
    context.user_data[QR_IDS] = [11]
    query = FakeQuery("hapus_qr", 5)
    asyncio.run(button_callback(SimpleNamespace(callback_query=query), context))
    assert query.answers == [("1 QR lama dihapus.", None)]
    assert bot.deleted == [(7, 11)]
    assert QR_IDS not in context.user_data


def test_reply_qr_caption():
    message = FakeMessage()
    bot = FakeBot()
    context = make_context(bot)
    asyncio.run(reply_qr(make_update(message), context, "https://contoh.com"))
    assert message.captions == ["https://contoh.com"]
    assert message.markups == [QR_KEYBOARD]
    assert bot.actions == [(7, "upload_photo")]
    assert bot.sent == []
    assert context.user_data[QR_IDS] == [42]

    long_url = "https://contoh.com/" + "a" * (MAX_CAPTION + 1)
    message = FakeMessage()
    bot = FakeBot()
    asyncio.run(reply_qr(make_update(message), make_context(bot), long_url))
    assert message.captions == [None]
    assert bot.actions == [(7, "upload_photo")]
    assert bot.sent == [(7, long_url, MENU_KEYBOARD)]

    huge_url = "https://contoh.com/" + "a" * MAX_QR_BYTES
    message = FakeMessage()
    bot = FakeBot()
    asyncio.run(reply_qr(make_update(message), make_context(bot), huge_url))
    assert message.captions == []
    assert bot.sent == [(7, "Link terlalu panjang untuk dibuat QR.", BACK_KEYBOARD)]


def test_reply_qr_clears_menu():
    bot = FakeBot()
    context = make_context(bot)
    context.user_data[MENU_ID] = 3
    context.user_data[MENU_TEXT] = PROMPT_TEXT
    asyncio.run(reply_qr(make_update(FakeMessage()), context, "https://contoh.com"))
    assert bot.deleted == [(7, 3)]
    assert MENU_ID not in context.user_data
    assert context.user_data[QR_IDS] == [42]


def test_rate_limited():
    assert all(not rate_limited(999) for _ in range(RATE_MAX))
    assert rate_limited(999)


def test_on_error():
    bot = FakeBot()
    context = SimpleNamespace(bot=bot, error=ValueError("boom"))
    with tempfile.TemporaryDirectory() as temp:
        old = os.getcwd()
        os.chdir(temp)
        try:
            asyncio.run(on_error(SimpleNamespace(effective_chat=SimpleNamespace(id=7)), context))
        finally:
            os.chdir(old)
    assert bot.sent == [(7, "Terjadi kesalahan. Coba kirim link lagi.", None)]


def test_rate_check():
    bot = FakeBot()
    context = make_context(bot)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=998))
    for _ in range(RATE_MAX):
        assert not asyncio.run(rate_check(update, context))
    assert bot.sent == []
    assert asyncio.run(rate_check(update, context))
    assert bot.sent == [(998, f"Terlalu banyak permintaan. Tunggu {rate_wait(998)} detik lagi.", MENU_KEYBOARD)]
    assert 1 <= rate_wait(998) <= RATE_WINDOW
    assert rate_wait(997) == 0


if __name__ == "__main__":
    test_extract_url()
    test_looks_like_bare_domain()
    test_text_message_without_scheme()
    test_make_qr()
    test_start()
    test_show_menu()
    test_button_callback()
    test_clear_qr()
    test_hapus_qr_button()
    test_reply_qr_caption()
    test_reply_qr_clears_menu()
    test_on_error()
    test_rate_limited()
    test_rate_check()
    print("ok")