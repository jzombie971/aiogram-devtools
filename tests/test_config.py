"""Tests for DevToolsConfig defaults and field values."""

from aiogram_devtools.config import DevToolsConfig


def test_defaults():
    cfg = DevToolsConfig()
    assert cfg.host == "127.0.0.1"
    assert cfg.port == 8001
    assert cfg.history_size == 1000
    assert cfg.capture_update_json is True
    assert cfg.redact_bot_token is True
    assert cfg.enable_sqlalchemy is True
    assert cfg.enable_http is True
    assert cfg.telegram_api_hosts == ["api.telegram.org"]
    assert cfg.enabled is True


def test_enabled_false():
    cfg = DevToolsConfig(enabled=False)
    assert cfg.enabled is False


def test_custom_host_port():
    cfg = DevToolsConfig(host="0.0.0.0", port=9000)
    assert cfg.host == "0.0.0.0"
    assert cfg.port == 9000


def test_telegram_api_hosts_default_is_independent():
    """Each DevToolsConfig instance must have its own telegram_api_hosts list."""
    cfg1 = DevToolsConfig()
    cfg2 = DevToolsConfig()
    cfg1.telegram_api_hosts.append("custom.host")
    assert "custom.host" not in cfg2.telegram_api_hosts


def test_history_size_custom():
    cfg = DevToolsConfig(history_size=500)
    assert cfg.history_size == 500


def test_capture_and_redaction_switches():
    cfg = DevToolsConfig(capture_update_json=False, redact_bot_token=False)
    assert cfg.capture_update_json is False
    assert cfg.redact_bot_token is False
