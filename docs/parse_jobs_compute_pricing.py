"""Parse Jobs Compute pricing data and update pricing_data.json.

This script parses the Jobs Compute instance pricing data and adds it to the JSON file
in a structured format alongside All-Purpose Compute pricing.
"""

import json
from pathlib import Path
from typing import Dict, Any, List, Tuple


# Jobs Compute DBU rate (Premium tier)
JOBS_COMPUTE_DBU_RATE_PREMIUM = 0.255  # EUR per DBU-hour


def parse_instance_data(data_lines: List[Tuple[str, int, int, float, float, float, float, float, str, str]]) -> Dict[str, Any]:
    """Parse instance data into structured format.

    Args:
        data_lines: List of tuples containing instance data
            (instance_name, vcpu, ram_gib, dbu_count, payg_total, 1year_total, 3year_total, spot_total, category, series)

    Returns:
        Dictionary of instance pricing data
    """
    instances = {}

    for instance_name, vcpu, ram_gib, dbu_count, payg_total, year1_total, year3_total, spot_total, category, series in data_lines:
        # Calculate VM-only prices by subtracting DBU cost
        dbu_cost = dbu_count * JOBS_COMPUTE_DBU_RATE_PREMIUM

        vm_payg = payg_total - dbu_cost
        vm_1year = year1_total - dbu_cost
        vm_3year = year3_total - dbu_cost
        vm_spot = spot_total - dbu_cost

        instances[instance_name] = {
            "vcpu": vcpu,
            "ram_gib": ram_gib,
            "category": category,
            "series": series,
            "dbu_count": dbu_count,
            "vm_prices": {
                "pay_as_you_go": round(vm_payg, 3),
                "1_year_reserved": round(vm_1year, 3),
                "3_year_reserved": round(vm_3year, 3),
                "spot": round(vm_spot, 3)
            },
            "total_prices_jobs_compute_premium": {
                "pay_as_you_go": payg_total,
                "1_year_reserved": year1_total,
                "3_year_reserved": year3_total,
                "spot": spot_total
            }
        }

    return instances


