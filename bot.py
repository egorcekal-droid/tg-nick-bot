import asyncio
import itertools
import os
import re
import string
from aiohttp import web
import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

BOT_TOKEN = "9160440336:AAFAxMTPvykdF4_FErZaXcdZXbQoHttSQPo"

VOWELS = set("aeiouy")
COMMON_WORDS = {
    "game", "play", "shop", "store", "pro", "vip", "top", "hub", "lab", "dev",
    "ai", "tg", "ton", "web", "net", "pay", "gold", "star", "fast", "cool",
    "best", "real", "true", "meta", "neo", "max", "leo", "alex", "dark", "fire"
}


class SearchStates(StatesGroup):
    waiting_prefix = State()
    waiting_suffix = State()


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔤 Начало слова (префикс)", callback_data="mode:prefix")],
        [InlineKeyboardButton(text="🔡 Конец слова (суффикс)", callback_data="mode:suffix")],
        [InlineKeyboardButton(text="🎲 Свободные 5 букв (без цифр)", callback_data="mode:rand5_letters")],
        [InlineKeyboardButton(text="🔢 5–6 симв. с цифрами", callback_data="mode:rand5_digits")],
    ])


def is_pronounceable(s: str) -> bool:
    s = s.lower()
    if len(s) >= 3 and re.search(r"[bcdfghjklmnpqrstvwxz]{4,}", s):
        return False
    return any(ch in VOWELS for ch in s)


def estimate_price_rub_and_token(username: str) -> str:
    """Примерная эвристическая оценка (ориентир, не финансовый совет)."""
    name = username.lower()
    length = len(name)
    has_digits = any(ch.isdigit() for ch in name)
    letters_only = name.isalpha()

    score = 10

    if length == 5:
        score += 25
    elif length == 6:
        score += 10

    if letters_only:
        score += 20
        if is_pronounceable(name):
            score += 15
        if any(w in name for w in COMMON_WORDS):
            score += 40
    if has_digits:
        score = max(5, score - 25)

    low = max(3, int(score * 0.7))
    high = max(low + 5, int(score * 1.5))
    return f"~{low}–{high} (усл. ед. / ориентир рынка)"


def generate_candidates(
    mode: str,
    anchor: str = "",
    target_len: int = 5,
    limit: int = 30,
) -> list[str]:
    anchor = re.sub(r"[^a-z0-9_]", "", anchor.lower())
    results: list[str] = []
    seen: set[str] = set()

    def add(candidate: str) -> None:
        if 5 <= len(candidate) <= 6 and candidate not in seen and len(results) < limit:
            if candidate[0].isalpha():
                seen.add(candidate)
                results.append(candidate)

    letters = string.ascii_lowercase
    alnum = string.ascii_lowercase + string.digits

    if mode == "prefix":
        rem = target_len - len(anchor)
        if rem <= 0:
            return []
        for tup in itertools.product(alnum, repeat=min(rem, 4)):
            cand = anchor + "".join(tup)
            if len(cand) == target_len:
                add(cand)
            if len(results) >= limit:
                break

    elif mode == "suffix":
        rem = target_len - len(anchor)
        if rem <= 0:
            return []
        for tup in itertools.product(alnum, repeat=min(rem, 4)):
            cand = "".join(tup) + anchor
            if len(cand) == target_len:
                add(cand)
            if len(results) >= limit:
                break

    elif mode == "rand5_letters":
        for a, b, c, d, e in itertools.product(letters, repeat=5):
            cand = f"{a}{b}{c}{d}{e}"
            if is_pronounceable(cand):
                add(cand)
            if len(results) >= limit:
                break

    elif mode == "rand5_digits":
        for tup in itertools.product(alnum, repeat=target_len):
            cand = "".join(tup)
            if any(ch.isdigit() for ch in cand) and is_pronounceable(re.sub(r"\d", "a", cand)):
                add(cand)
            if len(results) >= limit:
                break

    return results


