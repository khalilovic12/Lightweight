"""CLI commands for dbcost."""

import sys
from pathlib import Path
from typing import Optional, Dict, Tuple, TYPE_CHECKING

import click
import yaml
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich.prompt import Prompt

from dbcost.validation import validate_databricks_bundle
from dbcost.parser import parse_bundle
from dbcost.runtime import RuntimeCalculator, DurationEstimateStore, SchedulingMode
from dbcost.exceptions import ValidationError

if TYPE_CHECKING:
    from dbcost.pricing import PricingService


console = Console()


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """dbcost - Databricks Asset Bundle cost estimator.

    Analyze runtime duration and costs before deployment.
    """
    pass


@cli.command()
@click.option(
    "--bundle",
    "-b",
    type=click.Path(exists=True, path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration",
    "-d",
    type=float,
    default=30.0,
    help="Default duration per run for triggered workloads in minutes (default: 30)"
)
@click.option(
    "--resource",
    "-r",
    type=str,
    help="Show detailed view for specific resource (e.g., 'daily_etl')"
)
@click.option(
    "--safety-factor",
    "-s",
    type=float,
    default=1.2,
    help="Safety factor for triggered workloads (default: 1.2 = 20% buffer)"
)
def estimate(
    bundle: Path,
    default_duration: float,
    resource: Optional[str],
    safety_factor: float
):
    """Estimate runtime duration for workloads in bundle.

    Uses a default duration estimate of 30 minutes per run for triggered workloads.

    Examples:

        # Analyze entire bundle (default 30min per run)
        dbcost estimate --bundle databricks.yml

        # Use custom default duration (45min per run)
        dbcost estimate --bundle databricks.yml --default-duration 45

        # Focus on specific resource
        dbcost estimate --bundle databricks.yml --resource daily_etl

        # Use custom safety factor
        dbcost estimate --bundle databricks.yml --safety-factor 1.5
    """
    try:
        # Load and validate bundle
        console.print(f"[cyan]Loading bundle:[/cyan] {bundle}")
        bundle_data = validate_databricks_bundle(bundle)
        resources = parse_bundle(bundle_data)

        # Initialize calculator
        calc = RuntimeCalculator(safety_factor=safety_factor)

        # Collect duration estimates interactively
        duration_overrides = collect_duration_estimates(resources, calc, default_duration)

        # Show specific resource or all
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


def collect_duration_estimates(
    resources,
    calc: RuntimeCalculator,
    default_duration: float
) -> Dict[Tuple[str, str], float]:
    """Collect duration estimates for triggered workloads via interactive prompts.

    Args:
        resources: Parsed bundle resources
        calc: RuntimeCalculator instance
        default_duration: Fallback duration for skipped prompts

    Returns:
        Dict mapping (resource_type, resource_name) -> duration_minutes
    """
    duration_overrides: Dict[Tuple[str, str], float] = {}
    triggered_workloads = []

    # Scan jobs for triggered workloads (exclude serverless)
    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if not calc._is_continuous(job_dict) and calc._extract_cron(job_dict):
            # Skip serverless jobs - cannot estimate cost
            is_serverless = (
                not job.tasks or
                all(not task.new_cluster and not task.job_cluster_key
                    and not task.existing_cluster_id for task in job.tasks)
            )
            if not is_serverless:
                triggered_workloads.append(("job", job_name, job_dict))

    # Scan pipelines for triggered workloads (exclude serverless)
    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if not calc._is_continuous(pipeline_dict) and calc._extract_cron(pipeline_dict):
            # Skip serverless pipelines - cannot estimate cost
            is_serverless = (
                getattr(pipeline, 'serverless', False) or
                pipeline.configuration.get("serverless", False) or
                (not pipeline.clusters or len(pipeline.clusters) == 0)
            )
            if not is_serverless:
                triggered_workloads.append(("pipeline", pipeline_name, pipeline_dict))

    # Early return if no triggered workloads
    if not triggered_workloads:
        return duration_overrides

    console.print()
    console.print(Panel.fit(
        f"[bold cyan]Found {len(triggered_workloads)} triggered workload(s)[/bold cyan]\n"
        "Please provide duration estimates for each workload.\n"
        f"Press Enter to use default ({default_duration} minutes)",
        border_style="cyan"
    ))
    console.print()

    # Prompt for each triggered workload
    from dbcost.cron_parser import estimate_monthly_runs

    for idx, (resource_type, resource_name, config) in enumerate(triggered_workloads, 1):
        cron = calc._extract_cron(config)
        runs_per_month = estimate_monthly_runs(cron)

        # Display resource info
        info_table = Table(show_header=False, box=None, padding=(0, 2))
        info_table.add_column("Field", style="cyan")
        info_table.add_column("Value", style="white")
        info_table.add_row("Resource", resource_name)
        info_table.add_row("Type", resource_type.title())
        info_table.add_row("Schedule", _truncate_cron(cron, max_len=40))
        info_table.add_row("Runs/month", f"~{runs_per_month}")

        console.print(Panel(
            info_table,
            title=f"[bold]Workload {idx}/{len(triggered_workloads)}[/bold]",
            border_style="blue"
        ))

        # Prompt for duration with validation
        while True:
            try:
                user_input = Prompt.ask(
                    "[cyan]Duration per run (minutes)[/cyan]",
                    default=str(default_duration),
                    show_default=True
                )

                # Parse and validate
                duration = float(user_input)
                if duration <= 0:
                    console.print("[red]Duration must be positive[/red]")
                    continue

                # Store override
                duration_overrides[(resource_type, resource_name)] = duration
                break

            except ValueError:
                console.print("[red]Please enter a valid number[/red]")
                continue
            except KeyboardInterrupt:
                console.print("\n[yellow]Using default duration for remaining workloads[/yellow]")
                return duration_overrides

        console.print()

    return duration_overrides


def show_all_resources(
    resources,
    calc: RuntimeCalculator,
    default_duration: float,
    safety_factor: float,
    duration_overrides: Dict[Tuple[str, str], float]
):
    """Show runtime duration summary for all resources."""

    console.print()
    console.print(Panel.fit(
        "[bold cyan]Runtime Duration Estimate[/bold cyan]\n"
        f"Default duration: {default_duration} min/run\n"
        f"Safety factor: {safety_factor}x",
        border_style="cyan"
    ))
    console.print()

    # Jobs table
    if resources.jobs:
        show_jobs_table(resources.jobs, calc, default_duration, duration_overrides)

    # Pipelines table
    if resources.pipelines:
        show_pipelines_table(resources.pipelines, calc, default_duration, duration_overrides)

    # Warehouses (always continuous)
    if resources.warehouses:
        show_warehouses_table(resources.warehouses)

    # Summary
    show_summary(resources, calc, default_duration, duration_overrides)


def show_jobs_table(
    jobs_dict,
    calc: RuntimeCalculator,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float]
):
    """Display jobs runtime table."""

    table = Table(
        title="💼 Jobs Runtime",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
    )

    table.add_column("Job Name", style="white", no_wrap=True)
    table.add_column("Mode", style="yellow")
    table.add_column("Schedule", style="dim")
    table.add_column("Runs/Month", justify="right", style="cyan")
    table.add_column("Duration/Run", justify="right", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="green bold")
    table.add_column("Status", style="dim")

    for job_name, job in jobs_dict.items():
        job_dict = job.model_dump()

        # Determine mode
        is_continuous = calc._is_continuous(job_dict)
        mode = "CONTINUOUS" if is_continuous else "TRIGGERED"

        if is_continuous:
            # Continuous job
            runtime = calc.calculate_continuous()
            table.add_row(
                job_name,
                mode,
                "-",
                "-",
                "-",
                f"{runtime.monthly_hours}h",
                "✓"
            )
        else:
            # Triggered job
            cron = calc._extract_cron(job_dict)
            if cron:
                # Use override if available, otherwise default
                duration = duration_overrides.get(("job", job_name), default_duration)

                runtime = calc.calculate_from_config(
                    job_dict,
                    duration_per_run_minutes=duration
                )

                table.add_row(
                    job_name,
                    mode,
                    _truncate_cron(cron),
                    str(runtime.runs_per_month),
                    f"{runtime.duration_per_run_minutes}min",
                    f"{runtime.monthly_hours}h",
                    "✓"
                )
            else:
                # No schedule (manual trigger only)
                table.add_row(
                    job_name,
                    "MANUAL",
                    "-",
                    "-",
                    "-",
                    "[dim]N/A[/dim]",
                    "[dim]Manual only[/dim]"
                )

    console.print(table)
    console.print()


