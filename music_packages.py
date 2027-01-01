"""Controlled music-package taxonomy and high-intent discovery keywords.

Search routes are discovery hints only. A human must assign genre and vocal
profile after listening to the complete recording.
"""
from __future__ import annotations

GENRES = {
    "romantic": {"label": "Romantic / Love Songs",
                 "search_term": "romantic love song", "ccmixter_tag": "pop",
                 "keywords": "romantic love-song romantic-ballad love-ballad slow-dance sentimental acoustic-love-song soft-pop wedding-ballad",
                 "archive_terms": ["romantic", "love song", "romantic ballad", "love ballad", "slow dance", "acoustic love song"]},
    "pop": {"label": "Pop", "search_term": "pop", "ccmixter_tag": "pop",
            "keywords": "pop pop-ballad contemporary-pop indie-pop synth-pop dance-pop",
            "archive_terms": ["pop", "pop ballad", "indie pop", "synth pop", "dance pop"]},
    "jazz": {"label": "Jazz", "search_term": "jazz", "ccmixter_tag": "jazz",
             "keywords": "vocal-jazz jazz-standard swing-jazz big-band jazz-ballad",
             "archive_terms": ["jazz", "vocal jazz", "jazz standard", "swing jazz", "big band"]},
    "country_western": {"label": "Country / Western / Cowboy",
                        "search_term": "country western cowboy", "ccmixter_tag": "country",
                        "keywords": "country western cowboy western-swing bluegrass honky-tonk country-ballad",
                        "archive_terms": ["country", "western", "cowboy", "bluegrass", "honky tonk"]},
    "rock": {"label": "Rock", "search_term": "rock", "ccmixter_tag": "rock",
             "keywords": "rock classic-rock alternative-rock indie-rock soft-rock hard-rock",
             "archive_terms": ["rock", "classic rock", "alternative rock", "indie rock"]},
    "blues": {"label": "Blues", "search_term": "blues", "ccmixter_tag": "blues",
              "keywords": "blues delta-blues electric-blues blues-ballad",
              "archive_terms": ["blues", "delta blues", "electric blues"]},
    "soul_rnb": {"label": "Soul / R&B", "search_term": "soul rnb", "ccmixter_tag": "soul",
                 "keywords": "soul r-and-b rhythm-and-blues neo-soul contemporary-rnb",
                 "archive_terms": ["soul", "r&b", "rhythm and blues", "neo soul"]},
    "folk": {"label": "Folk / Acoustic", "search_term": "folk acoustic", "ccmixter_tag": "folk",
             "keywords": "folk acoustic-folk folk-ballad singer-songwriter",
             "archive_terms": ["folk", "acoustic folk", "folk ballad", "singer songwriter"]},
    "hip_hop": {"label": "Hip-Hop / Rap", "search_term": "hip hop rap", "ccmixter_tag": "hip_hop",
                "keywords": "hip-hop rap melodic-rap hip-hop-song",
                "archive_terms": ["hip hop", "rap", "melodic rap"]},
    "electronic_dance": {"label": "Electronic / Dance", "search_term": "electronic dance house",
                         "ccmixter_tag": "electronic",
                         "keywords": "electronic dance edm house synth-pop dance-pop",
                         "archive_terms": ["electronic", "dance", "edm", "house", "synth pop"]},
    "reggae": {"label": "Reggae", "search_term": "reggae", "ccmixter_tag": "reggae",
               "keywords": "reggae roots-reggae dancehall reggae-ballad",
               "archive_terms": ["reggae", "roots reggae", "dancehall"]},
    "latin": {"label": "Latin", "search_term": "latin pop salsa", "ccmixter_tag": "latin",
              "keywords": "latin latin-pop salsa bachata latin-ballad",
              "archive_terms": ["latin", "latin pop", "salsa", "bachata"]},
}

VOCAL_PROFILES = {
    "male": {"label": "Male lead vocals", "search": "male", "extra_search": "male vocalist male singing baritone tenor", "ccmixter_tag": "male_vocals",
             "archive_terms": ["male vocals", "male singer", "male vocalist"]},
    "female": {"label": "Female lead vocals", "search": "female", "extra_search": "female vocalist female singing soprano alto", "ccmixter_tag": "female_vocals",
               "archive_terms": ["female vocals", "female singer", "female vocalist"]},
    "mixed_duet": {"label": "Mixed duet / male + female", "search": "mixed duet", "extra_search": "male female duet duet vocals", "ccmixter_tag": "duet",
                   "archive_terms": ["duet", "male female duet", "mixed vocals"]},
    "choir": {"label": "Choir / vocal group", "search": "choir vocal group", "extra_search": "choir chorus group singing", "ccmixter_tag": "choir",
             "archive_terms": ["choir", "chorus", "vocal group"]},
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
    normalized = str(value or "").strip().lower()
    if normalized in {"", "unknown", "unclassified"}:
        return "Unclassified / review required"
    parsed = parse_package_id(normalized)
    if parsed is None:
        return "Automatic single-package selection"
    genre, vocal_profile = parsed
    return f"{GENRES[genre]['label']} — {VOCAL_PROFILES[vocal_profile]['label']}"


def search_routes() -> list[dict[str, str]]:
    """Prioritize romantic and Western/Cowboy searches without mixing packages."""
    routes = []
    preferred_genres = ("romantic", "country_western")
    solo_profiles = ("male", "female")

    def add_route(genre: str, vocal_profile: str) -> None:
        definition = GENRES[genre]
        voice = VOCAL_PROFILES[vocal_profile]
        routes.append({
            "package_id": package_id_for(genre, vocal_profile),
            "genre": genre,
            "vocal_profile": vocal_profile,
            "query": (
                f"English {voice['search']} {definition['search_term']} vocals singer "
                f"{voice['extra_search']} {definition['keywords']}"
            ),
            "ccmixter_tag_query": f"{definition['ccmixter_tag']}+{voice['ccmixter_tag']}",
            "keyword_expansion": definition["keywords"],
            "classification_confirmed": False,
        })

    # First search the requested styles for male and female lead vocals.
    for genre in preferred_genres:
        for vocal_profile in solo_profiles:
            add_route(genre, vocal_profile)

    # Then cover the remaining solo genres, still keeping voice profiles separate.
    for vocal_profile in solo_profiles:
        for genre in GENRES:
            if genre not in preferred_genres:
                add_route(genre, vocal_profile)

    # Mixed duets and vocal groups remain independent lower-priority packages.
    for vocal_profile in ("mixed_duet", "choir"):
        for genre in GENRES:
            add_route(genre, vocal_profile)
    return routes
