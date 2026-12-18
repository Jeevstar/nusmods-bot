"""Things that would go wrong with 180 real students, found by trying to break the bot."""

import asyncio
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from telegram.ext import ApplicationHandlerStop

import addflow
import bot
import changes
import config
import db
import schedule
from config import SGT


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))


# ---------- Fakes ----------


class Msg:
    def __init__(self, text="", reply_to=None):
        self.text = text
        self.reply_to_message = reply_to
        self.replies = []

    async def reply_text(self, text, **options):
        self.replies.append(text)


class FakeBot:
    id = 999
    username = "nusmods_helper_bot"

    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **options):
        self.sent.append((chat_id, text, options))


def group_update(text="", reply_to=None, **extra):
    fields = dict(
        edited_message=None, edited_channel_post=None, channel_post=None, my_chat_member=None, callback_query=None,
        effective_chat=SimpleNamespace(id=-100, type="group"), effective_message=Msg(text, reply_to),
    )
    fields.update(extra)
    return SimpleNamespace(**fields)


def run_gate(update, context):
    """True if the update was stopped (doesn't reach the real handlers)."""
    try:
        asyncio.run(bot.gatekeeper(update, context))
    except ApplicationHandlerStop:
        return True
    return False


# ---------- Group chats ----------


def test_group_chatter_is_ignored_silently():
    context = SimpleNamespace(bot=FakeBot())
    update = group_update("anyone free for lunch? /start")
    assert run_gate(update, context)
    assert update.effective_message.replies == []  # never spams a group


def test_group_mention_points_to_private_chat():
    context = SimpleNamespace(bot=FakeBot())
    update = group_update("/today@nusmods_helper_bot")
    assert run_gate(update, context)
    assert "private chat" in update.effective_message.replies[0]


def test_group_link_is_not_saved_as_the_groups_timetable():
    context = SimpleNamespace(bot=FakeBot())
    link = "https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1"
    reply_to = SimpleNamespace(from_user=SimpleNamespace(id=999))
    assert run_gate(group_update(link, reply_to=reply_to), context)


def test_added_to_group_says_hi_once():
    context = SimpleNamespace(bot=FakeBot())
    joined = SimpleNamespace(new_chat_member=SimpleNamespace(status="member"))
    assert run_gate(group_update(my_chat_member=joined), context)
    assert "private chat" in context.bot.sent[0][1]


def test_private_chat_goes_through():
    update = group_update("hi", effective_chat=SimpleNamespace(id=7, type="private"))
    assert not run_gate(update, SimpleNamespace(bot=FakeBot()))


def test_edited_messages_are_ignored():
    update = group_update("hi", effective_chat=SimpleNamespace(id=7, type="private"), edited_message=Msg("hi"))
    assert run_gate(update, SimpleNamespace(bot=FakeBot()))


# ---------- Wrong semester ----------


def test_finished_semester_is_not_saved():
    problem = bot.semester_problem(1, date(2026, 12, 18))
    assert "Semester 1" in problem and "didn't save" in problem


def test_special_term_is_not_saved():
    assert "Special Term" in bot.semester_problem(3, date(2026, 12, 18))


def test_current_semester_is_fine():
    assert bot.semester_problem(2, date(2026, 12, 18)) is None
    assert bot.semester_problem(2, date(2027, 3, 1)) is None


# ---------- Venues ----------


def test_online_classes_say_online():
    assert schedule._venue("E-Learn_A") == "💻 Online"


def test_venue_link_is_safe_with_spaces():
    assert 'href="https://nusmods.com/venues/my%20room"' in schedule._venue("my room")


# ---------- Week view shows tests ----------


def test_week_view_shows_tests():
    sem_start = date(2027, 1, 11)
    test = {"kind": "test", "date": "2027-02-17", "module": "CS1231S", "title": "Midterm",
            "start": "1000", "venue": "MPSH1"}
    text = schedule.format_week([], date(2027, 2, 15), sem_start, [test])
    assert "CS1231S" in text and "Midterm" in text


# ---------- Nightly change check ----------


def test_mass_change_is_treated_as_a_glitch():
    assert changes.looks_like_a_glitch(40, 60)  # most modules changed overnight
    assert not changes.looks_like_a_glitch(3, 60)  # a few real changes
    assert not changes.looks_like_a_glitch(2, 3)  # tiny numbers aren't a pattern