def show_pipelines_table(
    pipelines_dict,
    calc: RuntimeCalculator,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float]
):
    """Display pipelines runtime table."""

    table = Table(
        title="🔄 DLT Pipelines Runtime",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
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

        # Determine mode
        is_continuous = calc._is_continuous(pipeline_dict)
        mode = "CONTINUOUS" if is_continuous else "TRIGGERED"

        if is_continuous:
            # Continuous pipeline
            runtime = calc.calculate_continuous()
            table.add_row(
                pipeline_name,
                mode,
                "-",
                "-",
                "-",
                f"{runtime.monthly_hours}h",
                "✓"
            )
        else:
            # Triggered pipeline
            cron = calc._extract_cron(pipeline_dict)
            if cron:
                # Use override if available, otherwise default
                duration = duration_overrides.get(("pipeline", pipeline_name), default_duration)

                runtime = calc.calculate_from_config(
                    pipeline_dict,
                    duration_per_run_minutes=duration
                )

                table.add_row(
                    pipeline_name,
                    mode,
                    _truncate_cron(cron),
                    str(runtime.runs_per_month),
                    f"{runtime.duration_per_run_minutes}min",
                    f"{runtime.monthly_hours}h",
                    "✓"
                )
            else:
                # No trigger (manual only)
                table.add_row(
                    pipeline_name,
                    "MANUAL",
                    "-",
                    "-",
                    "-",
                    "[dim]N/A[/dim]",
                    "[dim]Manual only[/dim]"
                )

    console.print(table)
    console.print()


def show_warehouses_table(warehouses_dict):
    """Display SQL warehouses runtime table."""

    table = Table(
        title="💻 SQL Warehouses Runtime",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
    )

    table.add_column("Warehouse Name", style="white", no_wrap=True)
    table.add_column("Type", style="yellow")
    table.add_column("Size", style="cyan")
    table.add_column("Serverless", style="magenta")
    table.add_column("Monthly Hours", justify="right", style="green bold")
    table.add_column("Status", style="dim")

    for wh_name, warehouse in warehouses_dict.items():
        # Warehouses are always-on (autostop doesn't affect monthly estimate)
        # Conservative assumption: treat as continuous
        serverless = "Yes" if warehouse.enable_serverless_compute else "No"

        table.add_row(
            wh_name,
            "CONTINUOUS",
            warehouse.cluster_size,
            serverless,
            "730h",
            "✓"
        )

    console.print(table)
    console.print()


def show_summary(
    resources,
    calc: RuntimeCalculator,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float]
):
    """Show summary statistics."""

    total_hours = 0

    # Count jobs
    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if calc._is_continuous(job_dict):
            total_hours += 730
        else:
            cron = calc._extract_cron(job_dict)
            if cron:
                # Use override if available
                duration = duration_overrides.get(("job", job_name), default_duration)
                runtime = calc.calculate_from_config(job_dict, duration)
                total_hours += runtime.monthly_hours

    # Count pipelines
    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc._is_continuous(pipeline_dict):
            total_hours += 730
        else:
            cron = calc._extract_cron(pipeline_dict)
            if cron:
                # Use override if available
                duration = duration_overrides.get(("pipeline", pipeline_name), default_duration)
                runtime = calc.calculate_from_config(pipeline_dict, duration)
                total_hours += runtime.monthly_hours

    # Warehouses
    total_hours += len(resources.warehouses) * 730

    # Display summary
    summary_text = Text()
    summary_text.append("Total Monthly Runtime: ", style="cyan")
    summary_text.append(f"{total_hours:.1f} hours", style="green bold")

    console.print(Panel(summary_text, border_style="cyan", title="Summary"))
    console.print()


