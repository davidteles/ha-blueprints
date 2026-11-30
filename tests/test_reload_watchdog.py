"""Reload when an entity freezes: reload, then prove it worked (confirmed / NOT confirmed / FAILED)."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.core import HomeAssistant

from .conftest import settle

BP = "system/reload_when_entity_freezes.yaml"
WATCHED = "sensor.car_battery"


@pytest.fixture
async def watchdog(hass: HomeAssistant, load_blueprint, notify):
    hass.states.async_set(WATCHED, "50", {"friendly_name": "Car battery"})
    await load_blueprint(BP, {"watched": WATCHED, "problem": "either", "minutes": 10, "cooldown_hours": 2,
                              "confirm_minutes": 10, "notify_action": "notify.phone"})
    log = async_mock_service(hass, "logbook", "log")
    outcome = {"after_reload": None}

    def _reload(call):
        if outcome["after_reload"] is not None:
            hass.states.async_set(WATCHED, outcome["after_reload"], {"friendly_name": "Car battery"}, force_update=True)

    hass.services.async_register("homeassistant", "reload_config_entry", _reload)
    return {"log": log, "outcome": outcome}


def messages(log):
    return [c.data["message"] for c in log]


async def test_frozen_reload_confirmed_tells_you_once(hass, watchdog, notify, later):
    watchdog["outcome"]["after_reload"] = "52"          # the reload brings a new report
    await later(minutes=16)
    await settle(hass)
    assert messages(watchdog["log"])[0].startswith("asking for a reload: it had stopped updating")
    assert messages(watchdog["log"])[-1] == "confirmed: it reports again"
    assert [c.data["title"] for c in notify] == ["🔄 Reloaded Car battery"]


async def test_still_unavailable_after_the_reload_is_a_failure_and_notifies(hass, watchdog, notify, later):
    hass.states.async_set(WATCHED, "unavailable", {"friendly_name": "Car battery"})
    await later(minutes=16)                             # unavailable 10+ min -> reload, nothing comes back
    await later(minutes=11)
    assert messages(watchdog["log"])[-1].startswith("FAILED: still unavailable 10 minutes after the reload")
    assert notify[-1].data["title"] == "⚠️ Car battery did not come back"


async def test_available_but_nothing_new_is_not_confirmed(hass, watchdog, notify, later):
    await later(minutes=16)                             # frozen; the reload doesn't bring a report
    await later(minutes=11)
    assert messages(watchdog["log"])[-1].startswith("reloaded but NOT confirmed")
    assert notify == [], "not confirmed is logged, not pushed"


async def test_cooldown_still_holds(hass, watchdog, notify, later):
    await later(minutes=16)
    await later(minutes=11)
    n = len([m for m in messages(watchdog["log"]) if m.startswith("asking")])
    await later(minutes=30)
    assert len([m for m in messages(watchdog["log"]) if m.startswith("asking")]) == n, "no second reload within 2 h"
