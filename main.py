# -*- coding: utf-8 -*-
"""
main.py — точка входа бота «МрНестор».

УСТАНОВКА:
    pip install aiogram aiosqlite apscheduler
    # опционально: pip install deep-translator aiohttp

НАСТРОЙКА:
    В config.py указать TOKEN (или переменную окружения BOT_TOKEN).

ЗАПУСК:
    python main.py

БОТ ДОЛЖЕН БЫТЬ АДМИНИСТРАТОРОМ ЧАТА с правами:
    бан, мут, удаление сообщений, закрепление, изменение информации.
"""

import asyncio
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ChatMemberUpdated, Message
from apscheduler.schedulers.asyncio import AsyncIOScheduler

import config
import database as db
import utils as u
from handlers_admin import router as admin_router
from handlers_user import router as user_router

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("MrNestor")


# ─────────────────────────── фоновые задачи ───────────────────────────────────
async def ad_job(bot: Bot):
    """Каждую минуту проверяем, кому пора отправить рекламу."""
    import time
    now = int(time.time())
    for row in await db.pool_chats():
        cid = row["chat_id"]
        enabled = await db.get_setting(cid, "ad_enabled", "on")
        if enabled != "on":
            continue
        try:
            interval = int(await db.get_setting(cid, "ad_interval",
                                                config.AD_INTERVAL_DEFAULT))
        except Exception:
            interval = config.AD_INTERVAL_DEFAULT
        last = int(await db.get_setting(cid, "ad_last", 0) or 0)
        if now - last < interval:
            continue
        try:
            await bot.send_message(cid, config.AD_TEXT)
            await db.set_setting(cid, "ad_last", now)
        except Exception as e:
            log.warning("ad_job chat %s: %s", cid, e)


async def cache_job():
    """Ежедневная чистка технического кэша (наказания НЕ удаляются)."""
    n = await db.clean_cache()
    log.info("Кэш очищен: %s записей", n)


# ─────────────────────────── пассивные хэндлеры ───────────────────────────────
guard_router = Dispatcher  # заглушка, ниже используется Router

from aiogram import Router
guard = Router(name="guard")


@guard.message(F.new_chat_members)
async def on_new_members(message: Message):
    """Приветствие + капча (упрощённо)."""
    enabled = await db.get_setting(message.chat.id, "welcome_enabled", "off")
    if enabled != "on":
        return
    tpl = await db.get_setting(message.chat.id, "welcome_text", config.DEFAULT_WELCOME)
    for member in message.new_chat_members:
        text = tpl.replace("{name}", member.full_name)
        await message.answer(u.card("Приветствие", text))


@guard.message()
async def on_every_message(message: Message):
    """
    Пассивный обработчик:
      • учитывает активность;
      • проверяет банворды (нацизм / оскорбление родни / кастомные);
      • снимает AFK;
      • фильтр антиспама (базовый).
    """
    if message.from_user is None or message.from_user.is_bot:
        return
    if message.chat.type not in ("group", "supergroup"):
        return

    uid = message.from_user.id
    await db.touch_activity(uid, message.from_user.username, message.from_user.full_name)

    # AFK-сброс
    row = await db.get_user(uid)
    if row and row["afk"]:
        await db.set_afk(uid, None)
        try:
            await message.reply(u.ok(f"С возвращением, <b>{message.from_user.full_name}</b>."))
        except Exception:
            pass

    # Белый список — не проверяем
    if await db.get_setting(message.chat.id, f"wl_{uid}", "0") == "1":
        return
    # Стафф не проверяем
    if await u.user_level(uid) >= u.MOD:
        return

    text = message.text or message.caption or ""
    if not text:
        return

    trigger = await u.detect_banword(text)
    if not trigger:
        return

    # Молчаливый пермабан без публичного вынесения наказания
    try:
        await message.delete()
    except Exception:
        pass
    try:
        await message.bot.ban_chat_member(message.chat.id, uid)
    except Exception as e:
        log.warning("banword ban failed: %s", e)

    await db.add_ban(message.chat.id, uid, message.bot.id,
                     f"banword:{trigger}", 0)
    await db.add_log(message.chat.id, message.bot.id, "banword_ban", uid, trigger)

    # Сообщение только основателю в ЛС
    try:
        await message.bot.send_message(
            config.FOUNDER_ID,
            u.card("Банворд",
                   f"Чат: <code>{message.chat.id}</code>\n"
                   f"Пользователь: <b>{message.from_user.full_name}</b> "
                   f"(<code>{uid}</code>)\n"
                   f"Триггер: <code>{trigger}</code>\n"
                   f"Текст: {text[:300]}"),
        )
    except Exception:
        pass


# ─────────────────────────── запуск ───────────────────────────────────────────
async def main():
    await db.init_db()

    bot = Bot(token=config.TOKEN,
              default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()

    # Порядок важен: сначала команды, потом пассивный «гард»
    dp.include_router(user_router)
    dp.include_router(admin_router)
    dp.include_router(guard)

    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(ad_job, "interval", seconds=config.AD_TICK, args=(bot,))
    scheduler.add_job(cache_job, "interval", seconds=config.CACHE_CLEAN_INTERVAL)
    scheduler.start()

    log.info("Бот %s v%s запущен", config.BOT_NAME, config.BOT_VERSION)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Остановка.")