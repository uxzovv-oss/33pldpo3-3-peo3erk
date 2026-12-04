# -*- coding: utf-8 -*-
"""
handlers_user.py — команды для обычных участников (~48).
Все команды доступны всем; подкоманды /report list|take|close требуют модерации.
"""

import asyncio
import random
from datetime import datetime, timezone

from aiogram import Router, F
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

import config
import database as db
import utils as u

router = Router(name="user")

START_TS = datetime.now(timezone.utc)

QUOTES = [
    "Порядок — это свобода в дисциплине.",
    "Слово держи. Сказал — сделал.",
    "Сильный не кричит. Сильный решает.",
    "Уважение не просят. Уважение заслуживают.",
    "Дисциплина — мать победы.",
]

EIGHT_BALL = [
    "Да.", "Нет.", "Определённо да.", "Определённо нет.",
    "Пока не ясно.", "Спроси позже.", "Не рассчитывай на это.",
    "Безусловно.", "Мой ответ — нет.", "Скорее да.",
]


# ─────────────────────────── help / info ──────────────────────────────────────
@router.message(Command("help"))
async def cmd_help(message: Message):
    lvl = await u.user_level(message.from_user.id)
    groups: dict[int, list[str]] = {}
    for cmd, (need, desc) in u.COMMANDS.items():
        if need <= lvl:
            groups.setdefault(need, []).append(f"/{cmd} — {desc}")

    body = []
    titles = {
        u.EVERYONE: "Доступно всем",
        u.MOD: "Модератор",
        u.SENIOR_MOD: "Старший модератор",
        u.ADMIN: "Администратор",
        u.SENIOR_ADMIN: "Старший администратор",
        u.SPEC_ADMIN: "Спец. администратор",
        u.FOUNDER: "Основатель",
    }
    for level in sorted(groups):
        body.append(f"<b>{titles.get(level, '—')}</b>\n" + "\n".join(sorted(groups[level])))
    if not body:
        body = ["Нет доступных команд."]

    await message.reply(u.card("Команды", "\n\n".join(body)))


@router.message(Command("rules"))
async def cmd_rules(message: Message):
    rules = await db.get_setting(message.chat.id, "rules", config.DEFAULT_RULES)
    await message.reply(u.card("Правила чата", rules))


@router.message(Command("info"))
async def cmd_info(message: Message):
    body = (
        f"<b>{config.BOT_NAME}</b> — бот модерации.\n\n"
        f"Версия: <code>{config.BOT_VERSION}</code>\n"
        f"Пул чатов: <b>{len(await db.pool_chats())}</b>\n"
        f"Пользователей в базе: <b>{await db.users_count()}</b>\n\n"
        f"Поддержка: {config.SUPPORT_CONTACT}"
    )
    await message.reply(u.card("О боте", body))


@router.message(Command("myinfo"))
async def cmd_myinfo(message: Message):
    uid = message.from_user.id
    row = await db.get_user(uid)
    rank = await u.user_level(uid)
    rank_name = u.RANKS[rank] if rank >= 0 else "Участник"
    body = (
        f"ID: <code>{uid}</code>\n"
        f"Имя: <b>{message.from_user.full_name}</b>\n"
        f"Ранг: <b>{rank_name}</b>\n"
        f"Репутация: <b>{row['reputation'] if row else 0}</b>"
    )
    await message.reply(u.card("Моя карточка", body))


@router.message(Command("id"))
async def cmd_id(message: Message):
    await message.reply(u.ok(f"Ваш ID: <code>{message.from_user.id}</code>"))


@router.message(Command("profile"))
async def cmd_profile(message: Message):
    uid = message.from_user.id
    row = await db.get_user(uid)
    warns = await db.count_warns(message.chat.id, uid)
    body = (
        f"ID: <code>{uid}</code>\n"
        f"Уровень: <b>{(row['messages'] if row else 0) // 20}</b>\n"
        f"Сообщений: <b>{row['messages'] if row else 0}</b>\n"
        f"Репутация: <b>{row['reputation'] if row else 0}</b>\n"
        f"Варны: <b>{warns}</b>"
    )
    await message.reply(u.card("Профиль", body))


@router.message(Command("level"))
async def cmd_level(message: Message):
    row = await db.get_user(message.from_user.id)
    msgs = row["messages"] if row else 0
    await message.reply(u.card("Активность",
                               f"Сообщений: <b>{msgs}</b>\nУровень: <b>{msgs // 20}</b>"))


