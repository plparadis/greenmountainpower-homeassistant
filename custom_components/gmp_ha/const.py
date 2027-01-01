"""Constants for the GMP HA integration."""
from __future__ import annotations

from datetime import timedelta

# Base component constants
NAME = "GMP HA"
DOMAIN = "gmp_ha"
VERSION = "0.2.2"

ISSUE_URL = "https://github.com/plparadis/greenmountainpower-homeassistant/issues"

# Platforms
SENSOR = "sensor"
PLATFORMS = [SENSOR]

# Configuration and options
CONF_USERNAME = "username"
CONF_PASSWORD = "password"
CONF_ACCOUNT_NUMBER = "account_number"
CONF_PRICE_PER_KWH = "price_per_kwh"
CONF_BACKFILL_DAYS = "backfill_days"

# Defaults
DEFAULT_BACKFILL_DAYS = 365
MAX_BACKFILL_DAYS = 730
DEFAULT_PRICE_PER_KWH = 0.0

# GMP sends local Vermont wall-clock times labelled as UTC; hourly values are
# labelled with the end of the hour.
GMP_TIME_ZONE = "America/New_York"

SCAN_INTERVAL = timedelta(minutes=30)
# Hours re-imported on every refresh, so late or corrected hours are picked up.
HOURLY_LOOKBACK_HOURS = 48
HOURLY_AVAILABILITY_DELAY_HOURS = 3
# Longest range requested from the hourly endpoint in one call.
HOURLY_FETCH_CHUNK_DAYS = 30
# Seconds to wait for a connection, then for each part of the answer.
REQUEST_TIMEOUT = (10, 60)

STORAGE_VERSION = 1
