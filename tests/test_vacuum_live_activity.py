"""Robot vacuum Live Activity: one card per job.

"Finished" updates the cleaning card in place (no second card that could be
left frozen on the lock screen), the card closes only when the job is over,
and cards from the older one-card-per-phase version are cleaned up.
"""
from __future__ import annotations

import pytest

from homeassistant.core import HomeAssistant

VAC, AREA, PHASE, HIDE = "vacuum.robot", "sensor.robot_area", "input_text.robot_phase", "input_boolean.robot_hide"
TAG, OLD_TAGS = "live_robot", {"live_robot_cleaning", "live_robot_done"}


@pytest.fixture
async def robot(hass: HomeAssistant, load_blueprint, helpers, notify):
    await helpers(texts=["robot_phase"], booleans=["robot_hide"])
    hass.states.async_set(VAC, "docked", {"battery_level": 100})
    hass.states.async_set(AREA, "0", {"unit_of_measurement": "m²"})
    await load_blueprint("cleaning/robot_vacuum_live_activity.yaml", {
        "vacuum": VAC, "area": AREA, "phase_helper": PHASE, "hide_switch": HIDE,
        "name": "Robot", "notify_action": "notify.phone"})
    return notify


def _cards(calls):
    return [c for c in calls if c.data.get("message") != "clear_notification"]


def _cleared(calls):
    return [c.data["data"]["tag"] for c in calls if c.data.get("message") == "clear_notification"]


async def test_one_card_from_cleaning_to_finished(hass, robot, later):
    hass.states.async_set(VAC, "cleaning", {"battery_level": 90})
    await later(seconds=20)
    hass.states.async_set(AREA, "12", {"unit_of_measurement": "m²"})
    await later(seconds=20)
    hass.states.async_set(VAC, "docked", {"battery_level": 85})
    await later(seconds=20)

    cards = _cards(robot)
    assert {c.data["data"]["tag"] for c in cards} == {TAG}, "every update uses the same card"
    assert cards[0].data["title"] == "🧹 Robot is cleaning"
    finished = cards[-1]
    assert finished.data["title"] == "✅ Robot finished"
    assert finished.data["data"]["chronometer"] is False, "the countdown stops on the finished card"
    assert TAG not in _cleared(robot), "finishing does not close the card first"
    assert hass.states.get(PHASE).state == "done"


