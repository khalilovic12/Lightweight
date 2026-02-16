"""CLI commands for dbcost."""

import sys
from pathlib import Path
from typing import Optional, Dict, Tuple, List, TYPE_CHECKING

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.prompt import Prompt

from dbcost.validation import validate_databricks_bundle
from dbcost.parser import parse_bundle
from dbcost.runtime import RuntimeCalculator
from dbcost.exceptions import ValidationError
from dbcost.cost import (
    ResourceCost, BreakdownResult,
    is_serverless_job, is_serverless_pipeline,
    calculate_breakdown,
)

if TYPE_CHECKING:
    from dbcost.pricing import PricingService
    from dbcost.duration_cache import DurationCache


console = Console()


# ─── CLI Commands ─────────────────────────────────────────────────────────────

@click.group()
@click.version_option(version="0.1.0")
def cli():
    """dbcost - Databricks Asset Bundle cost estimator.

    Analyze runtime duration and costs before deployment.
    """
    pass


@cli.command()
@click.option(
    "--bundle", "-b",
    type=click.Path(exists=True, path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration", "-d",
    type=float, default=30.0,
    help="Default duration per run for triggered workloads in minutes (default: 30)"
)
@click.option(
    "--resource", "-r",
    type=str,
    help="Show detailed view for specific resource (e.g., 'daily_etl')"
)
@click.option(
    "--safety-factor", "-s",
    type=float, default=1.2,
    help="Safety factor for triggered workloads (default: 1.2 = 20% buffer)"
)
def estimate(bundle: Path, default_duration: float, resource: Optional[str], safety_factor: float):
    """Estimate runtime duration for workloads in bundle.

    Examples:
        dbcost estimate --bundle databricks.yml
        dbcost estimate --bundle databricks.yml --default-duration 45
        dbcost estimate --bundle databricks.yml --resource daily_etl
    """
    try:
        console.print(f"[cyan]Loading bundle:[/cyan] {bundle}")
        bundle_data = validate_databricks_bundle(bundle)
        resources = parse_bundle(bundle_data)

        calc = RuntimeCalculator(safety_factor=safety_factor)
        duration_overrides = collect_duration_estimates(resources, calc, default_duration)

        if resource:
            show_resource_detail(resource, resources, calc, default_duration, duration_overrides)
        else:
            show_all_resources(resources, calc, default_duration, safety_factor, duration_overrides)

    except ValidationError as e:
        console.print(f"[red bold]Validation Error:[/red bold] {e}", style="red")
        sys.exit(1)
    except FileNotFoundError as e:
        console.print(f"[red bold]File Not Found:[/red bold] {e}", style="red")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red bold]Error:[/red bold] {e}", style="red")
        sys.exit(1)


