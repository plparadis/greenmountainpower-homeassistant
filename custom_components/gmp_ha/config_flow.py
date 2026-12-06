"""Config flow for the GMP HA integration."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import requests
import voluptuous as vol
from greenmountainpower import exceptions as gmp_exceptions
from greenmountainpower.api import UsagePrecision
from homeassistant import config_entries
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from oauthlib.oauth2.rfc6749 import errors as oauth_errors

from .api import GmpAuthError
from .api import GmpClient
from .const import CONF_ACCOUNT_NUMBER
from .const import CONF_BACKFILL_DAYS
from .const import CONF_PASSWORD
from .const import CONF_PRICE_PER_KWH
from .const import CONF_USERNAME
from .const import DEFAULT_BACKFILL_DAYS
from .const import DEFAULT_PRICE_PER_KWH
from .const import DOMAIN
from .const import MAX_BACKFILL_DAYS

_LOGGER = logging.getLogger(__name__)

PRICE_VALIDATOR = vol.All(vol.Coerce(float), vol.Range(min=0))
BACKFILL_VALIDATOR = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_BACKFILL_DAYS))


def _settings_schema(values: Mapping[str, Any]) -> dict:
    """Return the price and backfill fields with the given defaults."""

    return {
        vol.Optional(
            CONF_PRICE_PER_KWH,
            default=values.get(CONF_PRICE_PER_KWH, DEFAULT_PRICE_PER_KWH),
        ): PRICE_VALIDATOR,
        vol.Optional(
            CONF_BACKFILL_DAYS,
            default=values.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS),
        ): BACKFILL_VALIDATOR,
    }


async def _async_validate(
    hass, account_number: int, username: str, password: str
) -> dict[str, str]:
    """Sign in and read recent usage; return form errors, if any."""

    try:
        client = await GmpClient.create(
            hass,
            account_number=int(account_number),
            username=username,
            password=password,
        )
        # The account status endpoint now returns fields that greenmountainpower
        # 0.0.6 cannot parse, so check access with a small usage request.
        now = dt_util.utcnow()
        await client.async_get_usage(
            UsagePrecision.DAILY, now - timedelta(days=2), now
        )
    except GmpAuthError:
        return {"base": "invalid_auth"}
    except (
        requests.RequestException,
        gmp_exceptions.Error,
        oauth_errors.OAuth2Error,
    ) as err:
        _LOGGER.debug("Unable to connect to Green Mountain Power: %s", err)
        return {"base": "cannot_connect"}
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Unexpected error while validating GMP credentials")
        return {"base": "unknown"}
    return {}


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for GMP HA."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""

        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(str(user_input[CONF_ACCOUNT_NUMBER]))
            self._abort_if_unique_id_configured()
            errors = await _async_validate(
                self.hass,
                user_input[CONF_ACCOUNT_NUMBER],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if not errors:
                return self.async_create_entry(
                    title=str(user_input[CONF_ACCOUNT_NUMBER]),
                    data=user_input,
                )

        defaults = user_input or {}
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ACCOUNT_NUMBER, default=defaults.get(CONF_ACCOUNT_NUMBER)
                    ): vol.Coerce(int),
                    vol.Required(
                        CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                    **_settings_schema(defaults),
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication after GMP rejected the saved credentials."""

        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials and reload the entry when they work."""

        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await _async_validate(
                self.hass,
                entry.data[CONF_ACCOUNT_NUMBER],
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
            )
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=entry.data.get(CONF_USERNAME, "")
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            description_placeholders={
                "account_number": str(entry.data[CONF_ACCOUNT_NUMBER])
            },
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlow:
        """Return the options flow."""

        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlowWithReload):
    """Change the price and backfill options; the entry reloads afterwards."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the options."""

        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(_settings_schema(current)),
        )
