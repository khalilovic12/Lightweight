"""SQLite caching for VM prices."""

import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional


class PriceCache:
    """Cache for VM prices with TTL support."""

    def __init__(self, cache_dir: Optional[Path] = None, ttl_days: int = 7):
        """
        Initialize price cache.

        Args:
            cache_dir: Directory for cache database (default: ~/.dbcost)
            ttl_days: Time-to-live for cached prices in days (default: 7)
        """
        if cache_dir is None:
            cache_dir = Path.home() / ".dbcost"

        cache_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = cache_dir / "price_cache.db"
        self.ttl_days = ttl_days
        self._init_db()

    def _init_db(self) -> None:
        """Initialize database schema."""
        with sqlite3.connect(self.db_path) as conn:
            # Legacy vm_prices table (for backward compatibility with CLI)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vm_prices (
                    region TEXT NOT NULL,
                    vm_size TEXT NOT NULL,
                    price_eur REAL NOT NULL,
                    currency TEXT DEFAULT 'EUR',
                    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (region, vm_size)
                )
            """)

            # New unified azure_prices table (for API)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS azure_prices (
                    service_type TEXT NOT NULL,
                    region TEXT NOT NULL,
                    resource_name TEXT NOT NULL,
                    price_type TEXT NOT NULL,
                    price_eur REAL NOT NULL,
                    currency TEXT DEFAULT 'EUR',
                    meter_id TEXT,
                    tier TEXT,
                    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (service_type, region, resource_name, price_type, tier)
                )
            """)

            # Create indexes for better query performance
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_azure_prices_service_region
                ON azure_prices(service_type, region)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_azure_prices_fetch_time
                ON azure_prices(fetched_at)
            """)

            conn.commit()

    def get(self, region: str, vm_size: str) -> Optional[float]:
        """
        Get cached VM price if not expired.

        Args:
            region: Azure region (e.g., 'francecentral')
            vm_size: VM size (e.g., 'Standard_DS4_v2')

        Returns:
            Price in EUR if cached and not expired, None otherwise
        """
        cutoff = datetime.now() - timedelta(days=self.ttl_days)

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                SELECT price_eur, fetched_at
                FROM vm_prices
                WHERE region = ? AND vm_size = ?
            """, (region, vm_size))

            row = cursor.fetchone()
            if row:
                price, fetched_at_str = row
                fetched_at = datetime.fromisoformat(fetched_at_str)

                if fetched_at >= cutoff:
                    return price
                else:
                    # Expired, delete it
                    conn.execute("""
                        DELETE FROM vm_prices
                        WHERE region = ? AND vm_size = ?
                    """, (region, vm_size))
                    conn.commit()

        return None

    def set(self, region: str, vm_size: str, price_eur: float) -> None:
        """
        Cache VM price.

        Args:
            region: Azure region
            vm_size: VM size
            price_eur: Price in EUR per hour
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO vm_prices (region, vm_size, price_eur, fetched_at)
                VALUES (?, ?, ?, ?)
            """, (region, vm_size, price_eur, datetime.now().isoformat()))
            conn.commit()

    def clear(self) -> None:
        """Clear all cached prices."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM vm_prices")
            conn.commit()

    def clear_expired(self) -> int:
        """
        Remove expired cache entries.

        Returns:
            Number of entries removed
        """
        cutoff = datetime.now() - timedelta(days=self.ttl_days)

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                DELETE FROM vm_prices
                WHERE fetched_at < ?
            """, (cutoff.isoformat(),))
            count = cursor.rowcount
            conn.commit()
            return count

    def get_price(
        self,
        service_type: str,
        region: str,
        resource_name: str,
        price_type: str,
        tier: Optional[str] = None
    ) -> Optional[float]:
        """
        Get cached price from unified azure_prices table.

        Args:
            service_type: 'vm' or 'dbu'
            region: Azure region
            resource_name: VM size or DBU workload type
            price_type: 'consumption', '1year', '3year'
            tier: Databricks tier (for DBU pricing)

        Returns:
            Price in EUR if cached and not expired, None otherwise
        """
        cutoff = datetime.now() - timedelta(days=self.ttl_days)

        with sqlite3.connect(self.db_path) as conn:
            # Handle tier NULL matching
            if tier is None:
                cursor = conn.execute("""
                    SELECT price_eur, fetched_at
                    FROM azure_prices
                    WHERE service_type = ?
                      AND region = ?
                      AND resource_name = ?
                      AND price_type = ?
                      AND tier IS NULL
                """, (service_type, region, resource_name, price_type))
            else:
                cursor = conn.execute("""
                    SELECT price_eur, fetched_at
                    FROM azure_prices
                    WHERE service_type = ?
                      AND region = ?
                      AND resource_name = ?
                      AND price_type = ?
                      AND tier = ?
                """, (service_type, region, resource_name, price_type, tier))

            row = cursor.fetchone()
            if row:
                price, fetched_at_str = row
                fetched_at = datetime.fromisoformat(fetched_at_str)

                if fetched_at >= cutoff:
                    return price
                else:
                    # Expired, delete it
                    if tier is None:
                        conn.execute("""
                            DELETE FROM azure_prices
                            WHERE service_type = ?
                              AND region = ?
                              AND resource_name = ?
                              AND price_type = ?
                              AND tier IS NULL
                        """, (service_type, region, resource_name, price_type))
                    else:
                        conn.execute("""
                            DELETE FROM azure_prices
                            WHERE service_type = ?
                              AND region = ?
                              AND resource_name = ?
                              AND price_type = ?
                              AND tier = ?
                        """, (service_type, region, resource_name, price_type, tier))
                    conn.commit()

        return None

    def set_price(
        self,
        service_type: str,
        region: str,
        resource_name: str,
        price_type: str,
        price_eur: float,
        tier: Optional[str] = None,
        meter_id: Optional[str] = None
    ) -> None:
        """
        Cache price in unified azure_prices table.

        Args:
            service_type: 'vm' or 'dbu'
            region: Azure region
            resource_name: VM size or DBU workload type
            price_type: 'consumption', '1year', '3year'
            price_eur: Price in EUR per hour
            tier: Databricks tier (for DBU pricing)
            meter_id: Azure meter ID (optional)
        """
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO azure_prices
                (service_type, region, resource_name, price_type, price_eur, tier, meter_id, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (service_type, region, resource_name, price_type, price_eur, tier, meter_id, datetime.now().isoformat()))
            conn.commit()

    def clear_all(self) -> None:
        """Clear all cached prices from both tables."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DELETE FROM vm_prices")
            conn.execute("DELETE FROM azure_prices")
            conn.commit()

    def clear_expired_all(self) -> int:
        """
        Remove expired cache entries from both tables.

        Returns:
            Total number of entries removed
        """
        cutoff = datetime.now() - timedelta(days=self.ttl_days)

        with sqlite3.connect(self.db_path) as conn:
            cursor1 = conn.execute("""
                DELETE FROM vm_prices
                WHERE fetched_at < ?
            """, (cutoff.isoformat(),))
            count1 = cursor1.rowcount

            cursor2 = conn.execute("""
                DELETE FROM azure_prices
                WHERE fetched_at < ?
            """, (cutoff.isoformat(),))
            count2 = cursor2.rowcount

            conn.commit()
            return count1 + count2
