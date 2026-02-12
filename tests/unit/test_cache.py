"""Tests for price caching."""

import tempfile
from pathlib import Path
from datetime import datetime, timedelta

import pytest

from dbcost.cache import PriceCache


def test_cache_init_creates_directory():
    """Test cache initialization creates directory and database."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache_dir = Path(tmpdir) / "test_cache"
        cache = PriceCache(cache_dir=cache_dir)

        assert cache_dir.exists()
        assert cache.db_path.exists()


def test_cache_set_and_get():
    """Test caching and retrieval of VM prices."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set price
        cache.set('francecentral', 'Standard_DS4_v2', 0.234)

        # Get price
        price = cache.get('francecentral', 'Standard_DS4_v2')
        assert price == 0.234


def test_cache_miss_returns_none():
    """Test cache miss returns None."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        price = cache.get('francecentral', 'Standard_NONEXISTENT')
        assert price is None


def test_cache_ttl_expiration():
    """Test cache entries expire after TTL."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir), ttl_days=0)  # Immediate expiration

        # Set price
        cache.set('francecentral', 'Standard_DS4_v2', 0.234)

        # Should return None (expired)
        price = cache.get('francecentral', 'Standard_DS4_v2')
        assert price is None


def test_cache_clear():
    """Test clearing cache."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set prices
        cache.set('francecentral', 'Standard_DS4_v2', 0.234)
        cache.set('westeurope', 'Standard_DS3_v2', 0.181)

        # Clear cache
        cache.clear()

        # Both should be None
        assert cache.get('francecentral', 'Standard_DS4_v2') is None
        assert cache.get('westeurope', 'Standard_DS3_v2') is None


def test_cache_clear_expired():
    """Test clearing only expired entries."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir), ttl_days=7)

        # Set prices
        cache.set('francecentral', 'Standard_DS4_v2', 0.234)
        cache.set('westeurope', 'Standard_DS3_v2', 0.181)

        # Clear expired (none should be cleared)
        count = cache.clear_expired()
        assert count == 0

        # Both should still exist
        assert cache.get('francecentral', 'Standard_DS4_v2') == 0.234
        assert cache.get('westeurope', 'Standard_DS3_v2') == 0.181


def test_cache_update_existing():
    """Test updating existing cache entry."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set initial price
        cache.set('francecentral', 'Standard_DS4_v2', 0.234)

        # Update price
        cache.set('francecentral', 'Standard_DS4_v2', 0.240)

        # Should return updated price
        price = cache.get('francecentral', 'Standard_DS4_v2')
        assert price == 0.240


# Tests for unified azure_prices table
# Note: These use mock prices to test cache functionality
# Real prices will be fetched from Azure API in Phase 2-3

def test_unified_cache_set_and_get_vm():
    """Test unified cache for VM prices."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set mock VM consumption price
        cache.set_price('vm', 'francecentral', 'Standard_DS4_v2', 'consumption', 0.234)

        # Get price
        price = cache.get_price('vm', 'francecentral', 'Standard_DS4_v2', 'consumption')
        assert price == 0.234


def test_unified_cache_set_and_get_dbu():
    """Test unified cache for DBU prices with tier."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set mock DBU prices for premium tier
        cache.set_price('dbu', 'francecentral', 'jobs_compute', 'consumption', 0.255, tier='premium')

        # Get price
        jobs_price = cache.get_price('dbu', 'francecentral', 'jobs_compute', 'consumption', tier='premium')
        assert jobs_price == 0.255


def test_unified_cache_tier_separation():
    """Test that premium and standard tier prices are cached separately."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        # Set different mock prices for premium and standard
        cache.set_price('dbu', 'francecentral', 'jobs_compute', 'consumption', 0.255, tier='premium')
        cache.set_price('dbu', 'francecentral', 'jobs_compute', 'consumption', 0.187, tier='standard')

        # Should get correct prices per tier
        premium_price = cache.get_price('dbu', 'francecentral', 'jobs_compute', 'consumption', tier='premium')
        standard_price = cache.get_price('dbu', 'francecentral', 'jobs_compute', 'consumption', tier='standard')

        assert premium_price == 0.255
        assert standard_price == 0.187


def test_unified_cache_miss():
    """Test unified cache miss returns None."""
    with tempfile.TemporaryDirectory() as tmpdir:
        cache = PriceCache(cache_dir=Path(tmpdir))

        price = cache.get_price('vm', 'francecentral', 'NONEXISTENT', 'consumption')
        assert price is None
