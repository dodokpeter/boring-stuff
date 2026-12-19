# translate + vocab-digest (issue #125): the picks, the translator's reply,
# the highlighted text, the morning emails and the scheduled task. Claude,
# Outlook, the clipboard and schtasks are faked. conftest.py points the home
# folder at tmp_path, so ~/.boring-stuff is a fresh folder in every test.

import json
from datetime import datetime
from pathlib import Path

import pytest

from cases.vocab import digest, schedule, selection, translator, vocabulary

TISCH = {
    "language": "de",
    "word": "Tisch",
    "base": "Tisch",
    "article": "der",
    "plural": "die Tische",
    "part_of_speech": "podstatné meno",
    "meanings": ["stôl"],
    "example": "Der Tisch ist neu.",
    "example_sk": "Stôl je nový.",
    "context": "",
    "context_sk": "",
}
TODAY = datetime(2026, 12, 8, 7, 0)


def config(text):
    folder = Path.home() / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")


def word(**changes):
    return {**TISCH, **changes}


# --- the picks ------------------------------------------------------------------


def test_a_pick_is_stored_once_until_it_is_sent():
    assert vocabulary.add_pick(word(), now=TODAY)
    assert not vocabulary.add_pick(word(base="tisch"), now=TODAY)  # same word, any case
    assert vocabulary.add_pick(word(language="it", base="tavolo", article="il"), now=TODAY)

    picks = vocabulary.read_picks()
    assert [p["base"] for p in picks] == ["Tisch", "tavolo"]
    assert picks[0]["sent"] is None and picks[0]["added"] == "2026-12-08T07:00:00"
    assert picks[0]["meanings"] == ["stôl"]

    vocabulary.mark_sent([picks[0]["id"]], TODAY)
    assert [p["base"] for p in vocabulary.unsent(vocabulary.read_picks())] == ["tavolo"]
    assert vocabulary.add_pick(word(), now=TODAY)  # sent before: it can come again


def test_only_words_in_the_configured_languages_are_added():
    with pytest.raises(ValueError):
        vocabulary.add_pick(word(language="other"))


def test_the_languages_come_from_the_config():
    assert vocabulary.languages() == {"en": "angličtina", "de": "nemčina", "it": "taliančina"}
    config("vocab:\n  languages:\n    fr: francúzština\n    de: nemčina\n")
    assert vocabulary.languages() == {"fr": "francúzština", "de": "nemčina"}
    assert vocabulary.add_pick(word(language="fr", base="table", article="la"), now=TODAY)
    with pytest.raises(ValueError, match="francúzština, nemčina"):
        vocabulary.add_pick(word(language="it"))


@pytest.mark.parametrize("languages", ["[]", "{}", "{EN: x}", "{en: ''}", "{sk: slovenčina}", "{other: x}"])
def test_invalid_languages_fall_back_to_the_defaults(languages):
    config(f"vocab:\n  languages: {languages}\n")
    assert list(vocabulary.languages()) == ["en", "de", "it"]


def test_a_damaged_line_is_skipped_and_kept():
    vocabulary.add_pick(word(), now=TODAY)
    path = vocabulary.vocabulary_path()
    path.write_text(path.read_text(encoding="utf-8") + "not json\n", encoding="utf-8")
    assert len(vocabulary.read_picks()) == 1
    vocabulary.mark_sent([vocabulary.read_picks()[0]["id"]], TODAY)
    assert vocabulary.read_picks()[0]["sent"]
    assert path.read_text(encoding="utf-8").splitlines()[-1] == "not json"  # still there


def test_elsewhere_than_on_windows_nothing_is_read_from_the_clipboard(monkeypatch):
    monkeypatch.setattr(selection.sys, "platform", "linux")
    monkeypatch.setattr("pyperclip.paste", lambda: pytest.fail("the clipboard may not be read"))

    assert selection.highlighted_text() == ("", False)


