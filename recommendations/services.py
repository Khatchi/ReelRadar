import logging
from dataclasses import dataclass, field
from typing import Any

import requests
from django.core.cache import cache

from movies.models import Rating, Watchlist
from movies.services import ServiceUnavailable, extract_release_year
from movies.tmdb import TMDbAPI, TMDbError, TMDbNotFoundError

logger = logging.getLogger(__name__)

# Taste-profile thresholds & weights
MIN_RATINGS_FOR_PERSONALIZATION = 3
HIGH_RATING_THRESHOLD = 7
LOW_RATING_THRESHOLD = 4
PREFERENCE_GENRE_BOOST = 2.0

# Candidate generation limits
MAX_SEED_MOVIES = 3
MAX_TOP_GENRES = 3
MAX_TMDB_CALLS_PER_REQUEST = 5
DEFAULT_LIMIT = 10
MAX_LIMIT = 20

# Scoring weights (sum to 1.0)
WEIGHT_GENRE_AFFINITY = 0.50
WEIGHT_VOTE_AVERAGE = 0.25
WEIGHT_POPULARITY = 0.15
WEIGHT_SEED_BONUS = 0.10

# Per-user recommendation cache TTL (10 minutes)
USER_REC_CACHE_TTL_SECONDS = 600


@dataclass(frozen=True)
class TasteProfile:
    genre_weights: dict[str, float]
    top_genres: list[str]
    seed_movies: list[tuple[int, str]]
    excluded_ids: set[int]
    preferred_genres: set[str]
    is_personalized_eligible: bool


@dataclass
class _Candidate:
    tmdb_id: int
    title: str
    release_year: int | None
    poster_path: str
    genres: list[str]
    popularity: float
    vote_average: float
    seed_title: str | None = None
    extra_reasons: list[str] = field(default_factory=list)


def _user_version_key(user_id: Any) -> str:
    return f"recommendations:version:{user_id}"


def invalidate_user_recommendations(user_id: Any) -> None:
    """Atomically bump the per-user cache version to invalidate all cached limits."""
    key = _user_version_key(user_id)
    ttl = USER_REC_CACHE_TTL_SECONDS * 24
    cache.add(key, 0, ttl)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, ttl)


def _user_cache_key(user_id: Any, limit: int) -> str:
    version = cache.get(_user_version_key(user_id), 0)
    return f"recommendations:user:{user_id}:v{version}:limit:{limit}"


def build_taste_profile(user: Any) -> TasteProfile:
    """Build a user's genre weights, top seed movies, and excluded movie IDs."""
    ratings = list(
        Rating.objects.filter(user=user)
        .select_related('movie')
        .order_by('-rating', '-timestamp')
    )
    watchlist_ids = set(
        Watchlist.objects.filter(user=user).values_list('movie_id', flat=True)
    )
    rated_ids = {r.movie_id for r in ratings}
    excluded_ids = rated_ids | watchlist_ids

    genre_weights: dict[str, float] = {}
    seed_movies: list[tuple[int, str]] = []

    for rating in ratings:
        score = rating.rating
        delta = 0.0
        if score >= HIGH_RATING_THRESHOLD:
            delta = float(score - 5)
            if len(seed_movies) < MAX_SEED_MOVIES:
                seed_movies.append((rating.movie_id, rating.movie.title))
        elif score <= LOW_RATING_THRESHOLD:
            delta = -float(6 - score)

        if delta != 0.0:
            for genre in rating.movie.genres or []:
                if isinstance(genre, str) and genre:
                    genre_weights[genre] = genre_weights.get(genre, 0.0) + delta

    prefs = user.preferences if isinstance(user.preferences, dict) else {}
    raw_prefs = prefs.get('genres', [])
    preferred_genres: set[str] = set()
    if isinstance(raw_prefs, list):
        for genre in raw_prefs:
            if isinstance(genre, str) and genre.strip():
                clean = genre.strip()
                preferred_genres.add(clean)
                genre_weights[clean] = genre_weights.get(clean, 0.0) + PREFERENCE_GENRE_BOOST

    positive_genres = sorted(
        ((g, w) for g, w in genre_weights.items() if w > 0),
        key=lambda item: (-item[1], item[0]),
    )
    top_genres = [g for g, _ in positive_genres[:MAX_TOP_GENRES]]

    is_eligible = (
        len(ratings) >= MIN_RATINGS_FOR_PERSONALIZATION or bool(preferred_genres)
    ) and (bool(seed_movies) or bool(top_genres))

    return TasteProfile(
        genre_weights=genre_weights,
        top_genres=top_genres,
        seed_movies=seed_movies,
        excluded_ids=excluded_ids,
        preferred_genres=preferred_genres,
        is_personalized_eligible=is_eligible,
    )


