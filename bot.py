import asyncio
import io
import logging
import os
import re

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from telethon import TelegramClient
from telethon.events import NewMessage
from telethon.sessions import StringSession

import config
from session_utils import (
    session_bytes_to_string,
    str_to_export_str,
    export_str_to_str,
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bot")

PERSIST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "session_str.txt")

# Ищем коды как изолированные числа нужной длины
RE_CODE = re.compile(r"(?<!\d)(\d{4,8})(?!\d)")

bot = Bot(token=config.BOT_TOKEN)
dp = Dispatcher()

user_client: TelegramClient | None = None


def load_persisted_session() -> str:
    """Возвращает «сырую» StringSession. Принимает и base64 (env-форма), и чистую строку."""
    raw = config.SESSION_STRING
    if os.path.exists(PERSIST_FILE):
        try:
            with open(PERSIST_FILE, "r", encoding="utf-8") as f:
                data = f.read().strip()
                if data:
                    raw = data
        except Exception:
            pass
    if not raw:
        return ""
    # если это base64-упаковка (env-форма) — раскодируем
    try:
        return export_str_to_str(raw)
    except Exception:
        return raw


def save_persisted_session(session_str: str):
    with open(PERSIST_FILE, "w", encoding="utf-8") as f:
        f.write(str_to_export_str(session_str))


def is_owner(user_id) -> bool:
    return config.ADMIN_ID and user_id == config.ADMIN_ID


async def create_logged_client(session_str: str) -> TelegramClient:
    c = TelegramClient(StringSession(session_str), config.API_ID, config.API_HASH)
    await c.connect()
    if not await c.is_user_authorized():
        await c.disconnect()
        raise RuntimeError("Сессия не авторизована в аккаунте")
    return c


def describe(me) -> str:
    parts = [me.first_name or ""]
    if getattr(me, "username", None):
        parts.append(f"@{me.username}")
    if getattr(me, "phone", None):
        parts.append(f"({me.phone})")
    return " ".join(parts).strip() or str(me.id)


async def attach_code_handler():
    """Регистрирует слушатель новых сообщений аккаунта -> пересылка кодов."""
    global user_client
    if user_client is None:
        return

    @user_client.on(NewMessage(incoming=True))
    async def handler(event):
        try:
            text = event.raw_text or ""
            m = RE_CODE.search(text)
            if not m:
                return
            code = m.group(1)
            who = ""
            try:
                s = event.sender
                who = getattr(s, "username", "") or getattr(s, "phone", "") or f"id{s.id}"
            except Exception:
                pass
            caption = f"🔑 <b>Код:</b> <code>{code}</code>\nОт: <i>{who or 'неизвестно'}</i>"
            # номер аккаунта, на который пойдёт вход
            try:
                me = await user_client.get_me()
                phone = getattr(me, "phone", None)
                if phone:
                    caption += f"\n📱 Номер аккаунта: <code>+{phone}</code>"
            except Exception:
                pass
            await bot.send_message(config.ADMIN_ID, caption, parse_mode="HTML")
            try:
                await bot.forward_message(config.ADMIN_ID, event.chat_id, event.id)
            except Exception:
                pass
            log.info("Forwarded code %s from %s", code, who)
        except Exception as e:
            log.exception("code handler error: %s", e)

    log.info("Слушатель кодов привязан к аккаунту")


@dp.message(Command("start", "help"))
async def cmd_help(message: types.Message):
    await message.answer(
        "Отправь мне файл сессии Telethon (.session) — я подключусь и буду "
        "пересылать тебе все коды входа этого аккаунта.\n\n"
        "/status — статус подключения\n"
        "/stop — отключить аккаунт"
    )


@dp.message(Command("status"))
async def cmd_status(message: types.Message):
    if not is_owner(message.from_user.id):
        return
    if user_client and user_client.is_connected():
        try:
            me = await user_client.get_me()
            await message.answer(f"Аккаунт подключен: {describe(me)}")
        except Exception:
            await message.answer("Аккаунт подключен")
    else:
        await message.answer("Аккаунт не подключен. Отправь файл .session")


@dp.message(Command("stop"))
async def cmd_stop(message: types.Message):
    global user_client
    if not is_owner(message.from_user.id):
        return
    if user_client:
        await user_client.disconnect()
        user_client = None
    await message.answer("Аккаунт отключен")


@dp.message(F.document)
async def on_session_file(message: types.Message):
    global user_client
    if not is_owner(message.from_user.id):
        await message.answer("Нет доступа")
        return

    doc = message.document
    if not doc.file_name.endswith(".session"):
        await message.answer("Это не .session файл. Пришли именно файл Telethon-сессии.")
        return

    await message.answer("Принял файл, обрабатываю…")
    file_data = io.BytesIO()
    await bot.download(doc, destination=file_data)
    file_data.seek(0)
    data = file_data.read()

    try:
        session_str = session_bytes_to_string(data, config.API_ID, config.API_HASH)
    except Exception as e:
        log.exception("convert failed")
        await message.answer(f"Не смог прочитать сессию: {e}")
        return

    # проверяем живость сессии
    try:
        probe = await create_logged_client(session_str)
        me = await probe.get_me()
        await probe.disconnect()
    except Exception as e:
        log.exception("probe failed")
        await message.answer(f"Сессия прочитана, но не удалось войти в аккаунт: {e}")
        return

    # отключаем старый клиент и ставим новый
    if user_client:
        try:
            await user_client.disconnect()
        except Exception:
            pass
    user_client = await create_logged_client(session_str)
    save_persisted_session(session_str)
    await attach_code_handler()

    await message.answer(
        f"✅ Аккаунт подключен: <b>{describe(me)}</b>\n"
        "Теперь пересылаю тебе коды входа.\n\n"
        "💾 Сессия сохранена на диске и в env-строке (ниже). Скопируй её в "
        "переменную SESSION_STRING (см. README), чтобы подключаться без загрузки "
        "файла после рестарта.\n\n<code>{0}</code>".format(
            str_to_export_str(session_str)
        ),
        parse_mode="HTML",
    )


async def main():
    global user_client
    session_str = load_persisted_session()
    if session_str:
        try:
            user_client = await create_logged_client(session_str)
            me = await user_client.get_me()
            log.info("Загружена сохранённая сессия: %s", describe(me))
            await attach_code_handler()
            if config.ADMIN_ID:
                try:
                    await bot.send_message(
                        config.ADMIN_ID,
                        f"🟢 Аккаунт подключен ({describe(me)}). Слушаю коды входа.",
                    )
                except Exception:
                    pass
        except Exception as e:
            log.error("Не удалось загрузить сохранённую сессию: %s", e)
            session_str = ""

    # даже без сессии запускаем бота — можно загрузить файл прямо в чат
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
