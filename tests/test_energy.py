"""Energy blueprints: the monthly summary (against a real recorder) and the night baseline."""
from __future__ import annotations

from datetime import datetime

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.core import SupportsResponse
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .conftest import settle

# --- Monthly summary (recorder_mock has to come before hass in each test) -------------


def local(*args) -> datetime:
    return datetime(*args, tzinfo=dt_util.get_default_time_zone())


async def add_months(hass, entity: str, unit: str, unit_class: str | None, device_class: str, november: float, december: float):
    """A meter with November's and December's use in its long-term statistics."""
    hass.states.async_set(entity, "1", {
        "unit_of_measurement": unit, "device_class": device_class, "state_class": "total_increasing"})
    async_import_statistics(
        hass,
        {"statistic_id": entity, "source": "recorder", "name": None, "unit_of_measurement": unit,
         "unit_class": unit_class, "has_sum": True, "mean_type": StatisticMeanType.NONE},
        [{"start": local(*when), "state": total, "sum": total} for when, total in (
            ((2026, 10, 31, 23), 0), ((2026, 11, 30, 23), november), ((2026, 12, 31, 23), november + december))],
    )


@pytest.fixture
async def summary(hass, load_blueprint, notify, freezer, later):
    freezer.move_to(local(2027, 1, 1, 8, 0))
    pages = async_mock_service(hass, "persistent_notification", "create")

    async def _run(**inputs) -> tuple[dict, dict]:
        await async_wait_recording_done(hass)
        await load_blueprint("energy/monthly_energy_summary.yaml", {"notify_action": "notify.phone", **inputs})
        await later(hours=1)
        await hass.async_block_till_done(wait_background_tasks=True)
        return pages[0].data, notify[0].data
    return _run


async def test_summary_shows_the_real_units(recorder_mock, hass, summary):
    await add_months(hass, "sensor.house", "MWh", "energy", "energy", 0.2, 0.3)
    await add_months(hass, "sensor.gas", "m³", "volume", "gas", 10, 25)
    await add_months(hass, "sensor.car", "Wh", "energy", "energy", 40000, 50500)
    page, _ = await summary(electricity="sensor.house", gas="sensor.gas", extra="sensor.car")
    assert page["title"] == "📊 December at home"
    assert page["message"].split("\n\n") == [
        "**⚡ Electricity:** 300 kWh (+50% vs November)",
        "**🔥 Gas:** 25 m³ (+150% vs November)",
        "**🚗 Car charging:** 50.5 kWh",
    ]


async def test_summary_with_costs(recorder_mock, hass, summary):
    await add_months(hass, "sensor.house", "kWh", "energy", "energy", 200, 300)
    await add_months(hass, "sensor.house_cost", "EUR", None, "monetary", 40, 50)
    await add_months(hass, "sensor.gas", "kWh", "energy", "energy", 100, 80)
    await add_months(hass, "sensor.gas_cost", "EUR", None, "monetary", 10, 8)
    page, push = await summary(
        electricity="sensor.house", electricity_cost="sensor.house_cost", gas="sensor.gas", gas_cost="sensor.gas_cost")
    assert page["message"].split("\n\n") == [
        "**⚡ Electricity:** 300 kWh · €50.00 (+25% vs November)",
        "**🔥 Gas:** 80 kWh · €8.00 (-20% vs November)",
        "**Total: €58.00** (+16% vs November)",
    ]
    assert push["message"] == "€58.00 for energy (+16% vs November). Tap for the details."


# --- Night standby baseline ----------------------------------------------------------

@pytest.fixture
async def night(hass, load_blueprint, freezer, later):
    """Load the blueprint with a recorder that answers with fixed 5-minute averages."""
    freezer.move_to(local(2027, 1, 4, 5, 0))
    assert await async_setup_component(hass, "input_number", {"input_number": {
        "standby": {"min": 0, "max": 5000, "initial": 0}}})

    async def _run(means: list[float], **inputs) -> dict:
        calls = async_mock_service(hass, "recorder", "get_statistics", supports_response=SupportsResponse.ONLY, response={
            "statistics": {"sensor.house": [{"start": f"row {n}", "mean": m} for n, m in enumerate(means)]}})
        await load_blueprint("energy/night_standby_baseline.yaml", {
            "power": "sensor.house", "target": "input_number.standby", **inputs})
        await later(minutes=6)
        await settle(hass)
        asked = dict(calls[0].data)
        return asked | {k: dt_util.parse_datetime(asked[k]) for k in ("start_time", "end_time")}
    return _run


async def test_baseline_is_the_lowest_average_of_the_night(hass, night):
    asked = await night([220.4, 180.2, 300.0])
    assert float(hass.states.get("input_number.standby").state) == 180
    assert asked["start_time"] == local(2027, 1, 4, 2, 0)
    assert asked["end_time"] == local(2027, 1, 4, 5, 0)
    assert asked.get("units") == {"power": "W"}, "a sensor in kW is read in watts"


async def test_baseline_window_that_starts_before_midnight(night):
    asked = await night([200.0], window_start="23:30:00", window_end="04:30:00")
    assert asked["start_time"] == local(2027, 1, 3, 23, 30)
    assert asked["end_time"] == local(2027, 1, 4, 4, 30)
