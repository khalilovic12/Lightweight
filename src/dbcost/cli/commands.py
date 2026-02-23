"""CLI commands for dbcost."""

import sys
from pathlib import Path
from typing import Optional, Dict, Tuple, List, TYPE_CHECKING

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.prompt import Prompt

from dbcost.ingestion.bundle_reader import read_bundle
from dbcost.services.runtime import RuntimeCalculator
from dbcost.domain.exceptions import ValidationError, BundleFileNotFoundError
from dbcost.services.cost_engine import (
    ResourceCost, BreakdownResult,
    is_serverless_job, is_serverless_pipeline,
    calculate_breakdown,
)
from dbcost.cli.renderers import (
    console,
    format_schedule,
    _truncate_cron,
    render_jobs_cost_table,
    render_pipelines_cost_table,
    render_serverless_warning,
    render_cost_summary,
    render_diff_table,
)

if TYPE_CHECKING:
    from dbcost.services.pricing import PricingService
    from dbcost.services.duration_cache import DurationCache


# ─── CLI group ────────────────────────────────────────────────────────────────

@click.group()
@click.version_option(version="0.1.0")
def cli():
    """dbcost - Databricks Asset Bundle cost estimator.

    Analyze runtime duration and costs before deployment.
    """
    pass


# ─── breakdown command ────────────────────────────────────────────────────────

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
    """Calculate monthly cost breakdown for all workloads."""
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier

    try:
        console.print(f"\n[cyan]Loading bundle:[/cyan] {bundle}")
        resources = read_bundle(bundle)

        if not resources.jobs and not resources.pipelines and not resources.warehouses:
            console.print("[yellow]No resources found in bundle[/yellow]")
            sys.exit(0)

        pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
        pricing_service = PricingService(tier=pricing_tier)
        calc = RuntimeCalculator(safety_factor=safety_factor)

        duration_overrides = collect_duration_estimates(resources, calc, default_duration)

        if duration_overrides:
            from dbcost.services.duration_cache import DurationCache
            cache = DurationCache(bundle.parent / "dbcost_durations.json")
            for (resource_type, resource_name, task_key), duration in duration_overrides.items():
                cache.set(resource_type, resource_name, task_key, duration, source="breakdown")
            cache.save()

        result = calculate_breakdown(
            resources, calc, pricing_service,
            default_duration, duration_overrides,
        )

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
    except BundleFileNotFoundError as e:
        console.print(f"[red]File not found:[/red] {e}")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        import traceback
        console.print(traceback.format_exc())
        sys.exit(1)


# ─── diff command ─────────────────────────────────────────────────────────────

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
    help="Monthly runtime hours to apply to both sides — overrides cache and duration"
)
def diff(bundle: Path, target: str, tier: str, default_duration: float, monthly_hours: Optional[float]):
    """Show cost delta between deployed state and pending bundle changes."""
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier
    from dbcost.ingestion.plan_runner import refresh_bundle_plan, load_tf_plan_json
    from dbcost.ingestion.plan_parser import extract_cluster_changes, extract_resource_changes
    from dbcost.services.diff_engine import build_cost_diff, build_resource_hours_map
    from dbcost.services.duration_cache import DurationCache
    from dbcost.domain.exceptions import (
        TerraformNotFoundError, TerraformError,
        BundleCliNotFoundError, BundleRefreshError,
    )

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

        hours_map, task_durations, cache_dirty = build_resource_hours_map(
            resource_changes, cache, monthly_hours, default_duration,
            prompt_fn=_prompt_duration_for_diff,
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


# ─── Duration collection (interactive prompting) ──────────────────────────────

def collect_duration_estimates(
    resources,
    calc: RuntimeCalculator,
    default_duration: float
) -> Dict[Tuple[str, str, Optional[str]], float]:
    """Collect duration estimates via interactive prompts for triggered resources."""
    duration_overrides: Dict[Tuple[str, str, Optional[str]], float] = {}
    prompts = []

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
        schedule_label = format_schedule(config)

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


def _prompt_duration_for_diff(label: str, resource_type: str, schedule: str) -> float:
    """Interactive prompt for duration of a newly added triggered resource (used in diff)."""
    from dbcost.ingestion.schedule_parser import estimate_monthly_runs_cron
    runs = estimate_monthly_runs_cron(schedule) if "Every" not in schedule else None
    runs_display = f"~{runs} runs/month" if runs else schedule
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]New triggered {resource_type}:[/bold cyan] {label}\n"
        f"Schedule: {_truncate_cron(schedule, max_len=60)}  ({runs_display})\n"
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


if __name__ == "__main__":
    cli()
