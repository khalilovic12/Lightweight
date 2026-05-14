# Tasks: Cost Guardrails CI/CD

**Feature**: 1-cost-guardrails
**Spec**: [spec.md](./spec.md)
**Total tasks**: 18

Tasks are ordered by dependency. Complete each group before starting the next.

---

## Group 1 — Domain & Config (no external dependencies)

### T-01: Add `GuardrailsConfigError` to exception hierarchy
**File**: `src/finowl/domain/exceptions.py`
**What**: Add a new `GuardrailsConfigError(DbcostError)` exception class.
**Why**: Guardrails config loader needs a typed error distinct from `ValidationError`.
**Done when**: Class exists and is importable from `finowl.domain.exceptions`.

---

### T-02: Define guardrails domain models
**File**: `src/finowl/domain/models.py` (or new `src/finowl/domain/guardrails.py`)
**What**: Add Pydantic models for the guardrails config:
- `CostThreshold(name, type: Literal["budget_ceiling","percentage","absolute"], value: float, action: Literal["block","warn"])`
- `CostGuardrailsConfig(currency: str = "EUR", thresholds: List[CostThreshold])`
- `GuardrailsConfig(version: str, cost: CostGuardrailsConfig)`
**Done when**: Models validate correctly and reject invalid input.

---

### T-03: Define cost state domain model
**File**: `src/finowl/domain/models.py` (or new `src/finowl/domain/state.py`)
**What**: Add Pydantic model for the state file:
- `ResourceStateCost(monthly_cost: float)`
- `ResourcesState(jobs: Dict[str, ResourceStateCost], pipelines: Dict[str, ResourceStateCost], warehouses: Dict[str, ResourceStateCost])`
- `CostState(version: str, last_updated: str, target: str, tier: str, total_monthly_cost: float, resources: ResourcesState)`
**Done when**: Model serializes/deserializes correctly to/from JSON.

---

## Group 2 — Ingestion (reads files, no CLI)

### T-04: Implement guardrails config loader
**File**: `src/finowl/ingestion/guardrails_reader.py` (new file)
**What**: Function `load_guardrails(path: Path) -> GuardrailsConfig` that:
- Reads and parses YAML from the given path
- Validates against `GuardrailsConfig` Pydantic model
- Raises `GuardrailsConfigError` with a clear message on missing file, invalid YAML, or schema violation
**Done when**: Unit tests pass for valid config, missing file, invalid YAML, and missing required fields.

---

### T-05: Implement cost state reader/writer
**File**: `src/finowl/ingestion/state_reader.py` (new file)
**What**:
- `load_state(path: Path) -> Optional[CostState]`: reads `finowl_state.json`, returns `None` if file absent
- `write_state(state: CostState, path: Path) -> None`: serializes and writes state to JSON
**Done when**: Round-trip test passes (write then read returns identical object). Returns `None` cleanly when file is absent.

---

## Group 3 — Services (pure business logic)

### T-06: Implement `GuardrailEvaluator`
**File**: `src/finowl/services/guardrail_evaluator.py` (new file)
**What**: Class `GuardrailEvaluator` with method:
```
evaluate(
    thresholds: List[CostThreshold],
    delta: float,
    cost_before_total: float,
    cost_after_total: float,
    state_total: Optional[float],
) -> GuardrailResult
```
Returns `GuardrailResult` dataclass:
- `violations: List[ThresholdViolation]`
- `warnings: List[ThresholdViolation]`
- `skipped: List[str]` (names of skipped thresholds with reason)
- `passed: bool` (True if no `block` violations)

Evaluation rules per threshold type:
- `budget_ceiling`: skip if `state_total is None`; trigger if `state_total + delta > value`
- `percentage`: skip if `cost_before_total == 0`; trigger if `(delta / cost_before_total) * 100 > value`
- `absolute`: always evaluate; trigger if `delta > value`

