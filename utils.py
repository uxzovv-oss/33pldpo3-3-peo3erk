# -*- coding: utf-8 -*-
"""
utils.py — ранги, проверка прав, парсинг времени/целей, банворды, стиль.
"""

import ast
import operator
import re

import config
import database as db


# ─────────────────────────── визуальный стиль ─────────────────────────────────
DARK = "◼️"
LIGHT = "◻️"
LINE = "▬▬▬▬▬▬▬▬▬▬▬▬"


def card(title: str, body: str) -> str:
    """Строгая карточка: тёмный маркер слева, светлый — справа."""
    return (f"{DARK} <b>{title}</b>\n{LINE}\n{body}\n{LINE}\n"
            f"{LIGHT} <i>{config.BOT_NAME} • v{config.BOT_VERSION}</i>")


def ok(text: str) -> str:
    return f"{LIGHT} {text}"


def err(text: str) -> str:
    return f"{DARK} {text}"


# ─────────────────────────── ранги ────────────────────────────────────────────
RANKS = [
    "Модератор",
    "Старший модератор",
    "Администратор",
    "Старший администратор",
    "Спец. администратор",
    "Основатель",
]
RANK_LEVEL = {name.lower(): i for i, name in enumerate(RANKS)}

EVERYONE = -1

MOD, SENIOR_MOD, ADMIN, SENIOR_ADMIN, SPEC_ADMIN, FOUNDER = range(6)


def resolve_rank(text: str):
    """'модератор' / 'старший админ' -> индекс ранга или None."""
    if not text:
        return None
    t = text.strip().lower()
    if t in RANK_LEVEL:
        return RANK_LEVEL[t]
    # поиск по префиксу («старший адм» и т.п.)
    for name, idx in RANK_LEVEL.items():
        if name.startswith(t):
            return idx
    return None


