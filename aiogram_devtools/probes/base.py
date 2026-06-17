"""Probe protocol: the uniform install/uninstall interface every probe implements."""

from typing import Protocol

from aiogram import Dispatcher


class Probe(Protocol):
    """Structural interface that every instrumentation probe must satisfy.

    Responsibilities:
    - Own one concern end to end; never reach into another probe's state.
    - Be exactly reversible: ``uninstall()`` undoes only what this probe's
      ``install()`` applied.
    - Be safe to install in a fixed order and uninstall in reverse.
    """

    name: str
    """Short identifier: one of "capture", "middleware", "filters", "fsm", "di"."""

    def install(self, dispatcher: Dispatcher) -> None:
        """Apply this probe's hooks to *dispatcher*.

        Must record enough state internally to reverse the operation exactly
        when :meth:`uninstall` is called later.
        """
        ...

    def uninstall(self) -> None:
        """Reverse exactly the hooks that :meth:`install` applied.

        Must leave all other dispatcher hooks unchanged.
        """
        ...