@cli.command()
@click.option(
    "--bundle", "-b",
    type=click.Path(exists=True, path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration", "-d",
    type=float, default=30.0,
    help="Default duration per run for triggered workloads in minutes (default: 30)"
)
@click.option(
    "--safety-factor", "-s",
    type=float, default=1.2,
    help="Safety factor for runtime variance (default: 1.2)"
)
@click.option(
    "--tier", "-t",
    type=click.Choice(["standard", "premium"], case_sensitive=False),
    default="premium",
    help="Databricks pricing tier (default: premium)"
)
def breakdown(bundle, default_duration, safety_factor, tier):
    """Calculate monthly cost breakdown for all workloads.

    Analyzes databricks.yml and calculates detailed cost estimates
    for jobs, pipelines, and warehouses using current Azure pricing.
    """
    from dbcost.pricing import PricingService, Tier

    try:
        console.print(f"\n[cyan]Loading bundle:[/cyan] {bundle}")
        bundle_config = validate_databricks_bundle(bundle)
        resources = parse_bundle(bundle_config)

        if not resources.jobs and not resources.pipelines and not resources.warehouses:
            console.print("[yellow]No resources found in bundle[/yellow]")
            sys.exit(0)

        pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
        pricing_service = PricingService(tier=pricing_tier)
        calc = RuntimeCalculator(safety_factor=safety_factor)

        duration_overrides = collect_duration_estimates(resources, calc, default_duration)

        # Persist collected durations so dbcost diff can use them without re-prompting
        if duration_overrides:
            from dbcost.duration_cache import DurationCache
            cache = DurationCache(bundle.parent / "dbcost_durations.json")
            for (resource_type, resource_name, task_key), duration in duration_overrides.items():
                cache.set(resource_type, resource_name, task_key, duration, source="breakdown")
            cache.save()

        # Calculate all costs via cost engine
        result = calculate_breakdown(
            resources, calc, pricing_service,
            default_duration, duration_overrides,
        )

        # Render results
        console.print()
        console.print(Panel.fit(
            f"[bold cyan]Monthly Cost Breakdown[/bold cyan]\n"
            f"Tier: {tier.upper()}\n"
            f"Pricing Model: resolved from azure_attributes (default: Pay As You Go)\n"
            f"Safety Factor: {safety_factor}x",
            border_style="cyan"
        ))
        console.print()

        if result.jobs:
            render_jobs_cost_table(result.jobs)
            console.print(f"\n[bold]Jobs Total: \u20ac{result.jobs_total:.2f}/month[/bold]\n")
            if result.serverless_jobs:
                render_serverless_warning("job", result.serverless_jobs)

        if result.pipelines:
            render_pipelines_cost_table(result.pipelines)
            console.print(f"\n[bold]Pipelines Total: \u20ac{result.pipelines_total:.2f}/month[/bold]\n")
            if result.serverless_pipelines:
                render_serverless_warning("pipeline", result.serverless_pipelines)

        render_cost_summary(result.total_cost)

    except ValidationError as e:
        console.print(f"[red]Validation error:[/red] {e}")
        sys.exit(1)
    except FileNotFoundError as e:
        console.print(f"[red]File not found:[/red] {e}")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        import traceback
        console.print(traceback.format_exc())
        sys.exit(1)


# ─── Duration Collection ──────────────────────────────────────────────────────

def collect_duration_estimates(
    resources,
    calc: RuntimeCalculator,
    default_duration: float
) -> Dict[Tuple[str, str, Optional[str]], float]:
    """Collect duration estimates via interactive prompts.

    For jobs: one prompt per task (keyed by job_name + task_key).
    For pipelines: one prompt per pipeline (task_key=None).
    """
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float] = {}
    prompts = []  # list of (resource_type, resource_name, task_key_or_none, job_dict, label)

    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if calc.is_continuous(job_dict) or calc.extract_runs_per_month(job_dict) is None:
            continue
        if is_serverless_job(job):
            continue
        enabled_tasks = [t for t in job.tasks if not t.disabled]
        for task in enabled_tasks:
            prompts.append(("job", job_name, task.task_key, job_dict, f"{job_name} / {task.task_key}"))

    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc.is_continuous(pipeline_dict) or calc.extract_runs_per_month(pipeline_dict) is None:
            continue
        if is_serverless_pipeline(pipeline):
            continue
        prompts.append(("pipeline", pipeline_name, None, pipeline_dict, pipeline_name))

    if not prompts:
        return duration_overrides

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Found {len(prompts)} triggered task(s)[/bold cyan]\n"
        "Please provide duration estimates for each task.\n"
        f"Press Enter to use default ({default_duration} minutes)",
        border_style="cyan"
    ))
    console.print()

    for idx, (resource_type, resource_name, task_key, config, label) in enumerate(prompts, 1):
        runs_per_month = calc.extract_runs_per_month(config)
        schedule_label = calc.format_schedule(config)

        info_table = Table(show_header=False, box=None, padding=(0, 2))
        info_table.add_column("Field", style="cyan")
        info_table.add_column("Value", style="white")
        info_table.add_row("Task", label)
        info_table.add_row("Type", resource_type.title())
        info_table.add_row("Schedule", _truncate_cron(schedule_label, max_len=40))
        info_table.add_row("Runs/month", f"~{runs_per_month}")

        console.print(Panel(
            info_table,
            title=f"[bold]Task {idx}/{len(prompts)}[/bold]",
            border_style="blue"
        ))

        while True:
            try:
                user_input = Prompt.ask(
                    "[cyan]Duration per run (minutes)[/cyan]",
                    default=str(default_duration),
                    show_default=True
                )
                duration = float(user_input)
                if duration <= 0:
                    console.print("[red]Duration must be positive[/red]")
                    continue
                duration_overrides[(resource_type, resource_name, task_key)] = duration
                break
            except ValueError:
                console.print("[red]Please enter a valid number[/red]")
                continue
            except KeyboardInterrupt:
                console.print("\n[yellow]Using default duration for remaining tasks[/yellow]")
                return duration_overrides

        console.print()

    return duration_overrides


# ─── Estimate Rendering ───────────────────────────────────────────────────────