# ─────────────────────────── реестр команд ────────────────────────────────────
# {команда: (минимальный ранг, описание)}
COMMANDS: dict[str, tuple[int, str]] = {
    # ── обычные пользователи ──
    "help": (EVERYONE, "доступные вам команды"),
    "rules": (EVERYONE, "правила чата"),
    "info": (EVERYONE, "о боте"),
    "myinfo": (EVERYONE, "моя карточка в боте"),
    "id": (EVERYONE, "мой Telegram ID"),
    "profile": (EVERYONE, "профиль: уровень, репутация, варны"),
    "level": (EVERYONE, "мой уровень активности"),
    "top": (EVERYONE, "топ активных участников"),
    "stats": (EVERYONE, "статистика чата"),
    "mywarns": (EVERYONE, "мои предупреждения"),
    "getban": (EVERYONE, "проверить баны пользователя"),
    "report": (EVERYONE, "репорт администрации / list|take|close"),
    "suggest": (EVERYONE, "предложить идею"),
    "faq": (EVERYONE, "частые вопросы"),
    "ping": (EVERYONE, "задержка бота"),
    "time": (EVERYONE, "текущее время"),
    "uptime": (EVERYONE, "время работы бота"),
    "version": (EVERYONE, "версия бота"),
    "dice": (EVERYONE, "бросить кубик"),
    "coin": (EVERYONE, "монетка"),
    "random": (EVERYONE, "случайное число 1..N"),
    "choose": (EVERYONE, "выбрать вариант"),
    "8ball": (EVERYONE, "магический шар"),
    "poll": (EVERYONE, "создать опрос"),
    "remind": (EVERYONE, "напоминание"),
    "afk": (EVERYONE, "статус «отошёл»"),
    "back": (EVERYONE, "вернуться из AFK"),
    "me": (EVERYONE, "действие от третьего лица"),
    "quote": (EVERYONE, "случайная цитата"),
    "calc": (EVERYONE, "калькулятор"),
    "translate": (EVERYONE, "перевод текста"),
    "weather": (EVERYONE, "погода"),
    "bio": (EVERYONE, "установить био"),
    "mybio": (EVERYONE, "посмотреть био"),
    "thanks": (EVERYONE, "поблагодарить (+реп)"),
    "reputation": (EVERYONE, "моя репутация"),
    "chatid": (EVERYONE, "ID чата"),
    "chatinfo": (EVERYONE, "информация о чате"),
    "roles": (EVERYONE, "список рангов"),
    "support": (EVERYONE, "поддержка"),
    "link": (EVERYONE, "ссылка чата"),
    "mypunishments": (EVERYONE, "моя история наказаний"),
    "mywarnings_check": (EVERYONE, "расшифровка варнов"),
    "appeal": (EVERYONE, "апелляция на наказание"),

    # ── модератор ──
    "mute": (MOD, "замутить"),
    "unmute": (MOD, "размутить"),
    "kick": (MOD, "исключить"),
    "warn": (MOD, "предупреждение"),
    "warns": (MOD, "посмотреть варны"),
    "del": (MOD, "удалить сообщение"),
    "slowmode": (MOD, "медленный режим"),
    "purge": (MOD, "удалить N сообщений"),

    # ── старший модератор ──
    "ban": (SENIOR_MOD, "забанить"),
    "unban": (SENIOR_MOD, "разбанить"),
    "pin": (SENIOR_MOD, "закрепить"),
    "unpin": (SENIOR_MOD, "открепить"),
    "lock": (SENIOR_MOD, "закрыть чат"),
    "unlock": (SENIOR_MOD, "открыть чат"),
    "antispam": (SENIOR_MOD, "антиспам on|off"),
    "warnlimit": (SENIOR_MOD, "варнов до автобана"),

    # ── администратор ──
    "gmute": (ADMIN, "мут по пулу"),
    "gkick": (ADMIN, "кик по пулу"),
    "snick": (ADMIN, "установить ник"),
    "rnick": (ADMIN, "снять ник"),
    "gwarn": (ADMIN, "варн по пулу"),
    "unwarn": (ADMIN, "снять варн(ы)"),
    "setwelcome": (ADMIN, "текст приветствия"),
    "welcome": (ADMIN, "приветствия on|off"),
    "banword": (ADMIN, "банворды add|del|list"),
    "raidmode": (ADMIN, "антирейд on|off"),
    "captcha": (ADMIN, "капча on|off"),

    # ── старший администратор ──
    "gban": (SENIOR_ADMIN, "бан по пулу"),
    "gsnick": (SENIOR_ADMIN, "ник по пулу"),
    "grnick": (SENIOR_ADMIN, "снять ник по пулу"),
    "gsrole": (SENIOR_ADMIN, "роль по пулу"),
    "broadcast": (SENIOR_ADMIN, "рассылка по пулу"),
    "blacklist": (SENIOR_ADMIN, "чёрный список"),
    "whitelist": (SENIOR_ADMIN, "белый список"),
    "logs": (SENIOR_ADMIN, "последние действия"),
    "lockdown": (SENIOR_ADMIN, "полный лок"),
    "purgebots": (SENIOR_ADMIN, "чистка сообщений ботов"),
    "setmuterole": (SENIOR_ADMIN, "роль для мута"),

    # ── спец. администратор ──
    "promote": (SPEC_ADMIN, "выдать ранг (запрос основателю)"),
    "demote": (SPEC_ADMIN, "снять ранг (запрос основателю)"),
    "grestore": (SPEC_ADMIN, "снять наказания по пулу"),
    "gcheck": (SPEC_ADMIN, "аудит наказаний"),
    "dbstats": (SPEC_ADMIN, "статистика БД"),
    "backup": (SPEC_ADMIN, "резервная копия bot.db"),
    "settings": (SPEC_ADMIN, "панель настроек"),
    "staff": (SPEC_ADMIN, "список стаффа"),

    # ── основатель ──
    "cpool": (FOUNDER, "подключить чат к пулу"),
    "rpool": (FOUNDER, "убрать чат из пула"),
    "mypools": (FOUNDER, "список пулов"),
    "confirm": (FOUNDER, "подтвердить запрос ранга"),
    "deny": (FOUNDER, "отклонить запрос ранга"),
    "setad_interval": (FOUNDER, "интервал рекламы"),
    "ad": (FOUNDER, "реклама on|off"),
    "cache": (FOUNDER, "cache clean"),
    "fullreset": (FOUNDER, "сброс настроек чата"),
    "godmode": (FOUNDER, "игнорирование ограничений"),
    "setcmd": (FOUNDER, "изменить уровень команды"),
}


# ─────────────────────────── проверка прав ────────────────────────────────────
async def user_level(user_id: int) -> int:
    """Возвращает уровень ранга пользователя (EVERYONE, если не в стаффе)."""
    if user_id == config.FOUNDER_ID:
        return FOUNDER
    rank = await db.get_staff_rank(user_id)
    return rank if rank is not None else EVERYONE


async def required_level(command: str) -> int:
    override = await db.get_cmd_level(command)
    if override is not None:
        return override
    return COMMANDS.get(command, (FOUNDER, ""))[0]


async def has_access(user_id: int, command: str) -> bool:
    """Централизованная проверка прав по уровням."""
    if user_id == config.FOUNDER_ID:
        return True
    need = await required_level(command)
    if need <= EVERYONE:
        return True
    return await user_level(user_id) >= need


async def deny(message):
    """Стандартный отказ в правах."""
    await message.reply(err("Недостаточно прав для этой команды."))


# ─────────────────────────── время ────────────────────────────────────────────
_TIME_RE = re.compile(r"^(\d+)(mo|s|m|h|d|w|y)?$", re.IGNORECASE)
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400,
          "w": 604800, "mo": 2592000, "y": 31536000}


