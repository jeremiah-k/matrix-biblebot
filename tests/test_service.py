"""Tests for pure systemd service planning and rendering."""

from pathlib import Path

from biblebot.service import ServicePlan, render_service_unit

BASE_TEMPLATE = """[Unit]
Description={SERVICE_DESCRIPTION}

[Service]
ExecStart=/old/biblebot
WorkingDirectory=/old/home
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=default.target
"""


def test_render_default_user_service_plan():
    plan = ServicePlan(
        service_path=Path("/home/user/.config/systemd/user/biblebot.service"),
        command=("/home/user/.local/bin/biblebot",),
        config_path="%h/.config/matrix-biblebot/config.yaml",
        working_directory="%h/.config/matrix-biblebot",
        preserve_specifiers=True,
    )

    rendered = render_service_unit(BASE_TEMPLATE, plan)

    assert "Description=Matrix Bible Bot Service" in rendered
    assert (
        "ExecStart=/home/user/.local/bin/biblebot --config "
        "%h/.config/matrix-biblebot/config.yaml" in rendered
    )
    assert "WorkingDirectory=%h/.config/matrix-biblebot" in rendered
    assert "BIBLEBOT_HOME=" not in rendered
    assert rendered.endswith("\n")


def test_render_portable_service_quotes_paths_and_sets_runtime_home(tmp_path: Path):
    runtime_home = tmp_path / 'BibleBot $Home "quoted"'
    plan = ServicePlan(
        service_path=tmp_path / "biblebot.service",
        command=("/opt/Bible Bot/python", "-m", "biblebot"),
        config_path=str(runtime_home / "config.yaml"),
        working_directory=str(runtime_home),
        environment=(("BIBLEBOT_HOME", str(runtime_home)),),
    )

    rendered = render_service_unit(BASE_TEMPLATE, plan)

    assert 'ExecStart="/opt/Bible Bot/python" -m biblebot --config ' in rendered
    assert "$$Home" in rendered
    assert '\\"quoted\\"' in rendered
    assert 'Environment="BIBLEBOT_HOME=' in rendered
    assert f"WorkingDirectory={runtime_home}\n" in rendered
    assert "Environment=PYTHONUNBUFFERED=1" in rendered


def test_render_service_unit_is_idempotent(tmp_path: Path):
    plan = ServicePlan(
        service_path=tmp_path / "biblebot.service",
        command=("/usr/bin/python3", "-m", "biblebot"),
        config_path="/srv/biblebot/config.yaml",
        working_directory="/srv/biblebot",
        environment=(("BIBLEBOT_HOME", "/srv/biblebot"),),
    )

    first = render_service_unit(BASE_TEMPLATE, plan)
    second = render_service_unit(first, plan)

    assert second == first
    assert second.count("ExecStart=") == 1
    assert second.count("WorkingDirectory=") == 1
    assert second.count("Environment=BIBLEBOT_HOME=") == 1


def test_render_adds_missing_service_settings(tmp_path: Path):
    plan = ServicePlan(
        service_path=tmp_path / "biblebot.service",
        command=("/usr/bin/biblebot",),
        config_path="/srv/biblebot/config.yaml",
        working_directory="/srv/biblebot",
    )

    rendered = render_service_unit("[Service]\nType=simple\n", plan)

    assert "ExecStart=/usr/bin/biblebot --config /srv/biblebot/config.yaml" in rendered
    assert "WorkingDirectory=/srv/biblebot" in rendered
    assert "Type=notify" in rendered


def test_render_preserves_literal_backslashes_and_environment_dollars(tmp_path):
    plan = ServicePlan(
        service_path=tmp_path / "biblebot.service",
        command=("/opt/biblebot",),
        config_path="/srv/Bible\\Bot $Home/config.yaml",
        working_directory="/srv/Bible\\Bot $Home",
        environment=(("BIBLEBOT_HOME", "/srv/Bible\\Bot $Home"),),
    )
    rendered = render_service_unit(BASE_TEMPLATE, plan)
    assert 'Environment="BIBLEBOT_HOME=/srv/Bible\\\\Bot $Home"' in rendered
    assert "WorkingDirectory=/srv/Bible\\Bot $Home\n" in rendered
    assert (
        'ExecStart=/opt/biblebot --config "/srv/Bible\\\\Bot $$Home/config.yaml"'
        in rendered
    )


def test_service_plan_carries_custom_xdg_state_home(monkeypatch, tmp_path):
    from biblebot import setup_utils

    monkeypatch.delenv("BIBLEBOT_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    plan = setup_utils._service_plan("/usr/bin/biblebot")
    assert plan.config_path == str(tmp_path / "config/matrix-biblebot/config.yaml")
    assert ("XDG_STATE_HOME", str(tmp_path / "state")) in plan.environment


def test_service_update_detects_config_path_change(monkeypatch, tmp_path):
    from biblebot import setup_utils

    monkeypatch.setenv("BIBLEBOT_HOME", str(tmp_path / "runtime"))
    monkeypatch.setattr(setup_utils, "get_executable_path", lambda: "/usr/bin/biblebot")
    monkeypatch.setattr(
        setup_utils, "get_template_service_path", lambda: tmp_path / "template"
    )
    monkeypatch.setattr(
        setup_utils,
        "read_service_file",
        lambda: "ExecStart=/usr/bin/biblebot --config /wrong/config.yaml",
    )
    assert setup_utils.service_needs_update()[0] is True


def test_service_update_detects_removed_runtime_environment(monkeypatch, tmp_path):
    from biblebot import setup_utils

    monkeypatch.delenv("BIBLEBOT_HOME", raising=False)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state dir"))
    monkeypatch.setattr(setup_utils, "get_executable_path", lambda: "/usr/bin/biblebot")
    service_path = tmp_path / "biblebot.service"
    monkeypatch.setattr(setup_utils, "get_user_service_path", lambda: service_path)
    template_path = tmp_path / "template.service"
    template_path.write_text(BASE_TEMPLATE)
    monkeypatch.setattr(setup_utils, "get_template_service_path", lambda: template_path)
    monkeypatch.setattr(
        setup_utils, "get_template_service_content", lambda: BASE_TEMPLATE
    )

    assert setup_utils.create_service_file()
    assert not setup_utils.service_needs_update()[0]

    monkeypatch.delenv("XDG_STATE_HOME")
    assert setup_utils.service_needs_update()[0]
    assert setup_utils.create_service_file()
    installed = service_path.read_text()
    assert "XDG_STATE_HOME=" not in installed
    assert "Environment=PYTHONUNBUFFERED=1" in installed
    assert not setup_utils.service_needs_update()[0]


def test_notify_systemd_delivers_readiness_to_unix_socket(monkeypatch):
    import socket
    from unittest.mock import MagicMock

    from biblebot.service import notify_systemd

    socket_factory = MagicMock()
    monkeypatch.setattr(socket, "socket", socket_factory)
    monkeypatch.setenv("NOTIFY_SOCKET", "@systemd-notify")
    notify_systemd("READY=1\nSTATUS=Matrix connection ready")

    socket_factory.assert_called_once_with(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock = socket_factory.return_value.__enter__.return_value
    sock.sendto.assert_called_once_with(
        b"READY=1\nSTATUS=Matrix connection ready", "\0systemd-notify"
    )