def show_all_resources(resources, calc, default_duration, safety_factor, duration_overrides):
    """Show runtime duration summary for all resources."""
    console.print()
    console.print(Panel.fit(
        "[bold cyan]Runtime Duration Estimate[/bold cyan]\n"
        f"Default duration: {default_duration} min/run\n"
        f"Safety factor: {safety_factor}x",
        border_style="cyan"
    ))
    console.print()

    if resources.jobs:
        show_jobs_table(resources.jobs, calc, default_duration, duration_overrides)
    if resources.pipelines:
        show_pipelines_table(resources.pipelines, calc, default_duration, duration_overrides)
    if resources.warehouses:
        show_warehouses_table(resources.warehouses)

    show_summary(resources, calc, default_duration, duration_overrides)


def show_jobs_table(jobs_dict, calc, default_duration, duration_overrides):
    """Display jobs runtime table (one row per task for triggered jobs)."""
    table = Table(
        title="\U0001f4bc Jobs Runtime",
        show_header=True, header_style="bold cyan", border_style="blue"
    )
    table.add_column("Job / Task", style="white", no_wrap=True)
    table.add_column("Mode", style="yellow")
    table.add_column("Schedule", style="dim")
    table.add_column("Runs/Month", justify="right", style="cyan")
    table.add_column("Duration/Run", justify="right", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="green bold")
    table.add_column("Status", style="dim")

    for job_name, job in jobs_dict.items():
        job_dict = job.model_dump()
        is_continuous = calc.is_continuous(job_dict)

        if is_continuous:
            runtime = calc.calculate_continuous()
            table.add_row(job_name, "CONTINUOUS", "-", "-", "-", f"{runtime.monthly_hours}h", "\u2713")
        else:
            if calc.extract_runs_per_month(job_dict) is not None:
                schedule_label = calc.format_schedule(job_dict)
                enabled_tasks = [t for t in job.tasks if not t.disabled]
                if not enabled_tasks:
                    table.add_row(job_name, "TRIGGERED", _truncate_cron(schedule_label), "-", "-", "[dim]N/A[/dim]", "[dim]All disabled[/dim]")
                    continue
                for task in enabled_tasks:
                    duration = duration_overrides.get(("job", job_name, task.task_key), default_duration)
                    runtime = calc.calculate_from_config(job_dict, duration_per_run_minutes=duration)
                    table.add_row(
                        f"  {job_name} / {task.task_key}", "TRIGGERED", _truncate_cron(schedule_label),
                        str(runtime.runs_per_month), f"{runtime.duration_per_run_minutes}min",
                        f"{runtime.monthly_hours}h", "\u2713"
                    )
            else:
                table.add_row(job_name, "MANUAL", "-", "-", "-", "[dim]N/A[/dim]", "[dim]Manual only[/dim]")

    console.print(table)
    console.print()


def show_pipelines_table(pipelines_dict, calc, default_duration, duration_overrides):
    """Display pipelines runtime table."""
    table = Table(
        title="\U0001f504 DLT Pipelines Runtime",
        show_header=True, header_style="bold cyan", border_style="blue"
    )
    table.add_column("Pipeline Name", style="white", no_wrap=True)
    table.add_column("Mode", style="yellow")
    table.add_column("Schedule", style="dim")
    table.add_column("Runs/Month", justify="right", style="cyan")
    table.add_column("Duration/Run", justify="right", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="green bold")
    table.add_column("Status", style="dim")

    for pipeline_name, pipeline in pipelines_dict.items():
        pipeline_dict = pipeline.model_dump()
        is_continuous = calc.is_continuous(pipeline_dict)

        if is_continuous:
            runtime = calc.calculate_continuous()
            table.add_row(pipeline_name, "CONTINUOUS", "-", "-", "-", f"{runtime.monthly_hours}h", "\u2713")
        else:
            if calc.extract_runs_per_month(pipeline_dict) is not None:
                schedule_label = calc.format_schedule(pipeline_dict)
                duration = duration_overrides.get(("pipeline", pipeline_name, None), default_duration)
                runtime = calc.calculate_from_config(pipeline_dict, duration_per_run_minutes=duration)
                table.add_row(
                    pipeline_name, "TRIGGERED", _truncate_cron(schedule_label),
                    str(runtime.runs_per_month), f"{runtime.duration_per_run_minutes}min",
                    f"{runtime.monthly_hours}h", "\u2713"
                )
            else:
                table.add_row(pipeline_name, "MANUAL", "-", "-", "-", "[dim]N/A[/dim]", "[dim]Manual only[/dim]")

    console.print(table)
    console.print()


