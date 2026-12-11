from typing import Any
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from movies.models import Movie, Rating, Watchlist
from recommendations.models import Recommendation


def _block_network(*args: Any, **kwargs: Any) -> None:
    raise AssertionError(
        "Unexpected real network call attempted during test! Mock TMDbAPI or requests.get."
    )


@override_settings(
    TMDB_API_KEY="test-tmdb-key",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
)
class BaseAPITestCase(APITestCase):
    """Shared APITestCase with isolated cache and a hard no-network guard."""

    def setUp(self) -> None:
        super().setUp()
        cache.clear()
        network_patcher = patch("requests.Session.request", side_effect=_block_network)
        network_patcher.start()
        self.addCleanup(network_patcher.stop)
        self.addCleanup(cache.clear)

    def authenticate(self, user: User) -> None:
        self.client.force_authenticate(user=user)


def create_user(
    *,
    email: str = "user@example.com",
    username: str = "testuser",
    password: str = "StrongPass123!",
    is_staff: bool = False,
    **extra: Any,
) -> User:
    return User.objects.create_user(
        email=email,
        username=username,
        password=password,
        is_staff=is_staff,
        **extra,
    )


def create_movie(
    *,
    tmdb_id: int = 550,
    title: str = "Fight Club",
    release_year: int = 1999,
    overview: str = "An insomniac office worker forms an underground fight club.",
    poster_path: str = "/fight_club.jpg",
    genres: list[str] | None = None,
    average_rating: float = 0.0,
    popularity: float = 85.5,
) -> Movie:
    return Movie.objects.create(
        tmdb_id=tmdb_id,
        title=title,
        release_year=release_year,
        overview=overview,
        poster_path=poster_path,
        genres=["Drama"] if genres is None else genres,
        average_rating=average_rating,
        popularity=popularity,
    )


def create_rating(
    user: User,
    *,
    movie: Movie | None = None,
    tmdb_id: int = 550,
    rating: int = 8,
) -> Rating:
    if movie is None:
        movie, _ = Movie.objects.get_or_create(
            tmdb_id=tmdb_id,
            defaults={"title": f"Movie {tmdb_id}", "release_year": 2000},
        )
    return Rating.objects.create(user=user, movie=movie, rating=rating)


def create_watchlist_entry(
    user: User,
    *,
    movie: Movie | None = None,
    tmdb_id: int = 550,
) -> Watchlist:
    if movie is None:
        movie, _ = Movie.objects.get_or_create(
            tmdb_id=tmdb_id,
            defaults={"title": f"Movie {tmdb_id}", "release_year": 2000},
        )
    return Watchlist.objects.create(user=user, movie=movie)


def create_recommendation(
    *,
    tmdb_id: int = 550,
    title: str = "Fight Club",
    popularity: float = 85.5,
) -> Recommendation:
    return Recommendation.objects.create(
        tmdb_id=tmdb_id,
        title=title,
        popularity=popularity,
    )


def build_tmdb_movie_detail(
    *,
    tmdb_id: int = 550,
    title: str = "Fight Club",
    release_date: str | None = "1999-10-15",
    overview: str | None = "An insomniac office worker forms an underground fight club.",
    poster_path: str | None = "/fight_club.jpg",
    genres: list[dict[str, Any]] | None = None,
    popularity: float = 85.5,
) -> dict[str, Any]:
    return {
        "id": tmdb_id,
        "title": title,
        "release_date": release_date,
        "overview": overview,
        "poster_path": poster_path,
        "genres": [{"id": 18, "name": "Drama"}] if genres is None else genres,
        "popularity": popularity,
    }


def build_tmdb_movie_list_item(
    *,
    tmdb_id: int = 550,
    title: str = "Fight Club",
    release_date: str | None = "1999-10-15",
    overview: str | None = "An insomniac office worker forms an underground fight club.",
    poster_path: str | None = "/fight_club.jpg",
    popularity: float = 85.5,
    genre_ids: list[int] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": tmdb_id,
        "title": title,
        "release_date": release_date,
        "overview": overview,
        "poster_path": poster_path,
        "popularity": popularity,
    }
    if genre_ids is not None:
        item["genre_ids"] = genre_ids
    return item