**Done when**: Unit tests cover all threshold types, skip conditions, and mixed block/warn scenarios.

---

### T-07: Add JSON output serializer for diff results
**File**: `src/finowl/services/diff_engine.py` or new `src/finowl/services/output_serializer.py`
**What**: Function `serialize_guard_result(diffs: List[ClusterCostDiff], result: GuardrailResult) -> dict`
that produces a JSON-serializable dict:
```json
{
  "passed": true,
  "delta": 250.00,
  "cost_before": 3000.00,
  "cost_after": 3250.00,
  "violations": [...],
  "warnings": [...],
  "skipped": [...],
  "resources": [...]
}
```
**Done when**: Output is valid JSON, all fields present, used by the CLI `--output json` flag.

---

### T-08: Implement `CostStateBuilder`
**File**: `src/finowl/services/state_builder.py` (new file)
**What**: Function `build_state_from_breakdown(result: BreakdownResult, target: str, tier: str) -> CostState`
- Maps `BreakdownResult` (from `cost_engine`) to `CostState`
- Sets `last_updated` to current UTC ISO 8601 timestamp
- Sets `version = "1.0"`
**Done when**: Unit test with a fixture `BreakdownResult` produces a valid `CostState`.

---

## Group 4 — CLI commands

### T-09: Add `guard` command group to CLI
**File**: `src/finowl/cli/commands.py`
**What**: Register a new Click group `guard` under the top-level `cli` group.
```python
@cli.group()
def guard():
    """Cost and governance guardrails for CI/CD."""
    pass
```
**Done when**: `finowl guard --help` works.

---

### T-10: Implement `finowl guard cost` command
**File**: `src/finowl/cli/commands.py`
**What**: Subcommand `cost` under `guard` group. Options:
- `--bundle / -b` (Path, default: `databricks.yml`)
- `--target / -t` (str, default: `prod`)
- `--tier` (choice: standard/premium, default: `premium`)
- `--default-duration / -d` (float, default: `30.0`)
- `--guardrails / -g` (Path, default: `.finowl/guardrails.yml`)
- `--output` (choice: table/json, default: `table`)

Execution flow:
1. Load guardrails config via `load_guardrails`
2. Load state via `load_state` (None if absent)
3. Run diff pipeline (non-interactive: `prompt_fn=None`)
4. Compute `delta`, `cost_before_total`, `cost_after_total` from diff results
5. Call `GuardrailEvaluator.evaluate(...)`
6. Render output (table or JSON)
7. `sys.exit(0)` if passed, `sys.exit(1)` if any block violation

**Done when**: Command runs end-to-end locally with a real bundle, exits correctly on violations.

---

### T-11: Implement `finowl state update` command
**File**: `src/finowl/cli/commands.py`
**What**: Top-level command `state` with subcommand `update`. Options:
- `--bundle / -b` (Path, default: `databricks.yml`)
- `--target / -t` (str, default: `prod`)
- `--tier` (choice: standard/premium, default: `premium`)
- `--default-duration / -d` (float, default: `30.0`)

Execution flow:
1. `read_bundle` → `calculate_breakdown` (non-interactive, `prompt_fn=None`)
2. `build_state_from_breakdown` → `CostState`
3. `write_state` → `finowl_state.json`
4. Print confirmation with total cost

**Done when**: `finowl_state.json` is written correctly; re-running overwrites cleanly.

---

### T-12: Implement Rich renderer for guard results
**File**: `src/finowl/cli/renderers.py`
**What**: Function `render_guard_result(result: GuardrailResult, diffs: List[ClusterCostDiff], currency: str)` that prints:
- Summary panel: cost before / after / delta
- Violations table (red) with: threshold name, type, limit, actual value, action
- Warnings table (yellow) if any
- Skipped thresholds list if any
- Final verdict: PASSED (green) or BLOCKED (red)
**Done when**: Output is readable in terminal and in GitHub Actions log.

