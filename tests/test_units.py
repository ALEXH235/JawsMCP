"""Tests that need neither JAWS nor a keyboard."""

import pytest

from jawsmcp.bridge import new_lines
from jawsmcp.install import USE_RE, _add_use_line
from jawsmcp.keys import jaws_key_name, parse_chord


def test_new_lines_appended():
    assert new_lines(["a", "b"], ["a", "b", "c", "d"]) == (["c", "d"], True)


def test_new_lines_nothing_new():
    assert new_lines(["a", "b"], ["a", "b"]) == ([], True)


def test_new_lines_from_empty():
    assert new_lines([], ["a"]) == (["a"], True)


def test_new_lines_old_ones_fell_off_the_front():
    assert new_lines(["a", "b", "c"], ["b", "c", "d"]) == (["d"], True)
    assert new_lines(["a", "b", "c"], ["c", "d", "e"]) == (["d", "e"], True)


def test_new_lines_no_overlap_reports_gap():
    assert new_lines(["a", "b"], ["x", "y"]) == (["x", "y"], False)


def test_new_lines_after_clear():
    assert new_lines(["a", "b"], []) == ([], False)


def test_new_lines_repeated_text():
    assert new_lines(["blank", "blank"], ["blank", "blank", "blank"]) == (["blank"], True)


def test_parse_chord_named_and_modifiers():
    assert parse_chord("ctrl+home") == [(0x11, False), (0x24, True)]
    assert parse_chord("Insert+F6") == [(0x2D, True), (0x75, False)]
    assert parse_chord("h") == [(0x48, False)]


def test_parse_chord_shifted_character_adds_shift():
    assert parse_chord("H") == [(0x10, False), (0x48, False)]


def test_parse_chord_rejects_unknown():
    with pytest.raises(ValueError):
        parse_chord("ctrl+banana")
    with pytest.raises(ValueError):
        parse_chord("")


def test_jaws_key_names():
    assert jaws_key_name("shift+tab") == "Shift+Tab"
    assert jaws_key_name("escape") == "Escape"
    assert jaws_key_name("ctrl+down") == "Control+DownArrow"
    assert jaws_key_name("alt+f4") == "Alt+F4"
    assert jaws_key_name("a") == "a"


def test_add_use_line_goes_after_includes_and_only_once():
    text = 'include "hjConst.jsh"\r\ninclude "common.jsm"\r\n\r\nvoid function AutostartEvent ()\r\nendFunction\r\n'
    out = _add_use_line(text)
    lines = out.split("\r\n")
    assert lines[2].startswith('use "jawsmcp.jsb"')
    assert _add_use_line(out) == out
    assert USE_RE.sub("", out) == text


def test_add_use_line_to_empty_file():
    assert _add_use_line("").startswith('use "jawsmcp.jsb"')