def test_a_line_separator_inside_a_pick_does_not_split_it():
    vocabulary.add_pick(word(context="Erst\u2028dann der Tisch.", context_sk="x"), now=TODAY)
    path = vocabulary.vocabulary_path()
    before = path.read_text(encoding="utf-8")

    picks = vocabulary.read_picks()
    assert len(picks) == 1 and "\u2028" in picks[0]["context"]
    vocabulary.mark_sent([picks[0]["id"]], TODAY)

    after = path.read_text(encoding="utf-8")
    assert after.count("\n") == before.count("\n") == 1
    assert vocabulary.read_picks()[0]["context"] == "Erst\u2028dann der Tisch."


def test_set_levels_keeps_a_damaged_line_where_it_was():
    vocabulary.add_pick(word(), now=TODAY)
    path = vocabulary.vocabulary_path()
    first = path.read_text(encoding="utf-8")
    path.write_text('{"broken": \n' + first, encoding="utf-8")
    pick_id = vocabulary.read_picks()[0]["id"]

    vocabulary.set_levels({pick_id: "B2"})

    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == '{"broken": '
    assert vocabulary.read_picks()[0]["level"] == "B2"


def test_a_saved_value_or_its_default():
    assert vocabulary.saved_value("vocab.model") == "sonnet"
    config("vocab:\n  model: haiku\n")
    assert vocabulary.saved_value("vocab.model") == "haiku"
    assert not (Path.home() / ".boring-stuff" / "vocabulary.jsonl").exists()


# --- the translator --------------------------------------------------------------


def reply(**data):
    return "Here it is:\n```json\n" + json.dumps(data, ensure_ascii=False) + "\n```"


def test_a_word_is_translated_with_the_configured_model():
    asked = []

    def ask(prompt, model):
        asked.append((prompt, model))
        return reply(
            language="de", kind="word", translation="stôl", words=[{k: TISCH[k] for k in TISCH if k != "language"}]
        )

    result = translator.translate("  Tisch \n", ask=ask)

    assert result["language"] == "de" and result["kind"] == "word"
    assert result["words"][0]["base"] == "Tisch"
    assert result["words"][0]["language"] == "de"
    assert result["words"][0]["context"] == ""
    assert "<text>\nTisch\n</text>" in asked[0][0]
    assert asked[0][1] == "sonnet"


def test_a_sentence_keeps_its_words_and_their_context():
    text = "Il servizio era lentissimo."
    result = translator.parse_reply(
        reply(
            language="it",
            kind="sentence",
            translation="Obsluha bola veľmi pomalá.",
            words=[{"word": "lentissimo", "base": "lento", "meanings": ["pomalý", "", "x", "y"]}, {"word": ""}],
        ),
        text,
    )
    assert [w["base"] for w in result["words"]] == ["lento"]
    assert result["words"][0]["meanings"] == ["pomalý", "x", "y"]
    assert result["words"][0]["context"] == text
    assert result["words"][0]["context_sk"] == "Obsluha bola veľmi pomalá."


def test_another_language_is_shown_but_has_no_dictionary():
    result = translator.parse_reply(reply(language="fr", kind="word", translation="stôl", words=[]), "table")
    assert result["language"] == "other"
    assert translator.dictionary_url({"language": "other", "base": "table"}) is None


def test_the_prompt_lists_the_configured_languages():
    config("vocab:\n  languages:\n    fr: francúzština\n    de: nemčina\n")
    prompt = translator.build_prompt("table")
    assert "learning French and German." in prompt
    assert 'Detect its language: "fr", "de"' in prompt
    assert '"language": "fr" | "de" | "other"' in prompt


def test_a_given_language_is_asked_for_and_kept():
    asked = []

    def ask(prompt, _model):
        asked.append(prompt)
        return reply(language="en", kind="word", translation="stôl", words=[{"word": "Tisch", "base": "Tisch"}])

    result = translator.translate("Tisch", language="de", ask=ask)

    assert 'The text is in German ("de")' in asked[0]
    assert "Detect its language" not in asked[0]
    assert result["language"] == "de" and result["words"][0]["language"] == "de"


def test_an_unknown_given_language_is_refused_before_asking():
    with pytest.raises(translator.TranslationError, match="vocab.languages"):
        translator.translate("Tisch", language="fr", ask=lambda *_args: pytest.fail("asked"))


