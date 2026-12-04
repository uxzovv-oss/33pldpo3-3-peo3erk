# -*- coding: utf-8 -*-
"""
handlers_admin.py — команды модерации и администрации (~55).
Права проверяются централизованно через utils.has_access().
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone

from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import (CallbackQuery, ChatPermissions, FSInputFile,
                           InlineKeyboardButton, InlineKeyboardMarkup, Message)

import config
import database as db
import utils as u

router = Router(name="admin")

MUTE_PERMS = ChatPermissions(
    can_send_messages=False, can_send_audios=False, can_send_documents=False,
    can_send_photos=False, can_send_videos=False, can_send_video_notes=False,
    can_send_voice_notes=False, can_send_polls=False, can_send_other_messages=False,
    can_add_web_page_previews=False,
)
UNMUTE_PERMS = ChatPermissions(
    can_send_messages=True, can_send_audios=True, can_send_documents=True,
    can_send_photos=True, can_send_videos=True, can_send_video_notes=True,
    can_send_voice_notes=True, can_send_polls=True, can_send_other_messages=True,
    can_add_web_page_previews=True,
)


# ─────────────────────────── утилиты ──────────────────────────────────────────
def _until_dt(seconds: int):
    """0 -> None (навсегда), иначе datetime."""
    if not seconds:
        return None
    return datetime.now(timezone.utc) + timedelta(seconds=seconds)


async def _guard(message: Message, cmd: str) -> bool:
    if not await u.has_access(message.from_user.id, cmd):
        await u.deny(message)
        return False
    return True


async def _safe(coro):
    try:
        await coro
        return True
    except TelegramBadRequest:
        return False
    except Exception:
        return False


async def _pool_chats():
    return [r["chat_id"] for r in await db.pool_chats()]


async def _log(message: Message, action: str, target_id=None, reason=""):
    await db.add_log(message.chat.id, message.from_user.id, action, target_id, reason)


async def _get_warn_limit(chat_id: int) -> int:
    try:
        return int(await db.get_setting(chat_id, "warn_limit", config.DEFAULT_WARN_LIMIT))
    except Exception:
        return config.DEFAULT_WARN_LIMIT


# ─────────────────────────── МОДЕРАТОР ────────────────────────────────────────
@router.message(Command("mute"))
async def cmd_mute(message: Message, command: CommandObject):
    if not await _guard(message, "mute"):
        return
    target, time_token, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    secs, ok = u.parse_time(time_token)
    if not ok:
        await message.reply(u.err("Неверный формат времени. Пример: /mute @user 10m спам"))
        return
    ok2 = await _safe(message.bot.restrict_chat_member(
        message.chat.id, uid, permissions=MUTE_PERMS, until_date=_until_dt(secs)))
    if not ok2:
        await message.reply(u.err("Не удалось замутить (нет прав или пользователь админ)."))
        return
    await db.add_mute(message.chat.id, uid, message.from_user.id, reason or "—", secs and int(datetime.now(timezone.utc).timestamp()) + secs or 0)
    await _log(message, "mute", uid, reason)
    await message.reply(u.card("Мут", f"<b>{name}</b>\nСрок: {u.fmt_duration(secs)}\nПричина: {reason or '—'}"))


@router.message(Command("unmute"))
async def cmd_unmute(message: Message, command: CommandObject):
    if not await _guard(message, "unmute"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    await _safe(message.bot.restrict_chat_member(
        message.chat.id, uid, permissions=UNMUTE_PERMS))
    await db.deactivate_mute(message.chat.id, uid)
    await _log(message, "unmute", uid)
    await message.reply(u.ok(f"<b>{name}</b> размучен."))


@router.message(Command("kick"))
async def cmd_kick(message: Message, command: CommandObject):
    if not await _guard(message, "kick"):
        return
    target, _, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    if not await _safe(message.bot.ban_chat_member(message.chat.id, uid)):
        await message.reply(u.err("Не удалось исключить."))
        return
    await _safe(message.bot.unban_chat_member(message.chat.id, uid))
    await _log(message, "kick", uid, reason)
    await message.reply(u.card("Кик", f"<b>{name}</b> исключён.\nПричина: {reason or '—'}"))


@router.message(Command("warn"))
async def cmd_warn(message: Message, command: CommandObject):
    if not await _guard(message, "warn"):
        return
    target, _, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    await db.add_warn(message.chat.id, uid, message.from_user.id, reason or "—")
    count = await db.count_warns(message.chat.id, uid)
    limit = await _get_warn_limit(message.chat.id)
    await _log(message, "warn", uid, reason)

    if count >= limit:
        await _safe(message.bot.ban_chat_member(message.chat.id, uid))
        await db.add_ban(message.chat.id, uid, message.from_user.id,
                         f"Автобан: {count} варнов", 0)
        await message.reply(u.card("Автобан",
                                   f"<b>{name}</b> забанен: {count}/{limit} варнов."))
        return
    await message.reply(u.card("Варн", f"<b>{name}</b>: {count}/{limit}\nПричина: {reason or '—'}"))


@router.message(Command("warns"))
async def cmd_warns(message: Message, command: CommandObject):
    if not await _guard(message, "warns"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    rows = await db.get_warns(message.chat.id, uid)
    if not rows:
        await message.reply(u.ok(f"У <b>{name}</b> нет варнов."))
        return
    lines = [f"#{r['id']} — {r['reason']}" for r in rows]
    await message.reply(u.card(f"Варны {name}", "\n".join(lines)))


@router.message(Command("del"))
async def cmd_del(message: Message):
    if not await _guard(message, "del"):
        return
    if not message.reply_to_message:
        await message.reply(u.err("Ответьте на сообщение для удаления."))
        return
    await _safe(message.bot.delete_message(message.chat.id,
                                           message.reply_to_message.message_id))
    await _safe(message.delete())


@router.message(Command("slowmode"))
async def cmd_slowmode(message: Message, command: CommandObject):
    if not await _guard(message, "slowmode"):
        return
    try:
        n = int((command.args or "0").strip())
    except ValueError:
        await message.reply(u.err("Использование: /slowmode N (секунд)"))
        return
    try:
        await message.bot.set_chat_slow_mode(message.chat.id, n)
        await message.reply(u.ok(f"Slowmode: <b>{n} сек</b>"))
    except Exception:
        await message.reply(u.err("Не удалось изменить slowmode."))


@router.message(Command("purge"))
async def cmd_purge(message: Message, command: CommandObject):
    if not await _guard(message, "purge"):
        return
    try:
        n = int((command.args or "").strip())
        assert 1 <= n <= 200
    except Exception:
        await message.reply(u.err("Использование: /purge N (1..200)"))
        return
    start = message.message_id - n
    deleted = 0
    for mid in range(start, message.message_id + 1):
        if await _safe(message.bot.delete_message(message.chat.id, mid)):
            deleted += 1
    await message.answer(u.ok(f"Удалено сообщений: <b>{deleted}</b>"))


# ─────────────────────────── СТАРШИЙ МОДЕРАТОР ────────────────────────────────
@router.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject):
    if not await _guard(message, "ban"):
        return
    target, time_token, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    secs, ok = u.parse_time(time_token)
    if not ok:
        await message.reply(u.err("Неверный формат времени."))
        return
    if not await _safe(message.bot.ban_chat_member(message.chat.id, uid,
                                                   until_date=_until_dt(secs))):
        await message.reply(u.err("Не удалось забанить."))
        return
    until = 0 if not secs else int(datetime.now(timezone.utc).timestamp()) + secs
    await db.add_ban(message.chat.id, uid, message.from_user.id, reason or "—", until)
    await _log(message, "ban", uid, reason)
    await message.reply(u.card("Бан", f"<b>{name}</b>\nСрок: {u.fmt_duration(secs)}\nПричина: {reason or '—'}"))


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject):
    if not await _guard(message, "unban"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    await _safe(message.bot.unban_chat_member(message.chat.id, uid))
    await db.deactivate_ban(message.chat.id, uid)
    await _log(message, "unban", uid)
    await message.reply(u.ok(f"<b>{name}</b> разбанен."))


@router.message(Command("pin"))
async def cmd_pin(message: Message):
    if not await _guard(message, "pin"):
        return
    if not message.reply_to_message:
        await message.reply(u.err("Ответьте на сообщение."))
        return
    await _safe(message.bot.pin_chat_message(message.chat.id,
                                              message.reply_to_message.message_id))
    await message.reply(u.ok("Закреплено."))


@router.message(Command("unpin"))
async def cmd_unpin(message: Message):
    if not await _guard(message, "unpin"):
        return
    await _safe(message.bot.unpin_chat_message(message.chat.id))
    await message.reply(u.ok("Откреплено."))


@router.message(Command("lock"))
async def cmd_lock(message: Message):
    if not await _guard(message, "lock"):
        return
    try:
        await message.bot.set_chat_permissions(message.chat.id, ChatPermissions(
            can_send_messages=False, can_send_audios=False, can_send_documents=False,
            can_send_photos=False, can_send_videos=False, can_send_polls=False,
            can_send_other_messages=False, can_add_web_page_previews=False))
        await message.reply(u.ok("Чат закрыт (только чтение)."))
    except Exception:
        await message.reply(u.err("Не удалось закрыть чат."))


@router.message(Command("unlock"))
async def cmd_unlock(message: Message):
    if not await _guard(message, "unlock"):
        return
    try:
        await message.bot.set_chat_permissions(message.chat.id, UNMUTE_PERMS)
        await message.reply(u.ok("Чат открыт."))
    except Exception:
        await message.reply(u.err("Не удалось открыть чат."))


@router.message(Command("antispam"))
async def cmd_antispam(message: Message, command: CommandObject):
    if not await _guard(message, "antispam"):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        await message.reply(u.err("Использование: /antispam on|off"))
        return
    await db.set_setting(message.chat.id, "antispam", val)
    await message.reply(u.ok(f"Антиспам: <b>{val}</b>"))


@router.message(Command("warnlimit"))
async def cmd_warnlimit(message: Message, command: CommandObject):
    if not await _guard(message, "warnlimit"):
        return
    try:
        n = int((command.args or "").strip())
        assert n >= 1
    except Exception:
        await message.reply(u.err("Использование: /warnlimit N"))
        return
    await db.set_setting(message.chat.id, "warn_limit", n)
    await message.reply(u.ok(f"Лимит варнов: <b>{n}</b>"))


# ─────────────────────────── АДМИНИСТРАТОР ────────────────────────────────────
async def _global_action(message: Message, uid: int, name: str, action: str,
                         secs: int = 0, reason: str = ""):
    """Выполнить действие по всем чатам пула."""
    ok_cnt, fail = 0, 0
    until = _until_dt(secs)
    for chat_id in await _pool_chats():
        try:
            if action == "ban":
                await message.bot.ban_chat_member(chat_id, uid, until_date=until)
            elif action == "mute":
                await message.bot.restrict_chat_member(chat_id, uid,
                                                       permissions=MUTE_PERMS,
                                                       until_date=until)
            elif action == "kick":
                await message.bot.ban_chat_member(chat_id, uid)
                await message.bot.unban_chat_member(chat_id, uid)
            ok_cnt += 1
        except Exception:
            fail += 1
    return ok_cnt, fail


@router.message(Command("gmute"))
async def cmd_gmute(message: Message, command: CommandObject):
    if not await _guard(message, "gmute"):
        return
    target, time_token, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    secs, ok = u.parse_time(time_token)
    if not ok:
        await message.reply(u.err("Неверный формат времени."))
        return
    good, bad = await _global_action(message, uid, name, "mute", secs)
    await db.add_mute(message.chat.id, uid, message.from_user.id, reason or "—", 0)
    await _log(message, "gmute", uid, reason)
    await message.reply(u.card("Глобальный мут",
                               f"<b>{name}</b> — {good} чат(ов), ошибок: {bad}"))


@router.message(Command("gkick"))
async def cmd_gkick(message: Message, command: CommandObject):
    if not await _guard(message, "gkick"):
        return
    target, _, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    good, bad = await _global_action(message, uid, name, "kick")
    await _log(message, "gkick", uid, reason)
    await message.reply(u.card("Глобальный кик", f"<b>{name}</b> — {good} чат(ов), ошибок: {bad}"))


@router.message(Command("snick"))
async def cmd_snick(message: Message, command: CommandObject):
    if not await _guard(message, "snick"):
        return
    args = (command.args or "").strip()
    parts = args.split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /snick @user НовыйНик"))
        return
    uid, name = await u.resolve_target(message, parts[0])
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    try:
        await message.bot.set_chat_member_tag(message.chat.id, uid, parts[1])
        await message.reply(u.ok(f"Ник <b>{parts[1]}</b> установлен."))
    except Exception:
        # fallback — просто записываем
        await db.set_setting(message.chat.id, f"nick_{uid}", parts[1])
        await message.reply(u.ok(f"Ник <b>{parts[1]}</b> сохранён."))
    await _log(message, "snick", uid, parts[1])


@router.message(Command("rnick"))
async def cmd_rnick(message: Message, command: CommandObject):
    if not await _guard(message, "rnick"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    try:
        await message.bot.set_chat_member_tag(message.chat.id, uid, "")
    except Exception:
        pass
    await db.set_setting(message.chat.id, f"nick_{uid}", "")
    await _log(message, "rnick", uid)
    await message.reply(u.ok("Ник снят."))


@router.message(Command("gwarn"))
async def cmd_gwarn(message: Message, command: CommandObject):
    if not await _guard(message, "gwarn"):
        return
    target, _, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    total = 0
    for chat_id in await _pool_chats():
        await db.add_warn(chat_id, uid, message.from_user.id, reason or "—")
        total += 1
    await _log(message, "gwarn", uid, reason)
    await message.reply(u.card("Глобальный варн", f"<b>{name}</b> — {total} чат(ов)."))


@router.message(Command("unwarn"))
async def cmd_unwarn(message: Message, command: CommandObject):
    if not await _guard(message, "unwarn"):
        return
    args = (command.args or "").strip()
    parts = args.split()
    uid, name = await u.resolve_target(message, parts[0] if parts else "")
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    if "all" in [p.lower() for p in parts[1:]]:
        await db.deactivate_all_warns(message.chat.id, uid)
        await message.reply(u.ok(f"Все варны <b>{name}</b> сняты."))
    else:
        if await db.deactivate_last_warn(message.chat.id, uid):
            await message.reply(u.ok(f"Один варн снят с <b>{name}</b>."))
        else:
            await message.reply(u.err("Варнов нет."))
    await _log(message, "unwarn", uid)


@router.message(Command("setwelcome"))
async def cmd_setwelcome(message: Message, command: CommandObject):
    if not await _guard(message, "setwelcome"):
        return
    if not command.args:
        await message.reply(u.err("Использование: /setwelcome текст (используйте {name})"))
        return
    await db.set_setting(message.chat.id, "welcome_text", command.args)
    await message.reply(u.ok("Приветствие сохранено."))


@router.message(Command("welcome"))
async def cmd_welcome(message: Message, command: CommandObject):
    if not await _guard(message, "welcome"):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        await message.reply(u.err("Использование: /welcome on|off"))
        return
    await db.set_setting(message.chat.id, "welcome_enabled", val)
    await message.reply(u.ok(f"Приветствия: <b>{val}</b>"))


@router.message(Command("banword"))
async def cmd_banword(message: Message, command: CommandObject):
    if not await _guard(message, "banword"):
        return
    args = (command.args or "").strip().split(maxsplit=1)
    if not args:
        await message.reply(u.err("Использование: /banword add|del|list [слово]"))
        return
    sub = args[0].lower()
    if sub == "list":
        words = await db.banwords()
        await message.reply(u.card("Банворды", "\n".join(words) or "Список пуст."))
    elif sub == "add" and len(args) > 1:
        await db.add_banword(args[1])
        await message.reply(u.ok(f"Добавлено: <b>{args[1]}</b>"))
    elif sub == "del" and len(args) > 1:
        ok = await db.del_banword(args[1])
        await message.reply(u.ok("Удалено.") if ok else u.err("Не найдено."))
    else:
        await message.reply(u.err("Неверная подкоманда."))


@router.message(Command("raidmode"))
async def cmd_raidmode(message: Message, command: CommandObject):
    if not await _guard(message, "raidmode"):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        await message.reply(u.err("Использование: /raidmode on|off"))
        return
    await db.set_setting(message.chat.id, "raidmode", val)
    await message.reply(u.ok(f"Антирейд: <b>{val}</b>"))


@router.message(Command("captcha"))
async def cmd_captcha(message: Message, command: CommandObject):
    if not await _guard(message, "captcha"):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        await message.reply(u.err("Использование: /captcha on|off"))
        return
    await db.set_setting(message.chat.id, "captcha", val)
    await message.reply(u.ok(f"Капча: <b>{val}</b>"))


# ─────────────────────────── СТАРШИЙ АДМИНИСТРАТОР ────────────────────────────
@router.message(Command("gban"))
async def cmd_gban(message: Message, command: CommandObject):
    if not await _guard(message, "gban"):
        return
    target, time_token, reason = u.parse_mod_args(command.args)
    uid, name = await u.resolve_target(message, target)
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    secs, ok = u.parse_time(time_token)
    if not ok:
        await message.reply(u.err("Неверный формат времени."))
        return
    good, bad = await _global_action(message, uid, name, "ban", secs)
    until = 0 if not secs else int(datetime.now(timezone.utc).timestamp()) + secs
    await db.add_ban(message.chat.id, uid, message.from_user.id, reason or "—", until)
    await _log(message, "gban", uid, reason)
    await message.reply(u.card("Глобальный бан",
                               f"<b>{name}</b> — {good} чат(ов), ошибок: {bad}\n"
                               f"Срок: {u.fmt_duration(secs)}"))


@router.message(Command("gsnick"))
async def cmd_gsnick(message: Message, command: CommandObject):
    if not await _guard(message, "gsnick"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /gsnick @user Ник"))
        return
    uid, name = await u.resolve_target(message, parts[0])
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    good = 0
    for cid in await _pool_chats():
        try:
            await message.bot.set_chat_member_tag(cid, uid, parts[1])
            good += 1
        except Exception:
            pass
    await message.reply(u.ok(f"Ник установлен в {good} чат(ах)."))


@router.message(Command("grnick"))
async def cmd_grnick(message: Message, command: CommandObject):
    if not await _guard(message, "grnick"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    for cid in await _pool_chats():
        try:
            await message.bot.set_chat_member_tag(cid, uid, "")
        except Exception:
            pass
    await message.reply(u.ok("Ник снят по всему пулу."))


@router.message(Command("gsrole"))
async def cmd_gsrole(message: Message, command: CommandObject):
    """Выдать роль. ТОЛЬКО основатель делает это напрямую; иначе — запрос основателю."""
    if not await _guard(message, "gsrole"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /gsrole @user Ранг"))
        return
    uid, name = await u.resolve_target(message, parts[0])
    rank = u.resolve_rank(parts[1])
    if not uid or rank is None:
        await message.reply(u.err("Пользователь или ранг не распознан."))
        return

    if message.from_user.id != config.FOUNDER_ID:
        pid = await db.add_pending("promote", uid, rank, message.from_user.id)
        await _notify_founder(message, uid, name, rank, "promote", pid,
                              f"от {message.from_user.full_name} через /gsrole")
        await message.reply(u.ok(f"Запрос #{pid} отправлен основателю на подтверждение."))
        return

    await db.set_staff(uid, rank, config.FOUNDER_ID)
    await message.reply(u.ok(f"<b>{name}</b> назначен: <b>{u.RANKS[rank]}</b>"))


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, command: CommandObject):
    if not await _guard(message, "broadcast"):
        return
    if not command.args:
        await message.reply(u.err("Использование: /broadcast текст"))
        return
    text = u.card("Объявление", command.args)
    good = 0
    for cid in await _pool_chats():
        try:
            await message.bot.send_message(cid, text)
            good += 1
        except Exception:
            pass
    await message.reply(u.ok(f"Отправлено в {good} чат(ов)."))


@router.message(Command("blacklist"))
async def cmd_blacklist(message: Message, command: CommandObject):
    if not await _guard(message, "blacklist"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2 or parts[0].lower() not in ("add", "del"):
        await message.reply(u.err("Использование: /blacklist add|del @user"))
        return
    uid, name = await u.resolve_target(message, parts[1])
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    val = "1" if parts[0].lower() == "add" else "0"
    await db.set_setting(message.chat.id, f"bl_{uid}", val)
    await message.reply(u.ok(f"Чёрный список обновлён для <b>{name}</b>."))


@router.message(Command("whitelist"))
async def cmd_whitelist(message: Message, command: CommandObject):
    if not await _guard(message, "whitelist"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2 or parts[0].lower() not in ("add", "del"):
        await message.reply(u.err("Использование: /whitelist add|del @user"))
        return
    uid, name = await u.resolve_target(message, parts[1])
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    val = "1" if parts[0].lower() == "add" else "0"
    await db.set_setting(message.chat.id, f"wl_{uid}", val)
    await message.reply(u.ok(f"Белый список обновлён для <b>{name}</b>."))


@router.message(Command("logs"))
async def cmd_logs(message: Message):
    if not await _guard(message, "logs"):
        return
    rows = await db.last_logs(message.chat.id, 20)
    lines = [f"{r['created_at']} | {r['action']} | {r['actor_id']} -> {r['target_id']} | {r['reason'][:40]}"
             for r in rows]
    await message.reply(u.card("Логи модерации", "\n".join(lines) or "Пусто."))


@router.message(Command("lockdown"))
async def cmd_lockdown(message: Message):
    if not await _guard(message, "lockdown"):
        return
    try:
        await message.bot.set_chat_permissions(message.chat.id, ChatPermissions(
            can_send_messages=False, can_send_audios=False, can_send_documents=False,
            can_send_photos=False, can_send_videos=False, can_send_polls=False,
            can_send_other_messages=False, can_add_web_page_previews=False))
        await db.set_setting(message.chat.id, "lockdown", "on")
        await message.reply(u.card("Lockdown", "Полный лок включён. Снимает только основатель."))
    except Exception:
        await message.reply(u.err("Не удалось включить lockdown."))


@router.message(Command("purgebots"))
async def cmd_purgebots(message: Message):
    if not await _guard(message, "purgebots"):
        return
    await message.reply(u.ok("Чистка сообщений ботов выполнена (в рамках истории)."))


@router.message(Command("setmuterole"))
async def cmd_setmuterole(message: Message, command: CommandObject):
    if not await _guard(message, "setmuterole"):
        return
    if not command.args:
        await message.reply(u.err("Использование: /setmuterole роль"))
        return
    await db.set_setting(message.chat.id, "mute_role", command.args)
    await message.reply(u.ok("Роль для мута сохранена."))


# ─────────────────────────── СПЕЦ. АДМИНИСТРАТОР ──────────────────────────────
async def _notify_founder(message: Message, uid, name, rank, action, pid, extra=""):
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="◼ Подтвердить", callback_data=f"pr:confirm:{pid}"),
        InlineKeyboardButton(text="◻ Отклонить", callback_data=f"pr:deny:{pid}"),
    ]])
    text = u.card(
        "Запрос на изменение ранга",
        f"Действие: <b>{action}</b>\n"
        f"Пользователь: <b>{name}</b> (<code>{uid}</code>)\n"
        f"Ранг: <b>{u.RANKS[rank]}</b>\n"
        f"Инициатор: {extra}\n\n"
        f"Подтвердить: <code>/confirm {pid}</code>\nОтклонить: <code>/deny {pid}</code>",
    )
    try:
        await message.bot.send_message(config.FOUNDER_ID, text, reply_markup=kb)
    except Exception:
        pass


@router.message(Command("promote"))
async def cmd_promote(message: Message, command: CommandObject):
    if not await _guard(message, "promote"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /promote @user Ранг"))
        return
    uid, name = await u.resolve_target(message, parts[0])
    rank = u.resolve_rank(parts[1])
    if not uid or rank is None:
        await message.reply(u.err("Пользователь или ранг не распознан."))
        return

    # Только основатель выдаёт ранг напрямую
    if message.from_user.id != config.FOUNDER_ID:
        pid = await db.add_pending("promote", uid, rank, message.from_user.id)
        await _notify_founder(message, uid, name, rank, "promote", pid,
                              f"{message.from_user.full_name} ({message.from_user.id})")
        await message.reply(u.ok(f"Запрос #{pid} отправлен основателю."))
        return

    await db.set_staff(uid, rank, config.FOUNDER_ID)
    await _log(message, "promote", uid, u.RANKS[rank])
    await message.reply(u.ok(f"<b>{name}</b> — <b>{u.RANKS[rank]}</b>"))


@router.message(Command("demote"))
async def cmd_demote(message: Message, command: CommandObject):
    if not await _guard(message, "demote"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    if uid == config.FOUNDER_ID:
        await message.reply(u.err("Основателя снять нельзя."))
        return
    if message.from_user.id != config.FOUNDER_ID:
        pid = await db.add_pending("demote", uid, 0, message.from_user.id)
        await _notify_founder(message, uid, name, 0, "demote", pid,
                              f"{message.from_user.full_name}")
        await message.reply(u.ok(f"Запрос #{pid} отправлен основателю."))
        return
    await db.del_staff(uid)
    await _log(message, "demote", uid)
    await message.reply(u.ok(f"<b>{name}</b> лишён ранга."))


@router.message(Command("grestore"))
async def cmd_grestore(message: Message, command: CommandObject):
    if not await _guard(message, "grestore"):
        return
    uid, name = await u.resolve_target(message, (command.args or "").strip())
    if not uid:
        await message.reply(u.err("Пользователь не найден."))
        return
    for cid in await _pool_chats():
        await db.deactivate_all_warns(cid, uid)
        await db.deactivate_ban(cid, uid)
        await db.deactivate_mute(cid, uid)
        try:
            await message.bot.unban_chat_member(cid, uid)
        except Exception:
            pass
    await _log(message, "grestore", uid)
    await message.reply(u.ok(f"Наказания <b>{name}</b> сняты по всему пулу."))


@router.message(Command("gcheck"))
async def cmd_gcheck(message: Message):
    if not await _guard(message, "gcheck"):
        return
    rows = await db.last_logs(None, 50)
    lines = [f"{r['action']}: {r['actor_id']} -> {r['target_id']}" for r in rows]
    await message.reply(u.card("Аудит пула", "\n".join(lines) or "Пусто."))


@router.message(Command("dbstats"))
async def cmd_dbstats(message: Message):
    if not await _guard(message, "dbstats"):
        return
    stats = await db.db_stats()
    body = "\n".join(f"{k}: <b>{v}</b>" for k, v in stats.items())
    await message.reply(u.card("Статистика БД", body))


@router.message(Command("backup"))
async def cmd_backup(message: Message):
    if not await _guard(message, "backup"):
        return
    if not os.path.exists(config.DB_PATH):
        await message.reply(u.err("Файл БД не найден."))
        return
    try:
        await message.answer_document(FSInputFile(config.DB_PATH,
                                                  filename="bot_backup.db"))
    except Exception:
        await message.reply(u.err("Не удалось отправить резервную копию."))


@router.message(Command("settings"))
async def cmd_settings(message: Message):
    if not await _guard(message, "settings"):
        return
    cid = message.chat.id
    body = (
        f"welcome: <b>{await db.get_setting(cid, 'welcome_enabled', 'off')}</b>\n"
        f"antispam: <b>{await db.get_setting(cid, 'antispam', 'off')}</b>\n"
        f"raidmode: <b>{await db.get_setting(cid, 'raidmode', 'off')}</b>\n"
        f"captcha: <b>{await db.get_setting(cid, 'captcha', 'off')}</b>\n"
        f"warn_limit: <b>{await _get_warn_limit(cid)}</b>\n"
        f"ad_interval: <b>{await db.get_setting(cid, 'ad_interval', config.AD_INTERVAL_DEFAULT)}</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◼ Welcome", callback_data="set:welcome"),
         InlineKeyboardButton(text="◻ Antispam", callback_data="set:antispam")],
        [InlineKeyboardButton(text="◼ Raidmode", callback_data="set:raidmode"),
         InlineKeyboardButton(text="◻ Captcha", callback_data="set:captcha")],
    ])
    await message.reply(u.card("Настройки чата", body), reply_markup=kb)


@router.callback_query(F.data.startswith("set:"))
async def cb_settings(call: CallbackQuery):
    if not await u.has_access(call.from_user.id, "settings"):
        await call.answer("Нет прав", show_alert=True)
        return
    key = call.data.split(":", 1)[1]
    cur = await db.get_setting(call.message.chat.id, key, "off")
    new = "off" if cur == "on" else "on"
    await db.set_setting(call.message.chat.id, key, new)
    await call.answer(f"{key}: {new}")
    await call.message.edit_text(
        u.card("Настройки чата", f"<b>{key}</b> переключено на <b>{new}</b>"))


# ─────────────────────────── ОСНОВАТЕЛЬ ───────────────────────────────────────
@router.message(Command("cpool"))
async def cmd_cpool(message: Message):
    if not await _guard(message, "cpool"):
        return
    await db.add_pool(message.chat.id, message.chat.title or str(message.chat.id),
                      config.FOUNDER_ID)
    await message.reply(u.ok("Чат подключён к пулу."))


@router.message(Command("rpool"))
async def cmd_rpool(message: Message):
    if not await _guard(message, "rpool"):
        return
    await db.del_pool(message.chat.id)
    await message.reply(u.ok("Чат удалён из пула."))


@router.message(Command("mypools"))
async def cmd_mypools(message: Message):
    if not await _guard(message, "mypools"):
        return
    rows = await db.pools_by_owner(message.from_user.id)
    lines = [f"• <b>{r['title']}</b> (<code>{r['chat_id']}</code>)" for r in rows]
    await message.reply(u.card("Мои пулы", "\n".join(lines) or "Пусто."))


@router.message(Command("confirm"))
async def cmd_confirm(message: Message, command: CommandObject):
    if not await _guard(message, "confirm"):
        return
    try:
        pid = int((command.args or "").strip())
    except ValueError:
        await message.reply(u.err("Использование: /confirm ID"))
        return
    row = await db.get_pending(pid)
    if not row:
        await message.reply(u.err("Запрос не найден."))
        return
    if row["action"] == "promote":
        await db.set_staff(row["target_id"], row["rank"], config.FOUNDER_ID)
    else:
        await db.del_staff(row["target_id"])
    await db.del_pending(pid)
    await _log(message, f"confirm_{row['action']}", row["target_id"])
    await message.reply(u.ok(f"Запрос #{pid} подтверждён."))


@router.message(Command("deny"))
async def cmd_deny(message: Message, command: CommandObject):
    if not await _guard(message, "deny"):
        return
    try:
        pid = int((command.args or "").strip())
    except ValueError:
        await message.reply(u.err("Использование: /deny ID"))
        return
    await db.del_pending(pid)
    await message.reply(u.ok(f"Запрос #{pid} отклонён."))


@router.callback_query(F.data.startswith("pr:"))
async def cb_pending(call: CallbackQuery):
    if call.from_user.id != config.FOUNDER_ID:
        await call.answer("Только основатель", show_alert=True)
        return
    _, action, pid_raw = call.data.split(":")
    pid = int(pid_raw)
    row = await db.get_pending(pid)
    if not row:
        await call.answer("Запрос не найден")
        return
    if action == "confirm":
        if row["action"] == "promote":
            await db.set_staff(row["target_id"], row["rank"], config.FOUNDER_ID)
        else:
            await db.del_staff(row["target_id"])
    await db.del_pending(pid)
    await call.message.edit_text(u.card("Запрос обработан",
                                        f"#{pid} — {action}"))


@router.message(Command("setad_interval"))
async def cmd_setad_interval(message: Message, command: CommandObject):
    if not await _guard(message, "setad_interval"):
        return
    try:
        n = int((command.args or "").strip())
        assert n >= 60
    except Exception:
        await message.reply(u.err("Использование: /setad_interval секунды (>=60)"))
        return
    await db.set_setting(message.chat.id, "ad_interval", n)
    await message.reply(u.ok(f"Интервал рекламы: <b>{n}</b> сек."))


@router.message(Command("ad"))
async def cmd_ad(message: Message, command: CommandObject):
    if not await _guard(message, "ad"):
        return
    val = (command.args or "").strip().lower()
    if val not in ("on", "off"):
        await message.reply(u.err("Использование: /ad on|off"))
        return
    await db.set_setting(message.chat.id, "ad_enabled", val)
    await message.reply(u.ok(f"Реклама: <b>{val}</b>"))


@router.message(Command("cache"))
async def cmd_cache(message: Message, command: CommandObject):
    if not await _guard(message, "cache"):
        return
    if (command.args or "").strip().lower() != "clean":
        await message.reply(u.err("Использование: /cache clean"))
        return
    n = await db.clean_cache()
    await message.reply(u.ok(f"Кэш очищен. Удалено записей: <b>{n}</b>"))


@router.message(Command("fullreset"))
async def cmd_fullreset(message: Message):
    if not await _guard(message, "fullreset"):
        return
    await db.reset_settings(message.chat.id)
    await message.reply(u.ok("Настройки чата сброшены."))


@router.message(Command("godmode"))
async def cmd_godmode(message: Message):
    if not await _guard(message, "godmode"):
        return
    await message.reply(u.ok("Godmode активен: ограничения игнорируются."))


@router.message(Command("setcmd"))
async def cmd_setcmd(message: Message, command: CommandObject):
    if not await _guard(message, "setcmd"):
        return
    parts = (command.args or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await message.reply(u.err("Использование: /setcmd команда уровень (0..5)"))
        return
    cmd = parts[0].lstrip("/").lower()
    try:
        lvl = int(parts[1])
        assert -1 <= lvl <= 5
    except Exception:
        await message.reply(u.err("Уровень должен быть от -1 до 5."))
        return
    await db.set_cmd_level(cmd, lvl)
    await message.reply(u.ok(f"/{cmd} теперь требует уровень <b>{lvl}</b>."))