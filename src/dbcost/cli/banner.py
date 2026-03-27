"""DBCOST terminal banner — printed on install and on bare `dbcost` invocation."""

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


def print_install_banner(version: str = "0.1.0") -> None:
    """Print the DBCOST welcome banner with metallic gradient styling."""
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
