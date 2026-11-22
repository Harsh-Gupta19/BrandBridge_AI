"""The Output01 -> app category crosswalk covers the taxonomy and uses only app category ids."""

import json

from app.core import taxonomy
from app.ml.content.crosswalk import CROSSWALK_PATH, load_crosswalk


def test_every_output01_category_except_unclear_has_an_entry():
    data = json.loads(CROSSWALK_PATH.read_text())
    assert data["taxonomy_version"] == taxonomy.version()
    assert set(data["output01_to_app"]) == taxonomy.ids("category") - {"unclear"}
    assert all(isinstance(v, list) for v in data["output01_to_app"].values())


def test_every_app_id_used_is_in_the_app_list():
    data = json.loads(CROSSWALK_PATH.read_text())
    used = {app for apps in data["output01_to_app"].values() for app in apps}
    assert used <= set(data["app_categories"])
    assert len(data["app_categories"]) == len(set(data["app_categories"])) == 12


def test_loader_round_trip():
    crosswalk = load_crosswalk()
    assert crosswalk.app_categories("health_and_wellness") == ("fitness", "health")
    assert crosswalk.app_categories("unclear") == ()
    assert crosswalk.output01_categories(["Fitness"]) == ["health_and_wellness"]