def parse_time(token: str | None):
    """
    '10d' -> (864000, True). Пусто/'0' -> (0, True)  (0 = навсегда).
    Неверный формат -> (None, False).
    """
    if token is None or token == "":
        return 0, True
    m = _TIME_RE.match(token.strip())
    if not m:
        return None, False
    num = int(m.group(1))
    unit = (m.group(2) or "s").lower()
    return num * _UNITS[unit], True


def fmt_duration(seconds: int) -> str:
    if not seconds:
        return "навсегда"
    parts, left = [], seconds
    for name, size in (("г", 31536000), ("мес", 2592000), ("нед", 604800),
                       ("д", 86400), ("ч", 3600), ("м", 60), ("с", 1)):
        n, left = divmod(left, size)
        if n:
            parts.append(f"{n}{name}")
    return " ".join(parts)


# ─────────────────────────── разбор аргументов ────────────────────────────────
_TIME_TOKEN_RE = re.compile(r"^\d+(mo|s|m|h|d|w|y)?$", re.IGNORECASE)


def parse_mod_args(args: str | None):
    """
    '@user 10d спам'  -> ('@user', '10d', 'спам')
    '@user спам'      -> ('@user', '',    'спам')
    ''                -> ('', '', '')
    """
    args = (args or "").strip()
    if not args:
        return "", "", ""
    parts = args.split(maxsplit=1)
    target = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    time_token, reason = "", rest
    if rest:
        first, _, tail = rest.partition(" ")
        if _TIME_TOKEN_RE.match(first):
            time_token, reason = first, tail
    return target, time_token, reason.strip()


async def resolve_target(message, arg: str):
    """
    Возвращает (user_id, display_name).
    Приоритет: reply -> @username -> числовой ID.
    """
    if not arg and message.reply_to_message and message.reply_to_message.from_user:
        u = message.reply_to_message.from_user
        return u.id, u.full_name
    if not arg:
        return None, None
    if arg.startswith("@"):
        row = await db.get_user_by_username(arg)
        if row:
            return row["user_id"], (row["first_name"] or arg)
        return None, arg
    if arg.lstrip("-").isdigit():
        return int(arg), arg
    return None, arg


# ─────────────────────────── банворды ─────────────────────────────────────────
# Триггеры нацизма / поддержки нацистской Германии
NAZI_PATTERNS = [
    r"хайль", r"heil", r"зиг\s*хайль", r"sieg\s*heil", r"гитлер", r"hitler",
    r"нацист", r"нацизм", r"nazi", r"nsdap", r"третий\s*рейх", r"3\s*-?\s*й\s*рейх",
    r"свастик", r"卐", r"卍", r"фюрер", r"f[üu]hrer", r"1488", r"14\s*/\s*88",
    r"white\s*power", r"арийск\w*\s*рас", r"waffen\s*ss", r"ваффен\s*сс",
    r"гитлерюгенд", r"hitlerjugend", r"холокост\s*не\s*был", r"газовая\s*камера",
    r"зиг\s*хайль", r"третья\s*империя", r"райх", r"анненербе", r"ahnenenerbe",
]

# Оскорбления родни / близких
FAMILY_PATTERNS = [
    r"тво[юяй]\s*(мать|мамк|мамаш|мам\b)",
    r"тво[юяй]\s*(отц|бат[яю])",
    r"тво[юяй]\s*(семь|родн|близк|сестр|брат)",
    r"(мать|мамк|мам)\s*тво[юя]",
    r"(отц|бат[яю])\s*тво[йе]",
    r"(вы[её]б\w*|ебал|ебу|еб\w*)\s*(тво[юяй]\s*)?(мать|мам)",
    r"(родител\w*)\s*(тво[ияйх])",
    r"(по\s*матери|по\s*отцу)\s*(тво[ей])",
    r"(твою|твоей)\s*(мам\w*)\s*(в|на)\s*\w+",
]

_NAZI_RE = re.compile("|".join(NAZI_PATTERNS), re.IGNORECASE | re.UNICODE)
_FAMILY_RE = re.compile("|".join(FAMILY_PATTERNS), re.IGNORECASE | re.UNICODE)


def _normalize(text: str) -> str:
    t = text.lower().replace("ё", "е")
    t = re.sub(r"[*_~`|]", "", t)     # срезаем markdown-маскировку
    t = re.sub(r"\s+", " ", t)
    return t


async def detect_banword(text: str) -> str | None:
    """Возвращает сработавший триггер или None."""
    if not text:
        return None
    t = _normalize(text)
    m = _NAZI_RE.search(t)
    if m:
        return f"nazi:{m.group(0)}"
    m = _FAMILY_RE.search(t)
    if m:
        return f"family:{m.group(0)}"
    for w in await db.banwords():
        if w and w in t:
            return f"custom:{w}"
    return None


# ─────────────────────────── безопасный калькулятор ───────────────────────────
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def safe_eval(expr: str) -> float:
    def _walk(node):
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](_walk(node.left), _walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](_walk(node.operand))
        raise ValueError("Недопустимое выражение")

    return _walk(ast.parse(expr.replace(",", "."), mode="eval"))