def show_warehouses_table(warehouses_dict):
    """Display SQL warehouses runtime table."""
    table = Table(
        title="\U0001f4bb SQL Warehouses Runtime",
        show_header=True, header_style="bold cyan", border_style="blue"
    )
    table.add_column("Warehouse Name", style="white", no_wrap=True)
    table.add_column("Type", style="yellow")
    table.add_column("Size", style="cyan")
    table.add_column("Serverless", style="magenta")
    table.add_column("Monthly Hours", justify="right", style="green bold")
    table.add_column("Status", style="dim")

    for wh_name, warehouse in warehouses_dict.items():
        serverless = "Yes" if warehouse.enable_serverless_compute else "No"
        table.add_row(wh_name, "CONTINUOUS", warehouse.cluster_size, serverless, "730h", "\u2713")

    console.print(table)
    console.print()


def show_summary(resources, calc, default_duration, duration_overrides):
    """Show summary statistics."""
    total_hours = 0

    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if calc.is_continuous(job_dict):
            total_hours += 730
        else:
            if calc.extract_runs_per_month(job_dict) is not None:
                enabled_tasks = [t for t in job.tasks if not t.disabled]
                for task in enabled_tasks:
                    duration = duration_overrides.get(("job", job_name, task.task_key), default_duration)
                    runtime = calc.calculate_from_config(job_dict, duration)
                    total_hours += runtime.monthly_hours

    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc.is_continuous(pipeline_dict):
            total_hours += 730
        else:
            if calc.extract_runs_per_month(pipeline_dict) is not None:
                duration = duration_overrides.get(("pipeline", pipeline_name, None), default_duration)
                runtime = calc.calculate_from_config(pipeline_dict, duration)
                total_hours += runtime.monthly_hours

    total_hours += len(resources.warehouses) * 730

    summary_text = Text()
    summary_text.append("Total Monthly Runtime: ", style="cyan")
    summary_text.append(f"{total_hours:.1f} hours", style="green bold")
    console.print(Panel(summary_text, border_style="cyan", title="Summary"))
    console.print()


def show_resource_detail(resource_name, resources, calc, default_duration, duration_overrides):
    """Show detailed view for a specific resource."""
    resource_type = None
    resource_obj = None

    if resource_name in resources.jobs:
        resource_type = "job"
        resource_obj = resources.jobs[resource_name]
    elif resource_name in resources.pipelines:
        resource_type = "pipeline"
        resource_obj = resources.pipelines[resource_name]
    elif resource_name in resources.warehouses:
        resource_type = "warehouse"
        resource_obj = resources.warehouses[resource_name]
    else:
        console.print(f"[red]Resource '{resource_name}' not found in bundle[/red]")
        available = list(resources.jobs.keys()) + list(resources.pipelines.keys()) + list(resources.warehouses.keys())
        if available:
            console.print(f"\n[dim]Available resources:[/dim]")
            for name in available:
                console.print(f"  \u2022 {name}")
        sys.exit(1)

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]{resource_name}[/bold cyan]\nType: {resource_type.title()}",
        border_style="cyan"
    ))
    console.print()

    config_table = Table(show_header=False, box=None, padding=(0, 2))
    config_table.add_column("Field", style="cyan")
    config_table.add_column("Value", style="white")

    resource_dict = resource_obj.model_dump()
    is_continuous = calc.is_continuous(resource_dict)
    mode = "CONTINUOUS" if is_continuous else "TRIGGERED"
    config_table.add_row("Mode", mode)

    if not is_continuous:
        runs = calc.extract_runs_per_month(resource_dict)
        if runs is not None:
            config_table.add_row("Schedule", calc.format_schedule(resource_dict))
            config_table.add_row("Runs per month", f"~{runs}")

    console.print(Panel(config_table, title="\U0001f4cb Configuration", border_style="blue"))
    console.print()

    calc_table = Table(show_header=False, box=None, padding=(0, 2))
    calc_table.add_column("Component", style="cyan")
    calc_table.add_column("Value", style="white")

    if is_continuous:
        runtime = calc.calculate_continuous()
        calc_table.add_row("Monthly Hours", f"{runtime.monthly_hours}h")
        calc_table.add_row("Type", "Always-on workload")
        console.print(Panel(calc_table, title="\U0001f4b0 Runtime Calculation", border_style="green"))
    else:
        if calc.extract_runs_per_month(resource_dict) is not None:
            duration = duration_overrides.get((resource_type, resource_name, None), default_duration)
            runtime = calc.calculate_from_config(resource_dict, duration)
            calc_table.add_row("Duration per run", f"{runtime.duration_per_run_minutes} minutes")
            calc_table.add_row("Runs per month", str(runtime.runs_per_month))
            calc_table.add_row("Safety factor", f"{runtime.safety_factor}x")
            calc_table.add_row("Monthly Hours", f"[green bold]{runtime.monthly_hours}h[/green bold]")
            console.print(Panel(calc_table, title="\U0001f4b0 Runtime Calculation", border_style="green"))
            console.print()

            formula = (
                f"({runtime.duration_per_run_minutes} min / 60) \u00d7 "
                f"{runtime.runs_per_month} runs \u00d7 "
                f"{runtime.safety_factor} safety = "
                f"[green bold]{runtime.monthly_hours}h[/green bold]"
            )
            console.print(Panel(formula, title="Formula", border_style="dim"))
        else:
            calc_table.add_row("Type", "Manual trigger only")
            console.print(Panel(calc_table, title="\U0001f4b0 Runtime Calculation", border_style="dim"))

    console.print()


