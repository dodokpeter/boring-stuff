# CEFR levels of the vocabulary (issue #140): my level per language, the
# level Claude gives each word, the digest's order and --fill-levels. Claude
# and Outlook are faked; conftest.py points the home folder at tmp_path.

import json
from datetime import datetime
from pathlib import Path

import pytest

from cases.vocab import digest, levels, translator, vocabulary

TODAY = datetime(2026, 12, 8, 7, 0)


def config(text):
    folder = Path.home() / ".boring-stuff"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "BoringStuff.yml").write_text(text, encoding="utf-8")


def word(base, level="", language="de", **changes):
    return {"language": language, "word": base, "base": base, "meanings": [f"{base}-sk"], "level": level, **changes}


def reply(data):
    return "```json\n" + json.dumps(data, ensure_ascii=False) + "\n```"


# --- my level ------------------------------------------------------------------------


def test_every_language_is_b1_by_default():
    assert vocabulary.levels() == {"en": "B1", "de": "B1", "it": "B1"}


def test_the_levels_come_from_the_config_per_language():
    config("vocab:\n  levels:\n    de: B2\n    it: A2\n    fr: C1\n")
    assert vocabulary.levels() == {"en": "B1", "de": "B2", "it": "A2"}  # fr isn't a vocab language


@pytest.mark.parametrize("value", ["[]", "B1", "{de: b2}", "{de: D1}"])
def test_invalid_levels_fall_back_to_b1(value):
    config(f"vocab:\n  levels: {value}\n")
    assert vocabulary.levels() == {"en": "B1", "de": "B1", "it": "B1"}


@pytest.mark.parametrize(
    ("value", "expected"), [(" b2 ", "B2"), ("C1", "C1"), ("D1", ""), ("", ""), (None, ""), (3, "")]
)
def test_a_level_is_cleaned(value, expected):
    assert vocabulary.clean_level(value) == expected


# --- the translator --------------------------------------------------------------------


def test_each_word_keeps_its_level_and_a_bad_one_is_unknown():
    result = translator.parse_reply(
        reply(
            {
                "language": "de",
                "kind": "sentence",
                "translation": "x",
                "words": [{"base": "Gift", "level": "b1"}, {"base": "Ohnmacht", "level": "very hard"}],
            }
        ),
        "Das Gift. Die Ohnmacht.",
    )
    assert [w["level"] for w in result["words"]] == ["B1", ""]


def test_the_prompt_asks_for_the_level():
    assert '"level": "the CEFR level' in translator.build_prompt("Tisch")


def test_a_sentence_is_picked_for_my_level_in_the_given_language():
    config("vocab:\n  levels:\n    de: C1\n")
    asked = []

    def ask(prompt, _model):
        asked.append(prompt)
        return reply({"language": "de", "kind": "sentence", "translation": "x", "words": []})

    translator.translate("Das ist ein Satz.", language="de", ask=ask)
    translator.translate("Das ist ein Satz.", ask=ask)  # detected: not known yet

    assert "words a C1 learner is least likely to know" in asked[0]
    assert "words a B1 learner is least likely to know" in asked[1]


def test_a_pick_keeps_its_level():
    vocabulary.add_pick(word("Gift", "B1"), now=TODAY)
    assert vocabulary.read_picks()[0]["level"] == "B1"


# --- the order ---------------------------------------------------------------------------


def test_my_level_and_one_above_come_first_then_by_distance_unknown_last():
    picks = [word(base, level) for base, level in [("u", ""), ("c2", "C2"), ("a1", "A1"), ("b2", "B2"),
                                                     ("c1", "C1"), ("a2", "A2"), ("b1", "B1")]]  # fmt: skip
    assert [p["base"] for p in levels.ordered(picks, "B1")] == ["b1", "b2", "a2", "c1", "a1", "c2", "u"]
    assert [p["base"] for p in levels.ordered(picks, "A1")] == ["a1", "a2", "b1", "b2", "c1", "c2", "u"]
    assert [p["base"] for p in levels.ordered(picks, "C2")] == ["c2", "c1", "b2", "b1", "a2", "a1", "u"]


def test_words_of_the_same_level_keep_the_order_they_were_added():
    picks = [word("erst", "B1"), word("zweit", "B1"), word("dritt", "B1")]
    assert [p["base"] for p in levels.ordered(picks, "B1")] == ["erst", "zweit", "dritt"]