@router.message(Command("top"))
async def cmd_top(message: Message):
    rows = await db.top_users(10)
    if not rows:
        await message.reply(u.err("Пока нет данных."))
        return
    lines = [f"{i}. <b>{r['first_name'] or r['user_id']}</b> — {r['messages']}"
             for i, r in enumerate(rows, 1)]
    await message.reply(u.card("Топ активных", "\n".join(lines)))


@router.message(Command("stats"))
async def cmd_stats(message: Message):
    cid = message.chat.id
    body = (
        f"Чатов в пуле: <b>{len(await db.pool_chats())}</b>\n"
        f"Открытых репортов: <b>{len(await db.list_reports(cid, 'open'))}</b>\n"
        f"Пользователей в базе: <b>{await db.users_count()}</b>"
    )
    await message.reply(u.card("Статистика", body))


@router.message(Command("mywarns"))
async def cmd_mywarns(message: Message):
    rows = await db.get_warns(message.chat.id, message.from_user.id)
    if not rows:
        await message.reply(u.ok("У вас нет предупреждений."))
        return
    lines = [f"#{r['id']} — {r['reason']} ({r['created_at']})" for r in rows]
    await message.reply(u.card("Мои варны", "\n".join(lines)))


@router.message(Command("mywarnings_check"))
async def cmd_mywarnings_check(message: Message):
    rows = await db.get_warns(message.chat.id, message.from_user.id)
    limit = int(await db.get_setting(message.chat.id, "warn_limit",
                                     config.DEFAULT_WARN_LIMIT))
    body = f"Активных варнов: <b>{len(rows)}</b> из <b>{limit}</b>\n\n"
    body += "\n".join(f"• {r['reason']} — {r['created_at']}" for r in rows) or "—"
    await message.reply(u.card("Расшифровка варнов", body))


@router.message(Command("getban"))
async def cmd_getban(message: Message, command: CommandObject):
    arg = (command.args or "").strip()
    uid, name = await u.resolve_target(message, arg)
    uid = uid or message.from_user.id
    bans = await db.get_bans(uid)
    mutes = await db.get_mutes(uid)
    if not bans and not mutes:
        await message.reply(u.ok(f"Наказаний для <b>{name or uid}</b> не найдено."))
        return
    lines = []
    for b in bans:
        lines.append(f"БАН: {b['reason']} — {'навсегда' if not b['until'] else u.fmt_duration(b['until'])} (активен: {b['active']})")
    for m in mutes:
        lines.append(f"МУТ: {m['reason']} — {'навсегда' if not m['until'] else u.fmt_duration(m['until'])} (активен: {m['active']})")
    await message.reply(u.card(f"Наказания {name or uid}", "\n".join(lines)))


# ─────────────────────────── report / suggest / appeal ────────────────────────
@router.message(Command("report"))
async def cmd_report(message: Message, command: CommandObject):
    """Репорт + подкоманды list/take/close (только для модерации)."""
    args = (command.args or "").strip()
    low = args.lower()

    if low.startswith(("list", "take", "close")):
        if not await u.has_access(message.from_user.id, "report"):
            pass
        if await u.user_level(message.from_user.id) < u.MOD:
            await u.deny(message)
            return

        if low.startswith("list"):
            rows = await db.list_reports(message.chat.id, "open")
            if not rows:
                await message.reply(u.ok("Открытых репортов нет."))
                return
            lines = [f"#{r['id']} [{r['kind']}] от {r['user_id']}: {r['text'][:80]}"
                     for r in rows]
            await message.reply(u.card("Открытые репорты", "\n".join(lines)))
            return

        parts = args.split(maxsplit=1)
        if len(parts) < 2 or not parts[1].isdigit():
            await message.reply(u.err("Укажите ID репорта: /report take 5"))
            return
        rid = int(parts[1])
        if low.startswith("take"):
            if await db.take_report(rid, message.from_user.id):
                await message.reply(u.ok(f"Репорт #{rid} взят в работу."))
                rep = await db.get_report(rid)
                if rep:
                    await _notify_author(message, rep, "Ваш репорт взят администрацией.")
            else:
                await message.reply(u.err("Репорт не найден или уже взят."))
        else:
            if await db.close_report(rid, message.from_user.id):
                await message.reply(u.ok(f"Репорт #{rid} закрыт."))
                rep = await db.get_report(rid)
                if rep:
                    await _notify_author(message, rep, "Ваш репорт закрыт.")
            else:
                await message.reply(u.err("Репорт не найден."))
        return

    # обычный репорт
    if not args:
        await message.reply(u.err("Использование: /report текст жалобы"))
        return
    rid = await db.create_report(message.chat.id, message.from_user.id,
                                 "report", args, message.message_id)
    try:
        await message.delete()
    except Exception:
        pass
    await message.answer(u.ok(f"Репорт #{rid} отправлен администрации."))
    await _send_to_staff(
        message,
        u.card(f"Репорт #{rid}",
               f"Чат: <code>{message.chat.id}</code>\n"
               f"Автор: <b>{message.from_user.full_name}</b> (<code>{message.from_user.id}</code>)\n"
               f"Текст: {args}\n\n"
               f"Взять: <code>/report take {rid}</code>"),
    )
    await db.add_log(message.chat.id, message.from_user.id, "report", None, args[:200])