# ─── Breakdown Rendering ──────────────────────────────────────────────────────

def render_jobs_cost_table(jobs: List[ResourceCost]):
    """Render jobs cost breakdown table — one row per task, grouped under job headers."""
    from itertools import groupby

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

    # Group by job name to insert job-level header rows
    for job_name, task_group in groupby(jobs, key=lambda r: r.name):
        task_list = list(task_group)
        job_total = sum(r.total_cost for r in task_list)

        # Job header row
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
    """Render pipelines cost breakdown table from ResourceCost results."""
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
    vat_rate = 0.20
    total_with_vat = total_cost * (1 + vat_rate)

    summary_table = Table(
        title="\U0001f4ca Total Monthly Cost Summary",
        show_header=False, box=None, padding=(0, 2), border_style="green"
    )
    summary_table.add_column("Description", style="cyan")
    summary_table.add_column("Amount", style="green bold", justify="right")
    summary_table.add_row("Subtotal (HT)", f"\u20ac{total_cost:.2f}")
    summary_table.add_row("VAT (20%)", f"\u20ac{total_cost * vat_rate:.2f}")
    summary_table.add_row("[bold]Total (TTC)[/bold]", f"[bold]\u20ac{total_with_vat:.2f}[/bold]")

    console.print(Panel(summary_table, border_style="green"))
    console.print()


# ─── Utilities ────────────────────────────────────────────────────────────────

def _truncate_cron(cron: str, max_len: int = 20) -> str:
    """Truncate cron expression for display."""
    if len(cron) <= max_len:
        return cron
    return cron[:max_len-3] + "..."


def _format_workers(num_workers: float) -> str:
    """Format worker count as int when whole number (e.g. 4.0 → '4', 4.5 → '4.5')."""
    return str(int(num_workers)) if num_workers == int(num_workers) else str(num_workers)


def _photon_icon(photon: bool) -> str:
    """Return a display icon when photon is enabled."""
    return " [orange_red1]\u26a1[/orange_red1]" if photon else ""  # ⚡


def _availability_icon(availability_type: Optional[str]) -> str:
    """Return a display icon for the cluster availability type."""
    if availability_type == "SPOT":
        return " \U0001f4b0"           # 💰
    if availability_type == "SPOT_WITH_FALLBACK":
        return " \U0001f4b0[yellow]~[/yellow]"  # 💰~
    return ""


def _prompt_duration_for_diff(label: str, resource_type: str, cron: str) -> float:
    """Interactive prompt for duration of a newly added triggered resource (used in diff)."""
    from dbcost.schedule_parser import estimate_monthly_runs
    runs = estimate_monthly_runs(cron)
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]New triggered {resource_type}:[/bold cyan] {label}\n"
        f"Schedule: {_truncate_cron(cron, max_len=60)}  (~{runs} runs/month)\n"
        "Provide an estimated duration so the cost delta can be computed accurately.",
        border_style="cyan",
    ))
    while True:
        try:
            raw = Prompt.ask("[cyan]Duration per run (minutes)[/cyan]", default="30")
            val = float(raw)
            if val > 0:
                return val
            console.print("[red]Duration must be positive.[/red]")
        except ValueError:
            console.print("[red]Enter a valid number.[/red]")
        except KeyboardInterrupt:
            console.print("\n[yellow]Using 30 min default.[/yellow]")
            return 30.0


