# Pricing Data Structure

This document describes the structure of the [pricing_data.json](../src/dbcost/pricing_data.json) file.

## Overview

The pricing data file contains comprehensive Azure Databricks pricing information including:
- DBU rates for all workload types
- Delta Live Tables (DLT) pricing
- Pre-purchase plans (1-year and 3-year)
- VM instance pricing for All-Purpose Compute and Jobs Compute workloads
- Storage and other pricing

## File Structure

```json
{
  "version": "1.2",
  "currency": "EUR",
  "region": "France Central",
  "last_updated": "2024-01",
  "dbu_rates": { ... },
  "dlt_rates": { ... },
  "prepurchase_1year": { ... },
  "prepurchase_3year": { ... },
  "storage": { ... },
  "other": { ... },
  "notes": [ ... ],
  "instances": {
    "all_purpose_compute": { ... },
    "jobs_compute": { ... }
  }
}
```

## DBU Rates (`dbu_rates`)

DBU rates for different workload types and tiers (Standard/Premium).

```json
{
  "workload_type": {
    "standard": <price_eur_per_dbu_hour> | null,
    "premium": <price_eur_per_dbu_hour> | null
  }
}
```

### Supported Workload Types

| Workload Type | Standard | Premium | Description |
|---------------|----------|---------|-------------|
| `interactive_serverless` | - | €0.85 | Interactive Serverless Compute |
| `all_purpose` | €0.34 | €0.468 | All-Purpose Compute |
| `automated_serverless` | - | €0.425 | Automated Serverless Compute |
| `jobs` | €0.13 | €0.255 | Jobs Compute |
| `jobs_light` | €0.06 | €0.187 | Jobs Light Compute |
| `sql` | - | €0.187 | SQL Compute |
| `sql_pro` | - | €0.612 | SQL Pro Compute |
| `serverless_sql` | - | €0.774 | Serverless SQL |
| `serverless_realtime_inference` | - | €0.07 | Serverless Real-Time Inference |
| `model_serving_anthropic` | - | €0.09 | Model Serving for Anthropic |
| `model_training` | - | €0.663 | Model Training |
| `database_serverless` | - | €0.264 | Database Serverless Compute |

## DLT Rates (`dlt_rates`)

Delta Live Tables pricing by edition.

```json
{
  "core": 0.26,
  "pro": 0.33,
  "advanced": 0.46
}
```

All prices in EUR per DBU-hour.

## Pre-Purchase Plans

### 1-Year Plan (`prepurchase_1year`)

Databricks Commit Units (DBCU) with discount tiers.

```json
{
  "dbcu_amount": {
    "price": <total_price_eur>,
    "discount": <discount_percentage>
  }
}
```

Available tiers: 12,500 to 2,000,000 DBCUs (4% to 33% discount)

### 3-Year Plan (`prepurchase_3year`)

Available tiers: 37,500 to 6,000,000 DBCUs (6% to 37% discount)

## Instance Pricing (`instances`)

VM instance pricing organized by workload type.

### Structure

```json
{
  "workload_type": {
    "instance_name": {
      "vcpu": <number>,
      "ram_gib": <number>,
      "category": "general_purpose" | "memory_optimized" | "compute_optimized" | "storage_optimized" | "gpu",
      "series": "<series_name>",
      "dbu_count": <number>,
      "vm_prices": {
        "pay_as_you_go": <eur_per_hour>,
        "1_year_reserved": <eur_per_hour>,
        "3_year_reserved": <eur_per_hour>,
        "spot": <eur_per_hour>
      },
      "total_prices_<workload>_premium": {
        "pay_as_you_go": <eur_per_hour>,
        "1_year_reserved": <eur_per_hour>,
        "3_year_reserved": <eur_per_hour>,
        "spot": <eur_per_hour>
      }
    }
  }
}
```

### Workload Types

#### All-Purpose Compute (`all_purpose_compute`)
- 21 instances
- Categories: general_purpose, memory_optimized, compute_optimized
- Series: DSv2, Dv2, Dsv3, Fsv2
- Total prices use All-Purpose Premium DBU rate (€0.468/DBU-hour)

#### Jobs Compute (`jobs_compute`)
- 164 instances
- Categories: general_purpose, memory_optimized, compute_optimized, storage_optimized, gpu
- Series: DSv2, Dv2, Dsv3, Dv3, Dasv4, Dav4, Ddsv4, Dadsv5, Dasv5, Ddsv5, Ddv4, Dsv5, Dpdsv6, Dpsv6, Easv4, Easv5, Eadsv5, Esv3, Ev3, Edsv4, Edsv5, Edv4, Esv4, Epdsv6, Epsv6, Esv5, Lsv2, Lasv3, Lsv3, Fsv2, F, Fs, NC_A100_v4, NCas_T4_v3, NCsv3, NVads_A10_v5
- Total prices use Jobs Compute Premium DBU rate (€0.255/DBU-hour)