def test_an_added_language_has_its_dictionary_from_the_yaml():
    config(
        "vocab:\n  languages:\n    fr: francúzština\n    es: španielčina\n"
        "  dictionaries:\n    fr: https://www.larousse.fr/dictionnaires/francais/{word}\n"
    )
    assert translator.dictionary_url(word(language="fr", base="table")) == (
        "https://www.larousse.fr/dictionnaires/francais/table"
    )
    assert translator.dictionary_url(word(language="es", base="mesa")) is None
    assert translator.dictionary_url(word(language="de")) is None  # not a language any more


@pytest.mark.parametrize("text", ["no json here", "{not json}", reply(language="de", kind="word", words=[])])
def test_a_useless_reply_is_an_error(text):
    with pytest.raises(translator.TranslationError):
        translator.parse_reply(text, "Tisch")


@pytest.mark.parametrize("text", ["", "   ", "x" * (translator.MAX_CHARS + 1)])
def test_nothing_or_too_much_text_is_refused_before_asking(text):
    with pytest.raises(translator.TranslationError):
        translator.translate(text, ask=lambda *_args: pytest.fail("asked"))


def test_the_dictionary_url_uses_the_base_form():
    assert translator.dictionary_url(word(base="Straße")) == "https://www.dict.cc/?s=Stra%C3%9Fe"
    config("vocab:\n  dictionaries:\n    de: https://www.duden.de/suchen/dudenonline/{word}\n")
    assert translator.dictionary_url(word()) == "https://www.duden.de/suchen/dudenonline/Tisch"


# --- the highlighted text ----------------------------------------------------------


class FakeClipboard:
    def __init__(self, text, copies=None, keys=0):
        self.value = text
        self.seq = 1
        self.copies = copies  # what Ctrl+C puts in, None: nothing highlighted
        self.keys = keys  # how many checks the hotkey's keys stay down
        self.pressed = 0

    def sequence(self):
        return self.seq

    def text(self):
        return self.value

    def set_text(self, text):
        self.value = text
        self.seq += 1

    def keys_down(self):
        self.keys -= 1
        return self.keys >= 0

    def press_copy(self):
        self.pressed += 1
        if self.copies is not None:
            self.set_text(self.copies)


def test_the_highlighted_text_is_copied_and_the_clipboard_put_back():
    clipboard = FakeClipboard("what I had", copies="Tisch", keys=3)
    assert selection.highlighted_text(clipboard, sleep=lambda _s: None) == ("Tisch", True)
    assert clipboard.value == "what I had"
    assert clipboard.pressed == 1


def test_nothing_highlighted_falls_back_to_the_clipboard():
    clipboard = FakeClipboard("copied before", copies=None)
    assert selection.highlighted_text(clipboard, sleep=lambda _s: None) == ("copied before", False)


def test_a_clipboard_without_text_is_left_with_the_copied_text():
    clipboard = FakeClipboard(None, copies="Tisch")
    assert selection.highlighted_text(clipboard, sleep=lambda _s: None) == ("Tisch", True)
    assert clipboard.value == "Tisch"


# --- the morning emails -------------------------------------------------------------


@pytest.fixture
def sent():
    return []


def fake_send(sent):
    return lambda to, subject, body: sent.append((to, subject, body))


def add_three():
    vocabulary.add_pick(word(), now=TODAY)
    vocabulary.add_pick(word(base="Stuhl", meanings=["stolička"]), now=TODAY)
    vocabulary.add_pick(
        word(
            language="it",
            base="lento",
            article="",
            plural="",
            context="Era lentissimo.",
            context_sk="Bol veľmi pomalý.",
        ),
        now=TODAY,
    )


