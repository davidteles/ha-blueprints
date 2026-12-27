"""One daily list of low and offline batteries."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr, entity_registry as er, label_registry as lr

from .conftest import settle


@pytest.fixture
def batteries(hass):
    """Add a battery device: batteries("Hall motion", "15", "zha")."""
    entries: dict[str, MockConfigEntry] = {}

    def _add(name, state, domain="zha", kind="sensor", device=None, restored=False):
        if domain not in entries:
            entries[domain] = MockConfigEntry(domain=domain, title=f"My {domain}")
            entries[domain].add_to_hass(hass)
            entries[domain].mock_state(hass, ConfigEntryState.LOADED)
        dev = dr.async_get(hass).async_get_or_create(
            config_entry_id=entries[domain].entry_id, identifiers={(domain, device or name)}, name=device or name)
        entity = er.async_get(hass).async_get_or_create(
            kind, domain, name, suggested_object_id=name.lower().replace(" ", "_"),
            config_entry=entries[domain], device_id=dev.id)
        hass.states.async_set(entity.entity_id, state, {"device_class": "battery", "restored": restored})
        return entity.entity_id, dev.id, entries[domain]

    yield _add
    for entry in entries.values():
        entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


@pytest.fixture
async def nine_o_clock(hass, load_blueprint, notify, freezer, later):
    pages = async_mock_service(hass, "persistent_notification", "create")
    dismissed = async_mock_service(hass, "persistent_notification", "dismiss")

    async def _run(**inputs):
        freezer.move_to("2026-06-01 15:58:00+00:00")  # 08:58 in the test's time zone
        await load_blueprint("system/low_battery_summary.yaml", {"notify_action": "notify.phone", **inputs})
        await later(minutes=2, seconds=1)
        return [c.data["message"] for c in notify], pages, dismissed
    return _run


async def test_low_and_offline_lowest_first(hass, batteries, nine_o_clock, notify):
    batteries("Hall motion", "15")
    batteries("Front door", "9.6")
    batteries("Window", "80")
    batteries("Smoke alarm", "on", "nest_protect", "binary_sensor")
    batteries("Remote", "unavailable", "matter")
    batteries("Sleepy", "unknown")
    messages, pages, _ = await nine_o_clock(url="/lovelace/batteries")
    assert messages == ["Smoke alarm: says it is low, Front door 10%, Hall motion 15% and 1 more."]
    assert pages[0].data["message"].splitlines() == [
        "- Smoke alarm: says it is low", "- Front door 10%", "- Hall motion 15%", "- Remote: offline"]
    assert notify[0].data["data"]["url"] == "/lovelace/batteries"


async def test_all_fine_takes_yesterdays_list_away(hass, batteries, nine_o_clock):
    batteries("Window", "80")
    messages, pages, dismissed = await nine_o_clock()
    assert messages == ["clear_notification"] and not pages and len(dismissed) == 1


async def test_phones_and_labels_are_left_out(hass, batteries, nine_o_clock):
    batteries("My phone", "5", "mobile_app")
    entity_id, _, _ = batteries("Car key", "5")
    _, device_id, _ = batteries("Robot", "5", "roborock")
    label = lr.async_get(hass).async_create("Ignore").label_id
    er.async_get(hass).async_update_entity(entity_id, labels={label})
    dr.async_get(hass).async_update_device(device_id, labels={label})
    batteries("Hall motion", "15")
    messages, _, _ = await nine_o_clock(ignore_label=label)
    assert messages == ["Hall motion 15%."]


async def test_integration_that_did_not_start(hass, batteries, nine_o_clock):
    _, _, entry = batteries("Hall motion", "unavailable", restored=True)
    entry.mock_state(hass, ConfigEntryState.SETUP_RETRY)
    messages, _, _ = await nine_o_clock()
    assert messages == ["Hall motion: offline."]


async def test_leftovers_of_a_removed_device(hass, batteries, nine_o_clock):
    batteries("Old sensor", "unavailable", restored=True)
    messages, _, _ = await nine_o_clock()
    assert messages == ["clear_notification"]


async def test_one_line_per_device_and_without_offline(hass, batteries, nine_o_clock):
    batteries("Lock battery", "12", device="Lock")
    batteries("Lock low", "on", kind="binary_sensor", device="Lock")
    batteries("Remote", "unavailable")
    messages, _, _ = await nine_o_clock(show_offline=False)
    assert messages == ["Lock: says it is low."]


async def test_battery_without_a_device(hass, nine_o_clock):
    hass.states.async_set("sensor.template_battery", "7", {"device_class": "battery", "friendly_name": "Gate"})
    messages, _, _ = await nine_o_clock()
    assert messages == ["Gate 7%."]
