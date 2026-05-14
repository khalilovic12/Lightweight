# Testing Manual — `finowl guard cost`

This guide walks you through the full lifecycle of the cost guardrails feature:
local validation → PR-triggered CI check → interpreting results.

---

## Prerequisites

| Tool | Check |
|---|---|
| Python 3.10+ | `python --version` |
| finowl installed | `pip install -e .` from repo root |
| Databricks CLI | `databricks --version` |
| Git + GitHub repo | with `main` branch protection enabled |
| Databricks workspace | with `SP_TOKEN` secret + `DATABRICKS_HOST` var configured in GitHub |

---

## Part 1 — Create the guardrails config

Create `.finowl/guardrails.yml` at the root of your data product repo:

```bash
mkdir -p .finowl
```

```yaml
# .finowl/guardrails.yml
version: "1.0"
cost:
  currency: EUR
  thresholds:
    - name: absolute-monthly-increase
      type: absolute
      value: 500          # block if delta > €500/month
      action: block

    - name: percentage-increase
      type: percentage
      value: 20           # warn if cost grows by more than 20%
      action: warn

    - name: budget-ceiling
      type: budget_ceiling
      value: 5000         # block if projected total > €5000/month
      action: block       # requires finowl_state.json to be present
```

**Threshold types explained:**

| Type | Triggers when | Skipped when |
|---|---|---|
| `absolute` | `delta > value` | never |
| `percentage` | `(delta / cost_before) * 100 > value` | `cost_before == 0` |
| `budget_ceiling` | `state_total + delta > value` | `finowl_state.json` absent |

---

## Part 2 — Set up Databricks auth

Configure the Databricks CLI so `bundle plan` can run:

```bash
# Option A — environment variables (recommended for CI)
export DATABRICKS_HOST=https://<your-workspace>.azuredatabricks.net
export DATABRICKS_TOKEN=<your-pat-or-sp-token>

# Option B — profile in ~/.databrickscfg
databricks configure --token
```

Verify auth works:

```bash
databricks bundle validate --target prod
```

---

## Part 3 — Local test (no cost change expected)

Run on the current bundle with no pending changes (baseline check):

```bash
finowl guard cost \
  --bundle databricks.yml \
  --target prod \
  --guardrails .finowl/guardrails.yml
```

**Expected output when nothing changed:**

```
No cluster changes detected — costs are unchanged.
```

Exit code: `0`

---

## Part 4 — Local test (simulate a cost increase)

Make a visible cluster change in your bundle — for example, increase `num_workers` in a job:

```yaml
# databricks.yml (before)
num_workers: 2

# databricks.yml (after — simulate a cost-increasing change)
num_workers: 8
```

Then run:

```bash
finowl guard cost \
  --bundle databricks.yml \
  --target prod \
  --guardrails .finowl/guardrails.yml
```

**Expected output — threshold NOT breached (delta < €500):**

```
╭──────────────────────────────╮
│     Cost Impact Summary      │
│ Cost Before:  EUR 1200.00    │
│ Cost After:   EUR 1450.00    │
│ Delta:        +EUR 250.00    │
╰──────────────────────────────╯

✓ PASSED — all cost guardrails satisfied.
```

Exit code: `0`

**Expected output — threshold BREACHED (delta > €500):**

```
╭──────────────────────────────╮
│     Cost Impact Summary      │
│ Cost Before:  EUR 1200.00    │
│ Cost After:   EUR 2000.00    │
│ Delta:        +EUR 800.00    │
╰──────────────────────────────╯

 Blocked Thresholds
┌────────────────────────────┬──────────┬───────┬────────┬────────┐
│ Threshold                  │ Type     │ Limit │ Actual │ Action │
├────────────────────────────┼──────────┼───────┼────────┼────────┤
│ absolute-monthly-increase  │ absolute │ 500   │ 800.00 │ BLOCK  │
└────────────────────────────┴──────────┴───────┴────────┴────────┘

✗ BLOCKED — one or more block thresholds exceeded.
```

Exit code: `1`

---

## Part 5 — Test JSON output (for CI parsing)

```bash
finowl guard cost \
  --bundle databricks.yml \
  --target prod \
  --guardrails .finowl/guardrails.yml \
  --output json
```

**Expected JSON shape:**

```json
{
  "passed": false,
  "delta": 800.00,
  "cost_before": 1200.00,
  "cost_after": 2000.00,
  "violations": [
    {
      "name": "absolute-monthly-increase",
      "type": "absolute",
      "limit": 500.0,
      "actual": 800.0,
      "action": "block"
    }
  ],
  "warnings": [],
  "skipped": ["budget-ceiling (budget_ceiling skipped: no baseline state)"],
  "resources": [...]
}
```

---

## Part 6 — Initialize the cost baseline (first-time setup)

The `budget_ceiling` threshold requires a `finowl_state.json` baseline. Generate it
after your first production deployment:

```bash
# After: databricks bundle deploy --target prod
finowl state update --bundle databricks.yml --target prod
```

This creates `finowl_state.json` in the repo root. Commit it to `main`:

```bash
git add finowl_state.json
git commit -m "chore: initialize finowl cost baseline"
git push origin main
```

From now on, `budget_ceiling` thresholds are active. The `deploy-prod.yml` workflow
keeps this file updated automatically on every successful deploy.

---

## Part 7 — Open a PR and trigger the CI check

1. Create a feature branch:

```bash
git checkout -b feat/increase-cluster-size
```

2. Make a cluster change in `databricks.yml` (e.g. change instance type or `num_workers`).

3. Commit and push:

```bash
git add databricks.yml
git commit -m "feat: upgrade worker instance"
git push origin feat/increase-cluster-size
```

4. Open a PR targeting `main` on GitHub.

5. The **Cost Guardrails Check** workflow runs automatically under **Checks**.

---

## Part 8 — Interpreting CI results

### Check passed (green)

The delta is within all thresholds. The PR can be merged.

```
✓ PASSED — all cost guardrails satisfied.
```

### Check failed (red) — block threshold breached

The PR is blocked. The engineer must either:
- Reduce the cluster size / instance type to bring the delta below the threshold
- Or request the threshold to be raised in `.finowl/guardrails.yml` via a separate PR

### Check passed with warnings (green + annotation)

A `warn` threshold was breached but no `block` threshold was. The check passes
but the output shows the warning table. The PR can merge but cost visibility is preserved.

### `budget_ceiling` always skipped

If `finowl_state.json` is not yet in the repo, `budget_ceiling` thresholds are
silently skipped — the check still runs for `absolute` and `percentage` thresholds.
This is the correct US-4 first-time behaviour.

---

## Part 9 — GitHub Actions setup checklist

Before the workflow can run, configure these in your GitHub repository settings:

| Setting | Where | Value |
|---|---|---|
| `SP_TOKEN` | Settings → Secrets → Actions | Databricks Service Principal token |
| `DATABRICKS_HOST` | Settings → Variables → Actions | `https://<workspace>.azuredatabricks.net` |
| Branch protection | Settings → Branches → `main` | Enable "Require status checks" → add `guard` |

---

## Quick reference

```bash
# Validate guardrails config
finowl guard cost --guardrails .finowl/guardrails.yml --bundle databricks.yml --target prod

# JSON output
finowl guard cost --output json ...

# Initialize/update baseline state
finowl state update --bundle databricks.yml --target prod

# Run all unit tests
pytest tests/unit/test_guardrail_evaluator.py tests/unit/test_guardrails_reader.py tests/unit/test_state_reader.py -v

# Run integration tests
pytest tests/integration/test_guard_cost.py -v
```
