"""Give an existing connection the address its device has now.

Ginnie's auto-fix calls this when a device with a fixed address was found
elsewhere on the home network. Home Assistant offers no general way to do it:
most integrations can only be removed and added again, which loses entity names
and automations. One value of one connection is changed, only if it still holds
the address the caller saw, and only that connection is reloaded.
"""

import ipaddress
from typing import TYPE_CHECKING

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN, LOGGER as _LOGGER

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall

SERVICE_SET_DEVICE_ADDRESS = "set_device_address"
ADDRESS_KEYS = ("host", "ip_address", "ip")


def _private_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError as err:
        raise vol.Invalid("not an IPv4 address") from err
    if not address.is_private or address.is_loopback or address.is_link_local or address.is_unspecified:
        raise vol.Invalid("not a home network address")
    return str(address)


SCHEMA = vol.Schema(
    {
        vol.Required("entry_id"): cv.string,
        vol.Required("from"): cv.string,
        vol.Required("to"): _private_ipv4,
    }
)


def async_register(hass: "HomeAssistant") -> None:
    """Register the admin-only service."""

    async def set_device_address(call: "ServiceCall"):
        entry = hass.config_entries.async_get_entry(call.data["entry_id"])
        if entry is None:
            return {"changed": False, "reason": "not_found"}
        if entry.disabled_by:
            return {"changed": False, "reason": "disabled"}
        if entry.state in (ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS):
            return {"changed": False, "reason": "busy"}
        if not entry.state.recoverable:
            return {"changed": False, "reason": "cannot_reload"}
        # Options win over data, as integrations read them.
        for where in ("options", "data"):
            values = getattr(entry, where)
            key = next((k for k in ADDRESS_KEYS if k in values), None)
            if key is not None:
                break
        else:
            return {"changed": False, "reason": "no_address"}
        if values[key] != call.data["from"]:
            return {"changed": False, "reason": "address_differs"}

        hass.config_entries.async_update_entry(entry, **{where: {**values, key: call.data["to"]}})
        hass.config_entries.async_schedule_reload(entry.entry_id)
        _LOGGER.info("%s: address changed from %s to %s", entry.domain, call.data["from"], call.data["to"])
        return {"changed": True}

    async_register_admin_service(
        hass,
        DOMAIN,
        SERVICE_SET_DEVICE_ADDRESS,
        set_device_address,
        SCHEMA,
        SupportsResponse.ONLY,
    )
