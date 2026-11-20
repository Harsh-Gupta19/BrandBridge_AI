"""Place names and codes, so eligibility compares like with like.

Campaign geographies arrive in two shapes: ISO codes (``IN``, ``IN-MH``) from seeded data and
names (``India``, ``Maharashtra``, ``Pune``) from the brief reader. Creator cities arrive as
``Pune`` or ``Pune, Maharashtra``. These helpers turn both into one form: a country code, an
ISO 3166-2 state code, or a canonical city name. Unknown places stay as they are; callers treat
"can't tell" as a review, never as a mismatch.

R1 (geography) compares countries and states only: ``wanted_regions`` turns a city in the brief
into its state, and ``creator_place`` does the same for the creator's city. R7 (attendance)
still compares cities with ``city_name``.
"""

from __future__ import annotations

from dataclasses import dataclass

COUNTRIES = {
    "india": "IN",
    "bharat": "IN",
    "united states": "US",
    "usa": "US",
    "united kingdom": "GB",
    "uk": "GB",
    "united arab emirates": "AE",
    "uae": "AE",
    "singapore": "SG",
    "canada": "CA",
    "australia": "AU",
}

# ISO 3166-2:IN, states and union territories.
STATES = {
    "andhra pradesh": "IN-AP",
    "arunachal pradesh": "IN-AR",
    "assam": "IN-AS",
    "bihar": "IN-BR",
    "chhattisgarh": "IN-CT",
    "goa": "IN-GA",
    "gujarat": "IN-GJ",
    "haryana": "IN-HR",
    "himachal pradesh": "IN-HP",
    "jharkhand": "IN-JH",
    "karnataka": "IN-KA",
    "kerala": "IN-KL",
    "madhya pradesh": "IN-MP",
    "maharashtra": "IN-MH",
    "manipur": "IN-MN",
    "meghalaya": "IN-ML",
    "mizoram": "IN-MZ",
    "nagaland": "IN-NL",
    "odisha": "IN-OR",
    "orissa": "IN-OR",
    "punjab": "IN-PB",
    "rajasthan": "IN-RJ",
    "sikkim": "IN-SK",
    "tamil nadu": "IN-TN",
    "telangana": "IN-TG",
    "tripura": "IN-TR",
    "uttar pradesh": "IN-UP",
    "uttarakhand": "IN-UT",
    "west bengal": "IN-WB",
    "andaman and nicobar islands": "IN-AN",
    "chandigarh": "IN-CH",
    "dadra and nagar haveli and daman and diu": "IN-DH",
    "delhi": "IN-DL",
    "nct of delhi": "IN-DL",
    "jammu and kashmir": "IN-JK",
    "ladakh": "IN-LA",
    "lakshadweep": "IN-LD",
    "puducherry": "IN-PY",
}

# Other spellings of the same city -> the name used below.
CITY_ALIASES = {
    "bangalore": "bengaluru",
    "bombay": "mumbai",
    "calcutta": "kolkata",
    "madras": "chennai",
    "gurgaon": "gurugram",
    "new delhi": "delhi",
    "trivandrum": "thiruvananthapuram",
    "mysore": "mysuru",
    "cochin": "kochi",
    "vizag": "visakhapatnam",
    "baroda": "vadodara",
    "pondicherry": "puducherry",
}

# Cities seen in the data (and the larger ones around them) -> state code.
CITY_STATE = {
    "mumbai": "IN-MH",
    "pune": "IN-MH",
    "nagpur": "IN-MH",
    "nashik": "IN-MH",
    "thane": "IN-MH",
    "navi mumbai": "IN-MH",
    "aurangabad": "IN-MH",
    "alibaug": "IN-MH",
    "lonavala": "IN-MH",
    "delhi": "IN-DL",
    "gurugram": "IN-HR",
    "faridabad": "IN-HR",
    "noida": "IN-UP",
    "ghaziabad": "IN-UP",
    "lucknow": "IN-UP",
    "kanpur": "IN-UP",
    "varanasi": "IN-UP",
    "agra": "IN-UP",
    "prayagraj": "IN-UP",
    "bengaluru": "IN-KA",
    "mysuru": "IN-KA",
    "mangaluru": "IN-KA",
    "chennai": "IN-TN",
    "coimbatore": "IN-TN",
    "madurai": "IN-TN",
    "hyderabad": "IN-TG",
    "secunderabad": "IN-TG",
    "vijayawada": "IN-AP",
    "visakhapatnam": "IN-AP",
    "kolkata": "IN-WB",
    "ahmedabad": "IN-GJ",
    "surat": "IN-GJ",
    "vadodara": "IN-GJ",
    "rajkot": "IN-GJ",
    "jaipur": "IN-RJ",
    "udaipur": "IN-RJ",
    "jodhpur": "IN-RJ",
    "bhopal": "IN-MP",
    "indore": "IN-MP",
    "patna": "IN-BR",
    "ranchi": "IN-JH",
    "bhubaneswar": "IN-OR",
    "guwahati": "IN-AS",
    "chandigarh": "IN-CH",
    "amritsar": "IN-PB",
    "ludhiana": "IN-PB",
    "kochi": "IN-KL",
    "thiruvananthapuram": "IN-KL",
    "munnar": "IN-KL",
    "shillong": "IN-ML",
    "leh": "IN-LA",
    "manali": "IN-HP",
    "shimla": "IN-HP",
    "dehradun": "IN-UT",
    "panaji": "IN-GA",
    "puducherry": "IN-PY",
}


