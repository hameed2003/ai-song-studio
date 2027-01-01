"""Controlled music-package taxonomy and high-intent discovery keywords.

Search routes are only discovery hints. They never certify musical genre or singer
profile; a human must assign both fields after listening to the complete recording.
"""
from __future__ import annotations

GENRES = {
    "pop": {
        "label": "Pop",
        "keywords": "pop pop-ballad contemporary-pop indie-pop synth-pop dance-pop",
    },
    "jazz": {
        "label": "Jazz",
        "keywords": "vocal-jazz jazz-standard swing-jazz big-band jazz-ballad",
    },
    "country_western": {
        "label": "Country / Western / Cowboy",
        "keywords": "country western cowboy western-swing bluegrass honky-tonk country-ballad",
    },
    "rock": {
        "label": "Rock",
        "keywords": "rock classic-rock alternative-rock indie-rock soft-rock hard-rock",
    },
    "blues": {
        "label": "Blues",
        "keywords": "blues delta-blues electric-blues blues-ballad",
    },
    "soul_rnb": {
        "label": "Soul / R&B",
        "keywords": "soul r-and-b rhythm-and-blues neo-soul contemporary-rnb",
    },
    "folk": {
        "label": "Folk / Acoustic",
        "keywords": "folk acoustic-folk folk-ballad singer-songwriter",
    },
    "hip_hop": {
        "label": "Hip-Hop / Rap",
        "keywords": "hip-hop rap melodic-rap hip-hop-song",
    },
    "electronic_dance": {
        "label": "Electronic / Dance",
        "keywords": "electronic dance edm house synth-pop dance-pop",
    },
    "reggae": {
        "label": "Reggae",
        "keywords": "reggae roots-reggae dancehall reggae-ballad",
    },
    "latin": {
        "label": "Latin",
        "keywords": "latin latin-pop salsa bachata latin-ballad",
    },
    "gospel": {
        "label": "Gospel",
        "keywords": "gospel contemporary-gospel spiritual gospel-song",
    },
}

VOCAL_PROFILES = {
    "male": {
        "label": "Male lead vocals",
        "search": "male singer male vocalist male lead vocals",
    },
    "female": {
        "label": "Female lead vocals",
        "search": "female singer female vocalist female lead vocals",
    },
    "mixed_duet": {
        "label": "Mixed duet / male + female",
        "search": "male female duet mixed duet vocals",
    },
    "choir": {
        "label": "Choir / vocal group",
        "search": "choir vocal group group singing",
    },
}

def package_id_for(genre: str, vocal_profile: str) -> str:
    genre = str(genre or "").strip().lower()
    vocal_profile = str(vocal_profile or "").strip().lower()
    if genre not in GENRES:
        raise ValueError(f"Unsupported music genre: {genre or 'missing'}")
    if vocal_profile not in VOCAL_PROFILES:
        raise ValueError(f"Unsupported vocal profile: {vocal_profile or 'missing'}")
    return f"{genre}__{vocal_profile}"


def parse_package_id(value: str) -> tuple[str, str] | None:
    value = str(value or "").strip().lower()
    if value == "auto":
        return None
    if "__" not in value:
        raise ValueError(f"Invalid package ID: {value or 'missing'}")
    genre, vocal_profile = value.split("__", 1)
    package_id_for(genre, vocal_profile)
    return genre, vocal_profile


def package_label(value: str) -> str:
    parsed = parse_package_id(value)
    if parsed is None:
        return "Automatic single-package selection"
    genre, vocal_profile = parsed
    return f"{GENRES[genre]['label']} — {VOCAL_PROFILES[vocal_profile]['label']}"


def search_routes() -> list[dict[str, str]]:
    """One independent English-language query route for every genre/voice pair."""
    routes = []
    for genre, definition in GENRES.items():
        for vocal_profile, voice in VOCAL_PROFILES.items():
            routes.append({
                "package_id": package_id_for(genre, vocal_profile),
                "genre": genre,
                "vocal_profile": vocal_profile,
                "query": (
                    f"English {voice['search']} singer song vocals "
                    f"{definition['keywords']}"
                ),
            })
    return routes
