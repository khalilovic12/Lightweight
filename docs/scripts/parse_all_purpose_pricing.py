"""Parse All-Purpose Compute pricing data and update pricing_data.json.

This script parses the instance pricing data and adds it to the JSON file
in a structured format.
"""

import json
from pathlib import Path
from typing import Dict, Any

# All-Purpose Compute instance pricing data
# Format: instance_name -> {vcpu, ram_gib, dbu_count, dbu_price, payg, 1year, 3year, spot}
ALL_PURPOSE_INSTANCES = {
    # General Purpose - DSv2 series
    "Standard_DS3_v2": {
        "vcpu": 4, "ram_gib": 14, "dbu_count": 0.75, "category": "general_purpose", "series": "DSv2",
        "payg_total": 0.649, "1year_total": 0.578, "3year_total": 0.515, "spot_total": 0.406
    },
    "Standard_DS4_v2": {
        "vcpu": 8, "ram_gib": 28, "dbu_count": 1.50, "category": "general_purpose", "series": "DSv2",
        "payg_total": 1.298, "1year_total": 1.155, "3year_total": 1.030, "spot_total": 0.812
    },
    "Standard_DS5_v2": {
        "vcpu": 16, "ram_gib": 56, "dbu_count": 3.00, "category": "general_purpose", "series": "DSv2",
        "payg_total": 2.596, "1year_total": 2.310, "3year_total": 2.059, "spot_total": 1.623
    },

    # General Purpose - Dv2 series
    "Standard_D3_v2": {
        "vcpu": 4, "ram_gib": 14, "dbu_count": 0.75, "category": "general_purpose", "series": "Dv2",
        "payg_total": 0.649, "1year_total": 0.578, "3year_total": 0.515, "spot_total": 0.406
    },
    "Standard_D4_v2": {
        "vcpu": 8, "ram_gib": 28, "dbu_count": 1.50, "category": "general_purpose", "series": "Dv2",
        "payg_total": 1.298, "1year_total": 1.155, "3year_total": 1.030, "spot_total": 0.812
    },
    "Standard_D5_v2": {
        "vcpu": 16, "ram_gib": 56, "dbu_count": 3.00, "category": "general_purpose", "series": "Dv2",
        "payg_total": 2.596, "1year_total": 2.310, "3year_total": 2.059, "spot_total": 1.623
    },

    # General Purpose - Dsv3 series
    "Standard_D4s_v3": {
        "vcpu": 4, "ram_gib": 16, "dbu_count": 0.75, "category": "general_purpose", "series": "Dsv3",
        "payg_total": 0.541, "1year_total": 0.496, "3year_total": 0.456, "spot_total": 0.386
    },
    "Standard_D8s_v3": {
        "vcpu": 8, "ram_gib": 32, "dbu_count": 1.50, "category": "general_purpose", "series": "Dsv3",
        "payg_total": 1.082, "1year_total": 0.991, "3year_total": 0.911, "spot_total": 0.772
    },
    "Standard_D16s_v3": {
        "vcpu": 16, "ram_gib": 64, "dbu_count": 3.00, "category": "general_purpose", "series": "Dsv3",
        "payg_total": 2.164, "1year_total": 1.981, "3year_total": 1.822, "spot_total": 1.543
    },
    "Standard_D32s_v3": {
        "vcpu": 32, "ram_gib": 128, "dbu_count": 6.00, "category": "general_purpose", "series": "Dsv3",
        "payg_total": 4.328, "1year_total": 3.962, "3year_total": 3.643, "spot_total": 3.086
    },
    "Standard_D64s_v3": {
        "vcpu": 64, "ram_gib": 256, "dbu_count": 12.00, "category": "general_purpose", "series": "Dsv3",
        "payg_total": 8.655, "1year_total": 7.924, "3year_total": 7.285, "spot_total": 6.172
    },

    # Memory Optimized - DSv2 series
    "Standard_DS12_v2": {
        "vcpu": 4, "ram_gib": 28, "dbu_count": 1.00, "category": "memory_optimized", "series": "DSv2",
        "payg_total": 0.866, "1year_total": 0.771, "3year_total": 0.687, "spot_total": 0.542
    },
    "Standard_DS13_v2": {
        "vcpu": 8, "ram_gib": 56, "dbu_count": 2.00, "category": "memory_optimized", "series": "DSv2",
        "payg_total": 1.732, "1year_total": 1.541, "3year_total": 1.373, "spot_total": 1.082
    },
    "Standard_DS14_v2": {
        "vcpu": 16, "ram_gib": 112, "dbu_count": 4.00, "category": "memory_optimized", "series": "DSv2",
        "payg_total": 3.463, "1year_total": 3.081, "3year_total": 2.746, "spot_total": 2.164
    },
    "Standard_DS15_v2": {
        "vcpu": 20, "ram_gib": 140, "dbu_count": 5.00, "category": "memory_optimized", "series": "DSv2",
        "payg_total": 4.329, "1year_total": 3.851, "3year_total": 3.433, "spot_total": 2.706
    },

    # Compute Optimized - Fsv2 series
    "Standard_F4s_v2": {
        "vcpu": 4, "ram_gib": 8, "dbu_count": 0.75, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 0.523, "1year_total": 0.477, "3year_total": 0.438, "spot_total": 0.383
    },
    "Standard_F8s_v2": {
        "vcpu": 8, "ram_gib": 16, "dbu_count": 1.50, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 1.045, "1year_total": 0.954, "3year_total": 0.875, "spot_total": 0.765
    },
    "Standard_F16s_v2": {
        "vcpu": 16, "ram_gib": 32, "dbu_count": 3.00, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 2.089, "1year_total": 1.908, "3year_total": 1.749, "spot_total": 1.530
    },
    "Standard_F32s_v2": {
        "vcpu": 32, "ram_gib": 64, "dbu_count": 6.00, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 4.178, "1year_total": 3.815, "3year_total": 3.497, "spot_total": 3.059
    },
    "Standard_F64s_v2": {
        "vcpu": 64, "ram_gib": 128, "dbu_count": 12.00, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 8.356, "1year_total": 7.630, "3year_total": 6.994, "spot_total": 6.117
    },
    "Standard_F72s_v2": {
        "vcpu": 72, "ram_gib": 144, "dbu_count": 13.50, "category": "compute_optimized", "series": "Fsv2",
        "payg_total": 9.401, "1year_total": 8.584, "3year_total": 7.868, "spot_total": 6.882
    },
}


