"""Alert that clears itself: sent after a delay, taken away when the problem is over."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from homeassistant.components.device_automation import action as device_action
from homeassistant.core import CoreState
from homeassistant.helpers import config_validation as cv, template

from .conftest import settle

PROBLEM, HOME = "binary_sensor.tank_full", "zone.home"


@pytest.fixture
async def load_alert(hass, load_blueprint, notify):
    """The blueprint with a stand-in for the phone app's "send a notification" device action."""
    async def _accept(hass, config):
        return config

    async def _send(hass, config, variables, context):
        fields = {key: config[key] for key in ("title", "message", "data") if key in config}
        await hass.services.async_call(
            "notify", "phone", template.render_complex(cv.template_complex(fields), variables), blocking=True)

    async def _load(state="off", **inputs):
        hass.states.async_set(PROBLEM, state)
        await load_blueprint("self_clearing_alert.yaml", {
            "problem": PROBLEM, "notify_device": "phone", "message": "Empty the tank.", "tag": "tank", **inputs})
        return notify

    with (patch.object(device_action, "async_validate_action_config", _accept),
          patch.object(device_action, "async_call_action_from_config", _send)):
        yield _load


@pytest.fixture
async def alert(load_alert):
    return await load_alert()


def _sent(notify) -> list[str]:
    assert all(c.data["data"]["tag"] == "tank" for c in notify)
    return [c.data["message"] for c in notify]


async def test_alert_then_solved(hass, alert, later):
    hass.states.async_set(PROBLEM, "on")
    await later(minutes=1)
    assert not alert
    await later(minutes=2)
    assert _sent(alert) == ["Empty the tank."]
    hass.states.async_set(PROBLEM, "off")
    await settle(hass)
    assert _sent(alert) == ["Empty the tank.", "clear_notification"]


async def test_solved_while_the_sensor_was_offline(hass, alert, later):
    hass.states.async_set(PROBLEM, "on")
    await later(minutes=3)
    hass.states.async_set(PROBLEM, "unavailable")
    await settle(hass)
    assert _sent(alert) == ["Empty the tank."], "offline is not solved"
    hass.states.async_set(PROBLEM, "off")
    await settle(hass)
    assert _sent(alert)[-1] == "clear_notification"


async def _restart(hass, load_alert, state, **inputs):
    hass.set_state(CoreState.not_running)
    notify = await load_alert(state, **inputs)
    await hass.async_start()
    await settle(hass)
    return notify


@pytest.mark.parametrize(("state", "expected"), [("on", "Empty the tank."), ("off", "clear_notification")])
async def test_checked_again_after_a_restart(hass, load_alert, later, state, expected):
    notify = await _restart(hass, load_alert, state)
    await later(minutes=1)
    assert not notify
    await later(minutes=2)
    assert _sent(notify) == [expected]


async def test_sensor_still_offline_after_a_restart(hass, load_alert, later):
    notify = await _restart(hass, load_alert, "unavailable")
    await later(minutes=10)
    assert not notify
    hass.states.async_set(PROBLEM, "on")
    await later(minutes=3)
    assert _sent(notify) == ["Empty the tank."]


async def test_nobody_home_waits_until_someone_is_back(hass, load_alert, later):
    hass.states.async_set(HOME, "0")
    notify = await load_alert(home_zone=HOME)
    hass.states.async_set(PROBLEM, "on")
    await later(hours=5)
    assert not notify
    hass.states.async_set(HOME, "1")
    await later(minutes=4)
    assert not notify, "let them come in first"
    await later(minutes=2)
    assert _sent(notify) == ["Empty the tank."]


async def test_solved_before_anyone_is_home(hass, load_alert, later):
    hass.states.async_set(HOME, "0")
    notify = await load_alert(home_zone=HOME)
    hass.states.async_set(PROBLEM, "on")
    await later(hours=1)
    hass.states.async_set(PROBLEM, "off")
    await settle(hass)
    hass.states.async_set(HOME, "1")
    await later(hours=1)
    assert _sent(notify) == ["clear_notification"]


async def test_someone_home_is_told_at_once(hass, load_alert, later):
    hass.states.async_set(HOME, "2")
    notify = await load_alert(home_zone=HOME)
    hass.states.async_set(PROBLEM, "on")
    await later(minutes=3)
    assert _sent(notify) == ["Empty the tank."]
