"""Buttons: one press runs one job, whatever the brand calls that press."""
from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

BUTTON = "event.sofa_button"
HUE = ["initial_press", "repeat", "short_release", "long_press", "long_release"]
MATTER = ["multi_press_1", "multi_press_2", "multi_press_3", "long_press", "long_release"]


@pytest.fixture
async def jobs(hass, load_blueprint):
    """Load the blueprint with one recorded service per job."""
    calls = {n: async_mock_service(hass, "job", n) for n in ("single", "double", "triple", "long")}
    clock = iter(range(1, 60))

    async def _press(kind: str, types: list[str]) -> None:
        hass.states.async_set(
            BUTTON, f"2027-01-01T08:00:{next(clock):02d}.000+00:00", {"event_type": kind, "event_types": types}
        )
        await hass.async_block_till_done()

    async def _load(**names) -> None:
        await load_blueprint(
            "buttons/one_button_several_jobs.yaml",
            {"button": BUTTON, **{n: [{"action": f"job.{n}"}] for n in calls}, **names},
        )

    def _count() -> dict:
        return {n: len(c) for n, c in calls.items() if c}

    hass.states.async_set(BUTTON, "2027-01-01T08:00:00.000+00:00", {"event_type": None, "event_types": []})
    return _load, _press, _count


async def test_hue_short_press_runs_the_job_once(jobs):
    load, press, count = jobs
    await load()
    await press("initial_press", HUE)
    await press("short_release", HUE)
    assert count() == {"single": 1}


async def test_hue_long_press_runs_only_the_long_job_once(jobs):
    load, press, count = jobs
    await load()
    for kind in ("initial_press", "repeat", "long_press", "repeat", "long_release"):
        await press(kind, HUE)
    assert count() == {"long": 1}


async def test_matter_long_press_runs_once(jobs):
    load, press, count = jobs
    await load()
    await press("long_press", MATTER)
    await press("long_release", MATTER)
    assert count() == {"long": 1}


async def test_button_that_only_reports_the_press_down(jobs):
    load, press, count = jobs
    await load()
    await press("initial_press", ["initial_press"])
    assert count() == {"single": 1}


async def test_react_on_press_down_when_only_that_name_is_listed(jobs):
    load, press, count = jobs
    await load(single_names="initial_press")
    await press("initial_press", HUE)
    await press("short_release", HUE)
    assert count() == {"single": 1}


@pytest.mark.parametrize(("kind", "job"), [
    # Shelly Gen2+
    ("single_push", "single"), ("double_push", "double"), ("triple_push", "triple"), ("long_push", "long"),
    # HomeKit Device
    ("single_press", "single"), ("double_press", "double"), ("long_press", "long"),
    # Z-Wave (the names have capitals; a held key repeats, so the job runs on release)
    ("KeyPressed", "single"), ("KeyPressed2x", "double"), ("KeyPressed3x", "triple"), ("KeyReleased", "long"),
    # SmartThings
    ("pushed", "single"), ("pushed_2x", "double"), ("pushed_3x", "triple"), ("held", "long"),
    # Matter, Shelly Gen1
    ("multi_press_1", "single"), ("multi_press_3", "triple"), ("double", "double"), ("long", "long"),
])
async def test_default_names_of_common_brands(jobs, kind, job):
    load, press, count = jobs
    await load()
    await press(kind, [kind])
    assert count() == {job: 1}


async def test_the_very_first_press_of_a_new_button_counts(hass, jobs):
    """A button that was never pressed is 'unknown': its first press comes from there."""
    load, press, count = jobs
    hass.states.async_set(BUTTON, "unknown", {"event_type": None, "event_types": MATTER})
    await load()
    await press("multi_press_1", MATTER)
    assert count() == {"single": 1}


async def test_coming_back_online_is_not_a_press(hass, jobs):
    load, press, count = jobs
    await load()
    await press("multi_press_1", MATTER)
    hass.states.async_set(BUTTON, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(BUTTON, "2027-01-01T08:00:01.000+00:00", {"event_type": "multi_press_1", "event_types": MATTER})
    await hass.async_block_till_done()
    assert count() == {"single": 1}


# --- IKEA BILRESA scroll wheel -------------------------------------------------

WHEEL = "event.bilresa_scroll_wheel_button_{}"


@pytest.fixture
async def wheel(hass, load_blueprint):
    on = async_mock_service(hass, "light", "turn_on")
    off = async_mock_service(hass, "light", "turn_off")
    toggle = async_mock_service(hass, "light", "toggle")
    long_any = async_mock_service(hass, "job", "long")
    clock = iter(range(1, 60))

    async def _turn(number: int, kind: str, **attributes) -> None:
        hass.states.async_set(
            WHEEL.format(number), f"2027-01-01T08:00:{next(clock):02d}.000+00:00", {"event_type": kind, **attributes}
        )
        await hass.async_block_till_done()

    for number in range(1, 10):
        hass.states.async_set(WHEEL.format(number), "unknown", {"event_type": None})
    await load_blueprint(
        "buttons/ikea_bilresa_scroll_wheel.yaml",
        {"lights_1": ["light.sofa", "light.shelf"], "long_any": [{"action": "job.long"}]},
    )
    return _turn, on, off, toggle, long_any


async def test_wheel_first_turn_of_a_new_remote_counts(wheel):
    turn, on, _, _, _ = wheel
    await turn(1, "multi_press_1", totalNumberOfPressesCounted=1)
    assert [c.data["brightness_step_pct"] for c in on] == [10]


async def test_wheel_faster_turn_is_a_bigger_step(wheel):
    turn, on, _, _, _ = wheel
    await turn(2, "multi_press_4", totalNumberOfPressesCounted=4)
    assert [c.data["brightness_step_pct"] for c in on] == [-40]


async def test_wheel_press_keeps_the_lights_together(hass, wheel):
    """One lamp on, one off: a press switches both off, the next one both on."""
    turn, on, off, toggle, _ = wheel
    hass.states.async_set("light.sofa", "on")
    hass.states.async_set("light.shelf", "off")
    await turn(3, "multi_press_1")
    assert not toggle and not on and len(off) == 1
    assert off[0].data["entity_id"] == ["light.sofa", "light.shelf"]

    hass.states.async_set("light.sofa", "off")
    await turn(3, "multi_press_1")
    assert len(on) == 1 and on[0].data["entity_id"] == ["light.sofa", "light.shelf"]


async def test_wheel_long_press_runs_once(wheel):
    turn, _, _, _, long_any = wheel
    await turn(3, "long_press")
    await turn(3, "long_release")
    assert len(long_any) == 1