def _build_resource_hours_map(
    resource_changes: list,
    cache: "DurationCache",
    monthly_hours_override: Optional[float],
    default_duration: float = 30.0,
) -> tuple:
    """Compute per-resource monthly_hours for the diff command.

    Returns:
        (hours_map, task_durations, cache_dirty) where:
        - hours_map keys are "resource_type:resource_name"
        - task_durations keys are ("job"|"pipeline", resource_name, task_key|None)
          and values are duration_minutes — used by the renderer for proportional
          per-task cost splits
        - cache_dirty signals the cache was mutated and must be saved
    """
    from dbcost.runtime import RuntimeCalculator

    task_durations: Dict[tuple, float] = {}

    # If user passed --monthly-hours, apply it flat to all resources (skip cache)
    if monthly_hours_override is not None:
        hours_map = {
            f"{rc.resource_type}:{rc.resource_name}": monthly_hours_override
            for rc in resource_changes
        }
        return hours_map, task_durations, False

    calc = RuntimeCalculator()
    hours_map: Dict[str, float] = {}
    cache_dirty = False

    for rc in resource_changes:
        rkey = f"{rc.resource_type}:{rc.resource_name}"
        rtype_short = "job" if rc.resource_type == "databricks_job" else "pipeline"

        if rc.is_continuous:
            hours_map[rkey] = 730.0
            continue

        if rc.action == "delete":
            # Use cached duration for the "before" cost, then evict from cache
            all_durations = cache.get_all_for_resource(rtype_short, rc.resource_name)
            if all_durations and rc.cron_expression:
                total_minutes = sum(all_durations.values())
                runtime = calc.calculate_triggered(rc.cron_expression, total_minutes)
                hours_map[rkey] = runtime.monthly_hours
                for tk, dur in all_durations.items():
                    task_durations[(rtype_short, rc.resource_name, tk)] = dur
            else:
                hours_map[rkey] = 730.0
            removed = cache.delete_resource(rtype_short, rc.resource_name)
            if removed:
                cache_dirty = True
            continue

        # Triggered create or update — resolve from cache, prompt if missing + create
        # No recognised schedule at all → unscheduled / manual trigger
        if rc.cron_expression is None and rc.periodic_interval is None:
            hours_map[rkey] = 0.0
            continue

        # Build a schedule label and a closure that computes monthly_hours from total_minutes
        if rc.cron_expression:
            schedule_label = rc.cron_expression

            def _monthly_hours(total_minutes: float) -> float:
                return calc.calculate_triggered(rc.cron_expression, total_minutes).monthly_hours
        else:
            from dbcost.schedule_parser import estimate_monthly_runs_periodic
            runs_pm = estimate_monthly_runs_periodic(rc.periodic_interval, rc.periodic_unit)
            schedule_label = f"Every {rc.periodic_interval} {rc.periodic_unit}"

            def _monthly_hours(total_minutes: float) -> float:
                return calc.calculate_triggered_with_runs(runs_pm, total_minutes).monthly_hours

        if rtype_short == "pipeline":
            cached = cache.get("pipeline", rc.resource_name, None)
            if cached is not None:
                dur = cached
            elif rc.action == "create":
                dur = _prompt_duration_for_diff(rc.resource_name, "pipeline", schedule_label)
                cache.set("pipeline", rc.resource_name, None, dur, source="diff")
                cache_dirty = True
            else:
                dur = default_duration
            task_durations[("pipeline", rc.resource_name, None)] = dur
            hours_map[rkey] = _monthly_hours(dur)
        else:
            # Job: per-task resolution; cluster runs for sum of task durations
            if rc.task_keys:
                durations: List[float] = []
                for tk in rc.task_keys:
                    cached_tk = cache.get("job", rc.resource_name, tk)
                    if cached_tk is not None:
                        dur = cached_tk
                    elif rc.action == "create":
                        dur = _prompt_duration_for_diff(
                            f"{rc.resource_name} / {tk}", "job", schedule_label
                        )
                        cache.set("job", rc.resource_name, tk, dur, source="diff")
                        cache_dirty = True
                    else:
                        dur = default_duration
                    task_durations[("job", rc.resource_name, tk)] = dur
                    durations.append(dur)
                hours_map[rkey] = _monthly_hours(sum(durations))
            else:
                hours_map[rkey] = 730.0

    return hours_map, task_durations, cache_dirty


