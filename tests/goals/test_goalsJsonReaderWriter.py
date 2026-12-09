# @author Claude
# @since December 8th, 2026
#
# Characterization tests for GoalsJsonReaderWriter: the file it writes, and
# how load() treats a missing, corrupt or schema-invalid goals.json.
import json
import os

from goals.goalsJsonReaderWriter import GoalsJsonReaderWriter


class FakeConfig:
    def __init__(self, path):
        self.pathToSaveDirectory = path


def makeReaderWriter(tmp_path):
    saveDirectory = str(tmp_path / "save")
    return GoalsJsonReaderWriter(FakeConfig(saveDirectory)), saveDirectory


def writeGoalsFile(saveDirectory, text):
    os.makedirs(saveDirectory, exist_ok=True)
    with open(os.path.join(saveDirectory, "goals.json"), "w") as f:
        f.write(text)


def test_save_writes_completed_goals_object(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    readerWriter.save(["witness_dawn", "explore_5_rooms"])
    with open(os.path.join(saveDirectory, "goals.json")) as f:
        assert json.load(f) == {"completedGoals": ["witness_dawn", "explore_5_rooms"]}


def test_save_creates_missing_save_directory(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    assert not os.path.exists(saveDirectory)
    readerWriter.save([])
    assert os.path.isfile(os.path.join(saveDirectory, "goals.json"))


def test_save_accepts_any_iterable(tmp_path):
    readerWriter, _ = makeReaderWriter(tmp_path)
    readerWriter.save(identifier for identifier in ("eat_10_food",))
    assert readerWriter.load() == ["eat_10_food"]


def test_save_empty_list_round_trips_as_empty(tmp_path):
    readerWriter, _ = makeReaderWriter(tmp_path)
    readerWriter.save([])
    assert readerWriter.load() == []


def test_load_preserves_saved_order(tmp_path):
    readerWriter, _ = makeReaderWriter(tmp_path)
    readerWriter.save(["reach_score_100", "discover_bear", "eat_10_food"])
    assert readerWriter.load() == ["reach_score_100", "discover_bear", "eat_10_food"]


def test_save_overwrites_previous_file(tmp_path):
    readerWriter, _ = makeReaderWriter(tmp_path)
    readerWriter.save(["explore_5_rooms", "eat_10_food"])
    readerWriter.save(["discover_bear"])
    assert readerWriter.load() == ["discover_bear"]


def test_load_returns_unknown_identifiers_unchanged(tmp_path):
    # The reader does not check identifiers against the registry; that is
    # left to Goals.setCompletedIdentifiers, which ignores unknown ones.
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, json.dumps({"completedGoals": ["retired_goal"]}))
    assert readerWriter.load() == ["retired_goal"]


def test_load_returns_empty_for_corrupt_json(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, '{"completedGoals": ["explore_5_rooms"')
    assert readerWriter.load() == []


def test_load_returns_empty_for_empty_file(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, "")
    assert readerWriter.load() == []


def test_load_returns_empty_when_completed_goals_missing(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, json.dumps({"goals": ["explore_5_rooms"]}))
    assert readerWriter.load() == []


def test_load_returns_empty_when_identifier_is_not_a_string(tmp_path):
    # One bad entry discards the whole list, not just that entry.
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(
        saveDirectory, json.dumps({"completedGoals": ["explore_5_rooms", 7]})
    )
    assert readerWriter.load() == []


def test_load_returns_empty_when_top_level_is_a_list(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, json.dumps(["explore_5_rooms"]))
    assert readerWriter.load() == []


def test_load_ignores_extra_top_level_fields(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(
        saveDirectory,
        json.dumps({"completedGoals": ["discover_chicken"], "version": 2}),
    )
    assert readerWriter.load() == ["discover_chicken"]


def test_load_does_not_rewrite_a_corrupt_file(tmp_path):
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    writeGoalsFile(saveDirectory, "not json")
    readerWriter.load()
    with open(os.path.join(saveDirectory, "goals.json")) as f:
        assert f.read() == "not json"


def test_save_with_non_string_identifier_still_writes_the_file(tmp_path):
    # Current behaviour: a schema failure on save is logged, not raised, and
    # the file is written anyway, so the next load discards it.
    readerWriter, saveDirectory = makeReaderWriter(tmp_path)
    readerWriter.save(["explore_5_rooms", 7])
    with open(os.path.join(saveDirectory, "goals.json")) as f:
        assert json.load(f) == {"completedGoals": ["explore_5_rooms", 7]}
    assert readerWriter.load() == []


def test_reads_the_directory_the_config_currently_names(tmp_path):
    # The path is read from the config on every call, so switching saves
    # (which replaces config.pathToSaveDirectory) switches goals files too.
    config = FakeConfig(str(tmp_path / "first"))
    readerWriter = GoalsJsonReaderWriter(config)
    readerWriter.save(["explore_5_rooms"])
    config.pathToSaveDirectory = str(tmp_path / "second")
    assert readerWriter.load() == []
    readerWriter.save(["discover_bear"])
    config.pathToSaveDirectory = str(tmp_path / "first")
    assert readerWriter.load() == ["explore_5_rooms"]
