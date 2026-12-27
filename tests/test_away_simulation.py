"""Away simulation: whole evenings, minute by minute."""
from __future__ import annotations

import pytest

from homeassistant.util import dt as dt_util

from .conftest import settle

LIVING, KITCHEN, BATH, BED = "light.living_room", "light.kitchen", "switch.bathroom", "light.bedroom"
LIGHTS = [LIVING, KITCHEN, BATH, BED]
ALARM, GUEST = "alarm_control_panel.house", "input_boolean.guest_at_home"


@pytest.fixture
async def evening(hass, load_blueprint, freezer, later):
    """`log` collects (time, light, on/off); `evening(until)` runs the clock to that time."""
    log: list[tuple[str, str, str]] = []

    def _make(state):
        async def _switch(call):
            ids = call.data["entity_id"]
            for entity_id in [ids] if isinstance(ids, str) else ids:
                log.append((dt_util.now().strftime("%d %H:%M"), entity_id, state))
                hass.states.async_set(entity_id, state)
        return _switch

    for domain in ("light", "switch"):
        for name, state in (("turn_on", "on"), ("turn_off", "off")):
            hass.services.async_register(domain, name, _make(state))

    async def _until(day_time: str) -> None:
        while dt_util.now().strftime("%d %H:%M") < day_time:
            await later(minutes=60 if 3 <= dt_util.now().hour < 16 else 1)

    async def _load(day="2026-11-03", **inputs):
        freezer.move_to(f"{day} 14:00:05-08:00")
        hass.states.async_set("zone.home", "0")
        hass.states.async_set(ALARM, "armed_away")
        hass.states.async_set(GUEST, "off")
        hass.states.async_set("sun.sun", "above_horizon", {"next_setting": "2026-11-04T01:05:00+00:00"})  # 17:05
        for entity_id in LIGHTS:
            hass.states.async_set(entity_id, "off")
        await load_blueprint("presence/away_simulation.yaml", {
            "main_lights": [LIVING], "other_lights": [KITCHEN, BATH], "bedtime_lights": [BED],
            "only_while": ALARM, "guest_switch": GUEST, **inputs})
        return log, _until
    return _load