def _edition_icon(edition: Optional[str]) -> str:
    """Return a colored edition label for DLT pipelines (Core / Pro / Advanced)."""
    if not edition:
        return ""
    _labels = {
        "core": " [dim]Core[/dim]",
        "pro": " [cyan]Pro[/cyan]",
        "advanced": " [bright_magenta]Advanced[/bright_magenta]",
    }
    return _labels.get(edition.lower(), f" {edition.capitalize()}")


@cli.command()
@click.option(
    "--bundle", "-b",
    type=click.Path(exists=True, path_type=Path),
    required=True,
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--target", "-t",
    default="dev", show_default=True,
    help="Databricks bundle target (dev, prod, ...)"
)
@click.option(
    "--tier",
    default="premium", show_default=True,
    type=click.Choice(["standard", "premium"], case_sensitive=False),
    help="Databricks pricing tier"
)
@click.option(
    "--default-duration", "-d",
    default=30.0, type=float, show_default=True,
    help="Default duration per run in minutes, used when a task has no cached estimate"
)
@click.option(
    "--monthly-hours", "-m",
    default=None, type=float,
    help="Monthly runtime hours to apply to both sides — overrides cache and duration (default: 730h continuous)"
)
def diff(bundle: Path, target: str, tier: str, default_duration: float, monthly_hours: Optional[float]):
    """Show cost delta between deployed state and pending bundle changes.

    The bundle root (the parent directory of databricks.yml) must contain a
    .databricks/bundle/<target>/terraform/ workspace from a previous
    'databricks bundle deploy'.

    Durations for triggered workloads are read from dbcost_durations.json
    (populated by 'dbcost breakdown').  Newly added triggered resources will
    be prompted interactively and saved to the cache for future runs.
    Deleted resources are removed from the cache automatically.

    \b
    Examples:
        dbcost diff --bundle databricks.yml
        dbcost diff -b databricks.yml --target prod --tier standard
        dbcost diff -b databricks.yml -m 400   # override all hours (skip cache)
    """
    from dbcost.pricing import PricingService, Tier
    from dbcost.tf_parser import (
        load_tf_plan_json, extract_cluster_changes, extract_resource_changes,
        TerraformNotFoundError, TerraformError,
        refresh_bundle_plan, BundleCliNotFoundError, BundleRefreshError,
    )
    from dbcost.diff import build_cost_diff
    from dbcost.duration_cache import DurationCache

    pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
    bundle_root = bundle.parent

    try:
        refresh_bundle_plan(target=target, bundle_root=bundle_root)
        tf_plan = load_tf_plan_json(target=target, bundle_root=bundle_root)

        cluster_changes = extract_cluster_changes(tf_plan)

        if not cluster_changes:
            console.print("[green]No cluster changes detected — costs are unchanged.[/green]\n")
            return

        resource_changes = extract_resource_changes(tf_plan)
        cache = DurationCache(bundle_root / "dbcost_durations.json")

        hours_map, task_durations, cache_dirty = _build_resource_hours_map(
            resource_changes, cache, monthly_hours, default_duration
        )

        if cache_dirty:
            cache.save()

        pricing_service = PricingService(tier=pricing_tier)
        diffs = build_cost_diff(
            cluster_changes, pricing_service, pricing_tier,
            resource_hours=hours_map,
        )

        if not diffs:
            console.print("[yellow]No cost differences could be calculated (pricing data missing for affected instances).[/yellow]\n")
            return

        render_diff_table(
            diffs,
            target=target,
            tier=tier,
            hours_map=hours_map,
            resource_changes=resource_changes,
            task_durations=task_durations,
        )

    except BundleCliNotFoundError as e:
        console.print(f"[red bold]Databricks CLI Error:[/red bold] {e}")
        sys.exit(1)
    except BundleRefreshError as e:
        console.print(f"[red bold]Bundle Plan Error:[/red bold] {e}")
        sys.exit(1)
    except TerraformNotFoundError as e:
        console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(1)
    except TerraformError as e:
        console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red bold]Error:[/red bold] {e}")
        import traceback
        console.print(traceback.format_exc())
        sys.exit(1)


# ─── Diff Rendering ───────────────────────────────────────────────────────────