# Jobs Compute instance pricing data
# Format: (instance_name, vcpu, ram_gib, dbu_count, payg_total, 1year_total, 3year_total, spot_total, category, series)
JOBS_COMPUTE_INSTANCES = [
    # General Purpose - DSv2 series
    ("Standard_DS3_v2", 4, 14, 0.75, 0.490, 0.418, 0.356, 0.247, "general_purpose", "DSv2"),
    ("Standard_DS4_v2", 8, 28, 1.50, 0.980, 0.836, 0.711, 0.493, "general_purpose", "DSv2"),
    ("Standard_DS5_v2", 16, 56, 3.00, 1.959, 1.672, 1.422, 0.986, "general_purpose", "DSv2"),

    # General Purpose - Dv2 series
    ("Standard_D3_v2", 4, 14, 0.75, 0.490, 0.418, 0.356, 0.247, "general_purpose", "Dv2"),
    ("Standard_D4_v2", 8, 28, 1.50, 0.980, 0.836, 0.711, 0.493, "general_purpose", "Dv2"),
    ("Standard_D5_v2", 16, 56, 3.00, 1.959, 1.672, 1.422, 0.986, "general_purpose", "Dv2"),

    # General Purpose - Dsv3 series
    ("Standard_D4s_v3", 4, 16, 0.75, 0.382, 0.336, 0.296, 0.227, "general_purpose", "Dsv3"),
    ("Standard_D8s_v3", 8, 32, 1.50, 0.764, 0.672, 0.592, 0.453, "general_purpose", "Dsv3"),
    ("Standard_D16s_v3", 16, 64, 3.00, 1.527, 1.344, 1.184, 0.906, "general_purpose", "Dsv3"),
    ("Standard_D32s_v3", 32, 128, 6.00, 3.053, 2.688, 2.368, 1.812, "general_purpose", "Dsv3"),
    ("Standard_D64s_v3", 64, 256, 12.00, 6.106, 5.375, 4.735, 3.623, "general_purpose", "Dsv3"),

    # General Purpose - Dv3 series
    ("Standard_D8_v3", 8, 32, 1.50, 0.764, 0.672, 0.592, 0.453, "general_purpose", "Dv3"),
    ("Standard_D16_v3", 16, 64, 3.00, 1.527, 1.344, 1.184, 0.906, "general_purpose", "Dv3"),
    ("Standard_D32_v3", 32, 128, 6.00, 3.053, 2.688, 2.368, 1.812, "general_purpose", "Dv3"),
    ("Standard_D64_v3", 64, 256, 12.00, 6.106, 5.375, 4.735, 3.623, "general_purpose", "Dv3"),

    # General Purpose - Dasv4 series
    ("Standard_D8as_v4", 8, 32, 1.50, 0.764, 0.670, 0.580, 0.453, "general_purpose", "Dasv4"),
    ("Standard_D16as_v4", 16, 64, 3.00, 1.527, 1.339, 1.160, 0.906, "general_purpose", "Dasv4"),
    ("Standard_D32as_v4", 32, 128, 6.00, 3.053, 2.678, 2.319, 1.812, "general_purpose", "Dasv4"),
    ("Standard_D48as_v4", 48, 192, 9.00, 4.579, 4.017, 3.479, 2.717, "general_purpose", "Dasv4"),
    ("Standard_D64as_v4", 64, 256, 12.00, 6.106, 5.355, 4.638, 3.623, "general_purpose", "Dasv4"),
    ("Standard_D96as_v4", 96, 384, 18.00, 9.158, 8.033, 6.957, 5.434, "general_purpose", "Dasv4"),

    # General Purpose - Dav4 series
    ("Standard_D4a_v4", 4, 16, 0.75, 0.382, 0.335, 0.290, 0.227, "general_purpose", "Dav4"),
    ("Standard_D8a_v4", 8, 32, 1.50, 0.764, 0.670, 0.580, 0.453, "general_purpose", "Dav4"),
    ("Standard_D16a_v4", 16, 64, 3.00, 1.527, 1.339, 1.160, 0.906, "general_purpose", "Dav4"),
    ("Standard_D32a_v4", 32, 128, 6.00, 3.053, 2.678, 2.319, 1.812, "general_purpose", "Dav4"),
    ("Standard_D48a_v4", 48, 192, 9.00, 4.579, 4.017, 3.479, 2.717, "general_purpose", "Dav4"),
    ("Standard_D64a_v4", 64, 256, 12.00, 6.106, 5.355, 4.638, 3.623, "general_purpose", "Dav4"),
    ("Standard_D96a_v4", 96, 384, 18.00, 9.158, 8.033, 6.957, 5.434, "general_purpose", "Dav4"),

    # General Purpose - Ddsv4 series
    ("Standard_D4ds_v4", 4, 16, 0.75, 0.416, 0.361, 0.308, 0.233, "general_purpose", "Ddsv4"),
    ("Standard_D8ds_v4", 8, 32, 1.50, 0.832, 0.721, 0.616, 0.466, "general_purpose", "Ddsv4"),
    ("Standard_D16ds_v4", 16, 64, 3.00, 1.663, 1.441, 1.231, 0.931, "general_purpose", "Ddsv4"),
    ("Standard_D32ds_v4", 32, 128, 6.00, 3.325, 2.881, 2.462, 1.862, "general_purpose", "Ddsv4"),
    ("Standard_D48ds_v4", 48, 192, 9.00, 4.987, 4.321, 3.693, 2.793, "general_purpose", "Ddsv4"),
    ("Standard_D64ds_v4", 64, 256, 12.00, 6.650, 5.761, 4.924, 3.723, "general_purpose", "Ddsv4"),

    # General Purpose - Dadsv5 series
    ("Standard_D4ads_v5", 4, 16, 1.00, 0.461, 0.410, 0.362, 0.293, "general_purpose", "Dadsv5"),
    ("Standard_D8ads_v5", 8, 32, 2.00, 0.922, 0.820, 0.723, 0.586, "general_purpose", "Dadsv5"),
    ("Standard_D16ads_v5", 16, 64, 4.00, 1.843, 1.639, 1.445, 1.172, "general_purpose", "Dadsv5"),
    ("Standard_D32ads_v5", 32, 128, 8.00, 3.685, 3.278, 2.890, 2.344, "general_purpose", "Dadsv5"),
    ("Standard_D48ads_v5", 48, 192, 12.00, 5.528, 4.917, 4.334, 3.516, "general_purpose", "Dadsv5"),
    ("Standard_D64ads_v5", 64, 256, 16.00, 7.370, 6.555, 5.779, 4.688, "general_purpose", "Dadsv5"),
    ("Standard_D96ads_v5", 96, 384, 24.00, 11.055, 9.833, 8.668, 7.031, "general_purpose", "Dadsv5"),

    # General Purpose - Dasv5 series
    ("Standard_D4as_v5", 4, 16, 1.00, 0.427, 0.385, 0.344, 0.287, "general_purpose", "Dasv5"),
    ("Standard_D8as_v5", 8, 32, 2.00, 0.854, 0.769, 0.688, 0.574, "general_purpose", "Dasv5"),
    ("Standard_D16as_v5", 16, 64, 4.00, 1.707, 1.538, 1.375, 1.147, "general_purpose", "Dasv5"),
    ("Standard_D32as_v5", 32, 128, 8.00, 3.413, 3.076, 2.750, 2.294, "general_purpose", "Dasv5"),
    ("Standard_D48as_v5", 48, 192, 12.00, 5.120, 4.613, 4.125, 3.441, "general_purpose", "Dasv5"),
    ("Standard_D64as_v5", 64, 256, 16.00, 6.826, 6.151, 5.500, 4.587, "general_purpose", "Dasv5"),
    ("Standard_D96as_v5", 96, 384, 24.00, 10.239, 9.226, 8.250, 6.881, "general_purpose", "Dasv5"),

    # General Purpose - Ddsv5 series
    ("Standard_D4ds_v5", 4, 16, 1.00, 0.480, 0.424, 0.372, 0.297, "general_purpose", "Ddsv5"),
    ("Standard_D8ds_v5", 8, 32, 2.00, 0.959, 0.848, 0.743, 0.593, "general_purpose", "Ddsv5"),
    ("Standard_D16ds_v5", 16, 64, 4.00, 1.918, 1.696, 1.486, 1.186, "general_purpose", "Ddsv5"),
    ("Standard_D32ds_v5", 32, 128, 8.00, 3.835, 3.391, 2.972, 2.372, "general_purpose", "Ddsv5"),
    ("Standard_D48ds_v5", 48, 192, 12.00, 5.752, 5.086, 4.458, 3.557, "general_purpose", "Ddsv5"),
    ("Standard_D64ds_v5", 64, 256, 16.00, 7.669, 6.781, 5.944, 4.743, "general_purpose", "Ddsv5"),
    ("Standard_D96ds_v5", 96, 384, 24.00, 11.504, 10.171, 8.915, 7.114, "general_purpose", "Ddsv5"),

    # General Purpose - Ddv4 series
    ("Standard_D4d_v4", 4, 16, 0.75, 0.416, 0.361, 0.308, 0.233, "general_purpose", "Ddv4"),
    ("Standard_D8d_v4", 8, 32, 1.50, 0.832, 0.721, 0.616, 0.466, "general_purpose", "Ddv4"),
    ("Standard_D16d_v4", 16, 64, 3.00, 1.663, 1.441, 1.231, 0.931, "general_purpose", "Ddv4"),
    ("Standard_D32d_v4", 32, 128, 6.00, 3.325, 2.881, 2.462, 1.862, "general_purpose", "Ddv4"),
    ("Standard_D48d_v4", 48, 192, 9.00, 4.987, 4.321, 3.693, 2.793, "general_purpose", "Ddv4"),
    ("Standard_D64d_v4", 64, 256, 12.00, 6.650, 5.761, 4.924, 3.723, "general_purpose", "Ddv4"),

    # General Purpose - Dsv5 series
    ("Standard_D4s_v5", 4, 16, 1.00, 0.446, 0.399, 0.354, 0.291, "general_purpose", "Dsv5"),
    ("Standard_D8s_v5", 8, 32, 2.00, 0.891, 0.797, 0.708, 0.581, "general_purpose", "Dsv5"),
    ("Standard_D16s_v5", 16, 64, 4.00, 1.782, 1.594, 1.415, 1.161, "general_purpose", "Dsv5"),
    ("Standard_D32s_v5", 32, 128, 8.00, 3.563, 3.188, 2.829, 2.322, "general_purpose", "Dsv5"),
    ("Standard_D48s_v5", 48, 192, 12.00, 5.344, 4.781, 4.244, 3.482, "general_purpose", "Dsv5"),
    ("Standard_D64s_v5", 64, 256, 16.00, 7.126, 6.375, 5.658, 4.643, "general_purpose", "Dsv5"),
    ("Standard_D96s_v5", 96, 384, 24.00, 10.688, 9.562, 8.487, 6.964, "general_purpose", "Dsv5"),

    # General Purpose - Dpdsv6 series
    ("Standard_D4pds_v6", 4, 16, 1.17, 0.482, 0.423, 0.385, 0.333, "general_purpose", "Dpdsv6"),
    ("Standard_D8pds_v6", 8, 32, 2.34, 0.963, 0.846, 0.769, 0.665, "general_purpose", "Dpdsv6"),
    ("Standard_D16pds_v6", 16, 64, 4.68, 1.924, 1.690, 1.537, 1.329, "general_purpose", "Dpdsv6"),
    ("Standard_D32pds_v6", 32, 128, 9.36, 3.847, 3.380, 3.073, 2.657, "general_purpose", "Dpdsv6"),
    ("Standard_D48pds_v6", 48, 192, 14.04, 5.771, 5.070, 4.610, 3.985, "general_purpose", "Dpdsv6"),
    ("Standard_D64pds_v6", 64, 256, 18.72, 7.694, 6.759, 6.146, 5.313, "general_purpose", "Dpdsv6"),
    ("Standard_D96pds_v6", 96, 384, 28.08, 11.540, 10.139, 9.219, 7.969, "general_purpose", "Dpdsv6"),

    # General Purpose - Dpsv6 series
    ("Standard_D4ps_v6", 4, 16, 1.17, 0.438, 0.394, 0.364, 0.325, "general_purpose", "Dpsv6"),
    ("Standard_D8ps_v6", 8, 32, 2.34, 0.876, 0.787, 0.728, 0.649, "general_purpose", "Dpsv6"),
    ("Standard_D16ps_v6", 16, 64, 4.68, 1.751, 1.573, 1.456, 1.297, "general_purpose", "Dpsv6"),
    ("Standard_D32ps_v6", 32, 128, 9.36, 3.502, 3.145, 2.911, 2.593, "general_purpose", "Dpsv6"),
    ("Standard_D48ps_v6", 48, 192, 14.04, 5.252, 4.717, 4.366, 3.889, "general_purpose", "Dpsv6"),
    ("Standard_D64ps_v6", 64, 256, 18.72, 7.003, 6.290, 5.821, 5.185, "general_purpose", "Dpsv6"),
    ("Standard_D96ps_v6", 96, 384, 28.08, 10.504, 9.434, 8.732, 7.778, "general_purpose", "Dpsv6"),

    # Memory Optimized - DSv2 series
    ("Standard_DS12_v2", 4, 28, 1.00, 0.654, 0.558, 0.475, 0.329, "memory_optimized", "DSv2"),
    ("Standard_DS13_v2", 8, 56, 2.00, 1.307, 1.116, 0.948, 0.658, "memory_optimized", "DSv2"),
    ("Standard_DS14_v2", 16, 112, 4.00, 2.613, 2.231, 1.896, 1.315, "memory_optimized", "DSv2"),
    ("Standard_DS15_v2", 20, 140, 5.00, 3.266, 2.789, 2.370, 1.643, "memory_optimized", "DSv2"),

    # Memory Optimized - Dv2 series
    ("Standard_D12_v2", 4, 28, 1.00, 0.654, 0.558, 0.475, 0.329, "memory_optimized", "Dv2"),
    ("Standard_D13_v2", 8, 56, 2.00, 1.307, 1.116, 0.948, 0.658, "memory_optimized", "Dv2"),
    ("Standard_D14_v2", 16, 112, 4.00, 2.613, 2.231, 1.896, 1.315, "memory_optimized", "Dv2"),
    ("Standard_D15_v2", 20, 140, 5.00, 3.266, 2.789, 2.370, 1.643, "memory_optimized", "Dv2"),

    # Memory Optimized - Easv4 series
    ("Standard_E4as_v4", 4, 32, 1.00, 0.507, 0.426, 0.375, 0.302, "memory_optimized", "Easv4"),
    ("Standard_E8as_v4", 8, 64, 2.00, 1.014, 0.851, 0.749, 0.603, "memory_optimized", "Easv4"),
    ("Standard_E16as_v4", 16, 128, 4.00, 2.027, 1.701, 1.497, 1.206, "memory_optimized", "Easv4"),
    ("Standard_E20as_v4", 20, 160, 5.00, 2.533, 2.126, 1.871, 1.508, "memory_optimized", "Easv4"),
    ("Standard_E32as_v4", 32, 256, 8.00, 4.053, 3.401, 2.993, 2.412, "memory_optimized", "Easv4"),
    ("Standard_E48as_v4", 48, 384, 12.00, 6.079, 5.101, 4.489, 3.618, "memory_optimized", "Easv4"),
    ("Standard_E64as_v4", 64, 512, 16.00, 8.105, 6.801, 5.985, 4.823, "memory_optimized", "Easv4"),
    ("Standard_E96as_v4", 96, 672, 24.00, 12.157, 10.202, 8.977, 7.235, "memory_optimized", "Easv4"),

    # Memory Optimized - Easv5 series
    ("Standard_E4as_v5", 4, 32, 1.50, 0.609, 0.536, 0.491, 0.425, "memory_optimized", "Easv5"),
    ("Standard_E8as_v5", 8, 64, 2.75, 1.154, 1.008, 0.918, 0.785, "memory_optimized", "Easv5"),
    ("Standard_E16as_v5", 16, 128, 5.50, 2.307, 2.016, 1.835, 1.570, "memory_optimized", "Easv5"),
    ("Standard_E20as_v5", 20, 160, 7.00, 2.915, 2.552, 2.326, 1.994, "memory_optimized", "Easv5"),
    ("Standard_E32as_v5", 32, 256, 11.00, 4.613, 4.032, 3.670, 3.139, "memory_optimized", "Easv5"),
    ("Standard_E48as_v5", 48, 384, 16.50, 6.920, 6.048, 5.504, 4.708, "memory_optimized", "Easv5"),
    ("Standard_E64as_v5", 64, 512, 22.00, 9.226, 8.064, 7.339, 6.278, "memory_optimized", "Easv5"),
    ("Standard_E96as_v5", 96, 672, 33.00, 13.839, 12.095, 11.008, 9.416, "memory_optimized", "Easv5"),

    # Memory Optimized - Eadsv5 series
    ("Standard_E4ads_v5", 4, 32, 1.50, 0.643, 0.562, 0.508, 0.431, "memory_optimized", "Eadsv5"),
    ("Standard_E8ads_v5", 8, 64, 2.75, 1.222, 1.059, 0.953, 0.798, "memory_optimized", "Eadsv5"),
    ("Standard_E16ads_v5", 16, 128, 5.50, 2.443, 2.118, 1.905, 1.595, "memory_optimized", "Eadsv5"),
    ("Standard_E20ads_v5", 20, 160, 7.00, 3.085, 2.679, 2.413, 2.025, "memory_optimized", "Eadsv5"),
    ("Standard_E32ads_v5", 32, 256, 11.00, 4.885, 4.235, 3.809, 3.189, "memory_optimized", "Eadsv5"),
    ("Standard_E48ads_v5", 48, 384, 16.50, 7.328, 6.352, 5.713, 4.784, "memory_optimized", "Eadsv5"),
    ("Standard_E64ads_v5", 64, 512, 22.00, 9.770, 8.469, 7.617, 6.378, "memory_optimized", "Eadsv5"),
    ("Standard_E96ads_v5", 96, 672, 33.00, 14.655, 12.703, 11.425, 9.567, "memory_optimized", "Eadsv5"),

    # Memory Optimized - Esv3 series
    ("Standard_E8s_v3", 8, 64, 2.00, 1.041, 0.913, 0.802, 0.608, "memory_optimized", "Esv3"),
    ("Standard_E16s_v3", 16, 128, 4.00, 2.081, 1.826, 1.604, 1.216, "memory_optimized", "Esv3"),
    ("Standard_E32s_v3", 32, 256, 8.00, 4.161, 3.652, 3.207, 2.432, "memory_optimized", "Esv3"),
    ("Standard_E64s_v3", 64, 432, 16.00, 7.894, 6.978, 6.177, 4.785, "memory_optimized", "Esv3"),

    # Memory Optimized - Ev3 series
    ("Standard_E8_v3", 8, 64, 2.00, 1.041, 0.913, 0.802, 0.608, "memory_optimized", "Ev3"),
    ("Standard_E16_v3", 16, 128, 4.00, 2.081, 1.826, 1.604, 1.216, "memory_optimized", "Ev3"),
    ("Standard_E32_v3", 32, 256, 8.00, 4.161, 3.652, 3.207, 2.432, "memory_optimized", "Ev3"),
    ("Standard_E64_v3", 64, 432, 16.00, 7.894, 6.978, 6.177, 4.785, "memory_optimized", "Ev3"),

    # Compute Optimized - Fsv2 series
    ("Standard_F4s_v2", 4, 8, 0.75, 0.363, 0.318, 0.278, 0.223, "compute_optimized", "Fsv2"),
    ("Standard_F8s_v2", 8, 16, 1.50, 0.726, 0.636, 0.556, 0.446, "compute_optimized", "Fsv2"),
    ("Standard_F16s_v2", 16, 32, 3.00, 1.452, 1.271, 1.111, 0.892, "compute_optimized", "Fsv2"),
    ("Standard_F32s_v2", 32, 64, 6.00, 2.904, 2.541, 2.223, 1.784, "compute_optimized", "Fsv2"),
    ("Standard_F64s_v2", 64, 128, 12.00, 5.807, 5.081, 4.444, 3.567, "compute_optimized", "Fsv2"),
    ("Standard_F72s_v2", 72, 144, 13.50, 6.532, 5.716, 5.000, 4.013, "compute_optimized", "Fsv2"),

    # Compute Optimized - F series
    ("Standard_F4", 4, 8, 0.50, 0.300, 0.258, 0.222, 0.160, "compute_optimized", "F"),
    ("Standard_F8", 8, 16, 1.00, 0.599, 0.516, 0.444, 0.319, "compute_optimized", "F"),
    ("Standard_F16", 16, 32, 2.00, 1.197, 1.032, 0.888, 0.637, "compute_optimized", "F"),

    # Compute Optimized - Fs series
    ("Standard_F4s", 4, 8, 0.50, 0.300, 0.258, 0.222, 0.160, "compute_optimized", "Fs"),
    ("Standard_F8s", 8, 16, 1.00, 0.599, 0.516, 0.444, 0.319, "compute_optimized", "Fs"),
    ("Standard_F16s", 16, 32, 2.00, 1.197, 1.032, 0.888, 0.637, "compute_optimized", "Fs"),

    # Storage Optimized - Lsv2 series
    ("Standard_L8s_v2", 8, 64, 2.00, 1.126, 0.962, 0.821, 0.624, "storage_optimized", "Lsv2"),
    ("Standard_L16s_v2", 16, 128, 4.00, 2.251, 1.923, 1.641, 1.248, "storage_optimized", "Lsv2"),
    ("Standard_L32s_v2", 32, 256, 8.00, 4.501, 3.846, 3.282, 2.495, "storage_optimized", "Lsv2"),
    ("Standard_L64s_v2", 64, 512, 16.00, 9.002, 7.692, 6.563, 4.989, "storage_optimized", "Lsv2"),
    ("Standard_L80s_v2", 80, 640, 20.00, 11.252, 9.614, 8.204, 6.237, "storage_optimized", "Lsv2"),

    # Storage Optimized - Lasv3 series
    ("Standard_L8as_v3", 8, 64, 2.75, 1.317, 1.153, 1.012, 0.815, "storage_optimized", "Lasv3"),
    ("Standard_L16as_v3", 16, 128, 5.50, 2.633, 2.306, 2.024, 1.630, "storage_optimized", "Lasv3"),
    ("Standard_L32as_v3", 32, 256, 11.00, 5.266, 4.611, 4.047, 3.260, "storage_optimized", "Lasv3"),
    ("Standard_L48as_v3", 48, 384, 16.50, 7.899, 6.916, 6.070, 4.889, "storage_optimized", "Lasv3"),
    ("Standard_L64as_v3", 64, 512, 22.00, 10.532, 9.221, 8.093, 6.519, "storage_optimized", "Lasv3"),
    ("Standard_L80as_v3", 80, 640, 27.50, 13.164, 11.527, 10.116, 8.149, "storage_optimized", "Lasv3"),

    # Storage Optimized - Lsv3 series
    ("Standard_L8s_v3", 8, 64, 2.75, 1.388, 1.206, 1.048, 0.829, "storage_optimized", "Lsv3"),
    ("Standard_L16s_v3", 16, 128, 5.50, 2.776, 2.411, 2.096, 1.657, "storage_optimized", "Lsv3"),
    ("Standard_L32s_v3", 32, 256, 11.00, 5.552, 4.821, 4.191, 3.313, "storage_optimized", "Lsv3"),
    ("Standard_L48s_v3", 48, 384, 16.50, 8.327, 7.231, 6.286, 4.969, "storage_optimized", "Lsv3"),
    ("Standard_L64s_v3", 64, 512, 22.00, 11.103, 9.641, 8.381, 6.625, "storage_optimized", "Lsv3"),
    ("Standard_L80s_v3", 80, 640, 27.50, 13.878, 12.051, 10.476, 8.281, "storage_optimized", "Lsv3"),

    # GPU - NC A100 v4 series
    ("Standard_NC24ads_A100_v4", 24, 220, 10.00, 6.452, 5.798, 4.957, 3.271, "gpu", "NC_A100_v4"),
    ("Standard_NC48ads_A100_v4", 48, 440, 20.00, 12.904, 11.596, 9.914, 6.542, "gpu", "NC_A100_v4"),
    ("Standard_NC96ads_A100_v4", 96, 880, 44.00, 26.826, 24.210, 20.846, 14.103, "gpu", "NC_A100_v4"),

    # GPU - NCas_T4_v3 series
    ("Standard_NC4as_T4_v3", 4, 28, 1.00, 0.778, 0.609, 0.532, 0.407, "gpu", "NCas_T4_v3"),
    ("Standard_NC8as_T4_v3", 8, 56, 1.50, 1.129, 0.887, 0.778, 0.599, "gpu", "NCas_T4_v3"),
    ("Standard_NC16as_T4_v3", 16, 110, 2.50, 1.834, 1.446, 1.271, 0.985, "gpu", "NCas_T4_v3"),
    ("Standard_NC64as_T4_v3", 64, 440, 10.00, 6.865, 5.468, 4.833, 3.801, "gpu", "NCas_T4_v3"),

    # GPU - NCsv3 series
    ("Standard_NC6s_v3", 6, 112, 5.00, 4.318, 3.562, 3.037, 1.837, "gpu", "NCsv3"),
    ("Standard_NC12s_v3", 12, 224, 10.00, 8.635, 7.124, 6.074, 3.674, "gpu", "NCsv3"),
    ("Standard_NC24s_v3", 24, 448, 20.00, 17.270, 14.248, 12.149, 7.349, "gpu", "NCsv3"),

    # GPU - NVads A10 v5 series
    ("Standard_NV36ads_A10_v5", 36, 440, 4.00, 4.420, 3.850, 3.117, 1.648, "gpu", "NVads_A10_v5"),
    ("Standard_NV36adms_A10_v5", 36, 880, 6.00, 6.332, 5.527, 4.492, 2.418, "gpu", "NVads_A10_v5"),
    ("Standard_NV72ads_A10_v5", 72, 880, 8.00, 8.966, 7.805, 6.313, 3.320, "gpu", "NVads_A10_v5"),
]


