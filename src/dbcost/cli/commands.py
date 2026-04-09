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
    _format_workers,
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

from dbcost.cli.banner import BannerGroup


@click.group(cls=BannerGroup, invoke_without_command=True)
@click.version_option(version="0.1.0")
@click.pass_context
def cli(ctx: click.Context) -> None:
    """dbcost - Databricks Asset Bundle cost estimator.

    Analyze runtime duration and costs before deployment.

    Most commands accept --bundle / -b <path> (default: databricks.yml).
    Run 'dbcost COMMAND --help' for per-command options.
    """
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


# ─── breakdown command ────────────────────────────────────────────────────────

@cli.command()
@click.option(
    "--bundle", "-b",
    type=click.Path(path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration", "-d",
    type=float, default=30.0,
    help="Default duration per run for triggered workloads in minutes (default: 30)"
)
@click.option(
    "--output",
    default="table", show_default=True,
    type=click.Choice(["table", "json"], case_sensitive=False),
    help="Output format"
)
def breakdown(bundle, default_duration, output):
    """Calculate monthly cost breakdown for all workloads."""
    import json as _json
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier
    from dbcost.services.output_serializer import build_envelope, serialize_breakdown_result

    if not bundle.exists():
        if output == "json":
            print(_json.dumps(build_envelope(
                "breakdown", bundle, passed=False,
                error=f"Bundle file not found: {bundle}",
            ), indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. dbcost breakdown --bundle path/to/databricks.yml[/dim]")
        sys.exit(1)

    try:
        if output != "json":
            console.print(f"\n[cyan]Loading bundle:[/cyan] {bundle}")
        resources = read_bundle(bundle)

        if not resources.jobs and not resources.pipelines and not resources.warehouses:
            if output == "json":
                print(_json.dumps(build_envelope(
                    "breakdown", bundle, passed=True,
                    result={"total_cost_excl_vat": 0, "total_cost_incl_vat": 0,
                            "jobs_total": 0, "pipelines_total": 0, "warehouses_total": 0,
                            "resources": [], "serverless_jobs": [], "serverless_pipelines": []},
                ), indent=2))
            else:
                console.print("[yellow]No resources found in bundle[/yellow]")
            sys.exit(0)

        pricing_service = PricingService(tier=Tier.PREMIUM)
        calc = RuntimeCalculator(safety_factor=1.2)

        if output == "json":
            # In JSON mode: no interactive prompts — require a durations cache file
            from dbcost.services.duration_cache import DurationCache
            cache_path = bundle.parent / ".dbcost" / "durations.json"
            if not cache_path.exists() and _has_triggered_tasks(resources, calc):
                print(_json.dumps(build_envelope(
                    "breakdown", bundle, passed=False,
                    error=(
                        f"No cached duration file found at {cache_path}. "
                        "Run 'dbcost breakdown' interactively first to populate it, "
                        "then re-run with --output json."
                    ),
                ), indent=2))
                sys.exit(1)
            duration_overrides: dict = {}
            if cache_path.exists():
                cache = DurationCache(cache_path)
                duration_overrides = _overrides_from_cache(resources, calc, cache)
        else:
            duration_overrides = collect_duration_estimates(resources, calc, default_duration)
            if duration_overrides:
                from dbcost.services.duration_cache import DurationCache
                cache = DurationCache(bundle.parent / ".dbcost" / "durations.json")
                for (resource_type, resource_name, task_key), duration in duration_overrides.items():
                    cache.set(resource_type, resource_name, task_key, duration)
                cache.save()

        result = calculate_breakdown(
            resources, calc, pricing_service,
            default_duration, duration_overrides,
        )

        if output == "json":
            print(_json.dumps(build_envelope(
                "breakdown", bundle, passed=True,
                result=serialize_breakdown_result(result),
            ), indent=2))
        else:
            console.print()
            console.print(Panel.fit(
                f"[bold cyan]Monthly Cost Breakdown[/bold cyan]\n"
                f"Pricing Model: Azure Pay As You Go — Premium tier",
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
        if output == "json":
            print(_json.dumps(build_envelope(
                "breakdown", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red]Validation error:[/red] {e}")
        sys.exit(1)
    except BundleFileNotFoundError as e:
        if output == "json":
            print(_json.dumps(build_envelope(
                "breakdown", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red]File not found:[/red] {e}")
        sys.exit(1)
    except Exception as e:
        if output == "json":
            print(_json.dumps(build_envelope(
                "breakdown", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red]Error:[/red] {e}")
            import traceback
            console.print(traceback.format_exc())
        sys.exit(1)


# ─── diff command ─────────────────────────────────────────────────────────────

@cli.command()
@click.option(
    "--bundle", "-b",
    type=click.Path(path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--default-duration", "-d",
    default=30.0, type=float, show_default=True,
    help="Default duration per run in minutes, used when a task has no cached estimate"
)
@click.option(
    "--output",
    default="table", show_default=True,
    type=click.Choice(["table", "json"], case_sensitive=False),
    help="Output format"
)
def diff(bundle: Path, default_duration: float, output: str):
    """Show cost delta between deployed state and pending bundle changes."""
    import json as _json
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier
    from dbcost.ingestion.plan_runner import refresh_bundle_plan, load_tf_plan_json
    from dbcost.ingestion.plan_parser import extract_cluster_changes, extract_resource_changes
    from dbcost.services.diff_engine import build_cost_diff, build_resource_hours_map
    from dbcost.services.duration_cache import DurationCache
    from dbcost.services.output_serializer import build_envelope, serialize_diff_result
    from dbcost.domain.exceptions import (
        TerraformNotFoundError, TerraformError,
        BundleCliNotFoundError, BundleRefreshError,
    )

    if not bundle.exists():
        if output == "json":
            print(_json.dumps(build_envelope(
                "diff", bundle, passed=False,
                error=f"Bundle file not found: {bundle}",
            ), indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. dbcost diff --bundle path/to/databricks.yml[/dim]")
        sys.exit(1)

    bundle_root = bundle.parent

    try:
        refresh_bundle_plan(bundle_root=bundle_root)
        tf_plan = load_tf_plan_json(bundle_root=bundle_root)

        cluster_changes = extract_cluster_changes(tf_plan)

        if not cluster_changes:
            if output == "json":
                print(_json.dumps(build_envelope(
                    "diff", bundle, passed=True,
                    result={"cost_before": 0, "cost_after": 0, "delta": 0, "resources": []},
                ), indent=2))
            else:
                console.print("[green]No cluster changes detected — costs are unchanged.[/green]\n")
            return

        resource_changes = extract_resource_changes(tf_plan)
        _patch_continuous_from_yaml(resource_changes, bundle)
        cache_path = bundle_root / ".dbcost" / "durations.json"
        cache = DurationCache(cache_path)

        # Detect instance/worker changes and re-prompt user to update cached durations
        # before the hours map is computed — so revised durations feed into cost calc.
        changed_resources = _detect_cluster_config_changes(cluster_changes)
        prompt_fn = _prompt_duration_for_diff if output != "json" else None
        reprompt_dirty = _reprompt_changed_resources(
            changed_resource_names=changed_resources,
            cluster_changes=cluster_changes,
            resource_changes=resource_changes,
            cache=cache,
            prompt_fn=prompt_fn,
        )

        if output == "json":
            hours_map, task_durations, cache_dirty = build_resource_hours_map(
                resource_changes, cache, None, default_duration,
                prompt_fn=None,
            )
        else:
            hours_map, task_durations, cache_dirty = build_resource_hours_map(
                resource_changes, cache, None, default_duration,
                prompt_fn=_prompt_duration_for_diff,
            )

        if reprompt_dirty or cache_dirty:
            cache.save()

        pricing_service = PricingService(tier=Tier.PREMIUM)
        diffs = build_cost_diff(
            cluster_changes, pricing_service, Tier.PREMIUM,
            resource_hours=hours_map,
        )

        if not diffs:
            if output == "json":
                print(_json.dumps(build_envelope(
                    "diff", bundle, passed=True,
                    result={"cost_before": 0, "cost_after": 0, "delta": 0, "resources": []},
                ), indent=2))
            else:
                console.print("[yellow]No cost differences could be calculated (pricing data missing for affected instances).[/yellow]\n")
            return

        if output == "json":
            print(_json.dumps(build_envelope(
                "diff", bundle, passed=True,
                result=serialize_diff_result(diffs),
            ), indent=2))
        else:
            render_diff_table(
                diffs,
                hours_map=hours_map,
                resource_changes=resource_changes,
                task_durations=task_durations,
            )

    except BundleCliNotFoundError as e:
        if output == "json":
            print(_json.dumps(build_envelope("diff", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Databricks CLI Error:[/red bold] {e}")
        sys.exit(1)
    except BundleRefreshError as e:
        if output == "json":
            print(_json.dumps(build_envelope("diff", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Bundle Plan Error:[/red bold] {e}")
        sys.exit(1)
    except TerraformNotFoundError as e:
        if output == "json":
            print(_json.dumps(build_envelope("diff", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(1)
    except TerraformError as e:
        if output == "json":
            print(_json.dumps(build_envelope("diff", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(1)
    except Exception as e:
        if output == "json":
            print(_json.dumps(build_envelope("diff", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Error:[/red bold] {e}")
            import traceback
            console.print(traceback.format_exc())
        sys.exit(1)


# ─── Duration helpers ─────────────────────────────────────────────────────────

def _has_triggered_tasks(resources, calc: RuntimeCalculator) -> bool:
    """Return True if the bundle has any triggered (non-continuous, non-serverless) tasks."""
    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if calc.is_continuous(job_dict) or calc.extract_runs_per_month(job_dict) is None:
            continue
        if is_serverless_job(job):
            continue
        return True
    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc.is_continuous(pipeline_dict) or calc.extract_runs_per_month(pipeline_dict) is None:
            continue
        if is_serverless_pipeline(pipeline):
            continue
        return True
    return False


def _overrides_from_cache(resources, calc: RuntimeCalculator, cache) -> Dict[Tuple[str, str, Optional[str]], float]:
    """Build a duration_overrides dict from a populated DurationCache."""
    overrides: Dict[Tuple[str, str, Optional[str]], float] = {}
    for job_name, job in resources.jobs.items():
        job_dict = job.model_dump()
        if calc.is_continuous(job_dict) or calc.extract_runs_per_month(job_dict) is None:
            continue
        if is_serverless_job(job):
            continue
        for task in [t for t in job.tasks if not t.disabled]:
            val = cache.get("job", job_name, task.task_key)
            if val is not None:
                overrides[("job", job_name, task.task_key)] = val
    for pipeline_name, pipeline in resources.pipelines.items():
        pipeline_dict = pipeline.model_dump()
        if calc.is_continuous(pipeline_dict) or calc.extract_runs_per_month(pipeline_dict) is None:
            continue
        if is_serverless_pipeline(pipeline):
            continue
        val = cache.get("pipeline", pipeline_name, None)
        if val is not None:
            overrides[("pipeline", pipeline_name, None)] = val
    return overrides


def _patch_continuous_from_yaml(resource_changes: list, bundle_path: Path) -> None:
    """Patch is_continuous on pipeline ResourceChanges from bundle YAML.

    The Databricks CLI does not emit 'continuous: true' into the generated
    Terraform JSON, so TF-plan-based detection always returns False for
    continuous DLT pipelines. The bundle YAML is the authoritative source.
    """
    from dbcost.ingestion.bundle_reader import read_bundle
    try:
        bundle_resources = read_bundle(bundle_path)
    except Exception:
        return
    for rc in resource_changes:
        if rc.resource_type == "databricks_pipeline" and not rc.is_continuous:
            pipeline = bundle_resources.pipelines.get(rc.resource_name)
            if pipeline and pipeline.continuous:
                rc.is_continuous = True


def _detect_cluster_config_changes(cluster_changes: list) -> set:
    """Return resource names where instance type or worker count changed in an update.

    Only examines 'update' actions — create/delete are handled elsewhere.
    """
    from dbcost.services.cost_engine import extract_worker_count

    changed: set = set()
    for change in cluster_changes:
        if change.action != "update":
            continue
        if change.before is None or change.after is None:
            continue
        if change.before.node_type_id != change.after.node_type_id:
            changed.add(change.resource_name)
            continue
        if extract_worker_count(change.before) != extract_worker_count(change.after):
            changed.add(change.resource_name)
    return changed


def _reprompt_changed_resources(
    changed_resource_names: set,
    cluster_changes: list,
    resource_changes: list,
    cache,
    prompt_fn,
) -> bool:
    """Prompt user to update duration estimates for resources with cluster config changes.

    Returns True if the cache was mutated (caller must call cache.save()).
    Silently skips when prompt_fn is None (CI/JSON mode).
    """
    if not changed_resource_names or prompt_fn is None:
        return False

    from dbcost.services.cost_engine import extract_worker_count

    rc_by_name = {rc.resource_name: rc for rc in resource_changes}
    cc_by_name: dict = {}
    for cc in cluster_changes:
        if cc.resource_name not in cc_by_name:
            cc_by_name[cc.resource_name] = cc

    cache_dirty = False

    for resource_name in sorted(changed_resource_names):
        rc = rc_by_name.get(resource_name)
        cc = cc_by_name.get(resource_name)
        if rc is None or cc is None:
            continue
        if rc.is_continuous:
            continue  # continuous pipelines always use 730h — no duration prompt needed

        rtype_short = "job" if rc.resource_type == "databricks_job" else "pipeline"
        schedule = rc.cron_expression or (
            f"Every {rc.periodic_interval} {rc.periodic_unit}"
            if rc.periodic_interval else "manual"
        )

        inst_b = (cc.before.node_type_id or "").replace("Standard_", "") if cc.before else "—"
        inst_a = (cc.after.node_type_id or "").replace("Standard_", "") if cc.after else "—"
        w_b = extract_worker_count(cc.before) if cc.before else None
        w_a = extract_worker_count(cc.after) if cc.after else None

        change_lines = []
        if inst_b != inst_a:
            change_lines.append(f"Instance: [yellow]{inst_b}[/yellow] → [cyan]{inst_a}[/cyan]")
        if w_b != w_a:
            change_lines.append(
                f"Workers: [yellow]{_format_workers(w_b) if w_b is not None else '—'}[/yellow]"
                f" → [cyan]{_format_workers(w_a) if w_a is not None else '—'}[/cyan]"
            )

        change_desc = "  \n".join(change_lines) if change_lines else "Cluster configuration changed"

        console.print()
        console.print(Panel.fit(
            f"[bold yellow]Cluster config changed for:[/bold yellow] [bold]{resource_name}[/bold]\n"
            f"{change_desc}\n\n"
            f"[dim]This may affect job duration. Please update estimates below.[/dim]",
            border_style="yellow",
        ))

        if rtype_short == "pipeline":
            old_dur = cache.get("pipeline", resource_name, None)
            new_dur = prompt_fn(resource_name, "pipeline", schedule, old_duration=old_dur)
            cache.set("pipeline", resource_name, None, new_dur)
            cache_dirty = True
        else:
            for tk in rc.task_keys:
                old_dur = cache.get("job", resource_name, tk)
                new_dur = prompt_fn(
                    f"{resource_name} / {tk}", "job", schedule, old_duration=old_dur
                )
                cache.set("job", resource_name, tk, new_dur)
                cache_dirty = True

    return cache_dirty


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


def _prompt_duration_for_diff(
    label: str,
    resource_type: str,
    schedule: str,
    old_duration: Optional[float] = None,
) -> float:
    """Interactive prompt for duration of a triggered resource (used in diff)."""
    from dbcost.ingestion.schedule_parser import estimate_monthly_runs_cron
    try:
        runs = estimate_monthly_runs_cron(schedule) if "Every" not in schedule else None
    except ValueError:
        runs = None
    runs_display = f"~{runs} runs/month" if runs else schedule
    old_hint = f"  Previous estimate: [yellow]{old_duration:.0f} min[/yellow]\n" if old_duration is not None else ""
    console.print()
    console.print(Panel.fit(
        f"[bold cyan]{resource_type.title()}:[/bold cyan] {label}\n"
        f"Schedule: {_truncate_cron(schedule, max_len=60)}  ({runs_display})\n"
        f"{old_hint}"
        "Provide an estimated duration so the cost delta can be computed accurately.",
        border_style="cyan",
    ))
    default_val = str(int(old_duration)) if old_duration is not None else "30"
    while True:
        try:
            raw = Prompt.ask("[cyan]Duration per run (minutes)[/cyan]", default=default_val)
            val = float(raw)
            if val > 0:
                return val
            console.print("[red]Duration must be positive.[/red]")
        except ValueError:
            console.print("[red]Enter a valid number.[/red]")
        except KeyboardInterrupt:
            fallback = old_duration if old_duration is not None else 30.0
            console.print(f"\n[yellow]Using {fallback:.0f} min.[/yellow]")
            return fallback


# ─── guard command group ──────────────────────────────────────────────────────

@cli.group()
def guard():
    """Cost and governance guardrails for CI/CD."""
    pass


@guard.command("cost")
@click.option(
    "--bundle", "-b",
    type=click.Path(path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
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
    help="Default duration per run in minutes, used when no cached estimate exists"
)
@click.option(
    "--guardrails", "-g",
    type=click.Path(path_type=Path),
    default=".dbcost/guardrails.yml",
    show_default=True,
    help="Path to guardrails config file"
)
@click.option(
    "--output",
    default="table", show_default=True,
    type=click.Choice(["table", "json"], case_sensitive=False),
    help="Output format"
)
def guard_cost(
    bundle: Path,
    tier: str,
    default_duration: float,
    guardrails: Path,
    output: str,
):
    """Check cost guardrails against the pending bundle diff (CI mode)."""
    import json as _json
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier
    from dbcost.ingestion.plan_runner import refresh_bundle_plan, load_tf_plan_json
    from dbcost.ingestion.plan_parser import extract_cluster_changes, extract_resource_changes
    from dbcost.services.diff_engine import build_cost_diff, build_resource_hours_map
    from dbcost.services.duration_cache import DurationCache
    from dbcost.services.guardrail_evaluator import GuardrailEvaluator
    from dbcost.services.output_serializer import build_envelope, serialize_guard_result
    from dbcost.ingestion.guardrails_reader import load_guardrails
    from dbcost.ingestion.state_reader import load_state
    from dbcost.cli.renderers import render_guard_result
    from dbcost.domain.exceptions import (
        GuardrailsConfigError,
        TerraformNotFoundError, TerraformError,
        BundleCliNotFoundError, BundleRefreshError,
    )

    if not bundle.exists():
        if output == "json":
            print(_json.dumps(build_envelope(
                "guard cost", bundle, passed=False,
                error=f"Bundle file not found: {bundle}",
            ), indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. dbcost guard cost --bundle path/to/databricks.yml[/dim]")
        sys.exit(2)

    try:
        guardrails_config = load_guardrails(guardrails)
    except GuardrailsConfigError as e:
        if output == "json":
            print(_json.dumps(build_envelope(
                "guard cost", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red bold]Guardrails Config Error:[/red bold] {e}")
        sys.exit(2)

    pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
    bundle_root = bundle.parent
    state = load_state(bundle_root / ".dbcost" / "state.json")
    state_total = state.total_monthly_cost if state else None

    try:
        refresh_bundle_plan(bundle_root=bundle_root)
        tf_plan = load_tf_plan_json(bundle_root=bundle_root)

        cluster_changes = extract_cluster_changes(tf_plan)
        if not cluster_changes:
            if output == "json":
                print(_json.dumps(build_envelope(
                    "guard cost", bundle, passed=True,
                    result={"delta": 0, "cost_before": 0, "cost_after": 0,
                            "violations": [], "warnings": [], "checked": [], "skipped": [], "resources": []},
                ), indent=2))
            else:
                console.print("[green]No cluster changes detected — costs are unchanged.[/green]\n")
            sys.exit(0)

        resource_changes = extract_resource_changes(tf_plan)
        _patch_continuous_from_yaml(resource_changes, bundle)
        cache = DurationCache(bundle_root / ".dbcost" / "durations.json")

        hours_map, task_durations, cache_dirty = build_resource_hours_map(
            resource_changes, cache, None, default_duration,
            prompt_fn=None,  # non-interactive in CI
        )
        if cache_dirty:
            cache.save()

        pricing_service = PricingService(tier=pricing_tier)
        diffs = build_cost_diff(
            cluster_changes, pricing_service, pricing_tier,
            resource_hours=hours_map,
        )

        if not diffs:
            if output == "json":
                print(_json.dumps(build_envelope(
                    "guard cost", bundle, passed=True,
                    result={"delta": 0, "cost_before": 0, "cost_after": 0,
                            "violations": [], "warnings": [], "checked": [], "skipped": [], "resources": []},
                ), indent=2))
            else:
                console.print("[yellow]No cost differences could be calculated (pricing data missing).[/yellow]\n")
            sys.exit(0)

        cost_before_total = sum(d.cost_before["total_cost"] for d in diffs if d.cost_before)
        cost_after_total = sum(d.cost_after["total_cost"] for d in diffs if d.cost_after)
        delta = round(cost_after_total - cost_before_total, 2)

        result = GuardrailEvaluator().evaluate(
            thresholds=guardrails_config.cost.thresholds,
            delta=delta,
            cost_before_total=cost_before_total,
            cost_after_total=cost_after_total,
            state_total=state_total,
        )

        if output == "json":
            payload = serialize_guard_result(diffs, result, cost_before_total, cost_after_total, delta)
            print(_json.dumps(build_envelope(
                "guard cost", bundle, passed=result.passed, result=payload,
            ), indent=2))
        else:
            render_guard_result(result)

        sys.exit(0 if result.passed else 1)

    except BundleCliNotFoundError as e:
        if output == "json":
            print(_json.dumps(build_envelope("guard cost", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Databricks CLI Error:[/red bold] {e}")
        sys.exit(2)
    except BundleRefreshError as e:
        if output == "json":
            print(_json.dumps(build_envelope("guard cost", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Bundle Plan Error:[/red bold] {e}")
        sys.exit(2)
    except TerraformNotFoundError as e:
        if output == "json":
            print(_json.dumps(build_envelope("guard cost", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(2)
    except TerraformError as e:
        if output == "json":
            print(_json.dumps(build_envelope("guard cost", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Terraform Error:[/red bold] {e}")
        sys.exit(2)
    except Exception as e:
        if output == "json":
            print(_json.dumps(build_envelope("guard cost", bundle, passed=False, error=str(e)), indent=2))
        else:
            console.print(f"[red bold]Error:[/red bold] {e}")
            import traceback
            console.print(traceback.format_exc())
        sys.exit(2)


@guard.command("governance")
@click.option(
    "--bundle", "-b",
    type=click.Path(path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--guardrails", "-g",
    type=click.Path(path_type=Path),
    default=".dbcost/guardrails.yml",
    show_default=True,
    help="Path to guardrails config file"
)
@click.option(
    "--output",
    default="table", show_default=True,
    type=click.Choice(["table", "json"], case_sensitive=False),
    help="Output format"
)
def guard_governance(bundle: Path, guardrails: Path, output: str):
    """Check governance and tag policy rules against the bundle (CI mode)."""
    import json as _json
    from dbcost.ingestion.guardrails_reader import load_guardrails
    from dbcost.ingestion.bundle_reader import read_bundle
    from dbcost.services.governance_evaluator import GovernanceEvaluator
    from dbcost.services.output_serializer import build_envelope, serialize_governance_result
    from dbcost.cli.renderers import render_governance_result
    from dbcost.domain.exceptions import (
        GuardrailsConfigError,
        BundleFileNotFoundError,
        InvalidYAMLError,
        ValidationError,
    )

    if not bundle.exists():
        if output == "json":
            print(_json.dumps(build_envelope(
                "guard governance", bundle, passed=False,
                error=f"Bundle file not found: {bundle}",
            ), indent=2))
        else:
            console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
            console.print("[dim]Hint: use --bundle to specify a path, e.g. dbcost guard governance --bundle path/to/databricks.yml[/dim]")
        sys.exit(2)

    try:
        guardrails_config = load_guardrails(guardrails)
    except GuardrailsConfigError as e:
        if output == "json":
            print(_json.dumps(build_envelope(
                "guard governance", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red bold]Guardrails Config Error:[/red bold] {e}")
        sys.exit(2)

    try:
        resources = read_bundle(bundle)
    except (BundleFileNotFoundError, InvalidYAMLError, ValidationError) as e:
        if output == "json":
            print(_json.dumps(build_envelope(
                "guard governance", bundle, passed=False, error=str(e),
            ), indent=2))
        else:
            console.print(f"[red bold]Bundle Error:[/red bold] {e}")
        sys.exit(2)

    result = GovernanceEvaluator().evaluate(
        rules=guardrails_config.governance.rules,
        resources=resources,
    )

    if output == "json":
        print(_json.dumps(build_envelope(
            "guard governance", bundle, passed=result.passed,
            result=serialize_governance_result(result),
        ), indent=2))
    else:
        render_governance_result(result)

    sys.exit(0 if result.passed else 1)


# ─── state command group ──────────────────────────────────────────────────────

@cli.group()
def state():
    """Manage the deployed cost baseline state."""
    pass


@state.command("update")
@click.option(
    "--bundle", "-b",
    type=click.Path(path_type=Path),
    default="databricks.yml",
    help="Path to databricks.yml bundle file"
)
@click.option(
    "--target", "-t",
    default="prod", show_default=True,
    help="Databricks bundle target"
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
    help="Default duration per run in minutes, used when no cached estimate exists"
)
def state_update(bundle: Path, target: str, tier: str, default_duration: float):
    """Snapshot current deployed costs to dbcost_state.json."""
    from dbcost.services.pricing import PricingService
    from dbcost.domain.enums import Tier
    from dbcost.ingestion.bundle_reader import read_bundle
    from dbcost.services.cost_engine import calculate_breakdown
    from dbcost.services.state_builder import build_state_from_breakdown
    from dbcost.ingestion.state_reader import write_state
    from dbcost.domain.exceptions import ValidationError, BundleFileNotFoundError

    if not bundle.exists():
        console.print(f"[red bold]Bundle file not found:[/red bold] {bundle}")
        console.print("[dim]Hint: use --bundle to specify a path, e.g. dbcost state update --bundle path/to/databricks.yml[/dim]")
        sys.exit(1)

    pricing_tier = Tier.STANDARD if tier == "standard" else Tier.PREMIUM
    bundle_root = bundle.parent
    state_path = bundle_root / ".dbcost" / "state.json"

    try:
        resources = read_bundle(bundle)
        pricing_service = PricingService(tier=pricing_tier)
        calc = RuntimeCalculator(safety_factor=1.0)

        result = calculate_breakdown(
            resources, calc, pricing_service,
            default_duration, {},
        )

        cost_state = build_state_from_breakdown(result, target=target, tier=tier)
        write_state(cost_state, state_path)

        console.print(
            f"\n[green]✓ State written to[/green] {state_path}\n"
            f"  Target: {target}  │  Tier: {tier.upper()}\n"
            f"  Total monthly cost: [bold]€{cost_state.total_monthly_cost:.2f}[/bold]\n"
        )

    except (ValidationError, BundleFileNotFoundError) as e:
        console.print(f"[red bold]Error:[/red bold] {e}")
        sys.exit(1)
    except Exception as e:
        console.print(f"[red bold]Error:[/red bold] {e}")
        import traceback
        console.print(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    cli()