---

## Group 5 — GitHub Actions workflows

### T-13: Create PR cost check workflow
**File**: `.github/workflows/pr-cost-check.yml` (new file)
**What**:
```yaml
name: Cost Guardrails Check
on:
  pull_request:
    types: [opened, synchronize]
    branches: [main]
jobs:
  guard:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: databricks/setup-cli@main
      - run: pip install finowl
      - run: finowl guard cost --bundle databricks.yml --target prod
        env:
          DATABRICKS_TOKEN: ${{ secrets.SP_TOKEN }}
          DATABRICKS_HOST: ${{ vars.DATABRICKS_HOST }}
```
**Done when**: File committed, workflow visible in GitHub Actions tab, triggers on PR open.

---

### T-14: Create production deploy + state update workflow
**File**: `.github/workflows/deploy-prod.yml` (new file)
**What**:
```yaml
name: Deploy to Production
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: databricks/setup-cli@main
      - run: databricks bundle deploy --target prod
        env:
          DATABRICKS_TOKEN: ${{ secrets.SP_TOKEN }}
          DATABRICKS_HOST: ${{ vars.DATABRICKS_HOST }}

  update-state:
    needs: [deploy]
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - uses: databricks/setup-cli@main
      - run: pip install finowl
      - run: finowl state update --bundle databricks.yml --target prod
        env:
          DATABRICKS_TOKEN: ${{ secrets.SP_TOKEN }}
          DATABRICKS_HOST: ${{ vars.DATABRICKS_HOST }}
      - run: |
          git config user.email "ci@github.com"
          git config user.name "GitHub Actions"
          git add finowl_state.json
          git diff --cached --quiet || git commit -m "chore: update finowl state [skip ci]"
          git push
```
**Done when**: File committed; on merge to main, deploy runs first, state update runs only on deploy success.

---

## Group 6 — Tests

### T-15: Unit tests for `GuardrailEvaluator`
**File**: `tests/unit/test_guardrail_evaluator.py`
**Coverage**:
- `budget_ceiling` triggers correctly / skips when no state
- `percentage` triggers correctly / skips when cost_before = 0
- `absolute` triggers correctly
- Mixed block + warn: passed=False, both lists populated
- All thresholds pass: passed=True, empty violations

---

### T-16: Unit tests for guardrails config loader
**File**: `tests/unit/test_guardrails_reader.py`
**Coverage**:
- Valid config loads correctly
- Missing file raises `GuardrailsConfigError`
- Invalid YAML raises `GuardrailsConfigError`
- Missing required field (`type`, `value`, `action`) raises `GuardrailsConfigError`

---

### T-17: Unit tests for state reader/writer
**File**: `tests/unit/test_state_reader.py`
**Coverage**:
- Write then read returns identical `CostState`
- `load_state` returns `None` when file absent
- `build_state_from_breakdown` produces correct totals and structure

---

### T-18: Integration test for `finowl guard cost`
**File**: `tests/integration/test_guard_cost.py`
**Coverage**:
- With a fixture guardrails.yml (absolute threshold) and a fixture diff result:
  - Delta below threshold → exit 0
  - Delta above `block` threshold → exit 1
  - Delta above `warn` threshold → exit 0 with warning in output
- No state file present → `budget_ceiling` skipped, check still runs

---

## Delivery Order Summary

```
Group 1 (domain)     → T-01, T-02, T-03
Group 2 (ingestion)  → T-04, T-05          (needs Group 1)
Group 3 (services)   → T-06, T-07, T-08    (needs Group 1 + 2)
Group 4 (CLI)        → T-09, T-10, T-11, T-12  (needs Group 3)
Group 5 (CI/CD)      → T-13, T-14          (needs Group 4 deployed)
Group 6 (tests)      → T-15, T-16, T-17    (parallel with Group 3-4)
                       T-18                 (needs Group 4 complete)
```