def show_resource_detail(
    resource_name: str,
    resources,
    calc: RuntimeCalculator,
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float]
):
    """Show detailed view for a specific resource."""

    # Find resource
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
                console.print(f"  • {name}")
        sys.exit(1)

    # Build detail panel
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]{resource_name}[/bold cyan]\n"
        f"Type: {resource_type.title()}",
        border_style="cyan"
    ))
    console.print()

    # Show configuration
    config_table = Table(show_header=False, box=None, padding=(0, 2))
    config_table.add_column("Field", style="cyan")
    config_table.add_column("Value", style="white")

    resource_dict = resource_obj.model_dump()

    # Determine mode
    is_continuous = calc._is_continuous(resource_dict)
    mode = "CONTINUOUS" if is_continuous else "TRIGGERED"

    config_table.add_row("Mode", mode)

    if not is_continuous:
        cron = calc._extract_cron(resource_dict)
        if cron:
            from dbcost.cron_parser import estimate_monthly_runs
            runs = estimate_monthly_runs(cron)
            config_table.add_row("Schedule", cron)
            config_table.add_row("Runs per month", f"~{runs}")

    console.print(Panel(config_table, title="📋 Configuration", border_style="blue"))
    console.print()

    # Show runtime calculation
    calc_table = Table(show_header=False, box=None, padding=(0, 2))
    calc_table.add_column("Component", style="cyan")
    calc_table.add_column("Value", style="white")

    if is_continuous:
        runtime = calc.calculate_continuous()
        calc_table.add_row("Monthly Hours", f"{runtime.monthly_hours}h")
        calc_table.add_row("Type", "Always-on workload")
        console.print(Panel(calc_table, title="💰 Runtime Calculation", border_style="green"))
    else:
        cron = calc._extract_cron(resource_dict)
        if cron:
            # Use override if available
            if resource_type == "job":
                duration = duration_overrides.get(("job", resource_name), default_duration)
            elif resource_type == "pipeline":
                duration = duration_overrides.get(("pipeline", resource_name), default_duration)
            else:
                duration = default_duration

            runtime = calc.calculate_from_config(resource_dict, duration)
            calc_table.add_row("Duration per run", f"{runtime.duration_per_run_minutes} minutes")
            calc_table.add_row("Runs per month", str(runtime.runs_per_month))
            calc_table.add_row("Safety factor", f"{runtime.safety_factor}x")
            calc_table.add_row("Monthly Hours", f"[green bold]{runtime.monthly_hours}h[/green bold]")

            # Show calculation
            console.print(Panel(calc_table, title="💰 Runtime Calculation", border_style="green"))
            console.print()

            # Show formula
            formula = (
                f"({runtime.duration_per_run_minutes} min / 60) × "
                f"{runtime.runs_per_month} runs × "
                f"{runtime.safety_factor} safety = "
                f"[green bold]{runtime.monthly_hours}h[/green bold]"
            )
            console.print(Panel(formula, title="Formula", border_style="dim"))
        else:
            calc_table.add_row("Type", "Manual trigger only")
            console.print(Panel(calc_table, title="💰 Runtime Calculation", border_style="dim"))

    console.print()


