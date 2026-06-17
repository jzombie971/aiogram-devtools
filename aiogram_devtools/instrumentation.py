"""Thin orchestrator that installs and uninstalls all probes in order."""

from __future__ import annotations

import logging
from typing import Callable

from aiogram import Dispatcher

from aiogram_devtools.bus import EventBus
from aiogram_devtools.config import DevToolsConfig
from aiogram_devtools.probes.capture import CaptureProbe
from aiogram_devtools.probes.di import DiProbe
from aiogram_devtools.probes.filters import FilterProbe
from aiogram_devtools.probes.fsm import FsmProbe
from aiogram_devtools.probes.middleware import MiddlewareTimingProbe
from aiogram_devtools.redaction import Redactor

logger = logging.getLogger(__name__)


class Instrumentation:
    """Installs probes in a fixed order and uninstalls them in reverse.

    Install order: Capture → Middleware → Filter → FSM → DI.
    Each probe's uninstall method is recorded so we can roll back cleanly.
    """

    def __init__(self, bus: EventBus, config: DevToolsConfig, bot_token: str | None = None) -> None:
        redactor = Redactor(bot_token, config)
        self._config = config

        self._mw_probe = MiddlewareTimingProbe(bus, config, redactor)
        self._probes = [
            CaptureProbe(bus, config, redactor),
            self._mw_probe,
            FilterProbe(bus),
            FsmProbe(bus, config, redactor),
            DiProbe(bus, self._mw_probe.provider_registry),
        ]
        self._reversals: list[Callable[[], None]] = []

    def install(self, dispatcher: Dispatcher) -> None:
        """Install all probes. No-op when config.enabled is False.

        On failure mid-way, rolls back already-installed probes and re-raises.
        """
        if not self._config.enabled:
            return

        for probe in self._probes:
            try:
                probe.install(dispatcher)
            except Exception:
                for reversal in reversed(self._reversals):
                    try:
                        reversal()
                    except Exception:
                        logger.exception("Instrumentation: rollback failed for %r", reversal)
                self._reversals.clear()
                raise
            self._reversals.append(probe.uninstall)

    def uninstall(self) -> None:
        """Uninstall all probes in reverse order. No-op if nothing was installed."""
        for reversal in reversed(self._reversals):
            try:
                reversal()
            except Exception:
                logger.exception("Instrumentation: uninstall failed for %r", reversal)
        self._reversals.clear()