async def is_username_free(session: aiohttp.ClientSession, username: str) -> bool | None:
    """
    True  — вероятно свободен
    False — занят
    None  — не удалось определить
    """
    url = f"https://t.me/{username}"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=8)) as resp:
            if resp.status != 200:
                return None
            html = await resp.text()
            if 'class="tgme_page_title"' in html and "tgme_page_extra" in html:
                return False
            if "If you have <strong>Telegram</strong>, you can contact" in html:
                return False
            return True
    except Exception:
        return None


async def run_check_and_reply(message: Message, candidates: list[str]) -> None:
    if not candidates:
        await message.answer("Не удалось сгенерировать кандидатов под заданные параметры (проверь длину слова: нужно до 4–5 символов).")
        return

    status_msg = await message.answer(f"Проверяю {len(candidates)} вариантов...")
    free_items: list[tuple[str, str]] = []

    async with aiohttp.ClientSession() as session:
        for cand in candidates:
            free = await is_username_free(session, cand)
            if free is True:
                free_items.append((cand, estimate_price_rub_and_token(cand)))
            await asyncio.sleep(0.25)

    if not free_items:
        await status_msg.edit_text("Среди проверенных вариантов свободных не нашлось. Попробуй другой фильтр или длину.")
        return

    lines = ["<b>Найденные свободные ники:</b>\n"]
    for u, price in free_items[:15]:
        lines.append(f"• <code>@{u}</code> — {price}")

    await status_msg.edit_text("\n".join(lines), parse_mode="HTML")


dp = Dispatcher()


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Привет! Я ищу свободные 5–6-символьные ники для Telegram и прикидываю их примерную ценность.\n\nВыбери режим поиска:",
        reply_markup=main_menu_kb(),
    )


@dp.callback_query(F.data.startswith("mode:"))
async def on_mode_select(callback: CallbackQuery, state: FSMContext) -> None:
    mode = callback.data.split(":", 1)[1]
    await callback.answer()

    if mode == "prefix":
        await state.set_state(SearchStates.waiting_prefix)
        await callback.message.answer("Введи начало слова (латиница/цифры, например `neo` или `ton`) и через пробел длину `5` или `6` (по умолчанию `5`). Пример: `neo 6`")
    elif mode == "suffix":
        await state.set_state(SearchStates.waiting_suffix)
        await callback.message.answer("Введи конец слова и через пробел длину `5` или `6` (по умолчанию `5`). Пример: `bot 5`")
    elif mode == "rand5_letters":
        cands = generate_candidates("rand5_letters", target_len=5, limit=35)
        await run_check_and_reply(callback.message, cands)
    elif mode == "rand5_digits":
        cands = generate_candidates("rand5_digits", target_len=5, limit=35)
        await run_check_and_reply(callback.message, cands)


def parse_word_and_len(text: str) -> tuple[str, int]:
    parts = text.strip().split()
    word = parts[0] if parts else ""
    length = 5
    if len(parts) > 1 and parts[1] in ("5", "6"):
        length = int(parts[1])
    return word, length


@dp.message(SearchStates.waiting_prefix)
async def handle_prefix(message: Message, state: FSMContext) -> None:
    word, length = parse_word_and_len(message.text or "")
    await state.clear()
    cands = generate_candidates("prefix", anchor=word, target_len=length, limit=35)
    await run_check_and_reply(message, cands)


@dp.message(SearchStates.waiting_suffix)
async def handle_suffix(message: Message, state: FSMContext) -> None:
    word, length = parse_word_and_len(message.text or "")
    await state.clear()
    cands = generate_candidates("suffix", anchor=word, target_len=length, limit=35)
    await run_check_and_reply(message, cands)


async def start_health_server() -> None:
    """Небольшой HTTP-сервер, чтобы Render видел открытый порт у Web Service."""
    app = web.Application()
    app.router.add_get("/", lambda request: web.Response(text="Bot is running"))
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()


async def main() -> None:
    await start_health_server()
    bot = Bot(token=BOT_TOKEN)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