def _truncate_cron(cron: str, max_len: int = 20) -> str:
    """Truncate cron expression for display."""
    if len(cron) <= max_len:
        return cron
    return cron[:max_len-3] + "..."


@cli.command()
@click.option(
    "--bundle",
    "-b",
    type=click.Path(exists=True, path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration",
    "-d",
    type=float,
    default=30.0,
    help="Default duration per run for triggered workloads in minutes (default: 30)"
)
@click.option(
    "--safety-factor",
    "-s",
    type=float,
    default=1.2,
    help="Safety factor for runtime variance (default: 1.2)"
)
@click.option(
    "--tier",
    "-t",
    type=click.Choice(["standard", "premium"], case_sensitive=False),
    default="premium",
    help="Databricks pricing tier (default: premium)"
)
@click.option(
    "--pricing-model",
    "-p",
    type=click.Choice(["pay_as_you_go", "1_year_reserved", "3_year_reserved", "spot"], case_sensitive=False),
    default="pay_as_you_go",
    help="VM pricing model (default: pay_as_you_go)"
)
def breakdown(bundle, default_duration, safety_factor, tier, pricing_model):
    """Calculate monthly cost breakdown for all workloads.

    Analyzes databricks.yml and calculates detailed cost estimates
    for jobs, pipelines, and warehouses using current Azure pricing.
    """
    from dbcost.pricing import PricingService, Tier

    try:
        # Load and validate bundle
        console.print(f"\n[cyan]Loading bundle:[/cyan] {bundle}")
        bundle_config = validate_databricks_bundle(bundle)

        # Parse bundle
        resources = parse_bundle(bundle_config)

        if not resources.jobs and not resources.pipelines and not resources.warehouses:
            console.print("[yellow]No resources found in bundle[/yellow]")
            sys.exit(0)

        # Initialize pricing service
        pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
        pricing_service = PricingService(tier=pricing_tier)

        # Initialize runtime calculator
        calc = RuntimeCalculator(safety_factor=safety_factor)

        # Collect duration estimates for triggered workloads
        duration_overrides = collect_duration_estimates(resources, calc, default_duration)

        console.print()
        console.print(Panel.fit(
            f"[bold cyan]Monthly Cost Breakdown[/bold cyan]\n"
            f"Tier: {tier.upper()}\n"
            f"Pricing Model: {pricing_model.replace('_', ' ').title()}\n"
            f"Safety Factor: {safety_factor}x",
            border_style="cyan"
        ))
        console.print()

        # Calculate costs for each resource type
        total_cost = 0.0

        # Jobs
        if resources.jobs:
            jobs_cost = calculate_jobs_cost(
                resources.jobs, calc, pricing_service,
                default_duration, duration_overrides, pricing_model
            )
            total_cost += jobs_cost

        # Pipelines
        if resources.pipelines:
            pipelines_cost = calculate_pipelines_cost(
                resources.pipelines, calc, pricing_service,
                default_duration, duration_overrides, pricing_model
            )
            total_cost += pipelines_cost

        # Warehouses
        if resources.warehouses:
            warehouses_cost = calculate_warehouses_cost(
                resources.warehouses, pricing_service
            )
            total_cost += warehouses_cost

        # Show total summary
        show_cost_summary(total_cost)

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


def _resolve_task_cluster(task, job_clusters):
    """Resolve cluster configuration for a task.

    Resolution order:
    1. task.new_cluster (inline definition)
    2. task.job_cluster_key → lookup in job_clusters
    3. task.existing_cluster_id → return None with 'existing' flag
    4. task.warehouse_id → return None with 'warehouse' flag

    Args:
        task: TaskConfig instance
        job_clusters: List of JobCluster instances

    Returns:
        Tuple of (ClusterConfig or None, status_flag)
        status_flag: None (resolved), 'existing' (existing_cluster_id), 'warehouse' (warehouse_id), 'invalid' (bad reference)
    """
    # Priority 1: Inline cluster
    if task.new_cluster:
        return (task.new_cluster, None)

    # Priority 2: Job cluster reference
    if task.job_cluster_key:
        for job_cluster in job_clusters:
            if job_cluster.job_cluster_key == task.job_cluster_key:
                return (job_cluster.new_cluster, None)
        # Key not found - validation error
        return (None, 'invalid')

    # Priority 3: Existing cluster - skip with warning
    if task.existing_cluster_id:
        return (None, 'existing')

    # Priority 4: Warehouse - handled separately
    if task.warehouse_id:
        return (None, 'warehouse')

    return (None, None)


def calculate_jobs_cost(
    jobs_dict,
    calc: RuntimeCalculator,
    pricing_service: "PricingService",
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float],
    pricing_model: str
):
    """Calculate costs for all jobs."""

    table = Table(
        title="💼 Jobs Cost Breakdown",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
    )

    table.add_column("Job Name", style="white", no_wrap=True)
    table.add_column("Instance", style="dim")
    table.add_column("Workers", justify="right", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="cyan")
    table.add_column("VM Cost", justify="right", style="yellow")
    table.add_column("DBU Cost", justify="right", style="magenta")
    table.add_column("Total Cost", justify="right", style="green bold")

    total_cost = 0.0
    serverless_jobs = []  # Track serverless jobs for warning

    for job_name, job in jobs_dict.items():
        job_dict = job.model_dump()

        # Calculate monthly hours
        is_continuous = calc._is_continuous(job_dict)
        if is_continuous:
            monthly_hours = 730.0
        else:
            cron = calc._extract_cron(job_dict)
            if cron:
                duration = duration_overrides.get(("job", job_name), default_duration)
                runtime = calc.calculate_from_config(job_dict, duration)
                monthly_hours = runtime.monthly_hours
            else:
                continue  # Skip manual jobs

        # Check if job is serverless (no cluster config at all)
        is_serverless = (
            not job.tasks or
            all(not task.new_cluster and not task.job_cluster_key and not task.existing_cluster_id for task in job.tasks)
        )

        if is_serverless:
            # Serverless job - cannot estimate DBU consumption
            serverless_jobs.append(job_name)
            table.add_row(
                job_name,
                "Serverless",
                "N/A",
                f"{monthly_hours:.1f}h",
                "[yellow]N/A[/yellow]",
                "[yellow]N/A[/yellow]",
                "[yellow]⚠ Cannot estimate[/yellow]"
            )
            continue

        # Filter out disabled tasks
        enabled_tasks = [task for task in job.tasks if not task.disabled]
        if not enabled_tasks:
            # All tasks disabled - skip job with message
            table.add_row(
                job_name,
                "All Disabled",
                "N/A",
                "0h",
                "€0.00",
                "€0.00",
                "[dim]All tasks disabled[/dim]"
            )
            continue

        # Resolve cluster configuration from task
        cluster_config = None
        task_with_cluster = None
        cluster_source = None

        # Try to resolve cluster from first enabled task
        for task in enabled_tasks:
            cluster_config, status = _resolve_task_cluster(task, job.job_clusters)

            if cluster_config:
                task_with_cluster = task
                # Determine cluster source for display
                if task.new_cluster:
                    cluster_source = "inline"
                elif task.job_cluster_key:
                    cluster_source = f"job_cluster:{task.job_cluster_key}"
                break

            # Handle special cases with appropriate messages
            if status == 'existing':
                table.add_row(
                    job_name,
                    "Existing Cluster",
                    "N/A",
                    f"{monthly_hours:.1f}h",
                    "[yellow]Skipped[/yellow]",
                    "[yellow]Skipped[/yellow]",
                    f"[yellow]Uses existing cluster:\n{task.existing_cluster_id}[/yellow]"
                )
                break

            if status == 'invalid':
                table.add_row(
                    job_name,
                    "Error",
                    "N/A",
                    f"{monthly_hours:.1f}h",
                    "[red]Error[/red]",
                    "[red]Error[/red]",
                    f"[red]Invalid job_cluster_key:\n{task.job_cluster_key}[/red]"
                )
                break

            if status == 'warehouse':
                # Warehouse-based task - no cluster cost
                # (Warehouse costs handled separately if warehouse is defined in bundle)
                continue

        if not cluster_config:
            # No resolvable cluster found - skip job
            continue

        # Extract cluster details
        instance_name = cluster_config.node_type_id

        # Handle autoscaling (use average of min and max workers)
        if cluster_config.autoscale:
            min_w = cluster_config.autoscale.min_workers or 1
            max_w = cluster_config.autoscale.max_workers or 1
            num_workers = (min_w + max_w) / 2
        elif cluster_config.num_workers:
            num_workers = cluster_config.num_workers
        else:
            num_workers = 0

        # Check for Photon (prefer cluster-level flag)
        photon_enabled = cluster_config.enable_photon
        if not photon_enabled:
            # Fallback: check spark_conf
            spark_conf = getattr(cluster_config, 'spark_conf', None)
            if spark_conf:
                photon_enabled = any(
                    "photon" in str(v).lower()
                    for v in spark_conf.values()
                )

        # Extract driver node type (may differ from worker node type)
        driver_node_type = getattr(cluster_config, 'driver_node_type_id', None)

        try:
            # Calculate cost
            cost = pricing_service.calculate_cluster_cost(
                instance_name=instance_name,
                num_workers=num_workers,
                workload_type="jobs",
                photon=photon_enabled,
                monthly_hours=monthly_hours,
                pricing_model=pricing_model,
                driver_node_type=driver_node_type
            )

            table.add_row(
                job_name,
                instance_name,
                str(num_workers),
                f"{monthly_hours:.1f}h",
                f"€{cost['vm_cost']:.2f}",
                f"€{cost['dbu_cost']:.2f}",
                f"€{cost['total_cost']:.2f}"
            )

            total_cost += cost['total_cost']

        except (ValueError, KeyError) as e:
            table.add_row(
                job_name,
                instance_name or "N/A",
                str(num_workers),
                f"{monthly_hours:.1f}h",
                "[red]Error[/red]",
                "[red]Error[/red]",
                f"[red]{str(e)[:30]}...[/red]"
            )

    console.print(table)
    console.print(f"\n[bold]Jobs Total: €{total_cost:.2f}/month[/bold]\n")

    # Show serverless warning if any serverless jobs were found
    if serverless_jobs:
        console.print(Panel.fit(
            f"[yellow bold]⚠ Serverless Workload Detected[/yellow bold]\n\n"
            f"The following job(s) use serverless compute:\n"
            f"  • " + "\n  • ".join(serverless_jobs) + "\n\n"
            f"[dim]Cost estimation is not available for serverless workloads as DBU consumption\n"
            f"cannot be predicted without runtime metrics.[/dim]\n\n"
            f"[cyan bold]📊 Recommendation:[/cyan bold]\n"
            f"Deploy a [bold]serverless budget policy[/bold] to monitor and control costs for these workloads.\n"
            f"See: https://learn.microsoft.com/en-us/azure/databricks/admin/usage/budget-policies",
            border_style="yellow"
        ))
        console.print()

    return total_cost


