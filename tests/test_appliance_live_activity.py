"""Appliance (washer) Live Activity: closes are sent again a few minutes later.

iPhones sometimes miss a close and keep a finished card on the lock screen for
hours, so every close is repeated 2 and 10 minutes after the phase changed,
without ever closing the card that belongs to the current phase.
"""
from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant

JOB, PHASE = "sensor.washer_job", "input_text.washer_phase"


@pytest.fixture
async def washer(hass: HomeAssistant, load_blueprint, helpers, notify):
    await helpers(texts=["washer_phase"])
    hass.states.async_set(JOB, "none")
    await load_blueprint("laundry/appliance_live_activity.yaml", {
        "job_state": JOB, "phase_helper": PHASE, "name": "Washer", "notify_action": "notify.phone"})
    return notify


def _cleared(calls):
    return [c.data["data"]["tag"] for c in calls if c.data.get("message") == "clear_notification"]


async def test_running_card_is_never_closed_by_the_resend(hass, washer, later):
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "running"
    await later(minutes=11)
    assert "live_washer_running" not in _cleared(washer)


async def test_close_is_sent_again_after_2_and_10_minutes(hass, washer, later):
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    hass.states.async_set(JOB, "none")          # stopped without finishing: card closes
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "none"
    assert _cleared(washer).count("live_washer_running") == 1
    await later(minutes=2)
    assert _cleared(washer).count("live_washer_running") == 2, "sent again after 2 min"
    await later(minutes=8)
    assert _cleared(washer).count("live_washer_running") == 3, "and after 10 min"
    await later(minutes=30)
    assert _cleared(washer).count("live_washer_running") == 3, "then it stops"


async def test_resend_is_best_effort_a_reload_drops_it(hass, washer, later):
    """A reload or restart before the 2-min resend drops both resends (best effort)."""
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    hass.states.async_set(JOB, "none")
    await later(seconds=20)
    assert _cleared(washer).count("live_washer_running") == 1
    for svc in ("turn_off", "turn_on"):
        await hass.services.async_call("automation", svc, {"entity_id": "automation.test_appliance_live_activity"}, blocking=True)
    await later(minutes=2)
    await later(minutes=8)
    assert _cleared(washer).count("live_washer_running") == 1, "no resend after a reload"
    assert hass.states.get(PHASE).state == "none", "phase helper kept"


async def test_reload_between_the_resends_drops_only_the_second(hass, washer, later):
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    hass.states.async_set(JOB, "none")
    await later(seconds=20)
    await later(minutes=2)
    assert _cleared(washer).count("live_washer_running") == 2
    for svc in ("turn_off", "turn_on"):
        await hass.services.async_call("automation", svc, {"entity_id": "automation.test_appliance_live_activity"}, blocking=True)
    await later(minutes=8)
    await later(minutes=30)
    assert _cleared(washer).count("live_washer_running") == 2, "bounded: the 10-min resend is gone"


async def test_new_job_between_the_resends_keeps_its_card(hass, washer, later):
    """The next wash reuses live_washer_running while the old 10-min resend is pending."""
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    hass.states.async_set(JOB, "none")
    await later(seconds=20)
    await later(minutes=2)
    assert _cleared(washer).count("live_washer_running") == 2
    hass.states.async_set(JOB, "wash")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "running"
    for _ in range(3):
        await later(minutes=5)
    assert _cleared(washer).count("live_washer_running") == 2, "the new wash's card is never closed"
