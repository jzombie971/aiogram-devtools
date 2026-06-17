from dataclasses import dataclass, field


@dataclass
class DevToolsConfig:
    """All settings for the devtools panel. Works out of the box with defaults."""

    host: str = "127.0.0.1"
    port: int = 8001

    # how many records to keep per type before evicting the oldest
    history_size: int = 1000

    # include the raw update JSON in each UpdateRecord
    capture_update_json: bool = True

    # replace the bot token with [REDACTED] in all captured data
    redact_bot_token: bool = True
    # additional keys whose values are redacted (e.g. ["password", "api_key"])
    secret_keys: list[str] = field(default_factory=list)

    # auto-detected integrations — skipped silently if the library is missing
    enable_sqlalchemy: bool = True
    enable_http: bool = True

    # outbound requests to these hosts are filtered out of the HTTP tab
    telegram_api_hosts: list[str] = field(
        default_factory=lambda: ["api.telegram.org"]
    )

    # set to False in production for zero overhead
    enabled: bool = True