def calculate_pipelines_cost(
    pipelines_dict,
    calc: RuntimeCalculator,
    pricing_service: "PricingService",
    default_duration: float,
    duration_overrides: Dict[Tuple[str, str], float],
    pricing_model: str
):
    """Calculate costs for all pipelines."""
    from dbcost.pricing import DLTEdition

    table = Table(
        title="🔄 DLT Pipelines Cost Breakdown",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
    )

    table.add_column("Pipeline Name", style="white", no_wrap=True)
    table.add_column("Config", style="dim")
    table.add_column("Edition", justify="center", style="cyan")
    table.add_column("Monthly Hours", justify="right", style="cyan")
    table.add_column("VM Cost", justify="right", style="yellow")
    table.add_column("DBU Cost", justify="right", style="magenta")
    table.add_column("Total Cost", justify="right", style="green bold")

    total_cost = 0.0
    serverless_pipelines = []  # Track serverless pipelines for warning

    for pipeline_name, pipeline in pipelines_dict.items():
        pipeline_dict = pipeline.model_dump()

        # Calculate monthly hours
        is_continuous = calc._is_continuous(pipeline_dict)
        if is_continuous:
            monthly_hours = 730.0
        else:
            cron = calc._extract_cron(pipeline_dict)
            if cron:
                duration = duration_overrides.get(("pipeline", pipeline_name), default_duration)
                runtime = calc.calculate_from_config(pipeline_dict, duration)
                monthly_hours = runtime.monthly_hours
            else:
                continue  # Skip manual pipelines

        # Check if serverless (Databricks Serverless for DLT)
        # Serverless is indicated by: serverless=True flag OR empty clusters list
        is_serverless = (
            getattr(pipeline, 'serverless', False) or
            pipeline.configuration.get("serverless", False) or
            (not pipeline.clusters or len(pipeline.clusters) == 0)
        )

        if is_serverless:
            # Cannot estimate Databricks Serverless
            serverless_pipelines.append(pipeline_name)
            table.add_row(
                pipeline_name,
                "Serverless",
                "N/A",
                f"{monthly_hours:.1f}h",
                "[yellow]N/A[/yellow]",
                "[yellow]N/A[/yellow]",
                "[yellow]⚠ Cannot estimate[/yellow]"
            )
            continue

        # Get cluster configuration
        cluster = pipeline.clusters[0]

        # Handle autoscaling (use average of min and max workers)
        if cluster.autoscale:
            min_w = cluster.autoscale.min_workers or 1
            max_w = cluster.autoscale.max_workers or 1
            num_workers = (min_w + max_w) / 2
        elif cluster.num_workers:
            num_workers = cluster.num_workers
        else:
            num_workers = 0

        # Check for Photon (cluster-level preferred, fallback to configuration, then pipeline-level)
        photon_enabled = False

        # Priority 1: Cluster-level enable_photon
        if hasattr(cluster, 'enable_photon'):
            photon_enabled = cluster.enable_photon

        # Priority 2: Configuration dict
        if not photon_enabled:
            photon_enabled = (
                pipeline.configuration.get('enable_photon', False) or
                pipeline.configuration.get('photon_enabled', False)
            )

        # Priority 3: Pipeline-level Photon field (for extra fields allowed by model)
        if not photon_enabled:
            photon_value = getattr(pipeline, 'Photon', None) or getattr(pipeline, 'photon', None)
            if photon_value is not None:
                # Handle boolean or string values
                photon_enabled = str(photon_value).lower() in ['true', '1', 'yes']

        # Check for spot instances (azure_attributes.availability)
        pricing_model_override = pricing_model  # Use global default
        if hasattr(cluster, 'azure_attributes') and cluster.azure_attributes:
            availability = getattr(cluster.azure_attributes, 'availability', None)
            if availability and 'SPOT' in str(availability).upper():
                pricing_model_override = 'spot'

        # DLT edition - check configuration, default to Pro
        edition_str = pipeline.configuration.get('edition', 'pro').lower()
        if edition_str == 'core':
            edition = DLTEdition.CORE
        elif edition_str == 'advanced':
            edition = DLTEdition.ADVANCED
        else:
            edition = DLTEdition.PRO

        try:
            # DLT pricing logic:
            # Step 1: Get VM type's DBU count from pricing data
            instance_name = cluster.node_type_id
            driver_node_type = getattr(cluster, 'driver_node_type_id', None)

            # Step 2: Calculate DBU/hour consumption with separate driver handling
            # Formula:
            # - Without Photon: DBU/hour = driver_dbu + worker_dbu × avg_workers (or worker_dbu × avg_workers × 2 for photon)
            # - With Photon: DBU/hour = driver_dbu + worker_dbu × avg_workers × 2
            if driver_node_type and driver_node_type != instance_name:
                # Different driver type - calculate separately
                driver_instance = pricing_service.get_instance_pricing(driver_node_type)
                driver_dbu_count = driver_instance.get("dbu_count")
                worker_instance = pricing_service.get_instance_pricing(instance_name)
                worker_dbu_count = worker_instance.get("dbu_count")

                if driver_dbu_count is None or worker_dbu_count is None:
                    raise ValueError(f"DBU count not found for driver {driver_node_type} or worker {instance_name}")

                if photon_enabled:
                    dbu_hourly = driver_dbu_count + (worker_dbu_count * num_workers * 2)
                else:
                    dbu_hourly = driver_dbu_count + (worker_dbu_count * num_workers)
            else:
                # Same driver and worker type (existing logic)
                instance_pricing = pricing_service.get_instance_pricing(instance_name)
                dbu_count = instance_pricing.get("dbu_count")

                if dbu_count is None:
                    raise ValueError(f"DBU count not found for instance {instance_name}")

                if photon_enabled:
                    dbu_hourly = dbu_count * (num_workers * 2 + 1)
                else:
                    dbu_hourly = dbu_count * (num_workers + 1)

            # Step 3: Get DLT edition rate
            dlt_rate = pricing_service.get_dlt_rate(edition, photon=False)

            # Step 4: Calculate monthly cost (DLT is DBU-only, no VM cost)
            vm_cost_monthly = 0.0
            dbu_cost_monthly = dbu_hourly * dlt_rate * monthly_hours
            total_monthly = dbu_cost_monthly

            photon_indicator = " (Photon)" if photon_enabled else ""
            table.add_row(
                pipeline_name,
                f"{num_workers}w{photon_indicator}",
                f"{edition.value.capitalize()}",
                f"{monthly_hours:.1f}h",
                f"€{vm_cost_monthly:.2f}",
                f"€{dbu_cost_monthly:.2f}",
                f"€{total_monthly:.2f}"
            )

            total_cost += total_monthly

        except (ValueError, KeyError) as e:
            table.add_row(
                pipeline_name,
                f"{num_workers}w",
                "Error",
                f"{monthly_hours:.1f}h",
                "[red]Error[/red]",
                "[red]Error[/red]",
                f"[red]{str(e)[:30]}...[/red]"
            )

    console.print(table)
    console.print(f"\n[bold]Pipelines Total: €{total_cost:.2f}/month[/bold]\n")

    # Show serverless warning if any serverless pipelines were found
    if serverless_pipelines:
        console.print(Panel.fit(
            f"[yellow bold]⚠ Serverless Workload Detected[/yellow bold]\n\n"
            f"The following pipeline(s) use serverless compute:\n"
            f"  • " + "\n  • ".join(serverless_pipelines) + "\n\n"
            f"[dim]Cost estimation is not available for serverless workloads as DBU consumption\n"
            f"cannot be predicted without runtime metrics.[/dim]\n\n"
            f"[cyan bold]📊 Recommendation:[/cyan bold]\n"
            f"Deploy a [bold]serverless budget policy[/bold] to monitor and control costs for these workloads.\n"
            f"See: https://learn.microsoft.com/en-us/azure/databricks/admin/usage/budget-policies",
            border_style="yellow"
        ))
        console.print()

    return total_cost


