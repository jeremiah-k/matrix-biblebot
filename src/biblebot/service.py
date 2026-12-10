"""Systemd service planning, rendering, and readiness notification."""

from __future__ import annotations

import logging
import os
import re
import socket
from dataclasses import dataclass
from pathlib import Path

from biblebot.constants.app import SERVICE_DESCRIPTION


@dataclass(frozen=True, slots=True)
class ServicePlan:
    """All values required to render and write one user service unit."""

    service_path: Path
    command: tuple[str, ...]
    config_path: str
    working_directory: str
    environment: tuple[tuple[str, str], ...] = ()
    preserve_specifiers: bool = False
    description: str = SERVICE_DESCRIPTION


def notify_systemd(status: str) -> None:
    """Send a readiness or status datagram when launched by systemd."""
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    # Linux systemd denotes abstract UNIX sockets with an initial @.
    if address.startswith("@"):
        address = "\0" + address[1:]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.setblocking(False)
            sock.sendto(status.encode(), address)
    except OSError:
        logging.getLogger(__name__).warning("Could not notify systemd", exc_info=True)


def quote_systemd_value(
    value: str, *, preserve_specifiers: bool = False, expand_variables: bool = True
) -> str:
    """Escape and quote one systemd value or command argument."""
    if not preserve_specifiers:
        value = value.replace("%", "%%")
    needs_quotes = any(char in value for char in (" ", "\t", '"', "\\", "$"))
    if not needs_quotes:
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    if expand_variables:
        escaped = escaped.replace("$", "$$")
    return f'"{escaped}"'


def _replace_or_add_setting(content: str, setting: str, value: str) -> str:
    replacement = f"{setting}={value}"
    content, replacements = re.subn(
        rf"^{re.escape(setting)}=.*$",
        lambda _match: replacement,
        content,
        count=1,
        flags=re.MULTILINE,
    )
    if replacements:
        return content
    return re.sub(
        r"(?m)^\[Service\]\s*$",
        lambda _match: f"[Service]\n{replacement}",
        content,
        count=1,
    )


def _replace_or_add_environment(content: str, name: str, value: str) -> str:
    replacement = (
        f"Environment={quote_systemd_value(f'{name}={value}', expand_variables=False)}"
    )
    content, replacements = re.subn(
        rf'^Environment="?{re.escape(name)}=.*$',
        lambda _match: replacement,
        content,
        count=1,
        flags=re.MULTILINE,
    )
    if replacements:
        return content
    return re.sub(
        r"(?m)^\[Service\]\s*$",
        lambda _match: f"[Service]\n{replacement}",
        content,
        count=1,
    )


def render_service_unit(template: str, plan: ServicePlan) -> str:
    """Render a deterministic systemd unit from a template and service plan."""
    content = template.replace("{SERVICE_DESCRIPTION}", plan.description)
    exec_start = " ".join(
        [
            *(
                quote_systemd_value(part, preserve_specifiers=plan.preserve_specifiers)
                for part in plan.command
            ),
            "--config",
            quote_systemd_value(
                plan.config_path, preserve_specifiers=plan.preserve_specifiers
            ),
        ]
    )
    content = _replace_or_add_setting(content, "Type", "notify")
    content = _replace_or_add_setting(content, "ExecStart", exec_start)
    # WorkingDirectory consumes a literal path with specifier expansion.
    working_directory = plan.working_directory
    if not plan.preserve_specifiers:
        working_directory = working_directory.replace("%", "%%")
    if working_directory.endswith("\\"):
        working_directory += "/"  # Keep the backslash off the end of the unit line.
    content = _replace_or_add_setting(content, "WorkingDirectory", working_directory)
    for name, value in plan.environment:
        content = _replace_or_add_environment(content, name, value)
    if not content.endswith("\n"):
        content += "\n"
    return content
