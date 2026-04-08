"""Rich rendering helpers for dbcost CLI output.

All presentation logic lives here: tables, panels, icons, and formatting.
No business logic — rendering only.
"""

from itertools import groupby
from collections import defaultdict
from typing import Optional, Dict, List, Any

from rich.console import Console
from rich.table import Table
from rich.panel import Panel

from dbcost.services.cost_engine import ResourceCost

console = Console()

VAT_RATE = 0.20


# ─── Schedule formatting (moved from RuntimeCalculator) ───────────────────────

def format_schedule(config: Dict[str, Any]) -> str:
    """Return a human-readable schedule label from a job/pipeline config dict."""
    if "schedule" in config and config["schedule"]:
        schedule = config["schedule"]
        if isinstance(schedule, dict):
            expr = schedule.get("quartz_cron_expression", "")
            return expr

    if "trigger" in config and config["trigger"]:
        trigger = config["trigger"]
        if isinstance(trigger, dict):
            if "cron" in trigger and isinstance(trigger["cron"], dict):
                return trigger["cron"].get("quartz_cron_expression", "")
            if "periodic" in trigger and isinstance(trigger["periodic"], dict):
                p = trigger["periodic"]
                return f"Every {p.get('interval')} {p.get('unit')}"

    return "unknown"


# ─── Breakdown rendering ──────────────────────────────────────────────────────

def render_jobs_cost_table(jobs: List[ResourceCost]):
    """Render jobs cost breakdown table — one row per task, grouped under job headers."""
    table = Table(
        title="\U0001f4bc Jobs / Pipelines Cost Breakdown",
        show_header=True, header_style="bold cyan", border_style="blue"
    )
    table.add_column("Job-Pipeline / Task", style="white", no_wrap=True)
    table.add_column("Instance", style="dim")
    table.add_column("Workers", justify="right", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="cyan")
    table.add_column("VM Cost", justify="right", style="yellow")
    table.add_column("DBU Cost", justify="right", style="magenta")
    table.add_column("Total Cost", justify="right", style="green bold")

    for job_name, task_group in groupby(jobs, key=lambda r: r.name):
        task_list = list(task_group)
        job_total = sum(r.total_cost for r in task_list)

        table.add_row(
            f"[bold]{job_name}[/bold]", "", "", "",
            "", "", f"[bold]\u20ac{job_total:.2f}[/bold]"
        )

        for r in task_list:
            availability_icon = _availability_icon(r.availability_type)
            photon_icon = _photon_icon(r.photon)
            base_label = r.task_key if r.task_key else r.name
            label = f"  {base_label}{availability_icon}{photon_icon}"

            if r.status == "serverless":
                table.add_row(
                    label, "Serverless", "N/A", f"{r.monthly_hours:.1f}h",
                    "[yellow]N/A[/yellow]", "[yellow]N/A[/yellow]",
                    "[yellow]\u26a0 Cannot estimate[/yellow]"
                )
            elif r.status == "warehouse":
                table.add_row(
                    label, r.instance_name or "SQL Warehouse", "N/A",
                    f"{r.monthly_hours:.1f}h",
                    f"\u20ac{r.vm_cost:.2f}", f"\u20ac{r.dbu_cost:.2f}",
                    f"\u20ac{r.total_cost:.2f}"
                )
            elif r.status == "pipeline_task":
                table.add_row(
                    label, "DLT Pipeline", "N/A", "N/A",
                    "[dim]N/A[/dim]", "[dim]N/A[/dim]",
                    "[dim]Via pipeline[/dim]"
                )
            elif r.status == "manual":
                continue
            elif r.status == "disabled":
                table.add_row(
                    label, "All Disabled", "N/A", "0h",
                    "\u20ac0.00", "\u20ac0.00", "[dim]All tasks disabled[/dim]"
                )
            elif r.status == "existing_cluster":
                table.add_row(
                    label, "Existing Cluster", "N/A", f"{r.monthly_hours:.1f}h",
                    "[yellow]Skipped[/yellow]", "[yellow]Skipped[/yellow]",
                    f"[yellow]Existing: {r.error_message}[/yellow]"
                )
            elif r.status == "error":
                table.add_row(
                    label, r.instance_name or "N/A", _format_workers(r.num_workers),
                    f"{r.monthly_hours:.1f}h",
                    "[red]Error[/red]", "[red]Error[/red]",
                    f"[red]{str(r.error_message)[:30]}...[/red]"
                )
            else:
                instance_display = f"{r.instance_name or 'N/A'}{_edition_icon(r.edition)}"
                table.add_row(
                    label, instance_display, _format_workers(r.num_workers),
                    f"{r.monthly_hours:.1f}h",
                    f"\u20ac{r.vm_cost:.2f}", f"\u20ac{r.dbu_cost:.2f}",
                    f"\u20ac{r.total_cost:.2f}"
                )

    console.print(table)