def test_one_email_per_language_with_new_words(sent):
    config("me:\n  vocab-summary-email: me@example.com\n")
    add_three()
    logged = []

    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 0

    assert [(to, subject) for to, subject, _body in sent] == [
        ("me@example.com", "Slovíčka - nemčina - 8. 12. 2026"),
        ("me@example.com", "Slovíčka - taliančina - 8. 12. 2026"),
    ]
    german, italian = sent[0][2], sent[1][2]
    assert "der Tisch" in german and "stolička" in german and "2 slová" in german
    assert "Era lentissimo." in italian and "Bol veľmi pomalý." in italian
    assert vocabulary.unsent(vocabulary.read_picks()) == []

    sent.clear()
    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 0
    assert sent == []  # nothing new - nothing sent
    assert logged[-1] == "No new words - nothing to send."


def test_the_emails_go_in_the_configured_order(sent):
    add_three()
    config("me:\n  vocab-summary-email: me@example.com\nvocab:\n  languages:\n    it: taliančina\n    de: nemčina\n")

    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _line: None) == 0

    assert [subject for _to, subject, _body in sent] == [
        "Slovíčka - taliančina - 8. 12. 2026",
        "Slovíčka - nemčina - 8. 12. 2026",
    ]


def test_no_email_address_sends_nothing_and_keeps_the_words(sent):
    add_three()
    logged = []
    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 1
    assert sent == []
    assert "me.vocab-summary-email" in logged[0]
    assert len(vocabulary.unsent(vocabulary.read_picks())) == 3


def test_a_failed_email_keeps_its_words_for_the_next_run(sent):
    config("me:\n  vocab-summary-email: me@example.com\n")
    add_three()

    def send(to, subject, body):
        if "nemčina" in subject:
            raise RuntimeError("Outlook is not available")
        sent.append(subject)

    logged = []
    assert digest.send_digest(TODAY, send=send, log=logged.append) == 1
    assert sent == ["Slovíčka - taliančina - 8. 12. 2026"]
    assert {p["language"] for p in vocabulary.unsent(vocabulary.read_picks())} == {"de"}
    assert any("Outlook is not available" in line for line in logged)


def test_a_failure_to_mark_words_sent_is_logged_and_the_other_languages_still_go(sent, monkeypatch):
    config("me:\n  vocab-summary-email: me@example.com\n")
    add_three()
    real_mark_sent = digest.mark_sent

    def mark_sent(ids, now=None):
        if len(sent) == 1:  # the German email has gone out
            raise PermissionError("the file is in use")
        real_mark_sent(ids, now)

    monkeypatch.setattr(digest, "mark_sent", mark_sent)
    logged = []

    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 1

    assert len(sent) == 2  # Italian went out too
    assert any("sent, but not marked sent" in line and "in use" in line for line in logged)
    assert {p["language"] for p in vocabulary.unsent(vocabulary.read_picks())} == {"de"}


def test_an_error_in_the_scheduled_run_is_logged():
    logged = []

    def run():
        raise PermissionError("the file is in use")

    assert digest.logged_scheduled_run(run=run, log=logged.append) == 1
    assert "Scheduled run stopped" in logged[0] and "PermissionError: the file is in use" in logged[0]
    assert digest.logged_scheduled_run(run=lambda: 0, log=logged.append) == 0


def test_the_words_are_saved_to_the_languages_folder(tmp_path, sent):
    folder = tmp_path / "nemcina"
    folder.mkdir()
    config(f"me:\n  vocab-summary-email: me@example.com\nvocab:\n  de:\n    folder: '{folder}'\n")
    add_three()
    logged = []

    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 0

    assert [p.name for p in folder.iterdir()] == ["2026-12-08_words_from_pc.md"]  # German only
    text = (folder / "2026-12-08_words_from_pc.md").read_text(encoding="utf-8")
    assert text.startswith("# Slovíčka - nemčina - 8. 12. 2026")
    assert "## der Tisch" in text and "> Der Tisch ist neu." in text and "lentissimo" not in text
    assert len(sent) == 2  # both emails still go
    assert "Slovíčka - nemčina - 8. 12. 2026: 2 slová sent to me@example.com and saved to " in logged[0]