def test_one_module_change_for_whole_cohort_is_sent(temp_db, monkeypatch):
    """Everyone takes CS1231S; its lecture moves. That's real, so all 30 get told."""
    lesson = {"module": "CS1231S", "lessonType": "Lecture", "classNo": "1", "day": "Monday",
              "startTime": "1000", "endTime": "1200", "venue": "LT27", "weeks": [1]}
    other = dict(lesson, module="MA1521", venue="LT26")
    for chat_id in range(30):
        db.save_timetable(chat_id, 2, [lesson, other])
    data = {
        "CS1231S": {"moduleCode": "CS1231S", "semesterData": [{"semester": 2, "timetable": [dict(lesson, venue="LT19")]}]},
        "MA1521": {"moduleCode": "MA1521", "semesterData": [{"semester": 2, "timetable": [other]}]},
    }

    async def fake_fetch(codes):
        return data

    monkeypatch.setattr(changes, "fetch_all", fake_fetch)
    fake_bot = FakeBot()
    assert asyncio.run(changes.check_all(fake_bot)) == 30


def test_glitch_holds_all_change_alerts(temp_db, monkeypatch):
    codes = [f"CS{1000 + i}" for i in range(6)]
    lessons = [{"module": c, "lessonType": "Tutorial", "classNo": "01", "day": "Monday",
                "startTime": "1000", "endTime": "1100", "venue": "COM1", "weeks": [1]} for c in codes]
    for chat_id in range(12):
        db.save_timetable(chat_id, 2, lessons)
    # Every module "moved" overnight: that's a data glitch, not real changes.
    moved = {c: {"moduleCode": c, "semesterData": [{"semester": 2, "timetable": [dict(l, venue="LT27")]}]}
             for c, l in zip(codes, lessons)}

    async def fake_fetch(codes):
        return moved

    alerts = []

    async def fake_alert(bot_, text):
        alerts.append(text)

    monkeypatch.setattr(changes, "fetch_all", fake_fetch)
    monkeypatch.setattr(changes.admin, "alert", fake_alert)
    fake_bot = FakeBot()
    assert asyncio.run(changes.check_all(fake_bot)) == 0
    assert fake_bot.sent == [] and "held" in alerts[0]
    assert db.get_timetable(0)[1][0]["venue"] == "COM1"  # nothing saved


def test_change_alerts_are_silent(temp_db, monkeypatch):
    lesson = {"module": "CS1231S", "lessonType": "Tutorial", "classNo": "01", "day": "Monday",
              "startTime": "1000", "endTime": "1100", "venue": "COM1", "weeks": [1]}
    db.save_timetable(1, 2, [lesson])
    moved = {"moduleCode": "CS1231S", "semesterData": [{"semester": 2, "timetable": [dict(lesson, venue="LT27")]}]}

    async def fake_fetch(codes):
        return {"CS1231S": moved}

    monkeypatch.setattr(changes, "fetch_all", fake_fetch)
    fake_bot = FakeBot()
    asyncio.run(changes.check_all(fake_bot))
    assert fake_bot.sent[0][2]["disable_notification"] is True  # 3am: don't wake anyone


# ---------- Morning message ----------


def test_changing_time_after_todays_message_doesnt_send_another(temp_db):
    db.save_timetable(1, 2, [])
    db.mark_notified(1, "2027-01-11")
    db.set_notify(1, time="09:30")
    user = next(u for u in db.get_users_to_notify() if u.chat_id == 1)
    assert user.last_notified == "2027-01-11"


# ---------- /add ----------


class AddUpdate:
    def __init__(self, text):
        self.callback_query = None
        self.effective_chat = SimpleNamespace(id=1)
        self.message = self.effective_message = Msg(text)


def test_deadline_time_already_passed_today_is_rejected(monkeypatch):
    now = datetime(2027, 1, 20, 18, 0, tzinfo=SGT)
    monkeypatch.setattr(addflow, "_today", lambda: now.date())

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(addflow, "datetime", FrozenDatetime)
    context = SimpleNamespace(user_data={"add": {"kind": "deadline", "module": "CS1231S", "date": "2027-01-20"}})
    update = AddUpdate("9am")
    assert asyncio.run(addflow.chose_time(update, context)) == addflow.TIME
    assert "already passed" in update.effective_message.replies[0]


def test_typing_instead_of_tapping_gets_a_hint():
    update = AddUpdate("deadline")
    asyncio.run(addflow.tap_please(update, None))
    assert "Tap one of the buttons" in update.effective_message.replies[0]


def test_link_pasted_mid_add_ends_add_and_imports():
    imported = []

    async def fake_import(update, context):
        imported.append(update.effective_message.text)

    conversation = addflow.add_conversation(on_link=fake_import)
    link_handler = next(h for h in conversation.fallbacks if getattr(h, "callback", None).__name__ == "link_pasted")
    context = SimpleNamespace(user_data={"add": {"kind": "deadline"}})
    update = AddUpdate("https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1")
    result = asyncio.run(link_handler.callback(update, context))
    assert result == addflow.ConversationHandler.END and imported and "add" not in context.user_data


