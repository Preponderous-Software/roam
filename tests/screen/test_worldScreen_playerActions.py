import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
from unittest.mock import MagicMock

import pytest

from config.config import Config
from entity.apple import Apple
from entity.banana import Banana
from entity.oakWood import OakWood
from player.player import Player
from screen.worldScreen import WorldScreen
from stats.stats import Stats
from world.tickCounter import TickCounter

# Characterization tests for the WorldScreen's per-tick player actions: the
# movement, gather and place cooldowns, eating food from the inventory, how
# handlePlayerActions dispatches between them, and the energy drain in
# removeEnergyAndCheckForPlayerDeath. They assert current behaviour only.

TICKS_PER_SECOND = 30

UP = 0
DOWN = 2


def _worldScreen(tick=1000):
    config = Config()
    config.ticksPerSecond = TICKS_PER_SECOND
    config.autoEatFoodInInventory = True
    config.energyDepletionRate = 1
    ws = WorldScreen.__new__(WorldScreen)
    ws.config = config
    ws.status = MagicMock()
    ws.stats = Stats(config)
    ws.tickCounter = TickCounter(config)
    ws.tickCounter.tick = tick
    ws.player = Player(0)
    ws.deathRespawnTicksRemaining = 0
    ws.movePlayer = MagicMock()
    ws.executeGatherAction = MagicMock()
    ws.executePlaceAction = MagicMock()
    return ws


def _food(cls, energy):
    item = cls()
    item.setEnergy(energy)
    return item


def _slotContents(ws):
    return [
        [item.getName() for item in slot.getContents()]
        for slot in ws.player.getInventory().getInventorySlots()
        if not slot.isEmpty()
    ]


# ---------------------------------------------------------------------------
# _checkCooldown and its three wrappers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "lastTick, expected",
    [
        (1000, False),  # just acted
        (999, False),  # 999 + 30/30 == 1000, not strictly below
        (998, True),  # 998 + 1 < 1000
        (-1, True),  # never acted
    ],
)
def test_cooldown_has_elapsed_only_once_the_wait_is_strictly_past(lastTick, expected):
    ws = _worldScreen(tick=1000)

    assert ws._checkCooldown(lastTick, 30) is expected


def test_cooldown_wait_is_ticks_per_second_divided_by_speed():
    ws = _worldScreen(tick=1000)

    # speed 3 -> a 10 tick wait
    assert ws._checkCooldown(990, 3) is False
    assert ws._checkCooldown(989, 3) is True


def test_movement_cooldown_uses_the_players_movement_speed():
    ws = _worldScreen(tick=1000)
    ws.player.setMovementSpeed(3)  # 10 tick wait
    ws.player.setGatherSpeed(30)
    ws.player.setPlaceSpeed(30)

    assert ws.checkPlayerMovementCooldown(995) is False
    assert ws.checkPlayerGatherCooldown(995) is True
    assert ws.checkPlayerPlaceCooldown(995) is True


def test_gather_cooldown_uses_the_players_gather_speed():
    ws = _worldScreen(tick=1000)
    ws.player.setGatherSpeed(3)

    assert ws.checkPlayerGatherCooldown(995) is False
    assert ws.checkPlayerMovementCooldown(995) is True


def test_place_cooldown_uses_the_players_place_speed():
    ws = _worldScreen(tick=1000)
    ws.player.setPlaceSpeed(3)

    assert ws.checkPlayerPlaceCooldown(995) is False
    assert ws.checkPlayerMovementCooldown(995) is True


# ---------------------------------------------------------------------------
# eatFoodInInventory
# ---------------------------------------------------------------------------


def test_eating_adds_the_food_energy_and_removes_one_item():
    ws = _worldScreen()
    ws.player.setEnergy(40)
    inventory = ws.player.getInventory()
    inventory.placeIntoFirstAvailableInventorySlot(_food(Apple, 7))
    inventory.placeIntoFirstAvailableInventorySlot(_food(Apple, 7))

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 47
    assert _slotContents(ws) == [["Apple"]]


