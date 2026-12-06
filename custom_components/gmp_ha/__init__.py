"""Integration setup for GMP HA."""
from __future__ import annotations

from homeassistant.components.recorder import get_instance
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.storage import Store

from .api import GmpAuthError
from .api import GmpClient
from .const import CONF_ACCOUNT_NUMBER
from .const import CONF_PASSWORD
from .const import CONF_USERNAME
from .const import PLATFORMS
from .const import STORAGE_VERSION
from .coordinator import GmpHaCoordinator
from .coordinator import statistic_ids
from .coordinator import storage_key


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up GMP HA from a config entry."""

    try:
        client = await GmpClient.create(
            hass,
            account_number=entry.data[CONF_ACCOUNT_NUMBER],
            username=entry.data[CONF_USERNAME],
            password=entry.data[CONF_PASSWORD],
        )
    except GmpAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except Exception as err:  # noqa: BLE001
        raise ConfigEntryNotReady(
            f"Unable to sign in to Green Mountain Power: {err}"
        ) from err

    coordinator = GmpHaCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""

    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Delete the imported statistics and saved state of a removed entry."""

    get_instance(hass).async_clear_statistics(
        list(statistic_ids(entry.data[CONF_ACCOUNT_NUMBER]))
    )
    await Store(hass, STORAGE_VERSION, storage_key(entry)).async_remove()
