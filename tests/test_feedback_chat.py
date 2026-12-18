"""/feedback and /module ask first, and the owner can answer feedback with a tap or a swipe.

These run the whole bot (every handler, in order) against a fake Telegram, because
the risk here is one handler stealing another one's message.
"""

import asyncio
import json

import pytest
from telegram import Update
from telegram.ext import Application
from telegram.request import HTTPXRequest

import bot
import community
import config
import db

OWNER, STUDENT, BOT_ID = 1, 2, 999
BOT_USER = {"id": BOT_ID, "is_bot": True, "first_name": "NUSMods Helper", "username": "nusmods_helper_bot"}


class FakeTelegram:
    """Feeds updates to the real app and records every message it sends."""

    def __init__(self, app):
        self.app, self.calls, self.n = app, [], 100

    async def do_request(self, _request, url, method, request_data=None, **_):
        name = url.rsplit("/", 1)[1]
        data = dict(request_data.json_parameters) if request_data else {}
        if name == "getMe":
            return 200, json.dumps({"ok": True, "result": BOT_USER}).encode()
        self.calls.append((name, data))
        self.n += 1
        result = True if name == "answerCallbackQuery" else self.message(int(data.get("chat_id", 0)), data.get("text", ""), BOT_USER)
        return 200, json.dumps({"ok": True, "result": result}).encode()

    def message(self, chat_id, text, sender=None, **extra):
        self.n += 1
        sender = sender or {"id": chat_id, "is_bot": False, "first_name": f"User{chat_id}"}
        message = {"message_id": self.n, "date": 1, "chat": {"id": chat_id, "type": "private", "first_name": "x"},
                   "from": sender, **extra}
        if text:
            message["text"] = text
            if text.startswith("/"):
                message["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return message

    async def feed(self, **payload):
        self.n += 1
        self.calls.clear()
        await self.app.process_update(Update.de_json({"update_id": self.n, **payload}, self.app.bot))
        return [(name, int(d.get("chat_id", 0)), d.get("text") or d.get("caption") or "", d.get("reply_markup", ""))
                for name, d in self.calls if name != "answerCallbackQuery"]

    async def says(self, chat_id, text="", **extra):
        return await self.feed(message=self.message(chat_id, text, **extra))

    async def taps(self, chat_id, data):
        return await self.feed(callback_query={
            "id": "1", "chat_instance": "1", "data": data, "from": {"id": chat_id, "is_bot": False, "first_name": "x"},
            "message": self.message(chat_id, "a bot message", BOT_USER)})


PHOTO = [{"file_id": "a", "file_unique_id": "a", "width": 1, "height": 1}]


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("OWNER_CHAT_ID", str(OWNER))
    monkeypatch.setattr(bot, "TOKEN", "123:TEST")
    built = []
    monkeypatch.setattr(Application, "run_polling", lambda self, *a, **k: built.append(self))

    def go(scenario):
        async def inner():
            bot.main()
            telegram = FakeTelegram(built[-1])

            async def do_request(self, url, method, request_data=None, **kw):
                return await telegram.do_request(self, url, method, request_data, **kw)

            monkeypatch.setattr(HTTPXRequest, "do_request", do_request)
            await telegram.app.initialize()
            await scenario(telegram)

        asyncio.run(inner())
    return go


def test_feedback_from_the_menu_waits_for_the_message(run):
    async def scenario(t):
        asked = await t.says(STUDENT, "/feedback")
        assert len(asked) == 1 and asked[0][1] == STUDENT and "What's your feedback" in asked[0][2]
        sent = await t.says(STUDENT, "the week view <is> nice")
        assert sent[0][1] == OWNER and "the week view &lt;is&gt; nice" in sent[0][2] and f"fb:to:{STUDENT}" in sent[0][3]
        assert "Thanks" in sent[1][2] and len(sent) == 2
        assert all(m[1] != OWNER for m in await t.says(STUDENT, "hello"))  # only that one message
    run(scenario)


def test_feedback_typed_in_one_go_still_works(run):
    async def scenario(t):
        sent = await t.says(STUDENT, "/feedback nice bot")
        assert sent[0][1] == OWNER and "nice bot" in sent[0][2] and "/feedback" not in sent[0][2]
    run(scenario)


def test_feedback_can_be_a_screenshot(run):
    async def scenario(t):
        await t.says(STUDENT, "/feedback")
        sent = await t.says(STUDENT, photo=PHOTO, caption="looks broken")
        assert sent[0][:2] == ("copyMessage", OWNER) and "looks broken" in sent[0][2]
    run(scenario)


@pytest.mark.parametrize("instead", ["/today", "📅 Today", "➕ Add", "https://nusmods.com/timetable/sem-2"])
def test_doing_something_else_cancels_feedback(run, instead):
    async def scenario(t):
        await t.says(STUDENT, "/feedback")
        assert all(m[1] != OWNER for m in await t.says(STUDENT, instead))
        assert all(m[1] != OWNER for m in await t.says(STUDENT, "private thought"))
    run(scenario)


def test_never_mind_cancels(run):
    async def scenario(t):
        await t.says(STUDENT, "/feedback")
        assert "cancelled" in (await t.taps(STUDENT, "fb:cancel"))[0][2]
        assert all(m[1] != OWNER for m in await t.says(STUDENT, "hello"))
    run(scenario)


def test_old_question_expires(run, monkeypatch):
    async def scenario(t):
        await t.says(STUDENT, "/feedback")
        monkeypatch.setattr(community, "WAIT_FOR", -community.WAIT_FOR)
        assert all(m[1] != OWNER for m in await t.says(STUDENT, "hello"))
    run(scenario)


def test_feedback_mid_add_is_not_taken_as_the_add_answer(run):
    db_lesson = {"module": "CS1231", "lessonType": "Lecture", "classNo": "1", "day": "Monday",
                 "startTime": "1000", "endTime": "1200", "venue": "LT27", "weeks": None}

    async def scenario(t):
        db.save_timetable(STUDENT, 2, [db_lesson])
        await t.says(STUDENT, "/add")
        await t.taps(STUDENT, "add:type:deadline")
        await t.says(STUDENT, "/feedback")
        assert (await t.says(STUDENT, "add is confusing"))[0][1] == OWNER
        assert "What's due for <b>CS1231</b>" in (await t.taps(STUDENT, "add:mod:CS1231"))[0][2]  # /add carries on
        assert "Which day" in (await t.says(STUDENT, "PS3"))[0][2]
    run(scenario)


def test_owner_taps_reply_and_student_answers_back(run):
    async def scenario(t):
        assert "Type your reply" in (await t.taps(OWNER, f"fb:to:{STUDENT}"))[0][2]
        sent = await t.says(OWNER, "fixed it, thanks!")
        assert sent[0][1] == STUDENT and "fixed it, thanks!" in sent[0][2] and "fb:start" in sent[0][3]
        assert sent[1][1:3] == (OWNER, "✅ Sent.")
        await t.taps(STUDENT, "fb:start")
        assert (await t.says(STUDENT, "works now"))[0][1] == OWNER
    run(scenario)


def swiped(t, data=None, text="💬 Feedback", sender=BOT_USER, chat=OWNER):
    extra = {"reply_markup": {"inline_keyboard": [[{"text": "↩️ Reply", "callback_data": data}]]}} if data else {}
    return t.message(chat, text, sender, **extra)


def test_owner_can_swipe_to_reply(run):
    async def scenario(t):
        sent = await t.says(OWNER, "on it", reply_to_message=swiped(t, f"fb:to:{STUDENT}"))
        assert sent[0][1] == STUDENT and "on it" in sent[0][2]
        old = swiped(t, text="💬 Feedback from A\n\nsend /reply 77 your message\n\nReply with /reply 2 your message")
        assert (await t.says(OWNER, "hi", reply_to_message=old))[0][1] == STUDENT
    run(scenario)


def test_students_cannot_message_other_people(run):
    async def scenario(t):
        for data in ("fb:to:3", "fb:to:1"):
            assert await t.taps(STUDENT, data) == []
            sent = await t.says(STUDENT, "hi", reply_to_message=swiped(t, data, chat=STUDENT))
            assert all(m[1] == STUDENT for m in sent)
    run(scenario)


def test_module_from_the_menu_asks_for_the_code(run, monkeypatch):
    async def fake_fetch(code, *a, **k):
        assert code == "CS1010"
        return {"moduleCode": "CS1010", "title": "Programming", "moduleCredit": "4", "semesterData": []}

    monkeypatch.setattr(bot.nusmods, "fetch_module", fake_fetch)

    async def scenario(t):
        assert "Which module" in (await t.says(STUDENT, "/module"))[0][2]
        sent = await t.says(STUDENT, "cs 1010")
        assert len(sent) == 1 and "Programming" in sent[0][2]
    run(scenario)