def render_pipelines_cost_table(pipelines: List[ResourceCost]):
    """Render pipelines cost breakdown table."""
    table = Table(
        title="\U0001f504 DLT Pipelines Cost Breakdown",
        show_header=True, header_style="bold cyan", border_style="blue"
    )
    table.add_column("Pipeline Name", style="white", no_wrap=True)
    table.add_column("Config", style="dim")
    table.add_column("Edition", justify="center", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="cyan")
    table.add_column("VM Cost", justify="right", style="yellow")
    table.add_column("DBU Cost", justify="right", style="magenta")
    table.add_column("Total Cost", justify="right", style="green bold")

    for r in pipelines:
        availability_icon = _availability_icon(r.availability_type)
        photon_icon = _photon_icon(r.photon)
        display_name = f"{r.name}{availability_icon}{photon_icon}"

        if r.status == "serverless":
            table.add_row(
                display_name, "Serverless", "N/A", f"{r.monthly_hours:.1f}h",
                "[yellow]N/A[/yellow]", "[yellow]N/A[/yellow]",
                "[yellow]\u26a0 Cannot estimate[/yellow]"
            )
        elif r.status == "manual":
            continue
        elif r.status == "error":
            table.add_row(
                display_name, f"{_format_workers(r.num_workers)}w", "Error", f"{r.monthly_hours:.1f}h",
                "[red]Error[/red]", "[red]Error[/red]",
                f"[red]{str(r.error_message)[:30]}...[/red]"
            )
        else:
            config_display = f"{_format_workers(r.num_workers)}w{_edition_icon(r.edition)}"
            table.add_row(
                display_name, config_display,
                f"{r.edition.capitalize()}" if r.edition else "N/A",
                f"{r.monthly_hours:.1f}h",
                f"\u20ac{r.vm_cost:.2f}", f"\u20ac{r.dbu_cost:.2f}",
                f"\u20ac{r.total_cost:.2f}"
            )

    if table.row_count > 0:
        console.print(table)


def render_serverless_warning(resource_type: str, names: List[str]):
    """Render serverless workload warning panel."""
    console.print(Panel.fit(
        f"[yellow bold]\u26a0 Serverless Workload Detected[/yellow bold]\n\n"
        f"The following {resource_type}(s) use serverless compute:\n"
        f"  \u2022 " + "\n  \u2022 ".join(names) + "\n\n"
        f"[dim]Cost estimation is not available for serverless workloads as DBU consumption\n"
        f"cannot be predicted without runtime metrics.[/dim]\n\n"
        f"[cyan bold]\U0001f4ca Recommendation:[/cyan bold]\n"
        f"Deploy a [bold]serverless budget policy[/bold] to monitor and control costs for these workloads.\n"
        f"See: https://learn.microsoft.com/en-us/azure/databricks/admin/usage/budget-policies",
        border_style="yellow"
    ))
    console.print()


def render_cost_summary(total_cost: float):
    """Show final cost summary with VAT."""
    total_with_vat = total_cost * (1 + VAT_RATE)

    summary_table = Table(
        title="\U0001f4ca Total Monthly Cost Summary",
        show_header=False, box=None, padding=(0, 2), border_style="green"
    )
    summary_table.add_column("Description", style="cyan")
    summary_table.add_column("Amount", style="green bold", justify="right")
    summary_table.add_row("Subtotal (HT)", f"\u20ac{total_cost:.2f}")
    summary_table.add_row(f"VAT ({VAT_RATE:.0%})", f"\u20ac{total_cost * VAT_RATE:.2f}")
    summary_table.add_row("[bold]Total (TTC)[/bold]", f"[bold]\u20ac{total_with_vat:.2f}[/bold]")

    console.print(Panel(summary_table, border_style="green"))
    console.print()


