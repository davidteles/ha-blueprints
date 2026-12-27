"""Shopping: "buy again" learns what you really buy, and voice never claims what didn't happen.

The list is Home Assistant's own Shopping list integration. Only the voice engine is a
stand-in: it hands the automation the sentence's trigger and returns the spoken answer.
"""
from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_component import DATA_INSTANCES
from homeassistant.setup import async_setup_component

from .conftest import REPO, settle

LIST, RANKING, SCRIPT = "todo.shopping_list", "input_text.buy_again", "script.add_item"


@pytest.fixture
async def shopping(hass: HomeAssistant, helpers):
    await helpers(texts=["buy_again"])
    with patch("homeassistant.components.shopping_list.common.ShoppingData.save"), \
         patch("homeassistant.components.shopping_list.common.load_json_array", return_value=[]):
        entry = MockConfigEntry(domain="shopping_list", title="Shopping list")
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(LIST)
        yield


async def _load_script(hass, **inputs) -> None:
    target = Path(hass.config.path("blueprints", "script", "test", "add_buy_again_item.yaml"))
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(REPO / "blueprints" / "script" / "shopping" / "add_buy_again_item.yaml", target)
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "script", {"script": {"add_item": {"use_blueprint": {
        "path": "test/add_buy_again_item.yaml",
        "input": {"todo_list": LIST, "ranking": RANKING, **inputs}}}}})
    await hass.async_block_till_done()


async def _add(hass, **data) -> None:
    await hass.services.async_call("script", "add_item", data, blocking=True)
    await settle(hass)


async def _type(hass, item: str) -> None:
    """Someone types it into the list."""
    await hass.services.async_call("todo", "add_item", {"entity_id": LIST, "item": item}, blocking=True)
    await settle(hass)


async def _items(hass, status: str) -> list[dict]:
    r = await hass.services.async_call("todo", "get_items", {"entity_id": LIST, "status": [status]},
                                       blocking=True, return_response=True)
    return r[LIST]["items"]


async def _tick_off_everything(hass) -> None:
    for item in await _items(hass, "needs_action"):
        await hass.services.async_call("todo", "update_item", {
            "entity_id": LIST, "item": item["uid"], "status": "completed"}, blocking=True)
    await settle(hass)


async def _names(hass, status: str) -> list[str]:
    return [i["summary"] for i in await _items(hass, status)]


def _offline(hass) -> None:
    entity = hass.data[DATA_INSTANCES]["todo"].get_entity(LIST)
    entity._attr_available = False
    entity.async_write_ha_state()


# --- The script: add without duplicates -------------------------------------------------------

async def test_an_item_already_on_the_list_is_not_added_twice(hass, shopping):
    await _load_script(hass)
    await _add(hass, item="milk")
    await _add(hass, item="Milk ")
    assert await _names(hass, "needs_action") == ["Milk"]


async def test_a_double_tap_adds_it_once(hass, shopping):
    await _load_script(hass)
    await asyncio.gather(_add(hass, item="milk"), _add(hass, item="milk"))
    assert await _names(hass, "needs_action") == ["Milk"]


async def test_reopening_keeps_one_line(hass, shopping):
    await _load_script(hass, ticked_off="reopen")
    await _add(hass, item="milk")
    await _tick_off_everything(hass)
    await _add(hass, item="milk")
    assert await _names(hass, "needs_action") == ["Milk"] and not await _names(hass, "completed")


async def test_by_position(hass, shopping):
    await _load_script(hass)
    await hass.services.async_call("input_text", "set_value", {"entity_id": RANKING, "value": "Milk|✓Eggs|Bread"}, blocking=True)
    await _add(hass, slot=3)
    await _add(hass, slot=9)
    assert await _names(hass, "needs_action") == ["Bread"]


# --- The ranking ------------------------------------------------------------------------------

async def test_what_you_buy_with_the_button_climbs_the_ranking(hass, shopping, load_blueprint, later):
    await _load_script(hass)
    await load_blueprint("shopping/buy_again_ranking.yaml", {"todo_list": LIST, "target": RANKING})
    await _type(hass, "Eggs")
    await _tick_off_everything(hass)
    for _ in range(3):
        await _add(hass, item="milk")
        await _tick_off_everything(hass)
    await later(seconds=1)
    assert hass.states.get(RANKING).state == "Milk|Eggs"
    await _add(hass, item="eggs")
    await later(seconds=1)
    assert hass.states.get(RANKING).state == "Milk|✓Eggs"


async def test_the_ranking_survives_a_cloud_list_dropping_out(hass, shopping, load_blueprint, later):
    await load_blueprint("shopping/buy_again_ranking.yaml", {"todo_list": LIST, "target": RANKING})
    await _type(hass, "Eggs")
    await later(seconds=1)
    _offline(hass)
    await later(seconds=1)
    assert hass.states.get(RANKING).state == "✓Eggs"


# --- By voice ---------------------------------------------------------------------------------

@pytest.fixture
async def say(hass, shopping, load_blueprint):
    """say(id, **slots) → the spoken answer (None: Home Assistant would just say "Done")."""
    actions = {}

    async def _attach(hass, config, action, info):
        actions[info["trigger_data"]["id"]] = action
        return lambda: None

    async def _validate(hass, config):
        return config

    package, trigger = ModuleType("conversation"), ModuleType("conversation.trigger")
    trigger.async_attach_trigger, trigger.async_validate_trigger_config = _attach, _validate
    name = "homeassistant.components.conversation"
    with patch.dict(sys.modules, {name: package, f"{name}.trigger": trigger}):
        await _load_script(hass)
        await load_blueprint("shopping/shopping_by_voice.yaml", {"todo_list": LIST, "add_script": SCRIPT})

        async def _say(sentence: str, **slots) -> str | None:
            result = await actions[sentence]({"trigger": {"platform": "conversation", "id": sentence, "slots": slots}})
            await settle(hass)
            return result.conversation_response if result else None
        yield _say


async def test_voice_adds_and_reads_the_list(hass, say):
    assert await say("read") == "The shopping list is empty."
    assert await say("add", item="milk") == "Added milk to the shopping list."
    assert await say("read") == "Just one thing: Milk."
    await say("add", item="eggs")
    await say("add", item="bread")
    assert await say("read") == "3 things: Milk, Eggs and Bread."


async def test_voice_says_when_it_was_already_on_the_list(hass, say):
    await say("add", item="milk")
    assert await say("add", item="milk") == "Milk is already on the shopping list."


async def test_voice_never_says_done_when_the_list_is_offline(hass, say):
    _offline(hass)
    assert await say("add", item="milk") == "The shopping list isn't available right now, so milk wasn't added."
    assert await say("read") == "The shopping list isn't available right now."