def update_pricing_json():
    """Update pricing_data.json with Jobs Compute instance pricing."""
    # Load existing pricing data
    pricing_file = Path(__file__).parent.parent / "src" / "dbcost" / "pricing_data.json"

    with open(pricing_file, "r", encoding="utf-8") as f:
        pricing_data = json.load(f)

    # Parse and add Jobs Compute instance pricing
    jobs_compute_instances = parse_instance_data(JOBS_COMPUTE_INSTANCES)

    # Ensure instances section exists
    if "instances" not in pricing_data:
        pricing_data["instances"] = {}

    pricing_data["instances"]["jobs_compute"] = jobs_compute_instances

    # Update metadata
    pricing_data["version"] = "1.2"
    pricing_data["last_updated"] = "2024-01"

    # Write back to file
    with open(pricing_file, "w", encoding="utf-8") as f:
        json.dump(pricing_data, f, indent=2, ensure_ascii=False)

    print(f"✓ Updated {pricing_file}")
    print(f"✓ Added {len(JOBS_COMPUTE_INSTANCES)} Jobs Compute instances")

    # Print summary by category
    categories = {}
    for _, _, _, _, _, _, _, _, category, _ in JOBS_COMPUTE_INSTANCES:
        categories[category] = categories.get(category, 0) + 1

    print("\n📊 Instances by category:")
    for category, count in sorted(categories.items()):
        print(f"  - {category}: {count} instances")


if __name__ == "__main__":
    update_pricing_json()