def score_candidate(
    candidate: _Candidate,
    profile: TasteProfile,
    max_genre_weight: float,
) -> tuple[float, str]:
    """Compute a deterministic relevance score and human-readable reason for a candidate."""
    if max_genre_weight > 0 and candidate.genres:
        raw_affinity = sum(profile.genre_weights.get(g, 0.0) for g in candidate.genres)
        genre_component = max(-1.0, min(1.0, raw_affinity / max_genre_weight))
    else:
        genre_component = 0.0

    vote_component = min(max(candidate.vote_average, 0.0) / 10.0, 1.0)
    popularity_component = min(max(candidate.popularity, 0.0) / 100.0, 1.0)
    seed_component = 1.0 if candidate.seed_title else 0.0

    total = (
        WEIGHT_GENRE_AFFINITY * genre_component
        + WEIGHT_VOTE_AVERAGE * vote_component
        + WEIGHT_POPULARITY * popularity_component
        + WEIGHT_SEED_BONUS * seed_component
    )

    if candidate.seed_title:
        reason = f"Because you rated {candidate.seed_title} highly"
    else:
        matched_top = next((g for g in profile.top_genres if g in candidate.genres), None)
        if matched_top:
            if matched_top in profile.preferred_genres and not profile.seed_movies:
                reason = f"Matches your preferred genre: {matched_top}"
            else:
                reason = f"Popular in {matched_top}, a genre you rate highly"
        else:
            reason = "Trending now"

    return round(total, 4), reason


def _to_candidate(
    movie_data: dict[str, Any],
    genre_map: dict[int, str],
    *,
    seed_title: str | None = None,
) -> _Candidate | None:
    tmdb_id = movie_data.get('id')
    if not isinstance(tmdb_id, int):
        return None
    raw_genre_ids = movie_data.get('genre_ids') or []
    genres = [genre_map[gid] for gid in raw_genre_ids if gid in genre_map]
    return _Candidate(
        tmdb_id=tmdb_id,
        title=movie_data.get('title') or '',
        release_year=extract_release_year(movie_data.get('release_date')),
        poster_path=movie_data.get('poster_path') or '',
        genres=genres,
        popularity=float(movie_data.get('popularity') or 0.0),
        vote_average=float(movie_data.get('vote_average') or 0.0),
        seed_title=seed_title,
    )


def _popularity_fallback(
    *,
    excluded_ids: set[int],
    limit: int,
    genre_map: dict[int, str] | None = None,
) -> dict[str, Any]:
    try:
        trending = TMDbAPI.get_trending_movies('day')
    except (TMDbError, requests.RequestException) as exc:
        logger.error("Failed to fetch trending fallback recommendations: %s", exc)
        raise ServiceUnavailable("Recommendation service is temporarily unavailable.") from None

    resolved_genres = genre_map or {}
    items: list[dict[str, Any]] = []
    for movie_data in trending:
        candidate = _to_candidate(movie_data, resolved_genres)
        if candidate is None or candidate.tmdb_id in excluded_ids:
            continue
        score = round(
            WEIGHT_VOTE_AVERAGE * min(max(candidate.vote_average, 0.0) / 10.0, 1.0)
            + WEIGHT_POPULARITY * min(max(candidate.popularity, 0.0) / 100.0, 1.0),
            4,
        )
        items.append(
            {
                'tmdb_id': candidate.tmdb_id,
                'title': candidate.title,
                'release_year': candidate.release_year,
                'poster_path': candidate.poster_path,
                'genres': candidate.genres,
                'popularity': candidate.popularity,
                'vote_average': candidate.vote_average,
                'score': score,
                'reason': "Trending now",
            }
        )
        if len(items) >= limit:
            break

    return {
        'source': 'popular',
        'count': len(items),
        'results': items,
    }