async def _notify_author(message: Message, report, text: str):
    try:
        await message.bot.send_message(report["user_id"], u.card("Репорт", text))
    except Exception:
        pass


async def _send_to_staff(message: Message, text: str):
    """Рассылка карточки всем стаффам + основателю в ЛС."""
    targets = {config.FOUNDER_ID}
    for row in await db.staff_list():
        targets.add(row["user_id"])
    for uid in targets:
        try:
            await message.bot.send_message(uid, text)
        except Exception:
            pass


@router.message(Command("suggest"))
async def cmd_suggest(message: Message, command: CommandObject):
    if not command.args:
        await message.reply(u.err("Использование: /suggest ваша идея"))
        return
    rid = await db.create_report(message.chat.id, message.from_user.id, "suggest",
                                 command.args, message.message_id)
    await message.reply(u.ok(f"Идея #{rid} отправлена администрации."))
    await _send_to_staff(message, u.card(f"Идея #{rid}",
                                         f"От: <b>{message.from_user.full_name}</b>\n{command.args}"))


@router.message(Command("appeal"))
async def cmd_appeal(message: Message, command: CommandObject):
    if not command.args:
        await message.reply(u.err("Использование: /appeal причина апелляции"))
        return
    rid = await db.create_report(message.chat.id, message.from_user.id, "appeal",
                                 command.args, message.message_id)
    await message.reply(u.ok(f"Апелляция #{rid} отправлена администрации."))
    await _send_to_staff(message, u.card(f"Апелляция #{rid}",
                                         f"От: <b>{message.from_user.full_name}</b>\n{command.args}"))


# ─────────────────────────── развлекательные ──────────────────────────────────
@router.message(Command("faq"))
async def cmd_faq(message: Message):
    body = ("<b>Как подать репорт?</b> — /report текст\n"
            "<b>Как снять мут?</b> — /appeal\n"
            "<b>Кто выдаёт ранги?</b> — только основатель.\n"
            "<b>Почему бан?</b> — /getban и /mypunishments")
    await message.reply(u.card("FAQ", body))


@router.message(Command("ping"))
async def cmd_ping(message: Message):
    await message.reply(u.ok("Понг. Задержка в норме."))


@router.message(Command("time"))
async def cmd_time(message: Message):
    await message.reply(u.ok(datetime.now(timezone.utc).strftime("UTC %Y-%m-%d %H:%M:%S")))


@router.message(Command("uptime"))
async def cmd_uptime(message: Message):
    delta = datetime.now(timezone.utc) - START_TS
    await message.reply(u.ok(f"Аптайм: <b>{u.fmt_duration(int(delta.total_seconds()))}</b>"))


@router.message(Command("version"))
async def cmd_version(message: Message):
    await message.reply(u.ok(f"{config.BOT_NAME} v{config.BOT_VERSION}"))


@router.message(Command("dice"))
async def cmd_dice(message: Message):
    await message.reply(u.ok(f"Выпало: <b>{random.randint(1, 6)}</b>"))


@router.message(Command("coin"))
async def cmd_coin(message: Message):
    await message.reply(u.ok(random.choice(["Орёл", "Решка"])))


@router.message(Command("random"))
async def cmd_random(message: Message, command: CommandObject):
    try:
        n = int((command.args or "").strip())
        if n <= 0:
            raise ValueError
    except ValueError:
        await message.reply(u.err("Использование: /random N (N > 0)"))
        return
    await message.reply(u.ok(f"Ваше число: <b>{random.randint(1, n)}</b>"))


