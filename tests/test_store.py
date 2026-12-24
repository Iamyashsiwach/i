import pytest

from multiverse.models import NewRun, Secret
from multiverse.store import Store

SECRET = Secret(name="Asha", mood="calm", pressure="budget", moved_by="proof", put_off_by="threats", knows="the job")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


@pytest.fixture
def run(store):
    run = store.new_run(NewRun(you="me", them="boss", goal="a raise"), demo=True)
    store.add_people(run, [SECRET], [None])
    return run


def test_path_goes_from_first_message_to_this_one(store, run):
    a = store.add(run, 0, None, "you", "hi")
    b = store.add(run, 0, a, "them", "hello")
    c = store.add(run, 0, b, "you", "so")
    store.add(run, 0, b, "you", "a different line")
    assert [n["id"] for n in store.path(c)] == [a, b, c]


def test_unfinished_ignores_finished_talks_and_human_replies(store, run):
    a = store.add(run, 0, None, "you", "hi")
    b = store.add(run, 0, None, "you", "hey")
    store.add(run, 0, b, "them", "no", status="left")
    assert store.unfinished(run) == [a]
    store.add(run, 0, a, "them", "typed by a person", round=-1)
    assert store.unfinished(run) == [a]
    store.add(run, 0, a, "them", "real answer")
    assert len(store.unfinished(run)) == 1 and store.unfinished(run) != [a]


def test_data_survives_reopening(store, run, tmp_path):
    store.add(run, 0, None, "you", "hi")
    store.spend(run, 0.25)
    store.spend(run, 0.25)
    again = Store(tmp_path / "t.db")
    assert again.run(run)["spent"] == 0.5
    assert again.people(run)[0]["secret"]["name"] == "Asha"
    assert len(again.nodes(run)) == 1


def test_a_file_from_an_earlier_version_still_opens(store, run, tmp_path):
    store.add(run, 0, None, "you", "hi")
    store.db.execute("ALTER TABLE nodes DROP COLUMN feedback")
    assert Store(tmp_path / "t.db").nodes(run)[0] | {"feedback": None} == Store(tmp_path / "t.db").nodes(run)[0]
