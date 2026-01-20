
⏺ I'll enhance the API code to fetch both VM prices and DBU costs, then calculate the total Databricks cost.

  import requests
  import pandas as pd
  from typing import List, Dict, Optional, Tuple
  from dataclasses import dataclass
  import json

  @dataclass
  class DatabricksVMMapping:
      """Mapping of common Databricks VM types"""
      # Azure VM series commonly used with Databricks
      STANDARD_SERIES = [
          'Standard_DS3_v2',
          'Standard_DS4_v2',
          'Standard_DS5_v2',
          'Standard_D4s_v3',
          'Standard_D8s_v3',
          'Standard_D16s_v3',
          'Standard_E4s_v3',
          'Standard_E8s_v3',
          'Standard_F4s',
          'Standard_F8s',
          'Standard_L4s',
          'Standard_L8s'
      ]

  class AzureDatabricksPricingFetcher:
      """
      Comprehensive Azure Databricks pricing fetcher
      Fetches both DBU and VM costs for total cost calculation
      """

      BASE_URL = "https://prices.azure.com/api/retail/prices"

      def __init__(self, region: str = "francecentral", currency: str = "EUR"):
          self.region = region
          self.currency = currency
          self.dbu_prices = {}
          self.vm_prices = {}

      def fetch_prices(self, service_name: str, additional_filters: str = "") -> List[Dict]:
          """
          Generic method to fetch pricing with pagination support
          
          Args:
              service_name: Service name to filter (e.g., 'Azure Databricks', 'Virtual Machines')
              additional_filters: Additional OData filter conditions
              
          Returns:
              List of pricing items
          """
          all_prices = []

          # Build filter query
          filter_query = (
              f"serviceName eq '{service_name}' "
              f"and armRegionName eq '{self.region}' "
              f"and currencyCode eq '{self.currency}'"
          )

          if additional_filters:
              filter_query += f" and {additional_filters}"

          url = self.BASE_URL
          params = {'$filter': filter_query}

          print(f"Fetching {service_name} pricing for {self.region} in {self.currency}...")

          # Handle pagination (API returns max 1000 records per page)
          page_count = 0
          while url:
              try:
                  response = requests.get(url, params=params, timeout=30)
                  response.raise_for_status()
                  data = response.json()

                  items = data.get('Items', [])
                  all_prices.extend(items)
                  page_count += 1

                  print(f"  - Fetched page {page_count}: {len(items)} items")

                  # Get next page if exists
                  url = data.get('NextPageLink')
                  params = None  # NextPageLink includes full URL with params

              except requests.exceptions.RequestException as e:
                  print(f"Error fetching pricing: {e}")
                  break

          print(f"Total items fetched: {len(all_prices)}")
          return all_prices

      def fetch_dbu_pricing(self) -> pd.DataFrame:
          """Fetch Azure Databricks DBU pricing"""
          prices = self.fetch_prices('Azure Databricks')

          parsed_data = []
          for item in prices:
              # Parse meter name to identify workload type
              meter_name = item.get('meterName', '')
              product_name = item.get('productName', '')
              sku_name = item.get('skuName', '')

              parsed_data.append({
                  'workload_type': meter_name,
                  'product_name': product_name,
                  'sku_name': sku_name,
                  'tier': self._extract_tier(sku_name),
                  'dbu_price_per_hour': item.get('retailPrice', 0),
                  'unit_of_measure': item.get('unitOfMeasure'),
                  'currency': item.get('currencyCode'),
                  'region': item.get('armRegionName'),
                  'effective_date': item.get('effectiveStartDate'),
                  'price_type': item.get('type')
              })

          df = pd.DataFrame(parsed_data)

          # Filter for hourly DBU pricing
          df = df[df['unit_of_measure'].str.contains('Hour', case=False, na=False)]

          # Store in dictionary for quick lookup
          for _, row in df.iterrows():
              key = f"{row['workload_type']}_{row['tier']}"
              self.dbu_prices[key] = row['dbu_price_per_hour']

          return df

      def fetch_vm_pricing(self, vm_types: Optional[List[str]] = None) -> pd.DataFrame:
          """
          Fetch Azure Virtual Machine pricing
          
          Args:
              vm_types: List of VM types to fetch. If None, fetches common Databricks VMs
              
          Returns:
              DataFrame with VM pricing
          """
          if vm_types is None:
              vm_types = DatabricksVMMapping.STANDARD_SERIES

          # Build filter for specific VM types
          vm_filter = " or ".join([f"armSkuName eq '{vm}'" for vm in vm_types])

          # Additional filter for Windows/Linux OS
          additional_filters = f"({vm_filter}) and priceType eq 'Consumption'"

          prices = self.fetch_prices('Virtual Machines', additional_filters)

          parsed_data = []
          for item in prices:
              # Filter for compute (not storage/network)
              if 'Compute' in item.get('meterName', ''):
                  parsed_data.append({
                      'vm_type': item.get('armSkuName'),
                      'vm_size': item.get('skuName'),
                      'os_type': self._extract_os_type(item),
                      'vm_price_per_hour': item.get('retailPrice', 0),
                      'unit_of_measure': item.get('unitOfMeasure'),
                      'currency': item.get('currencyCode'),
                      'region': item.get('armRegionName'),
                      'product_name': item.get('productName'),
                      'meter_name': item.get('meterName')
                  })

          df = pd.DataFrame(parsed_data)

          # Store in dictionary for quick lookup
          for _, row in df.iterrows():
              key = f"{row['vm_type']}_{row['os_type']}"
              self.vm_prices[key] = row['vm_price_per_hour']

          return df

      def calculate_total_cost(
          self, 
          workload_type: str,
          tier: str,
          vm_type: str,
          os_type: str = 'Linux',
          duration_hours: float = 1.0,
          num_nodes: int = 1,
          cluster_utilization: float = 1.0
      ) -> Dict:
          """
          Calculate total Databricks cost (VM + DBU)
          
          Args:
              workload_type: DBU workload type (e.g., 'Jobs Compute', 'All-Purpose Compute')
              tier: Databricks tier ('Premium' or 'Standard')
              vm_type: Azure VM type (e.g., 'Standard_DS3_v2')
              os_type: Operating system ('Linux' or 'Windows')
              duration_hours: Expected workload duration in hours
              num_nodes: Number of cluster nodes
              cluster_utilization: Cluster utilization factor (0.0 to 1.0)
              
          Returns:
              Dictionary with cost breakdown
          """
          # Get DBU price
          dbu_key = f"{workload_type}_{tier}"
          dbu_price_per_hour = self.dbu_prices.get(dbu_key, 0)

          # Get VM price
          vm_key = f"{vm_type}_{os_type}"
          vm_price_per_hour = self.vm_prices.get(vm_key, 0)

          if dbu_price_per_hour == 0:
              print(f"Warning: DBU price not found for {dbu_key}")
              print(f"Available DBU keys: {list(self.dbu_prices.keys())[:5]}...")

          if vm_price_per_hour == 0:
              print(f"Warning: VM price not found for {vm_key}")
              print(f"Available VM keys: {list(self.vm_prices.keys())[:5]}...")

          # Calculate costs
          dbu_cost = dbu_price_per_hour * duration_hours * num_nodes * cluster_utilization
          vm_cost = vm_price_per_hour * duration_hours * num_nodes * cluster_utilization
          total_cost = dbu_cost + vm_cost

          return {
              'workload_type': workload_type,
              'tier': tier,
              'vm_type': vm_type,
              'os_type': os_type,
              'duration_hours': duration_hours,
              'num_nodes': num_nodes,
              'cluster_utilization': cluster_utilization,
              'dbu_price_per_hour': dbu_price_per_hour,
              'vm_price_per_hour': vm_price_per_hour,
              'dbu_cost_total': round(dbu_cost, 2),
              'vm_cost_total': round(vm_cost, 2),
              'total_cost': round(total_cost, 2),
              'currency': self.currency,
              'cost_breakdown': {
                  'dbu_percentage': round((dbu_cost / total_cost * 100) if total_cost > 0 else 0, 1),
                  'vm_percentage': round((vm_cost / total_cost * 100) if total_cost > 0 else 0, 1)
              }
          }

      def estimate_workload_cost(
          self,
          workload_config: Dict
      ) -> Dict:
          """
          Estimate cost for a Databricks workload with multiple scenarios
          
          Args:
              workload_config: Dictionary with workload configuration
              
          Returns:
              Cost estimation results
          """
          base_cost = self.calculate_total_cost(**workload_config)

          # Calculate cost for different utilization scenarios
          scenarios = {}
          for utilization in [0.5, 0.75, 1.0]:
              config = workload_config.copy()
              config['cluster_utilization'] = utilization
              cost = self.calculate_total_cost(**config)
              scenarios[f'{int(utilization*100)}%_utilization'] = cost

          return {
              'base_estimate': base_cost,
              'scenarios': scenarios
          }

      def _extract_tier(self, sku_name: str) -> str:
          """Extract tier from SKU name"""
          if 'Premium' in sku_name:
              return 'Premium'
          elif 'Standard' in sku_name:
              return 'Standard'
          return 'Unknown'

      def _extract_os_type(self, item: Dict) -> str:
          """Extract OS type from pricing item"""
          product_name = item.get('productName', '').lower()
          if 'windows' in product_name:
              return 'Windows'
          return 'Linux'

      def get_workload_recommendations(self, vm_type: str) -> Dict:
          """
          Get workload-specific recommendations based on VM type
          
          Args:
              vm_type: Azure VM type
              
          Returns:
              Recommendations dictionary
          """
          # VM series categorization
          vm_categories = {
              'D-series': 'General purpose - balanced CPU-to-memory',
              'E-series': 'Memory optimized - high memory-to-CPU',
              'F-series': 'Compute optimized - high CPU-to-memory',
              'L-series': 'Storage optimized - high disk throughput'
          }

          category = None
          for series, description in vm_categories.items():
              if vm_type.startswith(f'Standard_{series[0]}'):
                  category = description
                  break

          return {
              'vm_type': vm_type,
              'category': category or 'Unknown',
              'recommended_for': self._get_workload_recommendations(vm_type)
          }

      def _get_workload_recommendations(self, vm_type: str) -> List[str]:
          """Map VM types to recommended workloads"""
          if vm_type.startswith('Standard_D'):
              return ['General ETL', 'Data Engineering', 'Interactive Analytics']
          elif vm_type.startswith('Standard_E'):
              return ['Large-scale analytics', 'In-memory processing', 'Machine Learning']
          elif vm_type.startswith('Standard_F'):
              return ['Compute-intensive jobs', 'Batch processing', 'High-performance computing']
          elif vm_type.startswith('Standard_L'):
              return ['High I/O workloads', 'Streaming', 'Large data ingestion']
          return ['General purpose']

      def export_pricing_data(self, filename_prefix: str = 'databricks_pricing'):
          """Export all pricing data to CSV files"""
          timestamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')

          # Export DBU pricing
          if self.dbu_prices:
              dbu_df = pd.DataFrame([
                  {'key': k, 'dbu_price_per_hour': v}
                  for k, v in self.dbu_prices.items()
              ])
              dbu_file = f"{filename_prefix}_dbu_{timestamp}.csv"
              dbu_df.to_csv(dbu_file, index=False)
              print(f"DBU pricing saved to: {dbu_file}")

          # Export VM pricing
          if self.vm_prices:
              vm_df = pd.DataFrame([
                  {'key': k, 'vm_price_per_hour': v}
                  for k, v in self.vm_prices.items()
              ])
              vm_file = f"{filename_prefix}_vm_{timestamp}.csv"
              vm_df.to_csv(vm_file, index=False)
              print(f"VM pricing saved to: {vm_file}")


  class DatabricksCostEstimator:
      """High-level cost estimator for common Databricks scenarios"""

      def __init__(self, fetcher: AzureDatabricksPricingFetcher):
          self.fetcher = fetcher

      def estimate_etl_job(
          self, 
          data_volume_gb: float,
          processing_speed_gb_per_hour: float = 100,
          vm_type: str = 'Standard_DS3_v2',
          num_workers: int = 4,
          tier: str = 'Premium'
      ) -> Dict:
          """
          Estimate cost for an ETL job
          
          Args:
              data_volume_gb: Amount of data to process (GB)
              processing_speed_gb_per_hour: Expected processing speed
              vm_type: VM type for cluster
              num_workers: Number of worker nodes
              tier: Databricks tier
              
          Returns:
              Cost estimation
          """
          # Calculate duration based on data volume and processing speed
          duration_hours = data_volume_gb / processing_speed_gb_per_hour

          config = {
              'workload_type': 'Jobs Compute',
              'tier': tier,
              'vm_type': vm_type,
              'os_type': 'Linux',
              'duration_hours': duration_hours,
              'num_nodes': num_workers + 1,  # +1 for driver node
              'cluster_utilization': 0.85  # Typical ETL utilization
          }

          return self.fetcher.calculate_total_cost(**config)

      def estimate_streaming_pipeline(
          self,
          hours_per_day: float = 24,
          days_per_month: int = 30,
          vm_type: str = 'Standard_DS4_v2',
          num_workers: int = 2,
          tier: str = 'Premium'
      ) -> Dict:
          """Estimate cost for continuous streaming pipeline"""

          total_hours = hours_per_day * days_per_month

          config = {
              'workload_type': 'Jobs Compute',  # or use DLT pricing if available
              'tier': tier,
              'vm_type': vm_type,
              'os_type': 'Linux',
              'duration_hours': total_hours,
              'num_nodes': num_workers + 1,
              'cluster_utilization': 0.7  # Lower utilization for streaming
          }

          return self.fetcher.calculate_total_cost(**config)

      def estimate_ml_training(
          self,
          training_hours: float,
          vm_type: str = 'Standard_E8s_v3',  # Memory-optimized for ML
          num_workers: int = 8,
          tier: str = 'Premium'
      ) -> Dict:
          """Estimate cost for ML model training"""

          config = {
              'workload_type': 'Model Training',
              'tier': tier,
              'vm_type': vm_type,
              'os_type': 'Linux',
              'duration_hours': training_hours,
              'num_nodes': num_workers + 1,
              'cluster_utilization': 0.95  # High utilization for ML training
          }

          return self.fetcher.calculate_total_cost(**config)

      def compare_vm_types(
          self,
          workload_type: str,
          tier: str,
          duration_hours: float,
          vm_types: List[str],
          num_nodes: int = 3
      ) -> pd.DataFrame:
          """Compare costs across different VM types"""

          results = []
          for vm_type in vm_types:
              config = {
                  'workload_type': workload_type,
                  'tier': tier,
                  'vm_type': vm_type,
                  'os_type': 'Linux',
                  'duration_hours': duration_hours,
                  'num_nodes': num_nodes,
                  'cluster_utilization': 1.0
              }

              cost = self.fetcher.calculate_total_cost(**config)
              results.append(cost)

          return pd.DataFrame(results).sort_values('total_cost')


  # =====================================================
  # USAGE EXAMPLES
  # =====================================================

  def main():
      """Main execution with examples"""

      print("=" * 80)
      print("Azure Databricks Complete Cost Calculator (VM + DBU)")
      print("=" * 80)
      print()

      # Initialize fetcher
      fetcher = AzureDatabricksPricingFetcher(
          region='francecentral',
          currency='EUR'
      )

      # Step 1: Fetch DBU pricing
      print("\n📊 STEP 1: Fetching DBU Pricing")
      print("-" * 80)
      dbu_df = fetcher.fetch_dbu_pricing()
      print(f"\nFetched {len(dbu_df)} DBU pricing records")
      print("\nSample DBU Pricing:")
      print(dbu_df[['workload_type', 'tier', 'dbu_price_per_hour']].head(10))

      # Step 2: Fetch VM pricing
      print("\n\n💻 STEP 2: Fetching VM Pricing")
      print("-" * 80)
      vm_df = fetcher.fetch_vm_pricing()
      print(f"\nFetched {len(vm_df)} VM pricing records")
      print("\nSample VM Pricing:")
      print(vm_df[['vm_type', 'os_type', 'vm_price_per_hour']].head(10))

      # Step 3: Calculate total cost for specific scenario
      print("\n\n💰 STEP 3: Calculate Total Cost (VM + DBU)")
      print("-" * 80)

      # Example 1: Jobs Compute workload
      print("\nExample 1: Jobs Compute Workload")
      print("-" * 40)
      cost1 = fetcher.calculate_total_cost(
          workload_type='Jobs Compute',
          tier='Premium',
          vm_type='Standard_DS3_v2',
          os_type='Linux',
          duration_hours=5.0,
          num_nodes=4,
          cluster_utilization=0.85
      )

      print(f"Workload: {cost1['workload_type']} ({cost1['tier']})")
      print(f"VM Type: {cost1['vm_type']} ({cost1['os_type']})")
      print(f"Configuration: {cost1['num_nodes']} nodes × {cost1['duration_hours']} hours")
      print(f"Cluster Utilization: {cost1['cluster_utilization']*100}%")
      print(f"\n💵 Cost Breakdown:")
      print(f"  DBU Cost:   €{cost1['dbu_cost_total']:>8.2f} ({cost1['cost_breakdown']['dbu_percentage']}%)")
      print(f"  VM Cost:    €{cost1['vm_cost_total']:>8.2f} ({cost1['cost_breakdown']['vm_percentage']}%)")
      print(f"  {'─' * 25}")
      print(f"  Total Cost: €{cost1['total_cost']:>8.2f}")

      # Example 2: All-Purpose Compute
      print("\n\nExample 2: All-Purpose Compute (Interactive)")
      print("-" * 40)
      cost2 = fetcher.calculate_total_cost(
          workload_type='All-Purpose Compute',
          tier='Premium',
          vm_type='Standard_D4s_v3',
          os_type='Linux',
          duration_hours=8.0,
          num_nodes=2,
          cluster_utilization=0.6
      )

      print(f"Workload: {cost2['workload_type']} ({cost2['tier']})")
      print(f"VM Type: {cost2['vm_type']} ({cost2['os_type']})")
      print(f"Configuration: {cost2['num_nodes']} nodes × {cost2['duration_hours']} hours")
      print(f"Cluster Utilization: {cost2['cluster_utilization']*100}%")
      print(f"\n💵 Cost Breakdown:")
      print(f"  DBU Cost:   €{cost2['dbu_cost_total']:>8.2f} ({cost2['cost_breakdown']['dbu_percentage']}%)")
      print(f"  VM Cost:    €{cost2['vm_cost_total']:>8.2f} ({cost2['cost_breakdown']['vm_percentage']}%)")
      print(f"  {'─' * 25}")
      print(f"  Total Cost: €{cost2['total_cost']:>8.2f}")

      # Step 4: High-level cost estimator
      print("\n\n🎯 STEP 4: High-Level Cost Estimates")
      print("-" * 80)

      estimator = DatabricksCostEstimator(fetcher)

      # ETL Job estimate
      print("\nETL Job Estimate (1 TB data processing):")
      print("-" * 40)
      etl_cost = estimator.estimate_etl_job(
          data_volume_gb=1000,
          processing_speed_gb_per_hour=100,
          vm_type='Standard_DS3_v2',
          num_workers=4,
          tier='Premium'
      )
      print(f"Data Volume: 1 TB")
      print(f"Estimated Duration: {etl_cost['duration_hours']:.2f} hours")
      print(f"Total Cost: €{etl_cost['total_cost']:.2f}")

      # Streaming pipeline estimate
      print("\n\nStreaming Pipeline Estimate (24/7 for 30 days):")
      print("-" * 40)
      stream_cost = estimator.estimate_streaming_pipeline(
          hours_per_day=24,
          days_per_month=30,
          vm_type='Standard_DS4_v2',
          num_workers=2,
          tier='Premium'
      )
      print(f"Duration: {stream_cost['duration_hours']:.0f} hours (30 days)")
      print(f"Monthly Cost: €{stream_cost['total_cost']:.2f}")

      # ML Training estimate
      print("\n\nML Training Estimate (24 hours training):")
      print("-" * 40)
      ml_cost = estimator.estimate_ml_training(
          training_hours=24,
          vm_type='Standard_E8s_v3',
          num_workers=8,
          tier='Premium'
      )
      print(f"Training Duration: 24 hours")
      print(f"Total Cost: €{ml_cost['total_cost']:.2f}")

      # Step 5: VM comparison
      print("\n\n📊 STEP 5: VM Type Comparison")
      print("-" * 80)

      vm_types_to_compare = [
          'Standard_DS3_v2',
          'Standard_D4s_v3',
          'Standard_E4s_v3',
          'Standard_F4s'
      ]

      comparison_df = estimator.compare_vm_types(
          workload_type='Jobs Compute',
          tier='Premium',
          duration_hours=10,
          vm_types=vm_types_to_compare,
          num_nodes=3
      )

      print("\nCost comparison for 10-hour Jobs Compute workload (3 nodes):")
      print(comparison_df[['vm_type', 'dbu_cost_total', 'vm_cost_total', 'total_cost']])

      # Step 6: Export data
      print("\n\n💾 STEP 6: Export Pricing Data")
      print("-" * 80)
      fetcher.export_pricing_data('azure_databricks_complete_pricing')

      print("\n✅ Done!")
      print("=" * 80)


  if __name__ == "__main__":
      main()

  Now let's create a shift-left cost estimation module specifically for your FinOps use case:

  # shift_left_cost_estimator.py

  import pandas as pd
  from typing import Dict, List, Optional
  from dataclasses import dataclass, asdict
  import json
  from datetime import datetime

  @dataclass
  class WorkloadEstimate:
      """Workload configuration for cost estimation"""
      name: str
      workload_type: str  # 'Jobs Compute', 'All-Purpose Compute', etc.
      tier: str  # 'Premium' or 'Standard'
      vm_type: str
      estimated_duration_hours: float
      num_nodes: int
      cluster_utilization: float = 0.85
      runs_per_day: int = 1
      days_per_month: int = 30

  class ShiftLeftCostEstimator:
      """
      Shift-left cost estimation for Databricks workloads
      Use this BEFORE deploying to production to estimate costs
      """

      def __init__(self, fetcher: AzureDatabricksPricingFetcher):
          self.fetcher = fetcher
          self.estimates = []

      def estimate_workload(self, workload: WorkloadEstimate) -> Dict:
          """Estimate cost for a single workload"""

          # Single run cost
          single_run_cost = self.fetcher.calculate_total_cost(
              workload_type=workload.workload_type,
              tier=workload.tier,
              vm_type=workload.vm_type,
              os_type='Linux',
              duration_hours=workload.estimated_duration_hours,
              num_nodes=workload.num_nodes,
              cluster_utilization=workload.cluster_utilization
          )

          # Calculate daily and monthly costs
          daily_cost = single_run_cost['total_cost'] * workload.runs_per_day
          monthly_cost = daily_cost * workload.days_per_month

          estimate = {
              'workload_name': workload.name,
              'workload_type': workload.workload_type,
              'tier': workload.tier,
              'vm_type': workload.vm_type,
              'configuration': {
                  'nodes': workload.num_nodes,
                  'duration_hours': workload.estimated_duration_hours,
                  'utilization': workload.cluster_utilization,
                  'runs_per_day': workload.runs_per_day
              },
              'costs': {
                  'per_run': round(single_run_cost['total_cost'], 2),
                  'per_day': round(daily_cost, 2),
                  'per_month': round(monthly_cost, 2),
                  'dbu_per_run': round(single_run_cost['dbu_cost_total'], 2),
                  'vm_per_run': round(single_run_cost['vm_cost_total'], 2)
              },
              'currency': self.fetcher.currency,
              'timestamp': datetime.now().isoformat()
          }

          self.estimates.append(estimate)
          return estimate

      def estimate_multiple_workloads(
          self, 
          workloads: List[WorkloadEstimate]
      ) -> pd.DataFrame:
          """Estimate costs for multiple workloads"""

          results = []
          for workload in workloads:
              estimate = self.estimate_workload(workload)
              results.append(estimate)

          return self._format_estimates_df(results)

      def get_monthly_projection(self) -> Dict:
          """Get total monthly cost projection for all workloads"""

          total_monthly = sum(est['costs']['per_month'] for est in self.estimates)

          breakdown = pd.DataFrame(self.estimates)

          return {
              'total_monthly_cost': round(total_monthly, 2),
              'currency': self.fetcher.currency,
              'num_workloads': len(self.estimates),
              'breakdown_by_workload': breakdown[
                  ['workload_name', 'workload_type']
              ].assign(
                  monthly_cost=breakdown.apply(
                      lambda x: x['costs']['per_month'], axis=1
                  )
              ).to_dict('records')
          }

      def optimize_recommendations(self) -> List[Dict]:
          """Provide cost optimization recommendations"""

          recommendations = []

          for estimate in self.estimates:
              workload_name = estimate['workload_name']
              monthly_cost = estimate['costs']['per_month']

              # Check if workload is expensive
              if monthly_cost > 1000:
                  recommendations.append({
                      'workload': workload_name,
                      'current_monthly_cost': monthly_cost,
                      'recommendation': 'Consider using Jobs Light Compute or optimizing cluster size',
                      'potential_savings': '20-40%'
                  })

              # Check utilization
              utilization = estimate['configuration']['utilization']
              if utilization < 0.7:
                  recommendations.append({
                      'workload': workload_name,
                      'current_utilization': f"{utilization*100}%",
                      'recommendation': 'Low cluster utilization detected. Consider right-sizing or using spot instances',
                      'potential_savings': '15-30%'
                  })

          return recommendations

      def export_estimates(self, filename: str = 'workload_cost_estimates.json'):
          """Export all estimates to JSON"""

          export_data = {
              'generated_at': datetime.now().isoformat(),
              'region': self.fetcher.region,
              'currency': self.fetcher.currency,
              'estimates': self.estimates,
              'summary': self.get_monthly_projection(),
              'recommendations': self.optimize_recommendations()
          }

          with open(filename, 'w') as f:
              json.dump(export_data, f, indent=2)

          print(f"Estimates exported to: {filename}")
          return filename

      def _format_estimates_df(self, estimates: List[Dict]) -> pd.DataFrame:
          """Format estimates as DataFrame"""

          formatted = []
          for est in estimates:
              formatted.append({
                  'Workload': est['workload_name'],
                  'Type': est['workload_type'],
                  'Tier': est['tier'],
                  'VM Type': est['vm_type'],
                  'Nodes': est['configuration']['nodes'],
                  'Duration (h)': est['configuration']['duration_hours'],
                  'Runs/Day': est['configuration']['runs_per_day'],
                  'Cost/Run': f"€{est['costs']['per_run']}",
                  'Cost/Day': f"€{est['costs']['per_day']}",
                  'Cost/Month': f"€{est['costs']['per_month']}"
              })

          return pd.DataFrame(formatted)


  # =====================================================
  # SHIFT-LEFT FINOPS EXAMPLE
  # =====================================================

  def shift_left_example():
      """
      Example: Estimate costs BEFORE deploying workloads to production
      """

      print("=" * 80)
      print("SHIFT-LEFT FINOPS: Pre-Production Cost Estimation")
      print("=" * 80)
      print()

      # Step 1: Initialize pricing fetcher
      print("Step 1: Fetching current pricing data...")
      fetcher = AzureDatabricksPricingFetcher(region='francecentral', currency='EUR')

      # Fetch pricing data
      fetcher.fetch_dbu_pricing()
      fetcher.fetch_vm_pricing()

      print("✅ Pricing data loaded\n")

      # Step 2: Define production workloads
      print("Step 2: Defining production workloads...")

      workloads = [
          WorkloadEstimate(
              name='Daily ETL Pipeline',
              workload_type='Jobs Compute',
              tier='Premium',
              vm_type='Standard_DS3_v2',
              estimated_duration_hours=2.5,
              num_nodes=4,
              cluster_utilization=0.85,
              runs_per_day=1,
              days_per_month=30
          ),
          WorkloadEstimate(
              name='Hourly Incremental Load',
              workload_type='Jobs Compute',
              tier='Premium',
              vm_type='Standard_D4s_v3',
              estimated_duration_hours=0.5,
              num_nodes=2,
              cluster_utilization=0.75,
              runs_per_day=24,
              days_per_month=30
          ),
          WorkloadEstimate(
              name='Weekly ML Model Training',
              workload_type='Model Training',
              tier='Premium',
              vm_type='Standard_E8s_v3',
              estimated_duration_hours=12,
              num_nodes=8,
              cluster_utilization=0.95,
              runs_per_day=1,
              days_per_month=4  # Weekly = 4 times per month
          ),
          WorkloadEstimate(
              name='Interactive Analytics Cluster',
              workload_type='All-Purpose Compute',
              tier='Premium',
              vm_type='Standard_DS4_v2',
              estimated_duration_hours=8,
              num_nodes=3,
              cluster_utilization=0.6,
              runs_per_day=1,
              days_per_month=22  # Business days
          ),
          WorkloadEstimate(
              name='Streaming Data Pipeline (DLT)',
              workload_type='Jobs Compute',  # Use DLT pricing if available
              tier='Premium',
              vm_type='Standard_DS4_v2',
              estimated_duration_hours=24,
              num_nodes=3,
              cluster_utilization=0.7,
              runs_per_day=1,
              days_per_month=30
          )
      ]

      print(f"✅ Defined {len(workloads)} workloads\n")

      # Step 3: Estimate costs
      print("Step 3: Estimating costs...")
      estimator = ShiftLeftCostEstimator(fetcher)
      estimates_df = estimator.estimate_multiple_workloads(workloads)

      print("\n📊 Cost Estimates:")
      print(estimates_df.to_string(index=False))

      # Step 4: Get monthly projection
      print("\n\n💰 Monthly Cost Projection:")
      print("-" * 80)
      projection = estimator.get_monthly_projection()
      print(f"\nTotal Monthly Cost: €{projection['total_monthly_cost']:,.2f} {projection['currency']}")
      print(f"Number of Workloads: {projection['num_workloads']}")

      print("\n\nCost Breakdown by Workload:")
      for item in projection['breakdown_by_workload']:
          print(f"  • {item['workload_name']:40s} €{item['monthly_cost']:>10,.2f}")

      # Step 5: Get optimization recommendations
      print("\n\n💡 Cost Optimization Recommendations:")
      print("-" * 80)
      recommendations = estimator.optimize_recommendations()

      if recommendations:
          for i, rec in enumerate(recommendations, 1):
              print(f"\n{i}. Workload: {rec['workload']}")
              print(f"   Recommendation: {rec['recommendation']}")
              print(f"   Potential Savings: {rec.get('potential_savings', 'N/A')}")
      else:
          print("No specific recommendations at this time.")

      # Step 6: Export results
      print("\n\n💾 Exporting Results:")
      print("-" * 80)
      export_file = estimator.export_estimates('shift_left_cost_estimates.json')

      print(f"\n✅ Complete! All estimates saved to: {export_file}")
      print("=" * 80)


  if __name__ == "__main__":
      shift_left_example()

  Finally, here's a simplified usage script for quick cost checks:

  # quick_cost_check.py

  from azure_databricks_pricing import AzureDatabricksPricingFetcher

  def quick_cost_check():
      """Quick cost check for common scenarios"""

      # Initialize
      fetcher = AzureDatabricksPricingFetcher(region='francecentral', currency='EUR')

      # Load pricing
      print("Loading pricing data...")
      fetcher.fetch_dbu_pricing()
      fetcher.fetch_vm_pricing()
      print("✅ Done\n")

      # Quick estimate
      cost = fetcher.calculate_total_cost(
          workload_type='Jobs Compute',
          tier='Premium',
          vm_type='Standard_DS3_v2',
          os_type='Linux',
          duration_hours=5.0,
          num_nodes=4,
          cluster_utilization=0.85
      )

      print(f"Workload: {cost['workload_type']}")
      print(f"Total Cost: €{cost['total_cost']:.2f}")
      print(f"  - DBU: €{cost['dbu_cost_total']:.2f}")
      print(f"  - VM:  €{cost['vm_cost_total']:.2f}")

  if __name__ == "__main__":
      quick_cost_check()

  Key Features of Enhanced Code:

  1. ✅ Fetches both VM and DBU pricing from Azure Retail Prices API
  2. ✅ Calculates total cost (VM + DBU) for any workload
  3. ✅ Supports multiple scenarios (ETL, streaming, ML training)
  4. ✅ VM type comparison for cost optimization
  5. ✅ Shift-left cost estimation for pre-production planning
  6. ✅ Monthly cost projections for budgeting
  7. ✅ Optimization recommendations based on utilization
  8. ✅ Export to CSV/JSON for reporting

