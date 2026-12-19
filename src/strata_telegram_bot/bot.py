'''Telegram front-end for a local Strata inference server.

Run `strata-telegram-bot` on the same machine as Strata. Incoming Telegram
messages are proxied to the local model and the answer is streamed back, so a
phone becomes a thin client for hardware you already own.
'''

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Deque

from telegram import Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .client import Message, StrataClient, StrataError

LOG = logging.getLogger('strata_telegram_bot')

MAX_MESSAGE_LEN = 4096
EDIT_INTERVAL = 1.5
DEFAULT_HISTORY_TURNS = 12
DEFAULT_SYSTEM_PROMPT = (
    'You are a helpful assistant running locally on the user hardware via Strata. '
    'Be concise. Telegram messages are limited to 4096 characters.'
)

_history: dict[int, Deque[Message]] = defaultdict(deque)


@dataclass(slots=True)
class Config:
    token: str
    base_url: str
    model: str
    api_key: str | None
    allowed_users: frozenset[int]
    system_prompt: str
    temperature: float
    max_tokens: int
    history_turns: int

    @classmethod
    def from_env(cls) -> Config:
        token = os.getenv('STRATA_TELEGRAM_TOKEN', '').strip()
        if not token:
            raise SystemExit('STRATA_TELEGRAM_TOKEN is required (get one from @BotFather)')

        raw = os.getenv('STRATA_ALLOWED_USERS', '').replace(' ', '')
        try:
            allowed = frozenset(int(part) for part in raw.split(',') if part)
        except ValueError as exc:
            raise SystemExit('STRATA_ALLOWED_USERS must be comma separated telegram user ids') from exc

        return cls(
            token=token,
            base_url=os.getenv('STRATA_API_BASE', 'http://127.0.0.1:8080/v1').strip(),
            model=os.getenv('STRATA_MODEL', 'local').strip() or 'local',
            api_key=os.getenv('STRATA_API_KEY') or None,
            allowed_users=allowed,
            system_prompt=os.getenv('STRATA_SYSTEM_PROMPT', DEFAULT_SYSTEM_PROMPT).strip(),
            temperature=float(os.getenv('STRATA_TEMPERATURE', '0.7')),
            max_tokens=int(os.getenv('STRATA_MAX_TOKENS', '1024')),
            history_turns=max(0, int(os.getenv('STRATA_HISTORY_TURNS', str(DEFAULT_HISTORY_TURNS)))),
        )


# -- helpers --------------------------------------------------------------
def _chunks(text: str, size: int = MAX_MESSAGE_LEN) -> list[str]:
    body = (text or '').strip() or '(empty response)'
    return [body[i : i + size] for i in range(0, len(body), size)] or [body]


def _is_allowed(update: Update, cfg: Config) -> bool:
    if not cfg.allowed_users:
        return True
    user = update.effective_user
    return bool(user and user.id in cfg.allowed_users)


def _history_for(chat_id: int, turns: int) -> Deque[Message]:
    hist = _history[chat_id]
    if turns <= 0:
        hist.clear()
        return hist
    limit = turns * 2  # user + assistant per turn
    while len(hist) > limit:
        hist.popleft()
    return hist


def _chat_model(context: ContextTypes.DEFAULT_TYPE, cfg: Config) -> str:
    data = context.chat_data or {}
    return str(data.get('model') or cfg.model)


async def _safe_edit(message, text: str) -> None:
    body = (text or '')[:MAX_MESSAGE_LEN] or '\u2026'
    try:
        await message.edit_text(body)
    except TelegramError as exc:
        if 'not modified' in str(exc).lower():
            return
        LOG.debug('edit failed: %s', exc)


