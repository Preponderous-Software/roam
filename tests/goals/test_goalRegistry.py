# @author Claude
# @since December 8th, 2026
#
# Characterization tests for the default goal list in GoalRegistry: each
# goal's target and which piece of game state its progress reads.
import pytest

from codex.codex import ALL_LIVING_ENTITY_TYPES
from goals.goalContext import GoalContext
from goals.goalRegistry import GoalRegistry
from world.dayNightCycle import DayNightCycle


class FakeStats:
    def __init__(self, rooms=0, food=0, score=0):
        self._rooms = rooms
        self._food = food
        self._score = score

    def getRoomsExplored(self):
        return self._rooms

    def getFoodEaten(self):
        return self._food

    def getScore(self):
        return self._score


class FakeCodex:
    def __init__(self, discovered=None):
        self._discovered = discovered or []

    def getDiscoveredEntities(self):
        return self._discovered


class RecordingDayNightCycle:
    def __init__(self, phase="day"):
        self._phase = phase
        self.ticksAsked = []

    def getPhase(self, tick):
        self.ticksAsked.append(tick)
        return self._phase


class FakeTickCounter:
    def __init__(self, tick=0):
        self._tick = tick

    def getTick(self):
        return self._tick


class FakeCycleConfig:
    def __init__(self, cycleLengthTicks):
        self.dayNightCycleLengthTicks = cycleLengthTicks


def makeContext(rooms=0, food=0, score=0, discovered=None, dayNightCycle=None, tick=0):
    return GoalContext(
        FakeStats(rooms, food, score),
        FakeCodex(discovered),
        dayNightCycle or RecordingDayNightCycle(),
        FakeTickCounter(tick),
    )


def goalById(identifier):
    return next(g for g in GoalRegistry().getGoals() if g.getIdentifier() == identifier)


def test_registry_defines_twelve_goals_in_order():
    ids = [g.getIdentifier() for g in GoalRegistry().getGoals()]
    assert ids == [
        "explore_5_rooms",
        "explore_25_rooms",
        "explore_100_rooms",
        "eat_10_food",
        "eat_50_food",
        "discover_chicken",
        "discover_bear",
        "discover_all_creatures",
        "experience_nightfall",
        "witness_dawn",
        "reach_score_25",
        "reach_score_100",
    ]


@pytest.mark.parametrize(
    "identifier, description, target",
    [
        ("explore_5_rooms", "Explore 5 rooms", 5),
        ("explore_25_rooms", "Explore 25 rooms", 25),
        ("explore_100_rooms", "Explore 100 rooms", 100),
        ("eat_10_food", "Eat 10 food", 10),
        ("eat_50_food", "Eat 50 food", 50),
        ("discover_chicken", "Discover a Chicken", 1),
        ("discover_bear", "Discover a Bear", 1),
        ("experience_nightfall", "Experience nightfall", 1),
        ("witness_dawn", "Witness the dawn", 1),
        ("reach_score_25", "Reach a score of 25", 25),
        ("reach_score_100", "Reach a score of 100", 100),
    ],
)
def test_goal_descriptions_and_targets(identifier, description, target):
    goal = goalById(identifier)
    assert goal.getDescription() == description
    assert goal.getTarget() == target


def test_discover_all_creatures_target_is_the_creature_count():
    goal = goalById("discover_all_creatures")
    assert goal.getDescription() == "Discover every creature"
    assert goal.getTarget() == len(ALL_LIVING_ENTITY_TYPES)


def test_every_registry_call_returns_fresh_goals():
    # Goals keeps its own list; completing one must not leak into the next
    # Goals instance through a shared Goal object.
    first = GoalRegistry().getGoals()
    first[0].setCompleted(True)
    second = GoalRegistry().getGoals()
    assert second[0] is not first[0]
    assert second[0].isCompleted() is False


@pytest.mark.parametrize(
    "identifier", ["explore_5_rooms", "explore_25_rooms", "explore_100_rooms"]
)
def test_exploration_goals_read_rooms_explored(identifier):
    goal = goalById(identifier)
    assert goal.getProgress(makeContext(rooms=3, food=40, score=90)) == 3


@pytest.mark.parametrize("identifier", ["eat_10_food", "eat_50_food"])
def test_food_goals_read_food_eaten(identifier):
    goal = goalById(identifier)
    assert goal.getProgress(makeContext(rooms=40, food=7, score=90)) == 7


@pytest.mark.parametrize("identifier", ["reach_score_25", "reach_score_100"])
def test_score_goals_read_score(identifier):
    goal = goalById(identifier)
    assert goal.getProgress(makeContext(rooms=40, food=40, score=19)) == 19


def test_explore_progress_is_clamped_per_goal():
    context = makeContext(rooms=30)
    assert goalById("explore_5_rooms").getProgress(context) == 5
    assert goalById("explore_25_rooms").getProgress(context) == 25
    assert goalById("explore_100_rooms").getProgress(context) == 30


def test_discover_bear_ignores_other_creatures():
    goal = goalById("discover_bear")
    assert goal.getProgress(makeContext(discovered=["Chicken"])) == 0
    assert goal.getProgress(makeContext(discovered=["Chicken", "Bear"])) == 1


def test_discover_all_creatures_counts_only_living_entity_types():
    goal = goalById("discover_all_creatures")
    creature = list(ALL_LIVING_ENTITY_TYPES)[0]
    context = makeContext(discovered=[creature, "Apple", "OakWood", "Stone"])
    assert goal.getProgress(context) == 1


def test_phase_goals_ask_for_the_phase_at_the_current_tick():
    cycle = RecordingDayNightCycle(phase="night")
    goal = goalById("experience_nightfall")
    assert goal.getProgress(makeContext(dayNightCycle=cycle, tick=1234)) == 1
    assert cycle.ticksAsked == [1234]


@pytest.mark.parametrize(
    "phase, nightfall, dawn",
    [("day", 0, 0), ("dusk", 0, 0), ("night", 1, 0), ("dawn", 0, 1)],
)
def test_phase_goals_by_phase(phase, nightfall, dawn):
    context = makeContext(dayNightCycle=RecordingDayNightCycle(phase=phase))
    assert goalById("experience_nightfall").getProgress(context) == nightfall
    assert goalById("witness_dawn").getProgress(context) == dawn


@pytest.mark.parametrize(
    "tick, nightfall, dawn",
    [(0, 0, 0), (299, 0, 0), (500, 1, 0), (749, 1, 0), (750, 0, 1), (1500, 1, 0)],
)
def test_phase_goals_with_the_real_day_night_cycle(tick, nightfall, dawn):
    # A 1000-tick cycle: night is ticks 500-749, dawn is 750-999, and the
    # cycle repeats, so tick 1500 is night again.
    cycle = DayNightCycle(FakeCycleConfig(1000))
    context = makeContext(dayNightCycle=cycle, tick=tick)
    assert goalById("experience_nightfall").getProgress(context) == nightfall
    assert goalById("witness_dawn").getProgress(context) == dawn


def test_phase_goals_never_complete_with_the_cycle_disabled():
    cycle = DayNightCycle(FakeCycleConfig(0))
    context = makeContext(dayNightCycle=cycle, tick=750)
    assert goalById("experience_nightfall").evaluate(context) is False
    assert goalById("witness_dawn").evaluate(context) is False