def calculate_warehouses_cost(warehouses_dict, pricing_service: "PricingService"):
    """Calculate costs for all warehouses."""

    table = Table(
        title="💻 SQL Warehouses Cost Breakdown",
        show_header=True,
        header_style="bold cyan",
        border_style="blue"
    )

    table.add_column("Warehouse Name", style="white", no_wrap=True)
    table.add_column("Size", style="cyan")
    table.add_column("Type", style="yellow")
    table.add_column("Monthly Hours", justify="right", style="cyan")
    table.add_column("VM Cost", justify="right", style="yellow")
    table.add_column("DBU Cost", justify="right", style="magenta")
    table.add_column("Total Cost", justify="right", style="green bold")

    total_cost = 0.0

    for wh_name, warehouse in warehouses_dict.items():
        serverless = warehouse.enable_serverless_compute
        cluster_size = warehouse.cluster_size

        # Warehouses assumed to run continuously (730h/month)
        monthly_hours = 730.0

        try:
            cost = pricing_service.calculate_warehouse_cost(
                cluster_size=cluster_size,
                serverless=serverless,
                monthly_hours=monthly_hours
            )

            wh_type = "Serverless" if serverless else "Classic"

            table.add_row(
                wh_name,
                cluster_size,
                wh_type,
                f"{monthly_hours:.1f}h",
                f"€{cost['vm_cost']:.2f}",
                f"€{cost['dbu_cost']:.2f}",
                f"€{cost['total_cost']:.2f}"
            )

            total_cost += cost['total_cost']

        except Exception as e:
            table.add_row(
                wh_name,
                cluster_size,
                "Error",
                f"{monthly_hours:.1f}h",
                "[red]Error[/red]",
                "[red]Error[/red]",
                f"[red]{str(e)[:30]}...[/red]"
            )

    console.print(table)
    console.print(f"\n[bold]Warehouses Total: €{total_cost:.2f}/month[/bold]\n")

    return total_cost


def show_cost_summary(total_cost: float):
    """Show final cost summary."""

    # Calculate with VAT (20% for France)
    vat_rate = 0.20
    total_with_vat = total_cost * (1 + vat_rate)

    summary_table = Table(
        title="📊 Total Monthly Cost Summary",
        show_header=False,
        box=None,
        padding=(0, 2),
        border_style="green"
    )

    summary_table.add_column("Description", style="cyan")
    summary_table.add_column("Amount", style="green bold", justify="right")

    summary_table.add_row("Subtotal (HT)", f"€{total_cost:.2f}")
    summary_table.add_row("VAT (20%)", f"€{total_cost * vat_rate:.2f}")
    summary_table.add_row("[bold]Total (TTC)[/bold]", f"[bold]€{total_with_vat:.2f}[/bold]")

    console.print(Panel(summary_table, border_style="green"))
    console.print()


if __name__ == "__main__":
    cli()