# ─── Diff rendering ───────────────────────────────────────────────────────────

def render_diff_table(
    diffs: list,
    hours_map: Dict[str, float],
    resource_changes: list,
    task_durations: Dict[tuple, float],
) -> None:
    """Render cost diff as a Rich table with task-level rows."""
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Cost Diff[/bold cyan]\n"
        f"Pricing Model: Azure Pay As You Go — Premium tier  │  Monthly hours: per-resource (from cache)",
        border_style="cyan",
    ))
    console.print()

    rc_by_name = {rc.resource_name: rc for rc in resource_changes}

    diffs_by_resource: Dict[str, list] = defaultdict(list)
    for d in diffs:
        diffs_by_resource[d.resource_name].append(d)

    table = Table(show_header=True, header_style="bold cyan", border_style="blue")
    table.add_column("Job / Task", style="white", no_wrap=True)
    table.add_column("Before", style="yellow", no_wrap=True)
    table.add_column("After", style="cyan", no_wrap=True)
    table.add_column("Workers", justify="right", style="dim")
    table.add_column("Monthly Hours", justify="right", style="green")
    table.add_column("VM Cost", justify="right", style="dim")
    table.add_column("DBU Cost", justify="right", style="dim")
    table.add_column("Total Cost", justify="right", style="bold")
    table.add_column("Δ Monthly", justify="right", style="bold")

    total_delta = 0.0

    for resource_name, resource_diffs in diffs_by_resource.items():
        rc = rc_by_name.get(resource_name)
        primary = resource_diffs[0]

        total_vm_before = sum(d.cost_before["vm_cost"] for d in resource_diffs if d.cost_before)
        total_dbu_before = sum(d.cost_before["dbu_cost"] for d in resource_diffs if d.cost_before)
        total_cost_before = sum(d.cost_before["total_cost"] for d in resource_diffs if d.cost_before)
        total_vm_after = sum(d.cost_after["vm_cost"] for d in resource_diffs if d.cost_after)
        total_dbu_after = sum(d.cost_after["dbu_cost"] for d in resource_diffs if d.cost_after)
        total_cost_after = sum(d.cost_after["total_cost"] for d in resource_diffs if d.cost_after)
        resource_delta = total_cost_after - total_cost_before

        before_conf = _diff_instance_label(primary.instance_before, primary.photon_before)
        after_conf = _diff_instance_label(primary.instance_after, primary.photon_after)
        workers_display = _format_workers(primary.workers_after or primary.workers_before or 0)

        resource_monthly_hours = hours_map.get(f"{primary.resource_type}:{resource_name}", 0.0)

        rtype_short = "job" if primary.resource_type == "databricks_job" else "pipeline"
        task_keys = rc.task_keys if rc else []
        pipeline_task_keys = rc.pipeline_task_keys if rc else []

        has_any_tasks = task_keys or pipeline_task_keys

        if has_any_tasks:
            table.add_row(
                f"[bold]{resource_name}[/bold]",
                "", "", "", "", "", "", "", "",
            )

            if task_keys:
                per_task_dur = {
                    tk: task_durations.get((rtype_short, resource_name, tk), 0.0)
                    for tk in task_keys
                }
                total_dur = sum(per_task_dur.values())
                use_equal = total_dur == 0.0
                n_tasks = len(task_keys)

                for tk in task_keys:
                    weight = (1.0 / n_tasks) if use_equal else (per_task_dur[tk] / total_dur)
                    task_vm_after = round(total_vm_after * weight, 2)
                    task_dbu_after = round(total_dbu_after * weight, 2)
                    task_total_after = round(total_cost_after * weight, 2)
                    task_total_before = round(total_cost_before * weight, 2)
                    task_delta = round(task_total_after - task_total_before, 2)
                    task_hours = round(resource_monthly_hours * weight, 1)

                    table.add_row(
                        f"  {tk}",
                        before_conf, after_conf,
                        workers_display,
                        f"{task_hours}h",
                        f"€{task_vm_after:.2f}",
                        f"€{task_dbu_after:.2f}",
                        f"€{task_total_after:.2f}",
                        _format_cost_delta(task_delta, total_cost_before > 0),
                    )
                    total_delta += task_delta

            for tk in pipeline_task_keys:
                table.add_row(
                    f"  {tk}",
                    "[dim]Serverless / DLT[/dim]", "[dim]Serverless / DLT[/dim]",
                    "[dim]—[/dim]", "[dim]—[/dim]",
                    "[dim]—[/dim]", "[dim]—[/dim]", "[dim]—[/dim]",
                    "[dim]—[/dim]",
                )
        else:
            table.add_row(
                resource_name,
                before_conf, after_conf,
                workers_display,
                f"{resource_monthly_hours:.1f}h",
                f"€{total_vm_after:.2f}",
                f"€{total_dbu_after:.2f}",
                f"€{total_cost_after:.2f}",
                _format_cost_delta(resource_delta, total_cost_before > 0),
            )
            total_delta += resource_delta

    console.print(table)

    delta_color = "green" if total_delta <= 0 else "red"
    console.print(
        f"\n[bold]Total monthly cost delta: [{delta_color}]€{total_delta:+.2f}[/{delta_color}][/bold]\n"
    )


