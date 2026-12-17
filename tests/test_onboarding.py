"""Setup should never need a friend to help: clear steps, short links, helpful errors, no silence."""

import asyncio
from datetime import date

import pytest

import bot
import config
import db
import demo
import nusmods


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))


class FakeResponse:
    def __init__(self, location):
        self.headers = {"location": location} if location else {}


class FakeClient:
    def __init__(self, location):
        self.location = location
        self.asked = []

    async def get(self, url, follow_redirects=True):
        self.asked.append(url)
        return FakeResponse(self.location)


def test_short_link_is_followed():
    full = "https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1"
    client = FakeClient(full)
    assert asyncio.run(nusmods.resolve_short_link("https://shorten.nusmods.com?shortUrl=fgnyxr", client)) == full


def test_normal_link_is_left_alone():
    client = FakeClient(None)
    link = "https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1"
    assert asyncio.run(nusmods.resolve_short_link(link, client)) == link
    assert client.asked == []  # no network needed


def test_broken_short_link_explains():
    with pytest.raises(nusmods.BadShareLink, match="full link"):
        asyncio.run(nusmods.resolve_short_link("https://shorten.nusmods.com?shortUrl=nope", FakeClient(None)))


def test_address_bar_link_explains_whats_wrong():
    with pytest.raises(nusmods.BadShareLink, match="not your share link"):
        nusmods.parse_share_link("https://nusmods.com/timetable/sem-2")


def test_setup_steps_match_nusmods_buttons():
    assert "Share/Sync" in demo.HOW_TO_IMPORT and "Telegram" in demo.HOW_TO_IMPORT
    row = demo.setup_buttons().inline_keyboard[0]
    assert row[0].url == demo.NUSMODS_URL and row[1].callback_data == "demo"
    assert len(demo.setup_buttons(demo=False).inline_keyboard[0]) == 1


def test_current_semester():
    assert bot.current_semester(date(2026, 12, 17)) == 2  # planning Sem 2 in December
    assert bot.current_semester(date(2026, 9, 1)) == 1
    assert bot.current_semester(date(2027, 3, 1)) == 2


class Msg:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append((text, kwargs.get("reply_markup")))


class Chat:
    id = 7


class Upd:
    def __init__(self):
        self.effective_chat = Chat()
        self.effective_message = Msg()


def test_random_message_gets_setup_help_for_new_users(temp_db):
    update = Upd()
    asyncio.run(bot.not_understood(update, None))
    text, markup = update.effective_message.replies[0]
    assert "To get started" in text and markup.inline_keyboard[0][0].url == demo.NUSMODS_URL


def test_random_message_gets_menu_for_existing_users(temp_db):
    db.save_timetable(7, 2, [])
    update = Upd()
    asyncio.run(bot.not_understood(update, None))
    assert "Not sure what you mean" in update.effective_message.replies[0][0]


def test_messages_with_setup_steps_get_open_nusmods_button(temp_db):
    update = Upd()
    asyncio.run(bot.reply(update, "Add your timetable first:\n\n" + bot.HOW_TO_IMPORT))
    assert update.effective_message.replies[0][1].inline_keyboard[0][0].text == "🌐 Open NUSMods"