def render_diff_table(
    diffs: list,
    target: str,
    tier: str,
    hours_map: Dict[str, float],
    resource_changes: list,
    task_durations: Dict[tuple, float],
) -> None:
    """Render cost diff as a Rich table with task-level rows.

    Layout mirrors dbcost breakdown, adding Before/After instance columns and
    a Δ Monthly cost column with directional indicators.
    """
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Cost Diff — target: {target}[/bold cyan]\n"
        f"Tier: {tier.capitalize()}  │  Monthly hours: per-resource (from cache)",
        border_style="cyan",
    ))
    console.print()

    # Index resource_changes by resource_name for quick lookup
    rc_by_name = {rc.resource_name: rc for rc in resource_changes}

    # Group ClusterCostDiff by resource_name (aggregated across multiple clusters)
    from collections import defaultdict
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
        primary = resource_diffs[0]  # representative diff (first cluster change)

        # Aggregate cluster costs across all clusters in this resource
        total_vm_before = sum(d.cost_before["vm_cost"] for d in resource_diffs if d.cost_before)
        total_dbu_before = sum(d.cost_before["dbu_cost"] for d in resource_diffs if d.cost_before)
        total_cost_before = sum(d.cost_before["total_cost"] for d in resource_diffs if d.cost_before)
        total_vm_after = sum(d.cost_after["vm_cost"] for d in resource_diffs if d.cost_after)
        total_dbu_after = sum(d.cost_after["dbu_cost"] for d in resource_diffs if d.cost_after)
        total_cost_after = sum(d.cost_after["total_cost"] for d in resource_diffs if d.cost_after)
        resource_delta = total_cost_after - total_cost_before

        # Format before/after cluster conf (instance + photon)
        before_conf = _diff_instance_label(primary.instance_before, primary.photon_before)
        after_conf = _diff_instance_label(primary.instance_after, primary.photon_after)
        workers_display = _format_workers(primary.workers_after or primary.workers_before or 0)

        resource_monthly_hours = hours_map.get(f"{primary.resource_type}:{resource_name}", 0.0)

        rtype_short = "job" if primary.resource_type == "databricks_job" else "pipeline"
        task_keys = rc.task_keys if rc else []
        pipeline_task_keys = rc.pipeline_task_keys if rc else []

        has_any_tasks = task_keys or pipeline_task_keys

        if has_any_tasks:
            # Job header row — resource name only, no costs, no conf
            table.add_row(
                f"[bold]{resource_name}[/bold]",
                "", "", "", "", "", "", "", "",
            )

            # Compute task rows — proportional cost split by duration
            if task_keys:
                per_task_dur = {
                    tk: task_durations.get((rtype_short, resource_name, tk), 0.0)
                    for tk in task_keys
                }
                total_dur = sum(per_task_dur.values())

                # Continuous job: no duration data → equal share per task
                use_equal = total_dur == 0.0
                n_tasks = len(task_keys)

                for tk in task_keys:
                    if use_equal:
                        weight = 1.0 / n_tasks
                    else:
                        weight = per_task_dur[tk] / total_dur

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

            # Pipeline task rows — DLT tasks have no cluster cost on the job side
            for tk in pipeline_task_keys:
                table.add_row(
                    f"  {tk}",
                    "[dim]Serverless / DLT[/dim]", "[dim]Serverless / DLT[/dim]",
                    "[dim]—[/dim]", "[dim]—[/dim]",
                    "[dim]—[/dim]", "[dim]—[/dim]", "[dim]—[/dim]",
                    "[dim]—[/dim]",
                )
        else:  # pipeline or job with no task metadata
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


def _diff_instance_label(instance: Optional[str], photon: bool) -> str:
    """Format instance type + photon flag for the Before/After conf columns."""
    if instance is None:
        return "—"
    short = instance.replace("Standard_", "")
    photon_str = " [orange_red1]⚡[/orange_red1]" if photon else ""
    return f"{short}{photon_str}"


def _format_cost_delta(delta: float, has_before: bool) -> str:
    """Format the Δ Monthly column with arrow indicator, amount, and percentage.

    Args:
        delta: cost_after - cost_before
        has_before: True if there was a non-zero before cost (enables percentage)
    """
    if delta == 0.0:
        return "[dim]→ ±€0.00[/dim]"

    arrow = "↑" if delta > 0 else "↓"
    color = "red" if delta > 0 else "green"
    sign = "+" if delta > 0 else ""
    amount_str = f"[{color}]{arrow} {sign}€{delta:.2f}[/{color}]"
    return amount_str


if __name__ == "__main__":
    cli()