def periods(log, light) -> list[tuple[str, str]]:
    times = [(when, state) for when, entity_id, state in log if entity_id == light]
    assert [s for _, s in times] == ["on", "off"] * (len(times) // 2), f"{light}: {times}"
    return [(times[i][0], times[i + 1][0]) for i in range(0, len(times), 2)]


async def test_two_evenings(hass, evening):
    log, until = await evening()
    await until("05 01:00")
    first, second = periods(log, LIVING)
    for (on, off), day in ((first, "03"), (second, "04")):
        assert f"{day} 17:30" <= on <= f"{day} 18:11" and f"{day} 22:39" <= off <= f"{day} 23:20"
    assert first[0][3:] != second[0][3:] and first[1][3:] != second[1][3:], "a little different every day"
    for light in (KITCHEN, BATH):
        assert 2 <= len(periods(log, light)) <= 4
        assert all(on[:2] == off[:2] and first[0][3:] <= on[3:] <= "23:20" for on, off in periods(log, light)[:1])
    bed = periods(log, BED)
    assert len(bed) == 2 and all(on > off for (on, _), (_, off) in zip(bed, (first, second), strict=True)), "bed after the living room"
    assert all(hass.states.is_state(entity_id, "off") for entity_id in LIGHTS)


async def test_someone_comes_home(hass, evening):
    log, until = await evening()
    await until("03 20:00")
    assert hass.states.is_state(LIVING, "on")
    hass.states.async_set("zone.home", "1")
    before = list(log)
    await until("04 01:00")
    assert log == before, "your lights are yours"


async def test_light_that_was_on_already_stays_on(hass, evening):
    log, until = await evening()
    hass.states.async_set(LIVING, "on")
    await until("04 01:00")
    assert not periods(log, LIVING) and hass.states.is_state(LIVING, "on")


async def test_light_you_switched_off_stays_off(hass, evening):
    log, until = await evening()
    await until("03 20:00")
    hass.states.async_set(LIVING, "off")
    await until("04 01:00")
    assert [state for _, entity_id, state in log if entity_id == LIVING] == ["on"]


@pytest.mark.parametrize("entity_state", [(ALARM, "disarmed"), (ALARM, "armed_night"), (GUEST, "on"), ("zone.home", "2")])
async def test_only_when_it_should(hass, evening, entity_state):
    log, until = await evening()
    hass.states.async_set(*entity_state)
    await until("04 01:00")
    assert not log


async def test_stopped_in_the_middle_finishes_its_time(hass, evening):
    log, until = await evening()
    await until("03 20:00")
    hass.states.async_set(ALARM, "disarmed")
    count = len(log)
    await until("04 01:00")
    assert all(state == "off" for _, _, state in log[count:])
    assert all(hass.states.is_state(entity_id, "off") for entity_id in LIGHTS), "nothing stays on for days"


async def test_out_for_an_hour_is_not_away(hass, evening):
    log, until = await evening()
    await until("03 17:20")
    hass.states.async_set("zone.home", "1")
    await until("03 18:15")
    hass.states.async_set("zone.home", "0")
    await until("03 20:10")
    assert not log
    await until("03 21:00")
    assert log, "after two hours"


async def test_restart_in_the_evening(hass, evening):
    """After a restart every light and the zone look as if they changed just now."""
    log, until = await evening(empty_for={"minutes": 10})
    await until("03 20:00")
    for entity_id in (*LIGHTS, "zone.home"):
        state = hass.states.get(entity_id).state
        hass.states.async_remove(entity_id)
        hass.states.async_set(entity_id, state)
    await settle(hass)
    await until("04 01:00")
    assert periods(log, LIVING)[0][1] >= "03 22:39"
    assert all(hass.states.is_state(entity_id, "off") for entity_id in LIGHTS)


async def test_restart_over_the_end_of_the_evening(hass, evening, later):
    """Home Assistant was off when the living room light had to go off (between 22:40 and 22:45)."""
    log, until = await evening(spread=1)
    await until("03 22:39")
    assert hass.states.is_state(LIVING, "on")
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    await until("03 22:50")
    hass.states.async_remove(LIVING)
    hass.states.async_set(LIVING, "on")
    await hass.services.async_call("automation", "turn_on", {"entity_id": "all"}, blocking=True)
    await later(minutes=2)
    assert hass.states.is_state(LIVING, "off")


async def test_switched_on_remotely_late_in_the_evening(hass, evening):
    log, until = await evening(spread=1)
    await until("03 23:55")
    hass.states.async_set(LIVING, "on")
    await until("04 02:00")
    assert hass.states.is_state(LIVING, "on"), "that was you"


async def test_logbook_stays_quiet(hass, evening):
    """Only what was switched is a run, not every minute."""
    runs = []
    hass.bus.async_listen("automation_triggered", runs.append)
    log, until = await evening()
    await until("04 01:00")
    assert 0 < len(runs) <= len(log)


async def test_clock_change(hass, evening):
    """The day the clocks go back has 25 hours; the evening still follows the clock."""
    log, until = await evening(day="2026-11-01")
    await until("02 01:00")
    (on, off), = periods(log, LIVING)
    assert "01 17:30" <= on <= "01 18:11" and "01 22:39" <= off <= "01 23:20"


async def test_bedtime_after_midnight(hass, evening):
    log, until = await evening(bedtime="00:15:00", spread=10)
    await until("04 03:00")
    (on, off), = periods(log, LIVING)
    assert on < "03 17:46" and "04 00:09" <= off <= "04 00:26"
    assert len(periods(log, BED)) == 1


async def test_summer_evening_too_short(hass, evening):
    hass.states.async_set("sun.sun", "above_horizon")
    log, until = await evening(after_sunset=120, not_before="22:30:00", spread=1)
    await until("04 01:00")
    assert not log
