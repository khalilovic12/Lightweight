"""FINOWL terminal banner — shown on every --help invocation."""

from typing import Optional

from rich.console import Console
from rich.text import Text

# FINOWL in Unicode block font (ANSI Shadow figlet style)
_BANNER_LINES = [
    "███████╗ ██╗ ███╗   ██╗  ██████╗  ██╗    ██╗ ██╗     ",
    "██╔════╝ ██║ ████╗  ██║ ██╔═══██╗ ██║    ██║ ██║     ",
    "█████╗   ██║ ██╔██╗ ██║ ██║   ██║ ██║ █╗ ██║ ██║     ",
    "██╔══╝   ██║ ██║╚██╗██║ ██║   ██║ ██║███╗██║ ██║     ",
    "██║      ██║ ██║ ╚████║ ╚██████╔╝ ╚███╔███╔╝ ███████╗",
    "╚═╝      ╚═╝ ╚═╝  ╚═══╝  ╚═════╝   ╚══╝╚══╝  ╚══════╝",
]

# Metallic silver gradient: bright highlight at top, darker shadow at bottom
_METALLIC_COLORS = ["#E8E8E8", "#D0D0D0", "#B8B8B8", "#A0A0A0", "#888888", "#707070"]


def _installed_version() -> str:
    try:
        from importlib.metadata import version
        return version("finowl")
    except Exception:
        return "0.1.0"


def print_banner(version: Optional[str] = None) -> None:
    """Print the FINOWL banner with metallic gradient styling."""
    if version is None:
        version = _installed_version()

    console = Console()
    console.print()
    for line, color in zip(_BANNER_LINES, _METALLIC_COLORS):
        console.print(Text(f"  {line}", style=f"bold {color}"), highlight=False)
    console.print()
    console.print(
        "  [dim]Shift-left FinOps CLI for Azure Databricks[/dim]"
        f"  [dim italic]v{version}[/dim italic]"
    )
    console.print()


import click as _click


class _BannerMixin:
    """Mixin that prepends the banner to every --help output."""

    def get_help(self, ctx) -> str:
        print_banner()
        return super().get_help(ctx)  # type: ignore[misc]


class BannerCommand(_BannerMixin, _click.Command):
    """click.Command that prints the FINOWL banner before help text."""


class BannerGroup(_BannerMixin, _click.Group):
    """click.Group that prints the FINOWL banner before help text.

    Sets command_class and group_class so all subcommands and nested groups
    automatically inherit banner behaviour without extra cls= annotations.
    """
    command_class = BannerCommand
    group_class: type  # forward-declared; set below


BannerGroup.group_class = BannerGroup
