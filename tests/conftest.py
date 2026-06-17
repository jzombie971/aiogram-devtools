"""Shared pytest fixtures for the aiogram-devtools test suite."""

import pytest

from aiogram_devtools.config import DevToolsConfig


@pytest.fixture
def default_config() -> DevToolsConfig:
    """Return a DevToolsConfig with all defaults."""
    return DevToolsConfig()


@pytest.fixture
def disabled_config() -> DevToolsConfig:
    """Return a DevToolsConfig with the master switch disabled."""
    return DevToolsConfig(enabled=False)