def _fetch_personalized_candidates(
    profile: TasteProfile,
) -> tuple[dict[int, _Candidate], dict[int, str]]:
    """Fetch and deduplicate TMDb candidates within MAX_TMDB_CALLS_PER_REQUEST."""
    calls_made = 0
    genre_map: dict[int, str] = {}
    candidates: dict[int, _Candidate] = {}

    if calls_made < MAX_TMDB_CALLS_PER_REQUEST:
        try:
            calls_made += 1
            genre_map = TMDbAPI.get_movie_genres()
        except (TMDbError, requests.RequestException) as exc:
            logger.warning("TMDb genre lookup failed during recommendations: %s", exc)
            return {}, {}

    # Source 1: TMDb recommendations for the user's top-rated seed movies
    for seed_id, seed_title in profile.seed_movies:
        if calls_made >= MAX_TMDB_CALLS_PER_REQUEST:
            break
        try:
            calls_made += 1
            recs = TMDbAPI.get_movie_recommendations(seed_id)
        except TMDbNotFoundError:
            continue
        except (TMDbError, requests.RequestException) as exc:
            logger.warning("TMDb error on seed %s, degrading early: %s", seed_id, exc)
            break

        for movie_data in recs:
            cand = _to_candidate(movie_data, genre_map, seed_title=seed_title)
            if cand is None or cand.tmdb_id in profile.excluded_ids:
                continue
            if cand.tmdb_id not in candidates:
                candidates[cand.tmdb_id] = cand

    # Source 2: Discover by top positive genres (at most 1 call)
    if calls_made < MAX_TMDB_CALLS_PER_REQUEST and profile.top_genres and genre_map:
        name_to_id = {name.lower(): gid for gid, name in genre_map.items()}
        top_genre_ids = [
            name_to_id[name.lower()]
            for name in profile.top_genres
            if name.lower() in name_to_id
        ]
        if top_genre_ids:
            try:
                calls_made += 1
                discovered = TMDbAPI.discover_movies(top_genre_ids)
                for movie_data in discovered:
                    cand = _to_candidate(movie_data, genre_map)
                    if cand is None or cand.tmdb_id in profile.excluded_ids:
                        continue
                    if cand.tmdb_id not in candidates:
                        candidates[cand.tmdb_id] = cand
            except (TMDbError, requests.RequestException) as exc:
                logger.warning("TMDb discover failed during recommendations: %s", exc)

    return candidates, genre_map


def get_recommendations_for_user(
    user: Any,
    *,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Return personalized or popularity-fallback recommendations for a user."""
    clamped_limit = max(1, min(limit, MAX_LIMIT))

    if not user or not getattr(user, 'is_authenticated', False):
        return _popularity_fallback(excluded_ids=set(), limit=clamped_limit)

    cache_key = _user_cache_key(user.user_id, clamped_limit)
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    profile = build_taste_profile(user)
    if not profile.is_personalized_eligible:
        result = _popularity_fallback(
            excluded_ids=profile.excluded_ids,
            limit=clamped_limit,
        )
        cache.set(cache_key, result, USER_REC_CACHE_TTL_SECONDS)
        return result

    candidates, genre_map = _fetch_personalized_candidates(profile)
    if not candidates:
        return _popularity_fallback(
            excluded_ids=profile.excluded_ids,
            limit=clamped_limit,
            genre_map=genre_map,
        )

    max_genre_weight = max((w for w in profile.genre_weights.values() if w > 0), default=0.0)
    scored: list[tuple[float, float, int, dict[str, Any]]] = []
    for cand in candidates.values():
        score, reason = score_candidate(cand, profile, max_genre_weight)
        scored.append(
            (
                -score,
                -cand.popularity,
                cand.tmdb_id,
                {
                    'tmdb_id': cand.tmdb_id,
                    'title': cand.title,
                    'release_year': cand.release_year,
                    'poster_path': cand.poster_path,
                    'genres': cand.genres,
                    'popularity': cand.popularity,
                    'vote_average': cand.vote_average,
                    'score': score,
                    'reason': reason,
                },
            )
        )

    scored.sort(key=lambda row: (row[0], row[1], row[2]))
    top_items = [row[3] for row in scored[:clamped_limit]]
    result = {
        'source': 'personalized',
        'count': len(top_items),
        'results': top_items,
    }
    cache.set(cache_key, result, USER_REC_CACHE_TTL_SECONDS)
    return result
