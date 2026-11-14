"""Place names and codes used by eligibility rule R1.

pytest tests/unit/test_places.py
"""

from app.services.places import city_name, creator_place, resolve, wanted_regions


def test_resolve_codes_and_names() -> None:
    assert (resolve("IN").kind, resolve("IN").code) == ("COUNTRY", "IN")
    assert (resolve("India").kind, resolve("India").code) == ("COUNTRY", "IN")
    assert (resolve("IN-MH").kind, resolve("IN-MH").code) == ("STATE", "IN-MH")
    assert (resolve("Maharashtra").kind, resolve("Maharashtra").code) == ("STATE", "IN-MH")
    assert (resolve("Pune").kind, resolve("Pune").code, resolve("Pune").country) == (
        "CITY",
        "pune",
        "IN",
    )
    # Delhi and Chandigarh are both a city and a territory: treated as the city.
    assert resolve("New Delhi").kind == "CITY" and resolve("New Delhi").code == "delhi"


def test_creator_place_reads_city_state_and_aliases() -> None:
    assert creator_place("IN", "Pune, Maharashtra").state == "IN-MH"
    assert creator_place(None, "Bangalore") == creator_place("IN", "Bengaluru")
    assert creator_place(None, "Hubballi, Karnataka").state == "IN-KA"
    assert creator_place(None, "Somewhere").state is None
    assert city_name("Gurgaon") == "gurugram"


def test_wanted_regions_turns_cities_into_their_state() -> None:
    wanted = wanted_regions(["India", "Pune", "Mumbai", "IN-KA", "Delhi", "Atlantis", " "])
    assert wanted.countries == {"IN"}
    assert wanted.states == {"IN-MH", "IN-KA", "IN-DL"}
    assert wanted.unresolved == ("Atlantis",)
    assert wanted.state_countries == {"IN"}
