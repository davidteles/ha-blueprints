"""Motion light auto-off with a pause timer."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.setup import async_setup_component

from .conftest import settle

MOTION, LIGHT, PAUSE = "binary_sensor.hall_motion", "light.hall", "timer.hall_pause"


@pytest.fixture
async def hall(hass, load_blueprint):
    assert await async_setup_component(hass, "timer", {"timer": {"hall_pause": {"duration": "00:30:00"}}})
    hass.states.async_set(MOTION, "off")
    hass.states.async_set(LIGHT, "off")
    off = async_mock_service(hass, "light", "turn_off")
    await load_blueprint("motion_light_off_with_pause.yaml", {
        "motion": MOTION, "light": LIGHT, "pause_timer": PAUSE, "no_motion_minutes": 5})
    return off


async def test_off_after_no_motion(hass, hall, later):
    hass.states.async_set(LIGHT, "on")
    hass.states.async_set(MOTION, "on")
    await later(minutes=8)
    assert not hall, "still motion"
    hass.states.async_set(MOTION, "off")
    await later(minutes=4)
    assert not hall
    await later(minutes=2)
    assert len(hall) == 1


async def test_switched_on_without_any_motion(hass, hall, later):
    await later(minutes=20)
    hass.states.async_set(LIGHT, "on")
    await later(minutes=4)
    assert not hall, "not at once"
    await later(minutes=2)
    assert len(hall) == 1


async def test_paused_until_the_timer_ends(hass, hall, later):
    hass.states.async_set(LIGHT, "on")
    hass.states.async_set(MOTION, "on")
    await hass.services.async_call("timer", "start", {"entity_id": PAUSE}, blocking=True)
    hass.states.async_set(MOTION, "off")
    await later(minutes=20)
    assert not hall, "paused"
    await later(minutes=11)
    await settle(hass)
    assert len(hall) == 1


async def test_motion_sensor_offline_leaves_the_light_alone(hass, hall, later):
    hass.states.async_set(LIGHT, "on")
    hass.states.async_set(MOTION, "unavailable")
    await later(minutes=30)
    assert not hall
