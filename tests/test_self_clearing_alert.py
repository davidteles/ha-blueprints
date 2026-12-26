"""Alert that clears itself: sent after a delay, taken away when the problem is over."""
from __future__ import annotations

from unittest.mock import patch

import pytest

from homeassistant.components.device_automation import action as device_action
from homeassistant.helpers import config_validation as cv, template

from .conftest import settle

PROBLEM = "binary_sensor.tank_full"


@pytest.fixture
async def alert(hass, load_blueprint, notify):
    """The blueprint with a stand-in for the phone app's "send a notification" device action."""
    async def _accept(hass, config):
        return config

    async def _send(hass, config, variables, context):
        fields = {key: config[key] for key in ("title", "message", "data") if key in config}
        await hass.services.async_call(
            "notify", "phone", template.render_complex(cv.template_complex(fields), variables), blocking=True)

    hass.states.async_set(PROBLEM, "off")
    with (patch.object(device_action, "async_validate_action_config", _accept),
          patch.object(device_action, "async_call_action_from_config", _send)):
        await load_blueprint("self_clearing_alert.yaml", {
            "problem": PROBLEM, "notify_device": "phone", "message": "Empty the tank.", "tag": "tank"})
        yield notify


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
