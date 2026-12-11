import django_filters

from movies.models import Movie, Rating, Watchlist


class MovieFilter(django_filters.FilterSet):
    genre = django_filters.CharFilter(method='filter_genre')
    release_year_min = django_filters.NumberFilter(field_name='release_year', lookup_expr='gte')
    release_year_max = django_filters.NumberFilter(field_name='release_year', lookup_expr='lte')
    min_rating = django_filters.NumberFilter(field_name='average_rating', lookup_expr='gte')

    class Meta:
        model = Movie
        fields = ['genre', 'release_year_min', 'release_year_max', 'min_rating']

    def filter_genre(self, queryset, name: str, value: str):
        if not value:
            return queryset
        return queryset.filter(genres__contains=[value])


class RatingFilter(django_filters.FilterSet):
    tmdb_id = django_filters.NumberFilter(field_name='movie_id', lookup_expr='exact')
    min_rating = django_filters.NumberFilter(field_name='rating', lookup_expr='gte')
    max_rating = django_filters.NumberFilter(field_name='rating', lookup_expr='lte')

    class Meta:
        model = Rating
        fields = ['tmdb_id', 'min_rating', 'max_rating']


class WatchlistFilter(django_filters.FilterSet):
    tmdb_id = django_filters.NumberFilter(field_name='movie_id', lookup_expr='exact')

    class Meta:
        model = Watchlist
        fields = ['tmdb_id']