def test_eating_counts_food_eaten_and_score_and_reports_it():
    ws = _worldScreen()
    ws.player.setEnergy(40)
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(_food(Banana, 9))

    ws.eatFoodInInventory()

    assert ws.stats.getFoodEaten() == 1
    assert ws.stats.getScore() == 1
    ws.status.set.assert_called_once_with("Ate Banana from inventory")


def test_eating_takes_only_one_item_per_call():
    ws = _worldScreen()
    ws.player.setEnergy(10)
    inventory = ws.player.getInventory()
    inventory.placeIntoFirstAvailableInventorySlot(_food(Apple, 5))
    inventory.placeIntoFirstAvailableInventorySlot(_food(Banana, 5))

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 15
    assert _slotContents(ws) == [["Banana"]]


def test_eating_skips_inedible_items_and_eats_the_first_food():
    ws = _worldScreen()
    ws.player.setEnergy(10)
    inventory = ws.player.getInventory()
    inventory.placeIntoFirstAvailableInventorySlot(OakWood())
    inventory.placeIntoFirstAvailableInventorySlot(_food(Banana, 6))

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 16
    assert _slotContents(ws) == [["Oak Wood"]]


def test_eating_skips_food_with_no_energy():
    ws = _worldScreen()
    ws.player.setEnergy(10)
    inventory = ws.player.getInventory()
    inventory.placeIntoFirstAvailableInventorySlot(_food(Apple, 0))
    inventory.placeIntoFirstAvailableInventorySlot(_food(Banana, 4))

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 14
    assert _slotContents(ws) == [["Apple"]]


def test_eating_caps_energy_at_one_hundred():
    ws = _worldScreen()
    ws.player.setEnergy(98)
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(_food(Apple, 10))

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 100
    assert _slotContents(ws) == []


def test_eating_with_no_food_changes_nothing():
    ws = _worldScreen()
    ws.player.setEnergy(10)
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(OakWood())

    ws.eatFoodInInventory()

    assert ws.player.getEnergy() == 10
    assert ws.stats.getFoodEaten() == 0
    assert ws.stats.getScore() == 0
    ws.status.set.assert_not_called()


# ---------------------------------------------------------------------------
# handlePlayerActions
# ---------------------------------------------------------------------------


def test_a_moving_player_moves_once_the_cooldown_has_elapsed():
    ws = _worldScreen(tick=1000)
    ws.player.setDirection(DOWN)
    ws.player.setTickLastMoved(900)

    ws.handlePlayerActions()

    ws.movePlayer.assert_called_once_with(DOWN)


def test_a_moving_player_does_not_move_during_the_cooldown():
    ws = _worldScreen(tick=1000)
    ws.player.setDirection(UP)
    ws.player.setTickLastMoved(1000)

    ws.handlePlayerActions()

    ws.movePlayer.assert_not_called()


def test_a_still_player_does_not_move():
    ws = _worldScreen(tick=1000)

    ws.handlePlayerActions()

    ws.movePlayer.assert_not_called()


def test_gathering_runs_the_gather_action_once_the_cooldown_has_elapsed():
    ws = _worldScreen(tick=1000)
    ws.player.setGathering(True)

    ws.handlePlayerActions()

    ws.executeGatherAction.assert_called_once_with()
    ws.executePlaceAction.assert_not_called()


def test_gathering_takes_precedence_over_placing():
    ws = _worldScreen(tick=1000)
    ws.player.setGathering(True)
    ws.player.setPlacing(True)

    ws.handlePlayerActions()

    ws.executeGatherAction.assert_called_once_with()
    ws.executePlaceAction.assert_not_called()


def test_placing_runs_when_gathering_is_still_on_its_cooldown():
    # The place branch is an elif on "gathering and its cooldown has
    # elapsed", so a gather on cooldown does not block a place.
    ws = _worldScreen(tick=1000)
    ws.player.setGathering(True)
    ws.player.setTickLastGathered(1000)
    ws.player.setPlacing(True)

    ws.handlePlayerActions()

    ws.executeGatherAction.assert_not_called()
    ws.executePlaceAction.assert_called_once_with()