def calculate_vm_cost(total_cost: float, dbu_count: float, dbu_rate: float = 0.468) -> float:
    """Calculate VM-only cost by subtracting DBU cost from total.

    Args:
        total_cost: Total price including VM + DBU
        dbu_count: Number of DBUs
        dbu_rate: DBU rate for All-Purpose Premium (€0.468/DBU-hour)

    Returns:
        VM-only cost per hour
    """
    dbu_cost = dbu_count * dbu_rate
    return total_cost - dbu_cost


def generate_instance_pricing() -> Dict[str, Any]:
    """Generate structured instance pricing data."""
    instances = {}

    for instance_name, data in ALL_PURPOSE_INSTANCES.items():
        dbu_rate_premium = 0.468  # All-Purpose Premium

        # Calculate VM-only prices by subtracting DBU cost
        vm_payg = calculate_vm_cost(data["payg_total"], data["dbu_count"], dbu_rate_premium)
        vm_1year = calculate_vm_cost(data["1year_total"], data["dbu_count"], dbu_rate_premium)
        vm_3year = calculate_vm_cost(data["3year_total"], data["dbu_count"], dbu_rate_premium)
        vm_spot = calculate_vm_cost(data["spot_total"], data["dbu_count"], dbu_rate_premium)

        instances[instance_name] = {
            "vcpu": data["vcpu"],
            "ram_gib": data["ram_gib"],
            "category": data["category"],
            "series": data["series"],
            "dbu_count": data["dbu_count"],
            "vm_prices": {
                "pay_as_you_go": round(vm_payg, 3),
                "1_year_reserved": round(vm_1year, 3),
                "3_year_reserved": round(vm_3year, 3),
                "spot": round(vm_spot, 3)
            },
            "total_prices_all_purpose_premium": {
                "pay_as_you_go": data["payg_total"],
                "1_year_reserved": data["1year_total"],
                "3_year_reserved": data["3year_total"],
                "spot": data["spot_total"]
            }
        }

    return instances


def update_pricing_json():
    """Update pricing_data.json with instance pricing."""
    # Load existing pricing data
    pricing_file = Path(__file__).parent.parent / "src" / "dbcost" / "pricing_data.json"

    with open(pricing_file, "r", encoding="utf-8") as f:
        pricing_data = json.load(f)

    # Add instance pricing
    pricing_data["instances"] = {
        "all_purpose_compute": generate_instance_pricing()
    }

    # Update metadata
    pricing_data["version"] = "1.1"
    pricing_data["last_updated"] = "2024-01"

    # Write back to file
    with open(pricing_file, "w", encoding="utf-8") as f:
        json.dump(pricing_data, f, indent=2, ensure_ascii=False)

    print(f"✓ Updated {pricing_file}")
    print(f"✓ Added {len(ALL_PURPOSE_INSTANCES)} All-Purpose Compute instances")


if __name__ == "__main__":
    update_pricing_json()