async def test_finished_card_closes_after_the_wait(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    assert TAG not in _cleared(robot)
    await later(minutes=31)
    assert TAG in _cleared(robot), "closed 30 min after finishing"
    assert hass.states.get(PHASE).state == "none"


async def test_new_clean_while_finished_is_showing_keeps_one_card(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=1)
    assert _cards(robot)[-1].data["title"] == "🧹 Robot is cleaning"
    assert {c.data["data"]["tag"] for c in _cards(robot)} == {TAG}
    assert TAG not in _cleared(robot)


async def test_stuck_closes_the_card_and_keeps_it_closed(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await later(minutes=61)
    assert TAG in _cleared(robot)
    assert hass.states.get(PHASE).state == "stale"
    before = len(_cards(robot))
    hass.states.async_set(VAC, "paused")
    await later(seconds=1)
    assert len(_cards(robot)) == before, "no card comes back until the robot is docked"


async def test_old_version_cards_are_closed_on_a_phase_change(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    assert OLD_TAGS <= set(_cleared(robot)), "an upgrade mid-clean leaves no old card behind"


async def test_hide_closes_the_card_and_sends_one_note_at_the_end(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": HIDE}, blocking=True)
    await later(seconds=1)
    assert {TAG} | OLD_TAGS <= set(_cleared(robot))
    before = len(_cards(robot))
    hass.states.async_set(VAC, "docked")
    await later(seconds=1)
    new = _cards(robot)[before:]
    assert len(new) == 1 and new[0].data["data"]["tag"] == "live_robot_hidden_done"
    assert "live_update" not in new[0].data["data"], "a normal notification, not a card"


async def test_close_is_sent_again_after_2_and_10_minutes(hass, robot, later):
    """iPhones sometimes miss a close and keep a finished card for hours."""
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    await later(minutes=31)
    assert _cleared(robot).count(TAG) == 1
    await later(minutes=2)
    assert _cleared(robot).count(TAG) == 2, "sent again after 2 min"
    await later(minutes=8)
    assert _cleared(robot).count(TAG) == 3, "and after 10 min"
    await later(minutes=30)
    assert _cleared(robot).count(TAG) == 3, "then it stops"


async def test_resend_never_closes_the_card_that_is_showing(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await later(minutes=11)
    assert TAG not in _cleared(robot), "the cleaning card stays"
    assert OLD_TAGS <= set(_cleared(robot))


async def test_a_new_clean_cancels_the_resend(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    await later(minutes=31)
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await later(minutes=11)
    assert _cleared(robot).count(TAG) == 1, "the new clean's card is not closed"


async def _reload(hass, entity_id):
    """Same effect on 'for:' waits as a reload or restart: the triggers are detached."""
    await hass.services.async_call("automation", "turn_off", {"entity_id": entity_id}, blocking=True)
    await hass.services.async_call("automation", "turn_on", {"entity_id": entity_id}, blocking=True)


async def test_resend_is_best_effort_a_reload_drops_it(hass, robot, later):
    """The 2/10-min resends are 'for:' waits: a reload or restart before they are due
    drops them (documented as best effort). The first close was already sent."""
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    await later(minutes=31)
    assert _cleared(robot).count(TAG) == 1
    await _reload(hass, "automation.test_robot_vacuum_live_activity")
    await later(minutes=2)
    await later(minutes=8)
    assert _cleared(robot).count(TAG) == 1, "no resend after a reload"


async def test_a_long_clean_that_keeps_going_still_ends_finished(hass, robot, later):
    """5 Dec 2026 at home: a 64-min clean was called stuck at 60 min, so no 'finished' card."""
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    for m in range(1, 46):
        hass.states.async_set(AREA, str(m), {"unit_of_measurement": "m²"})
        await later(minutes=2)
    assert hass.states.get(PHASE).state == "cleaning", "90 min of progress is not stuck"
    assert TAG not in _cleared(robot)
    hass.states.async_set(VAC, "docked")
    await later(seconds=20)
    assert _cards(robot)[-1].data["title"] == "✅ Robot finished"
    assert hass.states.get(PHASE).state == "done"


async def test_cleaning_with_no_progress_for_an_hour_is_stuck(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    for m in range(1, 11):
        hass.states.async_set(AREA, str(m), {"unit_of_measurement": "m²"})
        await later(minutes=2)
    await later(minutes=61)          # still "cleaning", area frozen at 10 m²
    assert hass.states.get(PHASE).state == "stale"
    assert TAG in _cleared(robot)


async def test_area_quiet_after_the_clean_never_marks_the_next_one_stale(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(AREA, "12", {"unit_of_measurement": "m²"})
    await later(seconds=20)
    hass.states.async_set(VAC, "docked")
    await later(minutes=90)          # area unchanged for an hour while docked
    assert hass.states.get(PHASE).state == "none"
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    assert hass.states.get(PHASE).state == "cleaning"
    assert _cards(robot)[-1].data["title"] == "🧹 Robot is cleaning"


async def test_hide_still_gets_its_one_note_after_a_long_clean(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await hass.services.async_call("input_boolean", "turn_on", {"entity_id": HIDE}, blocking=True)
    for m in range(1, 34):
        hass.states.async_set(AREA, str(m), {"unit_of_measurement": "m²"})
        await later(minutes=2)
    before = len(_cards(robot))
    hass.states.async_set(VAC, "docked")
    await later(seconds=1)
    new = _cards(robot)[before:]
    assert len(new) == 1 and new[0].data["data"]["tag"] == "live_robot_hidden_done"


async def test_without_an_area_sensor_an_hour_of_cleaning_still_counts_as_stuck(
        hass, load_blueprint, helpers, notify, later):
    await helpers(texts=["robot_phase"])
    hass.states.async_set(VAC, "docked")
    await load_blueprint("cleaning/robot_vacuum_live_activity.yaml", {
        "vacuum": VAC, "phase_helper": PHASE, "name": "Robot", "notify_action": "notify.phone"})
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    await later(minutes=59)
    assert hass.states.get(PHASE).state == "cleaning"
    await later(minutes=2)
    assert hass.states.get(PHASE).state == "stale"
    assert TAG in _cleared(notify)


async def test_an_unavailable_area_is_not_progress(hass, robot, later):
    """Area sensor drops out while the robot keeps reporting cleaning: still closes at the stuck time."""
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=20)
    hass.states.async_set(AREA, "10", {"unit_of_measurement": "m²"})
    await later(minutes=30)
    hass.states.async_set(AREA, "unavailable")
    await later(minutes=31)
    assert hass.states.get(PHASE).state == "stale"
    assert TAG in _cleared(robot)


# --- The robot goes offline in the middle of a clean --------------------------------

async def test_offline_robot_keeps_its_card(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=30)
    hass.states.async_set(VAC, "unavailable")
    await later(minutes=11)  # past both resends of the closes
    assert TAG not in _cleared(robot)
    assert hass.states.get(PHASE).state == "cleaning"


async def test_clean_that_ends_while_offline_still_finishes(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=30)
    hass.states.async_set(VAC, "unavailable")
    await later(minutes=20)
    hass.states.async_set(VAC, "docked")
    await later(seconds=1)
    assert _cards(robot)[-1].data["title"] == "✅ Robot finished"


async def test_robot_offline_for_an_hour_closes_the_card(hass, robot, later):
    hass.states.async_set(VAC, "cleaning")
    await later(seconds=30)
    hass.states.async_set(VAC, "unavailable")
    await later(minutes=61)
    assert TAG in _cleared(robot)
    hass.states.async_set(VAC, "docked")
    await later(seconds=1)
    assert hass.states.get(PHASE).state == "none"


async def test_docked_robot_going_offline_does_nothing(hass, robot, later):
    hass.states.async_set(VAC, "unavailable")
    await later(minutes=61)
    hass.states.async_set(VAC, "docked")
    await later(seconds=1)
    assert not _cards(robot)


async def test_the_card_says_which_room_it_is_in(hass, load_blueprint, helpers, notify, later):
    room = "sensor.robot_current_room"
    await helpers(texts=["robot_phase", "robot_job"])
    hass.states.async_set("input_text.robot_job", "Kitchen, Hall")
    hass.states.async_set(VAC, "docked", {"battery_level": 100})
    hass.states.async_set(AREA, "0")
    hass.states.async_set(room, "Docked")
    await load_blueprint("cleaning/robot_vacuum_live_activity.yaml", {
        "vacuum": VAC, "area": AREA, "phase_helper": PHASE, "job_name": "input_text.robot_job", "room": room,
        "name": "Robot", "notify_action": "notify.phone"})
    hass.states.async_set(VAC, "cleaning", {"battery_level": 90})
    await later(seconds=20)
    assert "Kitchen, Hall" in _cards(notify)[-1].data["message"], "no room yet: the job name stays"
    for place in ("Kitchen", "Hall"):
        hass.states.async_set(room, place)
        await later(seconds=5)
        assert _cards(notify)[-1].data["message"].startswith(f"📍 {place}")
    count = len(_cards(notify))
    hass.states.async_set(room, "unavailable")
    await later(seconds=5)
    hass.states.async_set(room, "Hall")
    await later(seconds=5)
    assert len(_cards(notify)) <= count + 1 and "unavailable" not in str([c.data for c in notify])
    hass.states.async_set(VAC, "returning", {"battery_level": 70})
    await later(seconds=5)
    assert "📍" not in _cards(notify)[-1].data["message"], "on the way home the rooms it crosses don't matter"
    count = len(_cards(notify))
    hass.states.async_set(room, "Kitchen")
    await later(seconds=5)
    assert len(_cards(notify)) == count, "crossing a room on the way home sends nothing"
    hass.states.async_set(VAC, "docked", {"battery_level": 68})
    await later(seconds=20)
    assert _cards(notify)[-1].data["message"].startswith("Kitchen, Hall"), "finished: the whole job again"
