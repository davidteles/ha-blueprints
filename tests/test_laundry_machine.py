"""The washer itself: finished while offline, switched on again, ready but never started."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from .conftest import settle

# --- Laundry done, stays waiting until emptied -------------------------------------------

MACHINE, POWER, WAITING = "sensor.washer_job_state", "binary_sensor.washer_power", "input_boolean.laundry_waiting"


@pytest.fixture
async def washer(hass, load_blueprint, helpers, notify):
    await helpers(booleans=["laundry_waiting"])
    hass.states.async_set(MACHINE, "wash")
    hass.states.async_set(POWER, "on")
    await load_blueprint("laundry/laundry_done_until_emptied.yaml", {
        "machine_state": MACHINE, "power": POWER, "waiting": WAITING, "notify_action": "notify.phone"})
    return notify


async def _goes(hass, entity: str, *states: str) -> None:
    for state in states:
        hass.states.async_set(entity, state)
        await settle(hass)


async def test_finished_while_offline(hass, washer, later):
    await _goes(hass, MACHINE, "spin", "unavailable")
    await later(minutes=20)
    await _goes(hass, MACHINE, "unknown", "finish")
    assert hass.states.get(WAITING).state == "on"
    assert len(washer) == 1


async def test_still_washing_after_a_dropout_sends_nothing(hass, washer, later):
    await _goes(hass, MACHINE, "unavailable")
    await later(minutes=1)
    await _goes(hass, MACHINE, "rinse")
    assert not washer and hass.states.get(WAITING).state == "off"
    await _goes(hass, MACHINE, "finish")
    assert len(washer) == 1


async def test_dropout_after_it_was_emptied_does_not_bring_it_back(hass, washer, later):
    await _goes(hass, MACHINE, "finish")
    await hass.services.async_call("input_boolean", "turn_off", {"entity_id": WAITING}, blocking=True)
    await _goes(hass, MACHINE, "unavailable")
    await later(minutes=30)
    await _goes(hass, MACHINE, "finish")
    assert hass.states.get(WAITING).state == "off"


async def test_switched_on_again_means_someone_is_there(hass, washer, later):
    await _goes(hass, MACHINE, "finish")
    await _goes(hass, POWER, "off")
    await later(minutes=30)
    await _goes(hass, POWER, "on")
    await later(minutes=6)
    assert hass.states.get(WAITING).state == "off"


async def test_connection_dropout_is_not_someone_at_the_machine(hass, washer, later):
    await _goes(hass, MACHINE, "finish")
    await _goes(hass, POWER, "unavailable")
    await later(minutes=2)
    await _goes(hass, POWER, "on")
    await later(minutes=10)
    assert hass.states.get(WAITING).state == "on"


async def test_switched_on_only_to_dry_the_same_load(hass, washer, later):
    await _goes(hass, MACHINE, "finish")
    await _goes(hass, POWER, "off")
    await later(minutes=5)
    await _goes(hass, POWER, "on")
    await later(minutes=2)
    await _goes(hass, MACHINE, "drying")
    await later(minutes=10)
    assert hass.states.get(WAITING).state == "on", "it is still in the machine"
    await _goes(hass, MACHINE, "finish")
    assert len(washer) == 2


# --- Ready but not started -------------------------------------------------------------------

READY = "binary_sensor.washer_remote_start"


@pytest.fixture
async def ready(hass, load_blueprint, notify):
    async def _load(button: bool = True):
        started = async_mock_service(hass, "test", "start")
        hass.states.async_set(READY, "off")
        hass.states.async_set(MACHINE, "none")
        await load_blueprint("laundry/appliance_ready_not_started.yaml", {
            "ready": READY, "machine_state": MACHINE, "notify_action": "notify.phone",
            **({"start_action": [{"action": "test.start"}]} if button else {})})
        await _goes(hass, READY, "on")
        return started
    return _load


def _button(notify) -> str:
    return notify[0].data["data"]["actions"][0]["action"]


async def _press(hass, button: str) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": button})
    await settle(hass)


async def test_start_now(hass, ready, notify, later):
    started = await ready()
    await later(minutes=16)
    await _press(hass, _button(notify))
    assert len(started) == 1 and notify[-1].data["title"] == "▶️ Washer started"


@pytest.mark.parametrize("button", [True, False])
async def test_started_at_the_machine_takes_the_alert_away(hass, ready, notify, later, button):
    started = await ready(button)
    await later(minutes=16)
    assert len(notify) == 1
    await _goes(hass, MACHINE, "wash")
    assert notify[-1].data["message"] == "clear_notification"
    if button:
        await _press(hass, _button(notify))
        assert not started, "an old button must not touch a running machine"


async def test_remote_start_switched_off_takes_the_alert_away(hass, ready, notify, later):
    await ready()
    await later(minutes=16)
    await _goes(hass, READY, "off")
    assert notify[-1].data["message"] == "clear_notification"


async def test_dropout_keeps_the_alert_and_does_not_repeat_it(hass, ready, notify, later):
    await ready(False)
    await later(minutes=16)
    await _goes(hass, MACHINE, "unavailable")
    await later(minutes=1)
    await _goes(hass, MACHINE, "none")
    await later(minutes=16)
    assert len(notify) == 1


async def test_started_after_the_button_expired_still_clears(hass, ready, notify, later):
    await ready()
    await later(minutes=16)
    for _ in range(10):
        await later(minutes=20)
    await _goes(hass, MACHINE, "wash")
    assert notify[-1].data["message"] == "clear_notification"
