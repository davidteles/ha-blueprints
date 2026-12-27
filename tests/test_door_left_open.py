"""Door left open: tell, say when it closed, then disappear."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import CoreState

from .conftest import settle

FRIDGE, GARAGE = "binary_sensor.fridge_door", "cover.garage_door"


@pytest.fixture
def closing(hass):
    return async_mock_service(hass, "cover", "close_cover")


@pytest.fixture
async def fridge(hass, load_blueprint, notify):
    hass.states.async_set(FRIDGE, "off")
    await load_blueprint("safety/door_left_open.yaml", {"door": FRIDGE, "notify_action": "notify.phone"})
    return notify


@pytest.fixture
async def garage(hass, load_blueprint, notify, closing):
    hass.states.async_set(GARAGE, "closed")
    await load_blueprint("safety/door_left_open.yaml", {
        "door": GARAGE, "name": "Garage door", "close_button": True, "notify_action": "notify.phone"})
    return notify


def _titles(notify) -> list[str]:
    return [c.data.get("title") or c.data["message"] for c in notify]


async def _press_close(hass) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": "CLOSE_COVER_GARAGE_DOOR"})
    await settle(hass)


async def test_open_too_long_then_closed(hass, fridge, later):
    hass.states.async_set(FRIDGE, "on")
    await later(minutes=5)
    assert not fridge
    await later(minutes=2)
    assert _titles(fridge) == ["🚪 Fridge door open"]
    await later(minutes=5)
    hass.states.async_set(FRIDGE, "off")
    await settle(hass)
    assert _titles(fridge)[1:] == ["✅ Fridge door closed"]
    assert "after 12 min" in fridge[-1].data["message"]
    await later(minutes=11)
    assert _titles(fridge)[2:] == ["clear_notification"]
    assert len({c.data["data"]["tag"] for c in fridge}) == 1


async def test_closed_in_time_sends_nothing(hass, fridge, later):
    for _ in range(3):
        hass.states.async_set(FRIDGE, "on")
        await later(minutes=2)
        hass.states.async_set(FRIDGE, "off")
        await later(minutes=2)
    assert not fridge


async def test_garage_door_that_takes_a_while_to_close(hass, garage, later):
    hass.states.async_set(GARAGE, "open")
    await later(minutes=7)
    hass.states.async_set(GARAGE, "closing")
    await later(seconds=20)
    hass.states.async_set(GARAGE, "closed")
    await settle(hass)
    assert _titles(garage) == ["🚪 Garage door open", "✅ Garage door closed"]


async def test_closed_while_the_sensor_was_offline(hass, fridge, later):
    hass.states.async_set(FRIDGE, "on")
    await later(minutes=7)
    hass.states.async_set(FRIDGE, "unavailable")
    await later(minutes=2)
    assert len(fridge) == 1, "offline is not closed"
    hass.states.async_set(FRIDGE, "off")
    await settle(hass)
    assert _titles(fridge)[-1] == "✅ Fridge door closed"


async def test_close_button(hass, garage, closing, later):
    hass.states.async_set(GARAGE, "open")
    await later(minutes=7)
    await _press_close(hass)
    assert len(closing) == 1
    hass.states.async_set(GARAGE, "closing")
    await later(seconds=20)
    hass.states.async_set(GARAGE, "closed")
    await settle(hass)
    assert _titles(garage) == ["🚪 Garage door open", "✅ Garage door closed"]
    assert "after 7 min" in garage[-1].data["message"]


async def test_close_button_but_the_door_stays_open(hass, garage, closing, later):
    hass.states.async_set(GARAGE, "open")
    await later(minutes=7)
    await _press_close(hass)
    hass.states.async_set(GARAGE, "closing")
    await later(seconds=10)
    hass.states.async_set(GARAGE, "open")  # something in the way: it opens again
    await later(minutes=2)
    assert _titles(garage)[-1] == "⚠️ Garage door did not close"
    assert garage[-1].data["data"]["actions"], "with the button to try again"


async def test_old_button_on_a_closed_door_never_moves_it(hass, garage, closing, later):
    await _press_close(hass)
    assert not closing and _titles(garage) == ["clear_notification"]


@pytest.fixture
async def restarted(hass, load_blueprint, notify):
    """Home Assistant starts with the fridge door in the given state."""
    async def _start(state: str):
        hass.states.async_set(FRIDGE, state)
        hass.set_state(CoreState.not_running)
        await load_blueprint("safety/door_left_open.yaml", {"door": FRIDGE, "notify_action": "notify.phone"})
        await hass.async_start()
        await settle(hass)
        return notify
    return _start


async def test_closed_during_a_restart_clears_the_old_alert(hass, restarted):
    assert _titles(await restarted("off")) == ["clear_notification"]


async def test_still_open_after_a_restart(hass, restarted, later):
    sent = await restarted("on")
    assert not sent
    await later(minutes=7)
    assert _titles(sent) == ["🚪 Fridge door open"]
    hass.states.async_set(FRIDGE, "off")
    await settle(hass)
    assert _titles(sent)[-1] == "✅ Fridge door closed"
