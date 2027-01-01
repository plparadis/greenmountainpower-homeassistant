"""API wrapper for GMP HA usage data."""
from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass
from functools import partial

import greenmountainpower.api as gmp_api
import oauthlib.oauth2
import requests
import requests_oauthlib
from greenmountainpower import exceptions as gmp_exceptions
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from oauthlib.oauth2.rfc6749 import errors as oauth_errors
from requests.adapters import HTTPAdapter

from .const import GMP_TIME_ZONE
from .const import HOURLY_FETCH_CHUNK_DAYS
from .const import REQUEST_TIMEOUT
from .energy_stats import merge_chunks

_LOGGER = logging.getLogger(__name__)

_TOKEN_URL = f"{gmp_api._BASE_URL}/api/v2/applications/token"

# Errors raised when the credentials are rejected at sign-in.
_AUTH_ERRORS = (oauth_errors.InvalidGrantError, gmp_exceptions.UnauthorizedException)
# Errors that mean the session is no longer valid (expired token, failed token
# refresh) and a new sign-in may help.
_SESSION_ERRORS = (oauth_errors.OAuth2Error, gmp_exceptions.UnauthorizedException)


class GmpAuthError(Exception):
    """Green Mountain Power rejected the credentials."""


class GmpConnectionError(Exception):
    """Green Mountain Power could not be reached, or did not answer in time."""


class _TimeoutAdapter(HTTPAdapter):
    """Give every request a time limit; the greenmountainpower library sets none."""

    def send(self, request, stream=False, timeout=None, **kwargs):
        return super().send(
            request, stream=stream, timeout=timeout or REQUEST_TIMEOUT, **kwargs
        )


@dataclass
class Usage:
    """Energy used during one interval (hour, day or month)."""

    start_time: datetime.datetime
    consumed_kwh: float


class GmpClient:
    """Client wrapper around the greenmountainpower library."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        account_number: int,
        username: str,
        password: str,
        time_zone: datetime.tzinfo,
    ) -> None:
        self.hass = hass
        self._account_number = account_number
        self._username = username
        self._password = password
        self._time_zone = time_zone
        self._api: gmp_api.GreenMountainPowerApi | None = None

    @classmethod
    async def create(
        cls, hass: HomeAssistant, account_number: int, username: str, password: str
    ) -> "GmpClient":
        """Create a client and sign in.

        Raises GmpAuthError when the credentials are rejected and
        GmpConnectionError when GMP cannot be reached.
        """

        client = cls(
            hass,
            account_number=account_number,
            username=username,
            password=password,
            time_zone=await dt_util.async_get_time_zone(GMP_TIME_ZONE),
        )
        await client._async_login()
        return client

    def _redact(self, err: Exception) -> str:
        """Return the error's text without the account number.

        The usage address contains the account number, and these texts end up
        in Home Assistant's log. Errors made from them are raised "from None"
        so a traceback does not print the original.
        """

        return str(err).replace(str(self._account_number), "<account>")

    async def _async_run(self, func, *args):
        """Run a blocking library call in a thread."""

        try:
            return await self.hass.async_add_executor_job(func, *args)
        except requests.RequestException as err:
            raise GmpConnectionError(self._redact(err)) from None
        except gmp_exceptions.BadRequestException as err:
            raise gmp_exceptions.BadRequestException(self._redact(err)) from None

    async def _async_login(self) -> None:
        try:
            self._api = await self._async_run(
                partial(
                    _create_gmp_api,
                    self._account_number,
                    self._username,
                    self._password,
                )
            )
        except _AUTH_ERRORS as err:
            raise GmpAuthError(self._redact(err)) from None

    async def _async_call(self, method: str, *args):
        """Call an API method, signing in again once if the session expired."""

        for attempt in range(2):
            try:
                return await self._async_run(getattr(self._api, method), *args)
            except _SESSION_ERRORS as err:
                reason = self._redact(err)
                if attempt:
                    raise GmpAuthError(reason) from None
                _LOGGER.debug("GMP session expired (%s), signing in again", reason)
                await self._async_login()

    async def async_get_usage(
        self,
        precision: gmp_api.UsagePrecision,
        start: datetime.datetime,
        end: datetime.datetime,
    ) -> list[Usage]:
        """Return usage between start and end, oldest first, with UTC starts.

        Long hourly ranges are requested in chunks. An older chunk that GMP
        refuses (for example, before its history starts) is skipped; only the
        most recent chunk must succeed.
        """

        chunk = (
            datetime.timedelta(days=HOURLY_FETCH_CHUNK_DAYS)
            if precision == gmp_api.UsagePrecision.HOURLY
            else end - start
        )
        chunks: list[list[tuple[datetime.datetime, float | None]]] = []
        chunk_start = start
        while chunk_start < end:
            chunk_end = min(chunk_start + chunk, end)
            try:
                values = await self._async_call(
                    "get_usage", precision, chunk_start, chunk_end
                )
            except gmp_exceptions.BadRequestException as err:
                if chunk_end >= end:
                    raise
                _LOGGER.warning(
                    "GMP refused usage from %s to %s, skipping: %s",
                    chunk_start,
                    chunk_end,
                    err,
                )
                values = []
            chunks.append([(value.start_time, value.consumed_kwh) for value in values])
            chunk_start = chunk_end

        return [
            Usage(start_time=start_time, consumed_kwh=kwh)
            for start_time, kwh in merge_chunks(
                chunks,
                self._time_zone,
                hour_ending=precision == gmp_api.UsagePrecision.HOURLY,
            )
        ]


def _create_gmp_api(
    account_number: int, username: str, password: str
) -> gmp_api.GreenMountainPowerApi:
    """Create a GMP API client without embedding credentials in the query string."""

    api = gmp_api.GreenMountainPowerApi.__new__(gmp_api.GreenMountainPowerApi)
    api.account_number = account_number

    def token_updater(token):
        api.session.token = token

    api.session = requests_oauthlib.OAuth2Session(
        client=oauthlib.oauth2.LegacyApplicationClient(client_id=gmp_api._CLIENT_ID),
        auto_refresh_url=_TOKEN_URL,
        token_updater=token_updater,
    )
    api.session.mount("https://", _TimeoutAdapter())
    api.session.fetch_token(
        token_url=_TOKEN_URL,
        username=username,
        password=password,
        include_client_id=True,
    )

    return api