def test_the_digest_sorts_by_my_level_in_each_language_and_shows_the_level():
    config("me:\n  vocab-summary-email: me@example.com\nvocab:\n  levels:\n    de: A2\n")
    for pick in [word("Ohnmacht", "C1"), word("Tisch", "A1"), word("Gift", "B1"), word("lento", "C1", "it")]:
        vocabulary.add_pick(pick, now=TODAY)
    sent = []

    assert digest.send_digest(TODAY, send=lambda to, subject, body: sent.append(body), log=lambda _m: None) == 0

    german, italian = sent
    assert german.index("Gift") < german.index("Tisch") < german.index("Ohnmacht")
    assert "tvoj level A2" in german and "tvoj level B1" in italian
    assert digest.details(word("Gift", "B1", part_of_speech="podstatné meno")) == "B1, podstatné meno"


def test_the_markdown_copy_is_sorted_too():
    config("vocab:\n  levels:\n    de: C1\n")
    picks = levels.ordered([word("Tisch", "A1"), word("Ohnmacht", "C1")], "C1")
    text = digest.render_markdown("de", picks, TODAY)
    assert text.index("Ohnmacht") < text.index("Tisch")
    assert "tvoj level C1" in text and "_C1_" in text


# --- --fill-levels ---------------------------------------------------------------------------


def test_fill_levels_asks_once_per_language_and_word_and_saves_them():
    vocabulary.add_pick(word("Tisch"), now=TODAY)
    vocabulary.add_pick(word("Gift", "B2"), now=TODAY)  # has one already
    vocabulary.add_pick(word("lento", language="it"), now=TODAY)
    vocabulary.mark_sent([p["id"] for p in vocabulary.read_picks()], TODAY)
    vocabulary.add_pick(word("tisch"), now=TODAY)  # sent before, picked again
    asked, logged = [], []

    def ask(prompt, model):
        asked.append((prompt, model))
        return reply({"1": "a1"}) if "German" in prompt else reply({"1": "X9"})

    assert levels.fill_levels(ask=ask, log=logged.append) == 0

    assert len(asked) == 2 and asked[0][1] == "sonnet"
    assert "1. Tisch (Tisch-sk)" in asked[0][0] and "Gift" not in asked[0][0]
    assert {p["base"]: p["level"] for p in vocabulary.read_picks()} == {
        "Tisch": "A1",
        "tisch": "A1",
        "Gift": "B2",
        "lento": "",
    }
    assert logged == ["nemčina: 2 of 2 words got a level.", "taliančina: 0 of 1 words got a level."]
    assert all(p["sent"] for p in vocabulary.read_picks() if p["base"] != "tisch")  # nothing else changed


def test_fill_levels_with_nothing_to_fill_asks_nothing():
    vocabulary.add_pick(word("Gift", "B1"), now=TODAY)
    logged = []
    assert levels.fill_levels(ask=lambda *_: pytest.fail("asked"), log=logged.append) == 0
    assert logged == ["Every word already has a level."]


def test_a_failed_call_is_reported_and_the_other_languages_still_filled():
    vocabulary.add_pick(word("Tisch"), now=TODAY)
    vocabulary.add_pick(word("lento", language="it"), now=TODAY)
    logged = []

    def ask(prompt, _model):
        if "German" in prompt:
            return "Sorry, I can't."
        return reply({"1": "A2"})

    assert levels.fill_levels(ask=ask, log=logged.append) == 1

    assert {p["base"]: p["level"] for p in vocabulary.read_picks()} == {"Tisch": "", "lento": "A2"}
    assert logged[0].startswith("nemčina: Claude's answer was not the expected JSON")


def test_many_words_go_in_batches(monkeypatch):
    monkeypatch.setattr(levels, "BATCH", 2)
    for base in ["eins", "zwei", "drei"]:
        vocabulary.add_pick(word(base), now=TODAY)
    asked = []

    def ask(prompt, _model):
        asked.append(prompt)
        return reply({"1": "A1", "2": "A1"})

    assert levels.fill_levels(ask=ask, log=lambda _m: None) == 0
    assert len(asked) == 2 and "1. drei" in asked[1]
    assert all(p["level"] == "A1" for p in vocabulary.read_picks())


def test_the_command_runs_fill_levels(monkeypatch):
    monkeypatch.setattr(levels, "fill_levels", lambda: 7)  # no other branch exits with 7
    with pytest.raises(SystemExit) as stopped:
        digest.main(["--fill-levels"])
    assert stopped.value.code == 7


def test_a_hung_claude_call_is_an_error_after_the_timeout(monkeypatch):
    monkeypatch.setattr(translator, "find_claude", lambda: "claude")

    def hang(*_args, **kwargs):
        assert kwargs["timeout"] == translator.TIMEOUT
        raise translator.subprocess.TimeoutExpired("claude", kwargs["timeout"])

    monkeypatch.setattr(translator.subprocess, "run", hang)
    with pytest.raises(translator.TranslationError, match="did not answer"):
        translator.ask_claude("prompt", "sonnet")