@pytest.mark.parametrize("off", ["off", "'off'", "OFF", "false"])
def test_a_languages_email_can_be_off_and_only_its_file_saved(tmp_path, sent, off):
    config(
        f"me:\n  vocab-summary-email: me@example.com\n  vocab-summary-email.de: {off}\n"
        f"vocab:\n  de:\n    folder: '{tmp_path}'\n"
    )
    add_three()

    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _m: None) == 0

    assert [subject for _to, subject, _body in sent] == ["Slovíčka - taliančina - 8. 12. 2026"]
    assert (tmp_path / "2026-12-08_words_from_pc.md").is_file()
    assert vocabulary.unsent(vocabulary.read_picks()) == []


def test_a_language_can_email_another_address(sent):
    config("me:\n  vocab-summary-email: me@example.com\n  vocab-summary-email.it: teacher@example.com\n")
    add_three()
    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _m: None) == 0
    assert [to for to, _subject, _body in sent] == ["me@example.com", "teacher@example.com"]


def test_a_language_with_email_off_and_no_folder_keeps_its_words(sent):
    config("me:\n  vocab-summary-email: me@example.com\n  vocab-summary-email.de: 'off'\n")
    add_three()
    logged = []

    assert digest.send_digest(TODAY, send=fake_send(sent), log=logged.append) == 0  # the day still finishes

    assert [subject for _to, subject, _body in sent] == ["Slovíčka - taliančina - 8. 12. 2026"]
    assert {p["language"] for p in vocabulary.unsent(vocabulary.read_picks())} == {"de"}
    assert any("kept for later" in line and "vocab.de.folder" in line for line in logged)


def test_a_second_run_the_same_day_adds_to_the_file(tmp_path, sent):
    config(f"vocab:\n  de:\n    folder: '{tmp_path}'\n")
    add_three()
    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _m: None) == 0  # Italian waits
    vocabulary.add_pick(word(base="Gift", meanings=["jed"]), now=TODAY)

    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _m: None) == 0

    text = (tmp_path / "2026-12-08_words_from_pc.md").read_text(encoding="utf-8")
    assert text.count("# Slovíčka - nemčina") == 1  # the title is not repeated
    assert text.index("## der Tisch") < text.index(" Gift\n")
    assert text.count("## der Tisch") == 1  # sent words are not saved again
    assert sent == []


def test_languages_sharing_a_folder_each_keep_their_title(tmp_path, sent):
    config(f"vocab:\n  de:\n    folder: '{tmp_path}'\n  it:\n    folder: '{tmp_path}'\n")
    add_three()

    assert digest.send_digest(TODAY, send=fake_send(sent), log=lambda _m: None) == 0

    text = (tmp_path / "2026-12-08_words_from_pc.md").read_text(encoding="utf-8")
    german, italian = text.index("# Slovíčka - nemčina"), text.index("# Slovíčka - taliančina")
    assert german < text.index("## der Tisch") < italian < text.index("lento")


def test_a_language_added_in_the_yaml_file_has_its_folder_there(tmp_path, sent):
    config(f"vocab:\n  languages:\n    es: španielčina\n  es:\n    folder: '{tmp_path}'\n")
    assert digest.folder_for("es") == str(tmp_path)
    assert digest.folder_for("de") == ""


def test_html_is_escaped():
    body = digest.render_html("de", [word(base="<b>x</b>", article="")], TODAY)
    assert "&lt;b&gt;x&lt;/b&gt;" in body and "<b>x</b>" not in body


LENTO = word(
    language="it",
    word="lentissimo",
    base="lento",
    article="",
    plural="",
    example="Il treno è lento.",
    example_sk="Vlak je pomalý.",
    context="Il servizio era lentissimo.",
    context_sk="Obsluha bola veľmi pomalá.",
)


def test_a_word_from_a_sentence_has_both_the_sentence_and_the_example():
    assert vocabulary.examples(LENTO) == [
        ("Il servizio era lentissimo.", "Obsluha bola veľmi pomalá."),
        ("Il treno è lento.", "Vlak je pomalý."),
    ]
    assert vocabulary.examples(word()) == [("Der Tisch ist neu.", "Stôl je nový.")]
    assert vocabulary.examples(word(example="", example_sk="")) == []