### Instance Categories

| Category | Description | Example Instances |
|----------|-------------|-------------------|
| `general_purpose` | Balanced CPU/memory ratio | D-series, DS-series |
| `memory_optimized` | High memory-to-CPU ratio | E-series, ES-series |
| `compute_optimized` | High CPU-to-memory ratio | F-series, FS-series |
| `storage_optimized` | High local storage | L-series, LS-series |
| `gpu` | GPU-accelerated computing | NC-series, NV-series |

### VM Prices vs Total Prices

- **`vm_prices`**: VM-only cost (infrastructure)
  - Calculated by subtracting DBU cost from total price
  - Same across all workload types (VMs have fixed pricing)

- **`total_prices_<workload>_premium`**: VM + DBU cost
  - Complete hourly cost for running the instance
  - Varies by workload type (different DBU rates)
  - Includes both compute and Databricks platform charges

### Example Calculation

For `Standard_D8s_v3` in Jobs Compute:
- DBU count: 1.5
- DBU rate (Jobs Premium): €0.255/DBU-hour
- DBU cost: 1.5 × €0.255 = €0.3825/hour

Pay-as-you-go:
- Total price: €0.764/hour
- VM price: €0.764 - €0.3825 = €0.3815/hour ≈ €0.382/hour

## Storage (`storage`)

```json
{
  "databricks_storage_unit": 0.021
}
```

Price in EUR per DSU (Databricks Storage Unit).

## Other Pricing (`other`)

```json
{
  "clean_rooms_collaborator_per_day": 42.492,
  "photon_dbu_multiplier": 1.5,
  "spot_discount_rate": 0.7
}
```

- **Clean Rooms**: EUR per day
- **Photon Multiplier**: DBU consumption increase when Photon is enabled
- **Spot Discount**: Percentage of regular price (0.7 = 30% savings)

## Notes

Important information about pricing:
1. Additional charges: managed disk, blob storage, Public IP Address
2. Photon increases DBU count
3. Serverless workloads: additional data transfer, NAT gateway, Private Endpoint charges
4. Private Link data processing charges waived indefinitely

## Usage in Code

### Load Pricing Data

```python
import json
from pathlib import Path

pricing_file = Path(__file__).parent / "pricing_data.json"
with open(pricing_file, "r", encoding="utf-8") as f:
    pricing_data = json.load(f)
```

### Get DBU Rate

```python
# All-Purpose Premium
dbu_rate = pricing_data["dbu_rates"]["all_purpose"]["premium"]  # 0.468

# Jobs Standard
dbu_rate = pricing_data["dbu_rates"]["jobs"]["standard"]  # 0.13
```

### Get Instance Pricing

```python
# Jobs Compute instance
instance = pricing_data["instances"]["jobs_compute"]["Standard_D8s_v3"]

vcpu = instance["vcpu"]  # 8
ram_gib = instance["ram_gib"]  # 32
dbu_count = instance["dbu_count"]  # 1.5
category = instance["category"]  # "general_purpose"

# VM-only price (pay-as-you-go)
vm_price = instance["vm_prices"]["pay_as_you_go"]  # 0.382

# Total price including DBUs
total_price = instance["total_prices_jobs_compute_premium"]["pay_as_you_go"]  # 0.764
```

### Calculate Monthly Cost

```python
# For continuous workload (730 hours/month)
monthly_hours = 730
vm_price_hourly = instance["vm_prices"]["pay_as_you_go"]
dbu_rate = pricing_data["dbu_rates"]["jobs"]["premium"]

vm_monthly = vm_price_hourly * monthly_hours
dbu_monthly = instance["dbu_count"] * dbu_rate * monthly_hours
total_monthly = vm_monthly + dbu_monthly

print(f"VM Cost: €{vm_monthly:.2f}/month")
print(f"DBU Cost: €{dbu_monthly:.2f}/month")
print(f"Total: €{total_monthly:.2f}/month")
```

## Maintenance

### Adding New Instances

1. Create a parser script in `scripts/` directory
2. Define instance data as tuples: `(name, vcpu, ram_gib, dbu_count, payg, 1yr, 3yr, spot, category, series)`
3. Use appropriate DBU rate for workload type to calculate VM-only prices
4. Update `pricing_data.json` with new instances
5. Increment version number

### Updating Pricing

When Azure pricing changes:
1. Update relevant sections in `pricing_data.json`
2. Increment version number
3. Update `last_updated` timestamp
4. Test pricing calculations to ensure accuracy

## Version History

- **1.2** (2024-01): Added Jobs Compute instances (164 instances)
- **1.1** (2024-01): Added All-Purpose Compute instances (21 instances)
- **1.0** (2024-01): Initial version with DBU rates, DLT rates, pre-purchase plans