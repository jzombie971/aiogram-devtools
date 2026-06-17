"""Tests for Redactor."""

import copy

import pytest

from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.redaction import REDACTED, Redactor


TOKEN = "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_redactor(
    token: str | None = TOKEN,
    redact_token: bool = True,
    secret_keys: list[str] | None = None,
) -> Redactor:
    cfg = DevToolsConfig(
        redact_bot_token=redact_token,
        secret_keys=secret_keys or [],
    )
    return Redactor(bot_token=token, config=cfg)


# token redaction

def test_token_replaced_in_string_when_enabled():
    r = make_redactor()
    result = r.redact(f"https://api.telegram.org/bot{TOKEN}/getMe")
    assert TOKEN not in result
    assert REDACTED in result


def test_token_not_replaced_when_disabled():
    r = make_redactor(redact_token=False)
    original = f"bot{TOKEN}"
    assert r.redact(original) == original


def test_token_not_replaced_when_token_is_none():
    r = make_redactor(token=None, redact_token=True)
    original = "some string"
    assert r.redact(original) == original


def test_token_not_replaced_when_token_is_empty_string():
    r = make_redactor(token="", redact_token=True)
    original = "some string"
    assert r.redact(original) == original


def test_token_replaced_multiple_occurrences():
    r = make_redactor()
    s = f"{TOKEN} and {TOKEN} again"
    result = r.redact(s)
    assert TOKEN not in result
    assert result.count(REDACTED) == 2


def test_string_without_token_unchanged():
    r = make_redactor()
    assert r.redact("hello world") == "hello world"


# secret key redaction

def test_secret_key_top_level_value_replaced():
    r = make_redactor(secret_keys=["password"])
    result = r.redact({"username": "alice", "password": "hunter2"})
    assert result["password"] == REDACTED
    assert result["username"] == "alice"


def test_secret_key_nested_value_replaced():
    r = make_redactor(secret_keys=["api_key"])
    payload = {"outer": {"api_key": "secret123", "safe": "ok"}}
    result = r.redact(payload)
    assert result["outer"]["api_key"] == REDACTED
    assert result["outer"]["safe"] == "ok"


def test_secret_key_only_matching_key_redacted():
    r = make_redactor(secret_keys=["token"])
    payload = {"token": "abc", "other": "visible"}
    result = r.redact(payload)
    assert result["token"] == REDACTED
    assert result["other"] == "visible"


def test_no_secret_keys_leaves_values_alone():
    r = make_redactor(secret_keys=[])
    payload = {"key": "value"}
    assert r.redact(payload) == {"key": "value"}


# non-mutation

def test_dict_not_mutated():
    r = make_redactor(secret_keys=["pw"])
    original = {"pw": "secret", "name": "alice"}
    original_copy = copy.deepcopy(original)
    r.redact(original)
    assert original == original_copy


def test_nested_dict_not_mutated():
    r = make_redactor(secret_keys=["pw"])
    original = {"outer": {"pw": "secret", "x": "y"}}
    r.redact(original)
    assert original["outer"]["pw"] == "secret"


def test_list_not_mutated():
    r = make_redactor()
    original = [f"bot{TOKEN}", "safe"]
    original_copy = original.copy()
    r.redact(original)
    assert original == original_copy


def test_string_not_mutated():
    r = make_redactor()
    original = f"url/bot{TOKEN}/method"
    r.redact(original)
    # strings are immutable in Python but verify we return a new value
    result = r.redact(original)
    assert result != original
    assert TOKEN not in result


# ---------------------------------------------------------------------------
# Passthrough for non-sensitive data
# ---------------------------------------------------------------------------

def test_int_passed_through():
    r = make_redactor()
    assert r.redact(42) == 42


def test_float_passed_through():
    r = make_redactor()
    assert r.redact(3.14) == 3.14


def test_bool_passed_through():
    r = make_redactor()
    assert r.redact(True) is True


def test_none_passed_through():
    r = make_redactor()
    assert r.redact(None) is None


def test_dict_with_non_string_values_passthrough():
    r = make_redactor()
    payload = {"count": 5, "flag": False, "ratio": 1.5, "empty": None}
    assert r.redact(payload) == payload


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

def test_list_of_strings_redacted():
    r = make_redactor()
    payload = ["hello", f"token={TOKEN}", "world"]
    result = r.redact(payload)
    assert TOKEN not in result[1]
    assert REDACTED in result[1]
    assert result[0] == "hello"
    assert result[2] == "world"


def test_list_of_dicts_redacted():
    r = make_redactor(secret_keys=["secret"])
    payload = [{"secret": "s1"}, {"secret": "s2", "safe": "ok"}]
    result = r.redact(payload)
    assert result[0]["secret"] == REDACTED
    assert result[1]["secret"] == REDACTED
    assert result[1]["safe"] == "ok"


# ---------------------------------------------------------------------------
# Mixed / deeply nested structures
# ---------------------------------------------------------------------------

def test_deeply_nested_token_redacted():
    r = make_redactor()
    payload = {"a": {"b": {"c": f"tok={TOKEN}"}}}
    result = r.redact(payload)
    assert TOKEN not in result["a"]["b"]["c"]
    assert REDACTED in result["a"]["b"]["c"]


def test_list_nested_in_dict():
    r = make_redactor(secret_keys=["key"])
    payload = {"items": [{"key": "private", "pub": "ok"}, 1, "text"]}
    result = r.redact(payload)
    assert result["items"][0]["key"] == REDACTED
    assert result["items"][0]["pub"] == "ok"
    assert result["items"][1] == 1
    assert result["items"][2] == "text"


def test_token_in_nested_list_in_dict():
    r = make_redactor()
    payload = {"urls": [f"https://api.telegram.org/bot{TOKEN}/getMe", "safe"]}
    result = r.redact(payload)
    assert TOKEN not in result["urls"][0]
    assert result["urls"][1] == "safe"


def test_both_token_and_secret_key():
    r = make_redactor(secret_keys=["password"])
    payload = {
        "password": f"mypass{TOKEN}",
        "url": f"https://api.telegram.org/bot{TOKEN}/getMe",
    }
    result = r.redact(payload)
    # key match wins — whole value replaced
    assert result["password"] == REDACTED
    # token replaced in url string
    assert TOKEN not in result["url"]
    assert REDACTED in result["url"]


# ---------------------------------------------------------------------------
# Config: secret_keys default is empty list (Req 18)
# ---------------------------------------------------------------------------

def test_default_config_has_empty_secret_keys():
    cfg = DevToolsConfig()
    assert cfg.secret_keys == []


def test_secret_keys_list_is_independent_per_instance():
    cfg1 = DevToolsConfig()
    cfg2 = DevToolsConfig()
    cfg1.secret_keys.append("x")
    assert "x" not in cfg2.secret_keys