def test_placing_waits_for_its_own_cooldown():
    ws = _worldScreen(tick=1000)
    ws.player.setPlacing(True)
    ws.player.setTickLastPlaced(1000)

    ws.handlePlayerActions()

    ws.executePlaceAction.assert_not_called()


def test_moving_and_gathering_both_happen_in_one_tick():
    ws = _worldScreen(tick=1000)
    ws.player.setDirection(DOWN)
    ws.player.setGathering(True)

    ws.handlePlayerActions()

    ws.movePlayer.assert_called_once_with(DOWN)
    ws.executeGatherAction.assert_called_once_with()


def test_a_hungry_player_eats_from_the_inventory():
    ws = _worldScreen()
    ws.player.setEnergy(49)  # below half of the target energy of 100
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(_food(Apple, 5))

    ws.handlePlayerActions()

    assert ws.player.getEnergy() == 54
    assert _slotContents(ws) == []


def test_a_player_at_half_energy_does_not_eat():
    ws = _worldScreen()
    ws.player.setEnergy(50)
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(_food(Apple, 5))

    ws.handlePlayerActions()

    assert ws.player.getEnergy() == 50
    assert _slotContents(ws) == [["Apple"]]


def test_a_hungry_player_does_not_eat_when_auto_eat_is_off():
    ws = _worldScreen()
    ws.config.autoEatFoodInInventory = False
    ws.player.setEnergy(10)
    ws.player.getInventory().placeIntoFirstAvailableInventorySlot(_food(Apple, 5))

    ws.handlePlayerActions()

    assert ws.player.getEnergy() == 10
    assert _slotContents(ws) == [["Apple"]]


# ---------------------------------------------------------------------------
# removeEnergyAndCheckForPlayerDeath — drain, warning and respawn timer
# ---------------------------------------------------------------------------


def test_energy_drains_by_the_configured_rate():
    ws = _worldScreen()
    ws.config.energyDepletionRate = 3
    ws.player.setEnergy(80)

    ws.removeEnergyAndCheckForPlayerDeath()

    assert ws.player.getEnergy() == 77
    ws.status.set.assert_not_called()


def test_low_energy_warning_shows_below_ten_percent():
    ws = _worldScreen()
    ws.player.setEnergy(10)

    ws.removeEnergyAndCheckForPlayerDeath()  # 10 -> 9

    ws.status.set.assert_called_once_with("Low on energy!", duration=150)


def test_no_low_energy_warning_at_exactly_ten_percent():
    ws = _worldScreen()
    ws.player.setEnergy(11)

    ws.removeEnergyAndCheckForPlayerDeath()  # 11 -> 10

    ws.status.set.assert_not_called()


def test_death_starts_a_three_second_respawn_timer():
    ws = _worldScreen()
    ws.player.setEnergy(1)

    ws.removeEnergyAndCheckForPlayerDeath()

    assert ws.player.getEnergy() == 0
    assert ws.deathRespawnTicksRemaining == 3 * TICKS_PER_SECOND
    ws.status.set.assert_called_with("You died! Respawning...")


def test_respawn_timer_is_at_least_one_tick():
    ws = _worldScreen()
    ws.config.ticksPerSecond = 0
    ws.player.setEnergy(1)

    ws.removeEnergyAndCheckForPlayerDeath()

    assert ws.deathRespawnTicksRemaining == 1


def test_a_death_is_not_counted_again_while_the_respawn_timer_runs():
    ws = _worldScreen()
    ws.player.setEnergy(0)
    ws.stats.setScore(50)
    ws.deathRespawnTicksRemaining = 12

    ws.removeEnergyAndCheckForPlayerDeath()

    assert ws.stats.getNumberOfDeaths() == 0
    assert ws.stats.getScore() == 50
    assert ws.deathRespawnTicksRemaining == 12
