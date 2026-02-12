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
        if calc.is_continuous(job_dict) or not calc.extract_cron(job_dict):
            continue
        if is_serverless_job(job):
            continue
        enabled_tasks = [t for t in job.tasks if not t.disabled]
        for task in enabled_tasks:
            prompts.append(("job", job_name, task.task_key, job_dict, f"{job_name} / {task.task_key}"))

    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc.is_continuous(pipeline_dict) or not calc.extract_cron(pipeline_dict):
            continue
        if is_serverless_pipeline(pipeline):
            continue
        prompts.append(("pipeline", pipeline_name, None, pipeline_dict, pipeline_name))

    if not prompts:
        return duration_overrides

    from dbcost.cron_parser import estimate_monthly_runs

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Found {len(prompts)} triggered task(s)[/bold cyan]\n"
        "Please provide duration estimates for each task.\n"
        f"Press Enter to use default ({default_duration} minutes)",
        border_style="cyan"
    ))
    console.print()

    for idx, (resource_type, resource_name, task_key, config, label) in enumerate(prompts, 1):
        cron = calc.extract_cron(config)
        runs_per_month = estimate_monthly_runs(cron)

        info_table = Table(show_header=False, box=None, padding=(0, 2))
        info_table.add_column("Field", style="cyan")
        info_table.add_column("Value", style="white")
        info_table.add_row("Task", label)
        info_table.add_row("Type", resource_type.title())
        info_table.add_row("Schedule", _truncate_cron(cron, max_len=40))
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
            cron = calc.extract_cron(job_dict)
            if cron:
                enabled_tasks = [t for t in job.tasks if not t.disabled]
                if not enabled_tasks:
                    table.add_row(job_name, "TRIGGERED", _truncate_cron(cron), "-", "-", "[dim]N/A[/dim]", "[dim]All disabled[/dim]")
                    continue
                for task in enabled_tasks:
                    duration = duration_overrides.get(("job", job_name, task.task_key), default_duration)
                    runtime = calc.calculate_from_config(job_dict, duration_per_run_minutes=duration)
                    table.add_row(
                        f"  {job_name} / {task.task_key}", "TRIGGERED", _truncate_cron(cron),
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
            cron = calc.extract_cron(pipeline_dict)
            if cron:
                duration = duration_overrides.get(("pipeline", pipeline_name, None), default_duration)
                runtime = calc.calculate_from_config(pipeline_dict, duration_per_run_minutes=duration)
                table.add_row(
                    pipeline_name, "TRIGGERED", _truncate_cron(cron),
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
            cron = calc.extract_cron(job_dict)
            if cron:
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
            cron = calc.extract_cron(pipeline_dict)
            if cron:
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
        cron = calc.extract_cron(resource_dict)
        if cron:
            from dbcost.cron_parser import estimate_monthly_runs
            runs = estimate_monthly_runs(cron)
            config_table.add_row("Schedule", cron)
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
        cron = calc.extract_cron(resource_dict)
        if cron:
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


if __name__ == "__main__":
    cli()