@router.message(Command("choose"))
async def cmd_choose(message: Message, command: CommandObject):
    options = [o.strip() for o in (command.args or "").replace("|", "|").split("|") if o.strip()]
    if len(options) < 2:
        await message.reply(u.err("Использование: /choose вариант1|вариант2|..."))
        return
    await message.reply(u.ok(f"Выбор: <b>{random.choice(options)}</b>"))


@router.message(Command("8ball"))
async def cmd_8ball(message: Message, command: CommandObject):
    if not command.args:
        await message.reply(u.err("Задайте вопрос: /8ball вопрос"))
        return
    await message.reply(u.card("Магический шар", random.choice(EIGHT_BALL)))


@router.message(Command("poll"))
async def cmd_poll(message: Message, command: CommandObject):
    args = (command.args or "").strip()
    if not args:
        await message.reply(u.err("Использование: /poll вопрос | вар1 | вар2"))
        return
    parts = [p.strip() for p in args.split("|") if p.strip()]
    question = parts[0]
    options = parts[1:] if len(parts) > 2 else ["Да", "Нет"]
    try:
        await message.bot.send_poll(message.chat.id, question, options,
                                    is_anonymous=True)
    except Exception as e:
        await message.reply(u.err(f"Не удалось создать опрос: {e}"))


@router.message(Command("remind"))
async def cmd_remind(message: Message, command: CommandObject):
    args = (command.args or "").strip()
    parts = args.split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /remind 10m текст"))
        return
    secs, ok = u.parse_time(parts[0])
    if not ok or not secs:
        await message.reply(u.err("Неверный формат времени."))
        return
    text = parts[1]
    chat_id = message.chat.id
    uid = message.from_user.id
    bot = message.bot

    async def _remind():
        await asyncio.sleep(secs)
        try:
            await bot.send_message(chat_id, u.ok(f"<a href='tg://user?id={uid}'>Напоминание</a>: {text}"))
        except Exception:
            pass

    asyncio.create_task(_remind())
    await message.reply(u.ok(f"Напомню через {u.fmt_duration(secs)}."))


@router.message(Command("afk"))
async def cmd_afk(message: Message, command: CommandObject):
    await db.set_afk(message.from_user.id, command.args or "отошёл")
    await message.reply(u.ok("Статус AFK установлен."))


@router.message(Command("back"))
async def cmd_back(message: Message):
    await db.set_afk(message.from_user.id, None)
    await message.reply(u.ok("С возвращением."))


@router.message(Command("me"))
async def cmd_me(message: Message, command: CommandObject):
    if not command.args:
        await message.reply(u.err("Использование: /me действие"))
        return
    await message.reply(f"<i>{message.from_user.full_name} {command.args}</i>")


@router.message(Command("quote"))
async def cmd_quote(message: Message):
    await message.reply(u.card("Цитата", random.choice(QUOTES)))


@router.message(Command("calc"))
async def cmd_calc(message: Message, command: CommandObject):
    expr = (command.args or "").strip()
    if not expr:
        await message.reply(u.err("Использование: /calc 2+2*2"))
        return
    try:
        await message.reply(u.ok(f"= <b>{u.safe_eval(expr)}</b>"))
    except Exception:
        await message.reply(u.err("Не удалось вычислить выражение."))


@router.message(Command("translate"))
async def cmd_translate(message: Message, command: CommandObject):
    text = (command.args or "").strip()
    if not text:
        await message.reply(u.err("Использование: /translate текст"))
        return
    try:
        # упрощённый перевод без внешних ключей
        from deep_translator import GoogleTranslator
        result = GoogleTranslator(source="auto", target="ru").translate(text)
        await message.reply(u.ok(result))
    except ImportError:
        await message.reply(u.err("Модуль перевода не установлен (pip install deep-translator)."))
    except Exception:
        await message.reply(u.err("Перевод временно недоступен."))


@router.message(Command("weather"))
async def cmd_weather(message: Message, command: CommandObject):
    if not config.OPENWEATHER_TOKEN:
        await message.reply(u.err("Погода не настроена: укажите OPENWEATHER_TOKEN в config.py."))
        return
    city = (command.args or "Moscow").strip()
    try:
        import aiohttp
        url = ("https://api.openweathermap.org/data/2.5/weather"
               f"?q={city}&appid={config.OPENWEATHER_TOKEN}&units=metric&lang=ru")
        async with aiohttp.ClientSession() as s:
            async with s.get(url) as r:
                data = await r.json()
        if r.status != 200:
            raise ValueError
        body = (f"Город: <b>{data['name']}</b>\n"
                f"Температура: <b>{data['main']['temp']}°C</b>\n"
                f"{data['weather'][0]['description'].capitalize()}")
        await message.reply(u.card("Погода", body))
    except Exception:
        await message.reply(u.err("Не удалось получить погоду."))


