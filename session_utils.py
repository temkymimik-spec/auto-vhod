import asyncio
import tempfile
import os
import base64

from telethon.sessions import StringSession, SQLiteSession
from telethon import TelegramClient


def session_bytes_to_string(data: bytes, api_id: int, api_hash: str) -> str:
    """Принимает сырые байты .session sqlite-файла и возвращает строку StringSession."""
    fd, tmp = tempfile.mkstemp(suffix=".session")
    with os.fdopen(fd, "wb") as f:
        f.write(data)

    try:
        sqlite = SQLiteSession(tmp)
        target = StringSession()
        target.auth_key = sqlite.auth_key
        target.set_dc(sqlite.dc_id, sqlite.server_address, sqlite.port)
        # dc-специфичный айпи подставится при save по номеру
        return target.save()
    finally:
        os.unlink(tmp)


def str_to_export_str(tg_session_string: str) -> str:
    return base64.b64encode(tg_session_string.encode()).decode()


def export_str_to_str(b64: str) -> str:
    return base64.b64decode(b64).decode()


def validate_session_str(tg_session_string: str, api_id: int, api_hash: str) -> str:
    """Проверяет строку на валидность и возвращает описание аккаунта."""
    async def _check():
        client = TelegramClient(StringSession(tg_session_string), api_id, api_hash)
        await client.connect()
        if not await client.is_user_authorized():
            raise ValueError("Сессия не авторизована")
        me = await client.get_me()
        await client.disconnect()
        return me

    me = asyncio.new_event_loop().run_until_complete(_check())
    phone = getattr(me, "phone", None) or ""
    username = getattr(me, "username", None) or ""
    desc = f"{me.first_name or ''}"
    if username:
        desc += f" @{username}"
    if phone:
        desc += f" ({phone})"
    return desc.strip() or str(me.id)
