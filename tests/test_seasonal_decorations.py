"""Seasonal decorations: the toggle follows the labelled devices, slowly off and quickly on."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from homeassistant.helpers import device_registry as dr, entity_registry as er, label_registry as lr

TREE, STRING, UPDATE, SEASON = "light.tree", "switch.balcony_string", "update.tree_firmware", "input_boolean.christmas"


@pytest.fixture
async def season(hass, load_blueprint, helpers, later):
    """A labelled tree (a light and an update entity) and a labelled plug; the toggle is on."""
    await helpers(booleans=["christmas"])
    label = lr.async_get(hass).async_create("Christmas").label_id
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "tree")})
    registry = er.async_get(hass)
    for entity_id in (TREE, UPDATE):
        domain, name = entity_id.split(".")
        registry.async_get_or_create(domain, "test", name, suggested_object_id=name, config_entry=entry, device_id=device.id)
    registry.async_get_or_create("switch", "test", "string", suggested_object_id="balcony_string")
    calls = async_mock_service(hass, "script", "put_away"), async_mock_service(hass, "script", "brought_out")

    async def _start(*, labelled=True, **inputs):
        if labelled:
            dr.async_get(hass).async_update_device(device.id, labels={label})
            registry.async_update_entity(STRING, labels={label})
        for entity_id, state in ((TREE, "off"), (STRING, "unavailable"), (UPDATE, "off")):
            hass.states.async_set(entity_id, state)
        await hass.services.async_call("input_boolean", "turn_on", {"entity_id": SEASON}, blocking=True)
        await load_blueprint("system/seasonal_decorations.yaml", {
            "label": label, "season": SEASON, "put_away": [{"action": "script.put_away"}],
            "brought_out": [{"action": "script.brought_out"}], **inputs})
        await later(minutes=5)
        return calls
    return _start


def on(hass) -> bool:
    return hass.states.get(SEASON).state == "on"


async def wait(later, minutes) -> None:
    for _ in range(minutes // 5):
        await later(minutes=5)


async def test_gone_after_two_hours_and_back_within_five_minutes(hass, season, later):
    put_away, brought_out = await season()
    assert on(hass) and not put_away, "switched off is not packed away"
    hass.states.async_set(TREE, "unavailable")
    await wait(later, 115)
    assert on(hass) and not put_away
    await wait(later, 10)
    assert not on(hass) and len(put_away) == 1
    await wait(later, 60)
    assert len(put_away) == 1, "once, not every five minutes"
    hass.states.async_set(STRING, "off")
    await later(minutes=5)
    assert on(hass) and len(brought_out) == 1


async def test_a_short_dropout_starts_the_wait_again(hass, season, later):
    await season()
    hass.states.async_set(TREE, "unavailable")
    await wait(later, 100)
    hass.states.async_set(TREE, "on")
    await later(minutes=5)
    hass.states.async_set(TREE, "unavailable")
    await wait(later, 100)
    assert on(hass)
    await wait(later, 30)
    assert not on(hass)


async def test_an_update_entity_does_not_keep_the_season_going(hass, season, later):
    await season(packed_after={"minutes": 30})
    hass.states.async_set(TREE, "unavailable")
    hass.states.async_set(UPDATE, "off")
    await wait(later, 40)
    assert not on(hass)


async def test_nothing_labelled_changes_nothing(hass, season, later):
    put_away, _ = await season(labelled=False)
    hass.states.async_set(TREE, "unavailable")
    await wait(later, 180)
    assert on(hass) and not put_away
