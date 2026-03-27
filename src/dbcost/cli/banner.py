"""DBCOST terminal banner — shown once per installed version on first CLI invocation."""

from pathlib import Path

from rich.console import Console
from rich.text import Text

# DBCOST in Unicode block font (generated from "block" figlet style)
_BANNER_LINES = [
    "██████╗ ██████╗  ██████╗ ██████╗ ███████╗████████╗",
    "██╔══██╗██╔══██╗██╔════╝██╔═══██╗██╔════╝╚══██╔══╝",
    "██║  ██║██████╔╝██║     ██║   ██║███████╗   ██║   ",
    "██║  ██║██╔══██╗██║     ██║   ██║╚════██║   ██║   ",
    "██████╔╝██████╔╝╚██████╗╚██████╔╝███████║   ██║   ",
    "╚═════╝ ╚═════╝  ╚═════╝ ╚═════╝ ╚══════╝   ╚═╝   ",
]

# Metallic silver gradient: bright highlight at top, darker shadow at bottom
_METALLIC_COLORS = ["#E8E8E8", "#D0D0D0", "#B8B8B8", "#A0A0A0", "#888888", "#707070"]


def _installed_version() -> str:
    try:
        from importlib.metadata import version
        return version("dbcost")
    except Exception:
        return "0.1.0"


def _marker_path() -> Path:
    import click
    return Path(click.get_app_dir("dbcost")) / ".banner_shown"


def _already_shown_for_current_version() -> bool:
    marker = _marker_path()
    if not marker.exists():
        return False
    try:
        return marker.read_text().strip() == _installed_version()
    except Exception:
        return False


def _record_banner_shown() -> None:
    marker = _marker_path()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(_installed_version())


def print_install_banner(version: str | None = None) -> None:
    """Print the DBCOST welcome banner with metallic gradient styling."""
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
    console.print("  [dim]Run [/dim][cyan]dbcost --help[/cyan][dim] to get started.[/dim]")
    console.print()


def show_banner_once() -> None:
    """Show the banner on the first CLI invocation after each install/upgrade."""
    if _already_shown_for_current_version():
        return
    print_install_banner()
    _record_banner_shown()