@router.message(Command("bio"))
async def cmd_bio(message: Message, command: CommandObject):
    if not command.args:
        await message.reply(u.err("Использование: /bio текст"))
        return
    await db.upsert_user(message.from_user.id, message.from_user.username,
                         message.from_user.full_name)
    await db.set_bio(message.from_user.id, command.args)
    await message.reply(u.ok("Био обновлено."))


@router.message(Command("mybio"))
async def cmd_mybio(message: Message):
    row = await db.get_user(message.from_user.id)
    bio = (row["bio"] if row else "") or "—"
    await message.reply(u.card("Моё био", bio))


@router.message(Command("thanks"))
async def cmd_thanks(message: Message, command: CommandObject):
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Укажите пользователя: /thanks @user"))
        return
    if uid == message.from_user.id:
        await message.reply(u.err("Нельзя благодарить самого себя."))
        return
    await db.upsert_user(uid, None, name)
    await db.add_reputation(uid, 1)
    await message.reply(u.ok(f"Репутация <b>{name}</b> повышена."))


@router.message(Command("reputation"))
async def cmd_reputation(message: Message):
    row = await db.get_user(message.from_user.id)
    await message.reply(u.card("Репутация", f"<b>{row['reputation'] if row else 0}</b>"))


@router.message(Command("chatid"))
async def cmd_chatid(message: Message):
    await message.reply(u.ok(f"ID чата: <code>{message.chat.id}</code>"))


@router.message(Command("chatinfo"))
async def cmd_chatinfo(message: Message):
    try:
        chat = await message.bot.get_chat(message.chat.id)
        count = await message.bot.get_chat_member_count(message.chat.id)
        body = (f"Название: <b>{chat.title}</b>\n"
                f"ID: <code>{chat.id}</code>\n"
                f"Участников: <b>{count}</b>\n"
                f"Тип: {chat.type}")
        await message.reply(u.card("О чате", body))
    except Exception:
        await message.reply(u.err("Не удалось получить информацию о чате."))


@router.message(Command("roles"))
async def cmd_roles(message: Message):
    body = "\n".join(f"{i + 1}. {name}" for i, name in enumerate(u.RANKS))
    await message.reply(u.card("Ранги", body))


@router.message(Command("support"))
async def cmd_support(message: Message):
    await message.reply(u.card("Поддержка", f"По вопросам бота: {config.SUPPORT_CONTACT}"))


@router.message(Command("link"))
async def cmd_link(message: Message):
    link = await db.get_setting(message.chat.id, "link", "не задана")
    await message.reply(u.card("Ссылка чата", str(link)))


@router.message(Command("mypunishments"))
async def cmd_mypunishments(message: Message):
    uid = message.from_user.id
    warns = await db.get_warns(message.chat.id, uid)
    bans = await db.get_bans(uid)
    mutes = await db.get_mutes(uid)
    lines = []
    lines += [f"ВАРН #{w['id']}: {w['reason']} ({w['created_at']})" for w in warns]
    lines += [f"БАН #{b['id']}: {b['reason']} (активен: {b['active']})" for b in bans]
    lines += [f"МУТ #{m['id']}: {m['reason']} (активен: {m['active']})" for m in mutes]
    await message.reply(u.card("Мои наказания", "\n".join(lines) or "Чисто."))


@router.message(Command("staff"))
async def cmd_staff(message: Message):
    """Список стаффа — только назначенные основателем."""
    if not await u.has_access(message.from_user.id, "staff"):
        await u.deny(message)
        return
    rows = await db.staff_list()
    lines = [f"{u.RANKS[config.FOUNDER_ID == 0]}"]  # placeholder, заменяется ниже
    lines = []
    founder_name = f"<code>{config.FOUNDER_ID}</code>"
    lines.append(f"• <b>Основатель</b> — {founder_name} (назначен системой)")
    for r in rows:
        if r["appointed_by"] != config.FOUNDER_ID:
            continue
        rank_name = u.RANKS[r["rank"]] if 0 <= r["rank"] < len(u.RANKS) else "—"
        lines.append(f"• <b>{rank_name}</b> — <code>{r['user_id']}</code>")
    await message.reply(u.card("Стафф", "\n".join(lines)))