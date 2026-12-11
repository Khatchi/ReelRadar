from datetime import timedelta

from django.db import migrations
from django.utils import timezone


def backfill_movie_foreign_keys(apps, schema_editor) -> None:
    """
    Backfill Rating.movie and Watchlist.movie from legacy tmdb_id values.
    - Existing Movie rows are linked directly.
    - Missing valid positive tmdb_ids get a minimal placeholder Movie with an
      expired cached_at so the next API lookup refreshes metadata from TMDb.
    - Invalid tmdb_id values (<= 0 or None) abort the migration with a clear
      listing rather than silently deleting user data.
    """
    Movie = apps.get_model('movies', 'Movie')
    Rating = apps.get_model('movies', 'Rating')
    Watchlist = apps.get_model('movies', 'Watchlist')

    invalid_refs: list[str] = []
    referenced_ids: set[int] = set()

    for model_name, model in (('Rating', Rating), ('Watchlist', Watchlist)):
        for row in model.objects.filter(movie__isnull=True).only('id', 'tmdb_id'):
            if row.tmdb_id is None or row.tmdb_id <= 0:
                invalid_refs.append(f"{model_name}(id={row.id}, tmdb_id={row.tmdb_id})")
            else:
                referenced_ids.add(row.tmdb_id)

    if invalid_refs:
        details = ", ".join(invalid_refs)
        raise RuntimeError(
            "Cannot migrate to ForeignKey(Movie): invalid tmdb_id references found "
            f"[{details}]. Clean or archive these rows before retrying."
        )

    if not referenced_ids:
        return

    existing_ids = set(
        Movie.objects.filter(tmdb_id__in=referenced_ids).values_list('tmdb_id', flat=True)
    )
    missing_ids = referenced_ids - existing_ids
    if missing_ids:
        expired_at = timezone.now() - timedelta(days=365)
        Movie.objects.bulk_create(
            [
                Movie(
                    tmdb_id=tmdb_id,
                    title=f"TMDB Movie {tmdb_id}",
                    release_year=None,
                    overview='',
                    poster_path='',
                    genres=[],
                    average_rating=0.0,
                    popularity=0.0,
                )
                for tmdb_id in sorted(missing_ids)
            ]
        )
        # auto_now=True sets cached_at on create; update it explicitly to an expired timestamp.
        Movie.objects.filter(tmdb_id__in=missing_ids).update(cached_at=expired_at)

    for model in (Rating, Watchlist):
        for row in model.objects.filter(movie__isnull=True).only('id', 'tmdb_id'):
            model.objects.filter(pk=row.pk).update(movie_id=row.tmdb_id)


def reverse_backfill_movie_foreign_keys(apps, schema_editor) -> None:
    Rating = apps.get_model('movies', 'Rating')
    Watchlist = apps.get_model('movies', 'Watchlist')

    for model in (Rating, Watchlist):
        for row in model.objects.filter(movie__isnull=False).only('id', 'movie_id'):
            model.objects.filter(pk=row.pk).update(tmdb_id=row.movie_id)


class Migration(migrations.Migration):

    dependencies = [
        ('movies', '0003_add_nullable_movie_fk'),
    ]

    operations = [
        migrations.RunPython(
            backfill_movie_foreign_keys,
            reverse_code=reverse_backfill_movie_foreign_keys,
        ),
    ]
