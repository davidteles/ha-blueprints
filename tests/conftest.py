"""Run the real blueprint files in a test Home Assistant.

`load_blueprint` copies a blueprint from this repository into the test
instance and creates an automation from it. Devices are plain states the
test sets; the services the blueprint calls are recorded, not executed, so
each test decides what the "device" does next.
"""
from __future__ import annotations

import asyncio
import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

REPO = Path(__file__).resolve().parent.parent
START = "2026-06-01 15:01:00+00:00"


@pytest.fixture
def expected_lingering_timers() -> bool:
    """Scenario tests end with automations still waiting ('for:' triggers, delays).

    Since pytest-homeassistant-custom-component 0.13.317 a timer left at teardown
    fails the test; here it is expected, so it is only logged.
    """
    return True


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Each test gets its own config folder, so tests can run side by side (pytest -n 4)."""
    return hass_tmp_config_dir


@pytest.fixture
async def load_blueprint(hass: HomeAssistant):
    async def _load(path: str, inputs: dict, domain: str = "automation") -> None:
        target = Path(hass.config.path("blueprints", domain, "test", Path(path).name))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / "blueprints" / domain / path, target)
        assert await async_setup_component(hass, "homeassistant", {})
        assert await async_setup_component(hass, domain, {domain: [{
            "alias": f"test {Path(path).stem}",
            "use_blueprint": {"path": f"test/{Path(path).name}", "input": inputs},
        }]})
        await hass.async_block_till_done()
        state = hass.states.get(f"{domain}.test_{Path(path).stem}")
        assert state is not None and state.state == "on", f"blueprint did not load: {state}"
    return _load


@pytest.fixture
async def helpers(hass: HomeAssistant):
    """Create input_boolean / input_text / input_datetime helpers by name."""
    async def _make(booleans=(), texts=(), datetimes=()) -> None:
        if booleans:
            assert await async_setup_component(hass, "input_boolean", {"input_boolean": {b: {} for b in booleans}})
        if texts:
            assert await async_setup_component(hass, "input_text", {"input_text": {t: {"max": 255} for t in texts}})
        if datetimes:
            assert await async_setup_component(hass, "input_datetime", {"input_datetime": {
                d: {"has_date": True, "has_time": True} for d in datetimes}})
    return _make


@pytest.fixture
def notify(hass: HomeAssistant) -> list[ServiceCall]:
    """notify.phone: every notification the blueprint sends."""
    return async_mock_service(hass, "notify", "phone")


_waiting = 0  # how many _idle() calls are waiting right now (a test can tap two buttons at once)


async def _idle(hass: HomeAssistant) -> None:
    """Give way until nothing else is ready to run (three quiet rounds in a row)."""
    global _waiting
    _waiting += 1
    try:
        quiet = 0
        for _ in range(10_000):
            await asyncio.sleep(0)
            quiet = quiet + 1 if len(hass.loop._ready) < _waiting else 0  # the others waiting here don't count
            if quiet == 3:
                return
        raise AssertionError("something keeps running without ever pausing")
    finally:
        _waiting -= 1


async def settle(hass: HomeAssistant) -> None:
    """Let pending events and their listeners run, without waiting for long delays.

    hass.async_block_till_done() would wait for an automation that is sitting in
    a 30-minute delay, which never ends while the clock is frozen.

    The first time a scene is restored, for example, Home Assistant loads code in
    another thread. That takes real time, so wait for such jobs too (a job is a
    plain future; a waiting automation is a Task).
    """
    for _ in range(2):
        await _idle(hass)
        while jobs := [job for job in (*hass._tasks, *hass._background_tasks) if not isinstance(job, asyncio.Task)]:
            await asyncio.wait(jobs)
            await _idle(hass)
        await hass.async_add_import_executor_job(bool)  # imports run one at a time: this one comes last
    await _idle(hass)


@pytest.fixture(autouse=True)
def _same_start_time(freezer) -> None:
    """Every test starts at 08:01 in the test's time zone (US/Pacific), whatever the real time is.

    With the real time, a run that happened to cross a full ten minutes or midnight saw an extra
    trigger, and a test failed now and then.
    """
    freezer.move_to(START)


@pytest.fixture
def later(hass: HomeAssistant, freezer):
    """Move the clock forward (now() and timers: 'for:' triggers, delays) and let things run."""
    async def _later(**delta) -> None:
        await settle(hass)  # let state changes start their timers first
        freezer.tick(timedelta(**delta))
        async_fire_time_changed(hass, dt_util.utcnow())
        await settle(hass)
    return _later


def owned_by(hass: HomeAssistant, entity_id: str, domain: str) -> None:
    """Make a test state belong to an integration (a registry entry with a config entry)."""
    entry = MockConfigEntry(domain=domain, title="Test")
    entry.add_to_hass(hass)
    old = hass.states.get(entity_id)
    hass.states.async_remove(entity_id)  # an id that is in use would get "_2"
    platform, object_id = entity_id.split(".")
    registered = er.async_get(hass).async_get_or_create(
        platform, domain, object_id, suggested_object_id=object_id, config_entry=entry)
    assert registered.entity_id == entity_id
    hass.states.async_set(entity_id, old.state, old.attributes)
