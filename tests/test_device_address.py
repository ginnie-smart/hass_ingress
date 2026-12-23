"""Runs inside the Home Assistant image, against a real config entries manager:

docker run --rm -v "$PWD":/w -w /w --entrypoint python3 <home-assistant image> tests/test_device_address.py
"""
import asyncio, sys, tempfile
from types import MappingProxyType

sys.path.insert(0, "/w/custom_components")
from homeassistant.config_entries import ConfigEntries, ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from ingress import device_address


def entry(eid, data, options=None, **kw):
    return ConfigEntry(data=data, options=options or {}, domain="fake", title=eid, entry_id=eid, unique_id=eid, source="user",
                       version=1, minor_version=1, discovery_keys=MappingProxyType({}), subentries_data=None, **kw)


async def main():
    hass = HomeAssistant(tempfile.mkdtemp())
    hass.config_entries = ConfigEntries(hass, {})
    reloads = []
    hass.config_entries.async_schedule_reload = reloads.append
    for e in (entry("a", {"host": "10.0.0.5", "token": "s"}), entry("b", {"host": "10.0.0.5"}, {"host": "10.0.0.6"}),
              entry("c", {"url": "x"}), entry("d", {"host": "10.0.0.5"}, disabled_by=ConfigEntryDisabler.USER)):
        hass.config_entries._entries[e.entry_id] = e
    device_address.async_register(hass)

    async def call(eid, frm, to):
        return await hass.services.async_call("ingress", "set_device_address", {"entry_id": eid, "from": frm, "to": to},
                                              blocking=True, return_response=True, context=Context())

    get = hass.config_entries.async_get_entry
    assert await call("a", "10.0.0.5", "10.0.0.9") == {"changed": True}
    assert dict(get("a").data) == {"host": "10.0.0.9", "token": "s"} and reloads == ["a"]
    assert await call("a", "10.0.0.5", "10.0.0.7") == {"changed": False, "reason": "address_differs"}
    assert await call("b", "10.0.0.6", "10.0.0.9") == {"changed": True}
    assert dict(get("b").options) == {"host": "10.0.0.9"} and dict(get("b").data) == {"host": "10.0.0.5"}
    assert (await call("c", "10.0.0.5", "10.0.0.9"))["reason"] == "no_address"
    assert (await call("d", "10.0.0.5", "10.0.0.9"))["reason"] == "disabled"
    assert (await call("zz", "10.0.0.5", "10.0.0.9"))["reason"] == "not_found"
    for state, reason in ((ConfigEntryState.FAILED_UNLOAD, "cannot_reload"), (ConfigEntryState.MIGRATION_ERROR, "cannot_reload"), (ConfigEntryState.SETUP_IN_PROGRESS, "busy")):
        object.__setattr__(get("a"), "state", state)
        assert await call("a", "10.0.0.9", "10.0.0.5") == {"changed": False, "reason": reason}
    object.__setattr__(get("a"), "state", ConfigEntryState.SETUP_RETRY)
    for bad in ("8.8.8.8", "127.0.0.1", "evil.local", ""):
        try:
            await call("a", "10.0.0.9", bad)
        except Exception as err:  # Home Assistant 2026.12 raises its own validator's class
            assert "Invalid" in type(err).__name__, repr(err)
        else:
            raise AssertionError(bad)
    assert reloads == ["a", "b"] and dict(get("a").data)["host"] == "10.0.0.9"
    print("ok")
    await hass.async_stop(force=True)

asyncio.run(main())