def test_the_email_shows_the_sentence_first_with_the_word_marked_then_the_example():
    body = digest.render_html("it", [LENTO], TODAY)
    sentence = body.index("Il servizio era <b>lentissimo</b>.")
    assert sentence < body.index("Obsluha bola veľmi pomalá.") < body.index("Il treno è lento.")
    assert "Vlak je pomalý." in body

    text = digest.render_markdown("it", [LENTO], TODAY)
    assert (
        "> Il servizio era **lentissimo**.\n> Obsluha bola veľmi pomalá.\n\n> Il treno è lento.\n> Vlak je pomalý."
        in text
    )


def test_a_word_on_its_own_shows_only_the_example():
    body = digest.render_html("de", [word()], TODAY)
    assert "<i>Der Tisch ist neu.</i><br>Stôl je nový." in body
    assert "<br><br>" not in body


@pytest.mark.parametrize(
    ("sentence", "marked_word", "expected"),
    [
        ("Der Tischler baut einen Tisch.", "Tisch", "Der Tischler baut einen <b>Tisch</b>."),
        ("Am Bahnhof wartet die Bahn.", "Bahn", "Am Bahnhof wartet die <b>Bahn</b>."),
        ("The grand old man ran away.", "ran", "The grand old man <b>ran</b> away."),
        ("Era lentissimo.", "lent", "Era <b>lent</b>issimo."),  # no whole word: a part of one
        ("Ho bevuto l'acqua.", "l'acqua", "Ho bevuto <b>l&#x27;acqua</b>."),
    ],
)
def test_the_whole_word_is_marked_before_a_part_of_a_longer_one(sentence, marked_word, expected):
    pick = word(word=marked_word, context=sentence, context_sk="x")
    assert f"<i>{expected}</i>" in digest.render_html("de", [pick], TODAY)


def test_the_marked_word_never_lands_inside_an_escape():
    pick = word(word="amp", context="Rock & roll needs an amp.", context_sk="x")
    assert "<i>Rock &amp; roll needs an <b>amp</b>.</i>" in digest.render_html("de", [pick], TODAY)
    pick = word(word="lt", context="a < b, lt", context_sk="x")
    assert "<i>a &lt; b, <b>lt</b></i>" in digest.render_html("de", [pick], TODAY)


def test_a_sentence_without_the_word_in_it_is_shown_unmarked():
    body = digest.render_html("it", [word(**{**LENTO, "word": "veloce"})], TODAY)
    assert "<i>Il servizio era lentissimo.</i>" in body


def test_an_elided_article_has_no_space():
    assert digest.headword({"article": "l'", "base": "acqua"}) == "l'acqua"


# --- the scheduled task --------------------------------------------------------------


def test_the_task_starts_when_available_and_runs_the_digest():
    xml = schedule.task_xml("07:30:00", today=TODAY.date())
    assert "<StartBoundary>2026-12-08T07:30:00</StartBoundary>" in xml
    assert "<StartWhenAvailable>true</StartWhenAvailable>" in xml
    assert "<LogonType>InteractiveToken</LogonType>" in xml
    assert "digest.py&quot;" not in xml and 'digest.py" --run' in xml


def test_the_task_also_starts_on_logon_and_unlock():
    xml = schedule.task_xml("07:30:00", today=TODAY.date())
    assert "<LogonTrigger>" in xml
    assert "<StateChange>SessionUnlock</StateChange>" in xml


class Schtasks:
    def __init__(self, time_of_day=None, outdated=False):
        self.calls = []
        self.time = time_of_day
        self.outdated = outdated

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == "/Query":
            if self.time is None:
                return Result(1, "")
            unlock = "" if self.outdated else "<StateChange>SessionUnlock</StateChange>"
            return Result(0, f"<Task><StartBoundary>2026-12-08T{self.time}</StartBoundary>{unlock}</Task>")
        if args[0] == "/Create":
            self.time = "set"
        return Result(0, "")


class Result:
    def __init__(self, returncode, stdout):
        self.returncode, self.stdout, self.stderr = returncode, stdout, ""