def _clean(value: str | None) -> str:
    return " ".join((value or "").strip().lower().replace(".", " ").split())


def city_name(value: str | None) -> str:
    """'Pune, Maharashtra' -> 'pune'; 'Bangalore' -> 'bengaluru'."""
    head = _clean((value or "").split(",", 1)[0])
    return CITY_ALIASES.get(head, head)


@dataclass(frozen=True)
class Place:
    """One campaign geography, resolved."""

    kind: str  # COUNTRY | STATE | CITY
    code: str  # 'IN', 'IN-MH' or a city name ('pune')
    country: str | None  # the country it lies in, when known
    label: str  # as written, for messages


def resolve(geo: str) -> Place:
    raw = geo.strip()
    upper = raw.upper()
    if len(upper) == 2 and upper.isalpha():
        return Place("COUNTRY", upper, upper, raw)
    head, sep, tail = upper.partition("-")
    if sep and len(head) == 2 and head.isalpha() and 1 <= len(tail) <= 3 and tail.isalnum():
        return Place("STATE", upper, head, raw)
    name = _clean(raw)
    if name in COUNTRIES:
        return Place("COUNTRY", COUNTRIES[name], COUNTRIES[name], raw)
    city = CITY_ALIASES.get(name, name)
    if name in STATES and city not in CITY_STATE:  # 'Delhi' / 'Chandigarh' stay cities
        return Place("STATE", STATES[name], "IN", raw)
    state = CITY_STATE.get(city)
    return Place("CITY", city, "IN" if state else None, raw)


@dataclass(frozen=True)
class WantedRegions:
    """A campaign's geographies as countries and states (R1 compares nothing finer)."""

    countries: frozenset[str]  # {'IN'}
    states: frozenset[str]  # {'IN-MH'}; a city in the brief is listed as its state
    unresolved: tuple[str, ...]  # entries we can't place, as written

    @property
    def state_countries(self) -> frozenset[str]:
        """Countries the wanted states lie in ('IN-MH' -> 'IN')."""
        return frozenset(code.split("-", 1)[0] for code in self.states)


def wanted_regions(geographies: list[str]) -> WantedRegions:
    """'IN', 'India' -> country IN; 'IN-MH', 'Maharashtra', 'Pune', 'Mumbai' -> state IN-MH."""
    countries: set[str] = set()
    states: set[str] = set()
    unresolved: list[str] = []
    for geo in geographies:
        if not geo or not geo.strip():
            continue
        place = resolve(geo)
        if place.kind == "COUNTRY":
            countries.add(place.code)
        elif place.kind == "STATE":
            states.add(place.code)
        elif place.code in CITY_STATE:
            states.add(CITY_STATE[place.code])
        else:
            unresolved.append(geo.strip())
    return WantedRegions(frozenset(countries), frozenset(states), tuple(unresolved))


@dataclass(frozen=True)
class CreatorPlace:
    country: str | None  # 'IN'
    city: str  # canonical city name, '' when unknown
    state: str | None  # 'IN-MH' when we can tell


def creator_place(country_code: str | None, city: str | None) -> CreatorPlace:
    name = city_name(city)
    state = CITY_STATE.get(name)
    if state is None and city and "," in city:
        # 'Pune, Maharashtra' style: the part after the comma may name the state.
        state = STATES.get(_clean(city.split(",", 1)[1]))
    country = (country_code or "").strip().upper() or ("IN" if state else None)
    return CreatorPlace(country, name, state)


def city_label(value: str | None) -> str:
    """For messages: the city as the creator wrote it, without the state part."""
    return (value or "").split(",", 1)[0].strip()