# ---------- Coming back after blocking the bot ----------


def test_welcome_back_mentions_reminders_that_are_off(temp_db, monkeypatch):
    db.save_timetable(1, 2, [])
    db.set_notify(1, enabled=False)
    db.set_nudge_minutes(1, 0)
    sent = []

    async def fake_reply(update, text, markup=None):
        sent.append(text)

    async def fake_show_day(update, day):
        pass

    monkeypatch.setattr(bot, "reply", fake_reply)
    monkeypatch.setattr(bot, "show_day", fake_show_day)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=1), effective_user=SimpleNamespace(first_name="Jeev"))
    asyncio.run(bot.start(update, None))
    assert "/notify on" in sent[0] and "/nudge on" in sent[0]


def test_screenshot_gets_an_explanation(monkeypatch):
    sent = []

    async def fake_reply(update, text, markup=None):
        sent.append(text)

    monkeypatch.setattr(bot, "reply", fake_reply)
    asyncio.run(bot.got_picture(None, None))
    assert "screenshot" in sent[0] and "Share/Sync" in sent[0]


# ---------- Telegram rate limits ----------


def test_slow_down_from_telegram_retries_instead_of_dropping(temp_db, monkeypatch):
    from telegram.error import RetryAfter

    import reminders

    class Busy:
        calls = 0

        async def send_message(self, **options):
            Busy.calls += 1
            if Busy.calls == 1:
                raise RetryAfter(0)

    asyncio.run(reminders._send(Busy(), 1, "hi", kind="nudge"))
    assert Busy.calls == 2 and db.counters("sent:")["sent:nudge"] == 1


# ---------- Early classes ----------


def lesson_at(start):
    return {"startTime": start, "endTime": "2359"}


def test_morning_message_comes_an_hour_before_an_early_class():
    import reminders

    assert reminders.send_time("08:00", [lesson_at("0800")]) == "07:00"
    assert reminders.send_time("08:00", [lesson_at("0830")]) == "07:30"
    assert reminders.send_time("08:00", [lesson_at("1000")]) == "08:00"  # plenty of time: their choice
    assert reminders.send_time("08:00", []) == "08:00"
    assert reminders.send_time("08:00", [lesson_at("0630")]) == "06:00"  # never before 6am


def test_early_class_morning_message_is_sent_at_7(temp_db):
    import reminders

    lesson = {"module": "CG2111A", "lessonType": "Laboratory", "classNo": "1", "day": "Monday",
              "startTime": "0800", "endTime": "1100", "venue": "E4A-04-08", "weeks": list(range(1, 14))}
    db.save_timetable(1, 2, [lesson])
    fake_bot = FakeBot()

    async def send_message(chat_id, text, **options):
        fake_bot.sent.append((chat_id, text, options))

    fake_bot.send_message = send_message
    asyncio.run(reminders.morning_check(fake_bot, datetime(2027, 1, 18, 7, 0, tzinfo=SGT)))
    assert len(fake_bot.sent) == 1 and "CG2111A" in fake_bot.sent[0][1]


def test_share_link_is_telegram_share_picker():
    url = bot.share_url("nusmods_helper_bot")
    assert url.startswith("https://t.me/share/url?") and "nusmods_helper_bot" in url


# ---------- Punctuation around a pasted link ----------


@pytest.mark.parametrize("text", [
    "here's mine: https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1.",
    "(https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1)",
    "https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1!",
])
def test_punctuation_around_link_is_ignored(temp_db, monkeypatch, text):
    seen = []

    async def fake_build(link):
        seen.append(link)
        return 2, [], [], []

    class Status:
        async def edit_text(self, *a, **k):
            pass

    async def fake_reply(update, text, markup=None):
        return Status()

    monkeypatch.setattr(bot.nusmods, "build_timetable", fake_build)
    monkeypatch.setattr(bot, "reply", fake_reply)
    update = SimpleNamespace(effective_message=Msg(text), effective_chat=SimpleNamespace(id=1))
    asyncio.run(bot.import_timetable(update, None))
    assert seen == ["https://nusmods.com/timetable/sem-2/share?MA1521=LEC:1"]


def test_sunday_preview_says_online():
    import weekly

    lesson = {"module": "GEA1000", "lessonType": "Lecture", "classNo": "1", "day": "Monday",
              "startTime": "1000", "endTime": "1200", "venue": "E-Learn_A", "weeks": list(range(1, 14))}
    text = weekly.preview_text([lesson], date(2027, 1, 18), date(2027, 1, 11))
    assert "online" in text and "E-Learn" not in text
