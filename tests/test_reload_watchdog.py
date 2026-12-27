"""Reload when an entity freezes: reload, then prove it worked (confirmed / NOT confirmed / FAILED)."""
from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, async_mock_service

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import settle

BP = "system/reload_when_entity_freezes.yaml"
WATCHED = "sensor.car_battery"


@pytest.fixture(autouse=True, params=["08:00:30", "08:02:10", "08:04:59", "08:21:40"])
def start_minute(request, freezer):
    """The result must not depend on where the clock starts relative to the 5-minute check."""
    freezer.move_to(f"2026-11-30 {request.param}+00:00")


@pytest.fixture
async def watchdog(hass: HomeAssistant, load_blueprint, notify):
    entry = MockConfigEntry(domain="car", entry_id="car_entry")
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", "car", "battery", suggested_object_id="car_battery", config_entry=entry)
    hass.states.async_set(WATCHED, "50", {"friendly_name": "Car battery"})
    await load_blueprint(BP, {"watched": WATCHED, "problem": "either", "minutes": 10, "cooldown_hours": 2,
                              "confirm_minutes": 10, "notify_action": "notify.phone"})
    log = async_mock_service(hass, "logbook", "log")
    outcome = {"after_reload": None, "reloads": []}

    @callback
    def _reload(call):
        # @callback: run in the event loop, in step with the automation (a plain function would
        # run in a worker thread, so the test could look before the reload finished).
        outcome["reloads"].append(dict(call.data))
        if outcome["after_reload"] is not None:
            hass.states.async_set(WATCHED, outcome["after_reload"], {"friendly_name": "Car battery"}, force_update=True)

    hass.services.async_register("homeassistant", "reload_config_entry", _reload)
    return {"log": log, "outcome": outcome}


async def reload_then_wait(hass, later):
    """Past the 10 minutes that trigger a reload, then past the 10-minute wait for proof.

    The wait's timeout runs on the event loop's own clock, which the frozen wall
    clock doesn't move on every runner, so it is also fired as a time 11 minutes
    ahead (the way Home Assistant's own tests expire timeouts)."""
    for _ in range(4):
        await later(minutes=5)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=11))
    await settle(hass)


def messages(log):
    return [c.data["message"] for c in log]


async def test_frozen_reload_confirmed_tells_you_once(hass, watchdog, notify, later):
    watchdog["outcome"]["after_reload"] = "52"          # the reload brings a new report
    await later(minutes=16)
    await settle(hass)
    assert messages(watchdog["log"])[0].startswith("asking for a reload: it had stopped updating")
    assert messages(watchdog["log"])[-1] == "confirmed: it reports again"
    assert watchdog["outcome"]["reloads"] == [{"entry_id": "car_entry"}], "by entry: by entity stops working in 2027.4"
    assert [c.data["title"] for c in notify] == ["🔄 Reloaded Car battery"]


async def test_still_unavailable_after_the_reload_is_a_failure_and_notifies(hass, watchdog, notify, later):
    hass.states.async_set(WATCHED, "unavailable", {"friendly_name": "Car battery"})
    await reload_then_wait(hass, later)                       # unavailable 10+ min -> reload, nothing comes back
    assert messages(watchdog["log"])[-1].startswith("FAILED: still unavailable 10 minutes after the reload")
    assert notify[-1].data["title"] == "⚠️ Car battery did not come back"


async def test_available_but_nothing_new_is_not_confirmed(hass, watchdog, notify, later):
    await reload_then_wait(hass, later)                       # frozen; the reload doesn't bring a report
    assert messages(watchdog["log"])[-1].startswith("reloaded but NOT confirmed")
    assert notify == [], "not confirmed is logged, not pushed"


async def test_cooldown_still_holds(hass, watchdog, notify, later):
    await reload_then_wait(hass, later)
    n = len([m for m in messages(watchdog["log"]) if m.startswith("asking")])
    await later(minutes=30)
    assert len([m for m in messages(watchdog["log"]) if m.startswith("asking")]) == n, "no second reload within 2 h"