# -- commands -------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if msg is None:
        return
    await msg.reply_text(
        'Hi. I relay your messages to the Strata model running on your own machine.\n\n'
        'Commands:\n'
        '/reset - clear the conversation context\n'
        '/model - list models, /model <name> to switch\n'
        '/health - is local Strata reachable?\n'
        '/id - show your Telegram user id'
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if msg is None or user is None or chat is None:
        return
    await msg.reply_text(
        f'user id: {user.id}\nchat id: {chat.id}\n\nAdd it to STRATA_ALLOWED_USERS to lock the bot down.'
    )


async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    if msg is None or chat is None:
        return
    _history.pop(chat.id, None)
    await msg.reply_text('Context cleared.')


async def cmd_health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if msg is None:
        return
    client: StrataClient = context.application.bot_data['client']
    cfg: Config = context.application.bot_data['config']
    if await client.health():
        await msg.reply_text(f'Strata is reachable at {cfg.base_url}')
    else:
        await msg.reply_text(f'Strata is NOT reachable at {cfg.base_url}')


async def cmd_model(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if msg is None:
        return
    cfg: Config = context.application.bot_data['config']
    client: StrataClient = context.application.bot_data['client']

    args = context.args or []
    if args:
        if context.chat_data is not None:
            context.chat_data['model'] = args[0]
        await msg.reply_text(f'Model for this chat: {args[0]}')
        return

    current = _chat_model(context, cfg)
    try:
        models = await client.list_models()
    except StrataError as exc:
        await msg.reply_text(f'{exc}')
        return

    listing = '\n'.join(f'- {m}' for m in models[:40]) or '- (none reported by the server)'
    await msg.reply_text(
        f'Current: {current}\n\nAvailable:\n{listing}\n\nSwitch with /model <name>'
    )


# -- main handler ---------------------------------------------------------
async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    chat = update.effective_chat
    if msg is None or chat is None or not msg.text:
        return

    cfg: Config = context.application.bot_data['config']
    client: StrataClient = context.application.bot_data['client']

    if not _is_allowed(update, cfg):
        await msg.reply_text('This bot is private. Ask the owner to add your user id.')
        return

    history = _history_for(chat.id, cfg.history_turns)
    history.append(Message('user', msg.text))

    messages: list[Message] = []
    if cfg.system_prompt:
        messages.append(Message('system', cfg.system_prompt))
    messages.extend(history)

    await context.bot.send_chat_action(chat.id, ChatAction.TYPING)
    placeholder = await msg.reply_text('\u2026')

    buf: list[str] = []
    last_edit = 0.0
    try:
        async for delta in client.stream_chat(
            messages,
            model=_chat_model(context, cfg),
            temperature=cfg.temperature,
            max_tokens=cfg.max_tokens,
        ):
            buf.append(delta)
            now = time.monotonic()
            if now - last_edit >= EDIT_INTERVAL:
                last_edit = now
                await _safe_edit(placeholder, ''.join(buf))
    except asyncio.CancelledError:
        raise
    except StrataError as exc:
        LOG.warning('inference failed: %s', exc)
        history.pop()
        await _safe_edit(placeholder, f'Error: {exc}\n\nIs Strata running at {cfg.base_url}?')
        return
    except Exception:
        LOG.exception('unexpected failure while handling a message')
        history.pop()
        await _safe_edit(placeholder, 'Unexpected error, check the bot logs.')
        return

    answer = ''.join(buf).strip()
    history.append(Message('assistant', answer))

    parts = _chunks(answer)
    await _safe_edit(placeholder, parts[0])
    for part in parts[1:]:
        await context.bot.send_message(chat.id, part)


# -- entrypoint -----------------------------------------------------------
def main() -> None:
    logging.basicConfig(
        level=os.getenv('LOG_LEVEL', 'INFO').upper(),
        format='%(asctime)s %(levelname)s %(name)s: %(message)s',
    )

    cfg = Config.from_env()
    client = StrataClient(base_url=cfg.base_url, model=cfg.model, api_key=cfg.api_key)

    async def on_startup(app: Application) -> None:
        try:
            models = await client.list_models()
            LOG.info('connected to Strata at %s (models: %s)', cfg.base_url, ', '.join(models) or 'n/a')
        except StrataError as exc:
            LOG.warning('%s', exc)

    async def on_shutdown(app: Application) -> None:
        await client.aclose()

    app = (
        ApplicationBuilder()
        .token(cfg.token)
        .concurrent_updates(True)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )
    app.bot_data['config'] = cfg
    app.bot_data['client'] = client

    app.add_handler(CommandHandler('start', cmd_start))
    app.add_handler(CommandHandler('help', cmd_help))
    app.add_handler(CommandHandler('id', cmd_id))
    app.add_handler(CommandHandler('reset', cmd_reset))
    app.add_handler(CommandHandler('health', cmd_health))
    app.add_handler(CommandHandler('model', cmd_model))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_message))

    LOG.info('polling Telegram; local Strata at %s', cfg.base_url)
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == '__main__':
    main()
