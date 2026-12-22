"""خروجی TXT: پیام تلگرام، لینک درست هر حرکت، تقسیم امن پیام بلند و سالم‌بودن PDF/Excel."""
import re
from html.parser import HTMLParser
from types import SimpleNamespace

import pytest

from app.handlers import common, exports
from app.services import export_service as exp, program_service as ps
from app.services.storage import LocalStorage
from tests.test_core_rules import mk_coach, mk_ex


class Chat:
    def __init__(self):
        self.texts, self.docs = [], []
        self.bot = SimpleNamespace(me=self._me)

    async def _me(self):
        return SimpleNamespace(username="FitBot")

    async def answer(self, text, **kw):
        self.texts.append(text)

    async def answer_document(self, doc, **kw):
        self.docs.append(doc)


class Telegram(HTMLParser):
    """متن قابل‌مشاهده و توازن تگ‌ها، مثل تجزیه‌ی تلگرام."""

    def __init__(self, raw):
        super().__init__()
        self.stack, self.text = [], ""
        self.feed(raw)
        self.close()
        assert not self.stack

    def handle_starttag(self, tag, attrs):
        assert tag == "b"
        self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack.pop() == tag

    def handle_data(self, data):
        self.text += data


def units(s):
    return len(s.encode("utf-16-le")) // 2


async def _program(session, exercises):
    _, coach = await mk_coach(session, 3003)
    p = await ps.create_draft(session, coach.id, None, "برنامه <A&B>")
    for ex in exercises:
        await ps.add_exercise(session, p, ex)
    return p


async def test_txt_is_a_message_with_the_right_link_per_exercise(session, tmp_path):
    a = await mk_ex(session, "پرس سینه دمبل", "سینه", gif_file_id="A")
    b = await mk_ex(session, "اسکوات", gif_file_id="B")
    no_gif = await mk_ex(session, "پلانک", "شکم")
    off = await mk_ex(session, "کرانچ", "شکم", gif_file_id="C")
    p = await _program(session, [b, a, no_gif, off])
    off.is_archived = True
    await ps.update_item(session, p, p.items[0].id, sets=4, reps="10", rest_seconds=120, notes="آرام <x> & y")

    for kind in ("txt", "msg"):
        chat = Chat()
        await exports.deliver(chat, session, LocalStorage(tmp_path), p, kind)
        assert not chat.docs and len(chat.texts) == 1
    text = Telegram(chat.texts[0]).text
    blocks = {m.group(1): m.group(0) for m in re.finditer(r"[۱-۴]\. (.+?)\n(?:.+\n?)+", text)}
    assert list(blocks) == ["اسکوات", "پرس سینه دمبل", "پلانک", "کرانچ"]
    # لینک تلگرامی GIF (deep link) برای حرکات دارای GIF؛ بدون رابط وب عمومی
    assert "https://t.me/FitBot?start=g_" in blocks["اسکوات"] and "https://t.me/FitBot?start=g_" in blocks["پرس سینه دمبل"]
    tok_b = re.search(r"start=g_([A-Za-z0-9_-]{22})", blocks["اسکوات"]).group(1)
    tok_a = re.search(r"start=g_([A-Za-z0-9_-]{22})", blocks["پرس سینه دمبل"]).group(1)
    assert tok_a != tok_b and "/g/" not in text
    assert "ست: ۴ | تکرار: ۱۰\nاستراحت: ۱۲۰ ثانیه\nتوضیحات: آرام <x> & y" in blocks["اسکوات"]
    assert "در دسترس نیست" in blocks["پلانک"] and "در دسترس نیست" in blocks["کرانچ"]
    assert "ست:" not in blocks["پلانک"] and "None" not in text


async def test_export_link_is_telegram_native_and_stable(session, tmp_path):
    a = await mk_ex(session, gif_file_id="A")
    p = await _program(session, [a])
    chat = Chat()
    await exports.deliver(chat, session, LocalStorage(tmp_path), p, "txt")
    from app.services import public_links
    link = await public_links.link_for(session, a, "FitBot")
    assert link.startswith("https://t.me/FitBot?start=g_") and "/g/" not in link
    text = Telegram(chat.texts[0]).text
    assert link in text and text.count("مشاهده GIF:") == 1


@pytest.mark.parametrize("notes", ["کوتاه", "نکته 💪 & <دقت> " * 40, "x&<y " * 1500, "😀" * 5000])
async def test_long_programs_split_without_losing_or_breaking_anything(session, tmp_path, notes):
    exercises = [await mk_ex(session, f"حرکت {i}", gif_file_id=str(i)) for i in range(45)]
    p = await _program(session, exercises)
    for it in p.items[:6]:
        it.notes = notes
    p.notes = notes
    view = await exp.build_view(session, LocalStorage(tmp_path), p, "FitBot")
    messages = exp.build_messages(view)
    assert len(messages) > 1
    for m in messages:
        assert m.strip() and units(m) <= 4096
        assert Telegram(m).text.count("?start=g_") <= exp.MAX_ITEMS_PER_MESSAGE
    text = "\n".join(Telegram(m).text for m in messages)
    tokens = re.findall(r"start=g_([A-Za-z0-9_-]{22})", text)
    assert len(tokens) == len(exercises) and len(set(tokens)) == len(exercises)
    squash = lambda s: re.sub(r"\s", "", s)  # noqa: E731
    assert squash(text).count(squash(notes)) == 7


async def test_pdf_and_excel_still_send_files(session, tmp_path):
    p = await _program(session, [await mk_ex(session, gif_file_id="A")])
    chat = Chat()
    for kind in ("pdf", "xlsx"):
        await exports.deliver(chat, session, LocalStorage(tmp_path), p, kind)
    assert [d.filename.rsplit(".", 1)[1] for d in chat.docs] == ["pdf", "xlsx"] and not chat.texts
    assert chat.docs[0].data.startswith(b"%PDF") and chat.docs[1].data[:2] == b"PK"
    assert [b.text for row in exports.export_rows("at", p.id) for b in row] == ["📄 PDF", "📊 Excel", "📝 TXT"]