# ─── Guard rendering ──────────────────────────────────────────────────────────

def render_guard_result(result) -> None:
    """Render the cost guardrail evaluation result."""
    if result.violations:
        table = Table(title="Blocked Thresholds", header_style="bold red", border_style="red")
        table.add_column("Threshold", style="white")
        table.add_column("Type", style="dim")
        table.add_column("Limit", justify="right", style="yellow")
        table.add_column("Actual", justify="right", style="red")
        table.add_column("Action", justify="center", style="bold red")
        for v in result.violations:
            table.add_row(v.name, v.type, str(v.limit), f"{v.actual:.2f}", v.action.upper())
        console.print(table)
        console.print()

    if result.warnings:
        table = Table(title="Warning Thresholds", header_style="bold yellow", border_style="yellow")
        table.add_column("Threshold", style="white")
        table.add_column("Type", style="dim")
        table.add_column("Limit", justify="right", style="yellow")
        table.add_column("Actual", justify="right", style="yellow")
        table.add_column("Action", justify="center", style="bold yellow")
        for w in result.warnings:
            table.add_row(w.name, w.type, str(w.limit), f"{w.actual:.2f}", w.action.upper())
        console.print(table)
        console.print()

    if result.checked:
        table = Table(title="Passed Thresholds", header_style="bold green", border_style="green")
        table.add_column("Threshold", style="white")
        table.add_column("Type", style="dim")
        table.add_column("Limit", justify="right", style="green")
        table.add_column("Actual", justify="right", style="green")
        table.add_column("Action", justify="center", style="dim")
        for c in result.checked:
            table.add_row(c.name, c.type, str(c.limit), f"{c.actual:.2f}", c.action.upper())
        console.print(table)
        console.print()

    if result.skipped:
        console.print("[dim]Skipped: " + ", ".join(result.skipped) + "[/dim]")
        console.print()

    if result.passed:
        console.print("[bold green]✓ PASSED — all cost guardrails satisfied.[/bold green]")
    else:
        console.print("[bold red]✗ BLOCKED — one or more block thresholds exceeded.[/bold red]")
    console.print()


# ─── Governance guard rendering ──────────────────────────────────────────────

def render_governance_result(result) -> None:
    """Render the governance guardrail evaluation result."""
    from dbcost.services.governance_evaluator import GovernanceResult

    if not result.rule_results:
        console.print("[dim]No governance rules configured — nothing to evaluate.[/dim]")
        console.print()
        return

    table = Table(
        title="Governance Policy Results",
        show_header=True,
        header_style="bold cyan",
        border_style="blue",
    )
    table.add_column("Rule", style="white", no_wrap=True)
    table.add_column("Type", style="dim")
    table.add_column("Action", justify="center")
    table.add_column("Status", justify="center")
    table.add_column("Violated Resources", style="white")

    for r in result.rule_results:
        action_display = (
            "[bold red]BLOCK[/bold red]" if r.action == "block"
            else "[bold yellow]WARN[/bold yellow]"
        )
        if r.status == "PASS":
            status_display = "[bold green]PASS[/bold green]"
        elif r.status == "FAIL":
            status_display = "[bold red]FAIL[/bold red]"
        else:
            status_display = "[bold yellow]WARN[/bold yellow]"

        resources_display = _format_violated_resources(r.violated_resources)

        table.add_row(r.rule_name, r.rule_type, action_display, status_display, resources_display)

    console.print(table)
    console.print()

    if result.passed:
        console.print("[bold green]✓ PASSED — all governance rules satisfied.[/bold green]")
    else:
        console.print("[bold red]✗ BLOCKED — one or more governance rules failed.[/bold red]")
    console.print()


