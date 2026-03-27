"""DBCOST terminal banner — shown once on the first CLI invocation after each install."""

from pathlib import Path
from typing import Optional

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


def _dist_install_mtime() -> float:
    """Return the mtime of the package METADATA file.

    pip overwrites this file on every install (including reinstalls of the same
    version), so its mtime reliably reflects the last install time.
    """
    try:
        from importlib.metadata import files as pkg_files
        for f in (pkg_files("dbcost") or []):
            if f.name == "METADATA":
                return f.locate().stat().st_mtime
    except Exception:
        pass
    return 0.0


def _marker_path() -> Path:
    import click
    return Path(click.get_app_dir("dbcost")) / ".banner_shown"


def _banner_needed() -> bool:
    """True when the banner has not yet been shown for the current install."""
    marker = _marker_path()
    if not marker.exists():
        return True
    # pip rewrites METADATA on every install; if it is newer than the marker,
    # the package was reinstalled since the banner last fired.
    return _dist_install_mtime() > marker.stat().st_mtime


def _record_banner_shown() -> None:
    marker = _marker_path()
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(_installed_version())


def print_install_banner(version: Optional[str] = None) -> None:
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
    """Show the banner on the first CLI invocation after each install or reinstall."""
    if not _banner_needed():
        return
    print_install_banner()
    _record_banner_shown()