def test_setup_registers_at_the_configured_time(monkeypatch, capsys):
    config('vocab:\n  digestTime: "06:45:00"\n')
    fake = Schtasks()
    monkeypatch.setattr(schedule, "schtasks", fake)
    created = []
    monkeypatch.setattr(schedule, "register", created.append)

    schedule.main([])

    assert created == ["06:45:00"]
    out = capsys.readouterr().out
    assert "06:45" in out and "me.vocab-summary-email" in out


def test_the_morning_run_moves_a_task_whose_time_changed(monkeypatch):
    config('vocab:\n  digestTime: "06:45:00"\n')
    monkeypatch.setattr(schedule, "schtasks", Schtasks("07:00:00"))
    moved = []
    monkeypatch.setattr(schedule, "register", moved.append)

    schedule.sync_time(log=lambda _m: None)
    assert moved == ["06:45:00"]

    monkeypatch.setattr(schedule, "schtasks", Schtasks("06:45:00"))
    moved.clear()
    schedule.sync_time(log=lambda _m: None)
    assert moved == []


def test_uninstall(monkeypatch, capsys):
    fake = Schtasks("07:00:00")
    monkeypatch.setattr(schedule, "schtasks", fake)
    schedule.main(["--uninstall"])
    assert fake.calls[-1][:3] == ("/Delete", "/TN", schedule.TASK_NAME)

    monkeypatch.setattr(schedule, "schtasks", Schtasks(None))
    schedule.main(["--uninstall"])
    assert "nothing to remove" in capsys.readouterr().out


def test_a_task_without_the_unlock_trigger_is_updated(monkeypatch):
    config('vocab:\n  digestTime: "07:00:00"\n')
    monkeypatch.setattr(schedule, "schtasks", Schtasks("07:00:00", outdated=True))
    updated = []
    monkeypatch.setattr(schedule, "register", updated.append)

    schedule.sync_time(log=lambda _m: None)

    assert updated == ["07:00:00"]


# --- once a day, also after a sleepy morning ------------------------------------------


@pytest.fixture
def no_task(monkeypatch):
    monkeypatch.setattr(schedule, "schtasks", Schtasks(None))


def test_the_run_waits_for_the_digest_time(no_task):
    config('me:\n  vocab-summary-email: me@example.com\nvocab:\n  digestTime: "07:00:00"\n')
    vocabulary.add_pick(word(), now=TODAY)
    sent = []

    assert digest.scheduled_run(TODAY.replace(hour=6, minute=59), send=fake_send(sent), log=lambda _m: None) == 0
    assert sent == []

    assert digest.scheduled_run(TODAY.replace(hour=10, minute=30), send=fake_send(sent), log=lambda _m: None) == 0
    assert len(sent) == 1
    assert digest.last_run() == TODAY.date()


def test_only_the_first_run_of_the_day_sends(no_task):
    config("me:\n  vocab-summary-email: me@example.com\n")
    vocabulary.add_pick(word(), now=TODAY)
    sent = []
    digest.scheduled_run(TODAY, send=fake_send(sent), log=lambda _m: None)
    vocabulary.add_pick(word(base="Stuhl", word="Stuhl"), now=TODAY)

    digest.scheduled_run(TODAY.replace(hour=12), send=fake_send(sent), log=lambda _m: None)  # unlock at noon

    assert len(sent) == 1
    digest.scheduled_run(TODAY.replace(day=9), send=fake_send(sent), log=lambda _m: None)  # the next morning
    assert len(sent) == 2


def test_a_failed_run_is_tried_again_on_the_next_unlock(no_task):
    config("me:\n  vocab-summary-email: me@example.com\n")
    vocabulary.add_pick(word(), now=TODAY)

    def broken(*_args):
        raise RuntimeError("Outlook is not answering")

    assert digest.scheduled_run(TODAY, send=broken, log=lambda _m: None) == 1
    assert digest.last_run() is None
    sent = []
    assert digest.scheduled_run(TODAY.replace(hour=9), send=fake_send(sent), log=lambda _m: None) == 0
    assert len(sent) == 1


def test_a_day_with_nothing_to_send_is_finished_too(no_task):
    digest.scheduled_run(TODAY, send=fake_send([]), log=lambda _m: None)

    assert digest.last_run() == TODAY.date()