def _format_violated_resources(resources: list, max_shown: int = 3) -> str:
    """Format a list of violated resource IDs for display, truncating if long."""
    if not resources:
        return "[dim]—[/dim]"
    shown = resources[:max_shown]
    remainder = len(resources) - max_shown
    lines = "\n".join(shown)
    if remainder > 0:
        lines += f"\n[dim]...+{remainder} more[/dim]"
    return lines


# ─── Icon and format utilities ────────────────────────────────────────────────

def _truncate_cron(cron: str, max_len: int = 20) -> str:
    """Truncate cron expression for display."""
    if len(cron) <= max_len:
        return cron
    return cron[:max_len - 3] + "..."


def _format_workers(num_workers: float) -> str:
    """Format worker count: 4.0 → '4', 4.5 → '4.5'."""
    return str(int(num_workers)) if num_workers == int(num_workers) else str(num_workers)


def _photon_icon(photon: bool) -> str:
    return " [orange_red1]\u26a1[/orange_red1]" if photon else ""


def _availability_icon(availability_type: Optional[str]) -> str:
    if availability_type == "SPOT":
        return " \U0001f4b0"
    if availability_type == "SPOT_WITH_FALLBACK":
        return " \U0001f4b0[yellow]~[/yellow]"
    return ""


def _edition_icon(edition: Optional[str]) -> str:
    if not edition:
        return ""
    _labels = {
        "core": " [dim]Core[/dim]",
        "pro": " [cyan]Pro[/cyan]",
        "advanced": " [bright_magenta]Advanced[/bright_magenta]",
    }
    return _labels.get(edition.lower(), f" {edition.capitalize()}")


def _diff_instance_label(instance: Optional[str], photon: bool) -> str:
    if instance is None:
        return "—"
    short = instance.replace("Standard_", "")
    photon_str = " [orange_red1]⚡[/orange_red1]" if photon else ""
    return f"{short}{photon_str}"


def _diff_arrow(before: Optional[str], after: Optional[str]) -> str:
    """Return 'before → after' if they differ, 'before' if same, '—' if both None."""
    if before is None and after is None:
        return "—"
    if before is None:
        return str(after)
    if after is None:
        return str(before)
    if before == after:
        return str(before)
    return f"{before} → {after}"


def _diff_instance_arrow(
    inst_before: Optional[str],
    photon_before: bool,
    inst_after: Optional[str],
    photon_after: bool,
) -> str:
    """Arrow-formatted instance label, stripping 'Standard_' prefix."""
    def _short(inst: Optional[str]) -> Optional[str]:
        if inst is None:
            return None
        return inst.replace("Standard_", "")

    sb = _short(inst_before)
    sa = _short(inst_after)

    if sb is None and sa is None:
        return "—"
    if sb is None:
        ph = " [orange_red1]⚡[/orange_red1]" if photon_after else ""
        return f"{sa}{ph}"
    if sa is None:
        ph = " [orange_red1]⚡[/orange_red1]" if photon_before else ""
        return f"{sb}{ph}"

    photon_before_str = " [orange_red1]⚡[/orange_red1]" if photon_before else ""
    photon_after_str = " [orange_red1]⚡[/orange_red1]" if photon_after else ""
    photon_changed = photon_before != photon_after
    if sb == sa and not photon_changed:
        return f"{sa}{photon_after_str}"
    return f"{sb}{photon_before_str} → {sa}{photon_after_str}"


def _diff_workers_arrow(workers_before: Optional[float], workers_after: Optional[float]) -> str:
    """Arrow-formatted worker count label."""
    fb = _format_workers(workers_before) if workers_before is not None else None
    fa = _format_workers(workers_after) if workers_after is not None else None
    return _diff_arrow(fb, fa)


def _format_cost_delta(delta: float, has_before: bool) -> str:
    if delta == 0.0:
        return "[dim]→ ±€0.00[/dim]"
    arrow = "↑" if delta > 0 else "↓"
    color = "red" if delta > 0 else "green"
    sign = "+" if delta > 0 else ""
    return f"[{color}]{arrow} {sign}€{delta:.2f}[/{color}]"
