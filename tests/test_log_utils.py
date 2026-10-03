"""Tests for log_utils module."""

import logging
from pathlib import Path
from unittest.mock import patch

from biblebot import log_utils


class TestLogConfiguration:
    """Test log configuration functionality."""

    def test_configure_logging_default(self):
        """Test configure_logging with default config."""
        log_utils.configure_logging()

        # Check that config is set to None by default
        assert log_utils.config is None

    def test_configure_logging_with_config(self):
        """Test configure_logging with config dict."""
        test_config = {"logging": {"debug": {"matrix_nio": True}}}
        log_utils.configure_logging(test_config)

        # Check that config is stored
        assert log_utils.config == test_config

    def test_configure_component_debug_logging(self):
        """Test component debug logging configuration."""
        # This function should not raise errors
        log_utils.configure_component_debug_logging()

        # Call twice to ensure idempotence and no exceptions
        log_utils.configure_component_debug_logging()


class TestLogDirectory:
    """Test log directory functionality."""

    def test_get_log_dir(self):
        """Test getting log directory."""
        log_dir = log_utils.get_log_dir()
        assert isinstance(log_dir, Path)
        assert str(log_dir).endswith("logs")

    @patch("biblebot.paths.get_log_dir")
    def test_get_log_dir_with_mock(self, mock_get_log_dir):
        """Test get_log_dir with mocked path authority."""
        mock_get_log_dir.return_value = Path("/test/state/logs")

        log_dir = log_utils.get_log_dir()
        assert log_dir == Path("/test/state/logs")


class TestLoggerCreation:
    """Test logger creation functionality."""

    def test_get_logger_with_name(self):
        """Test getting logger with specific name."""
        logger = log_utils.get_logger("test_logger")
        assert logger.name == "test_logger"
        assert isinstance(logger, logging.Logger)

    def test_get_logger_has_handlers(self):
        """Test that created logger has handlers."""
        logger = log_utils.get_logger("test_with_handlers")
        # Should have at least a console handler
        assert len(logger.handlers) > 0


class TestLoggerErrorHandling:
    """Test error handling in logging utilities."""

    def test_configure_logging_with_none(self):
        """Test configure_logging with None config."""
        # Should not raise exception
        log_utils.configure_logging(None)
        assert log_utils.config is None

    @patch("logging.getLogger", side_effect=Exception("Logger error"))
    def test_get_logger_error_handling(self, _mock_get_logger):
        """Test get_logger propagates exceptions from logging.getLogger."""
        import pytest

        with pytest.raises(Exception, match="Logger error"):
            log_utils.get_logger("test")


class TestLogUtilsIntegration:
    """Test integration scenarios for log utilities."""

    def test_logging_integration_workflow(self):
        """Test complete logging setup workflow."""
        # Configure logging
        test_config = {"logging": {"debug": {"matrix_nio": False}}}
        log_utils.configure_logging(test_config)

        # Get a logger
        logger = log_utils.get_logger("integration_test")

        # Verify logger works
        assert logger.name == "integration_test"
        assert isinstance(logger, logging.Logger)

    def test_multiple_logger_creation(self):
        """Test creating multiple loggers."""
        logger1 = log_utils.get_logger("test1")
        logger2 = log_utils.get_logger("test2")

        assert logger1.name == "test1"
        assert logger2.name == "test2"
        assert logger1 is not logger2


def test_file_directory_failure_keeps_console_logging(monkeypatch, tmp_path):
    def fail_mkdir(*_a, **_k):
        raise OSError("read-only filesystem")

    log_utils.configure_logging(
        {"logging": {"filename": str(tmp_path / "logs/bot.log")}}
    )
    monkeypatch.setattr(Path, "mkdir", fail_mkdir)
    logger = log_utils.get_logger("directory-failure-test", force=True)
    assert len(logger.handlers) == 1
    assert isinstance(logger.handlers[0], logging.Handler)
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)


def test_interrupted_log_migration_keeps_cli_available(monkeypatch, tmp_path, capsys):
    from biblebot.cli import main

    monkeypatch.delenv("BIBLEBOT_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    staging = tmp_path / "state" / "matrix-biblebot" / ".logs.migrate-interrupted"
    staging.mkdir(parents=True)
    saved_log = staging / "biblebot.log"
    saved_log.write_text("original log")

    config_path = tmp_path / "generated.yaml"
    monkeypatch.setattr(
        "sys.argv", ["biblebot", "--config", str(config_path), "config", "generate"]
    )
    main()

    assert "File logging unavailable" in capsys.readouterr().out
    assert config_path.is_file()
    assert saved_log.read_text() == "original log"


def test_rich_handler_renders_external_text_literally():
    from rich.logging import RichHandler

    log_utils.configure_logging({"logging": {"log_to_file": False}})
    logger = log_utils.get_logger("literal-message-test", force=True)
    handler = logger.handlers[0]
    assert isinstance(handler, RichHandler)
    assert handler.markup is False
    handler.close()
    logger.removeHandler(handler)


async def test_startup_applies_config_level_and_cli_override(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock, MagicMock

    from biblebot import bot
    from biblebot.auth import Credentials

    client = MagicMock()
    client.close = AsyncMock()
    instance = MagicMock()
    instance.http_session = None
    instance.start = AsyncMock()
    instance.close = AsyncMock()
    monkeypatch.setattr(bot, "AsyncClient", lambda *a, **k: client)
    monkeypatch.setattr(bot, "BibleBot", lambda *a, **k: instance)
    monkeypatch.setattr(
        bot,
        "load_credentials",
        lambda: Credentials("https://server", "@bot:server", "token", "DEVICE"),
    )
    monkeypatch.setattr(bot, "load_environment", lambda *_a: (None, {}))
    monkeypatch.setattr(bot, "perform_startup_update_check", AsyncMock())
    config = {
        "matrix_room_ids": ["!room:server"],
        "logging": {"level": "warning", "log_to_file": False},
    }
    await bot.main(config=config)
    assert logging.getLogger("BibleBot").level == logging.WARNING
    await bot.main(config=config, log_level="debug")
    assert logging.getLogger("BibleBot").level == logging.DEBUG
