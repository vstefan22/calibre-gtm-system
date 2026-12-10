from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI

from .evidence import normalized, public_url
from .models import COUNTRIES, ZONES, DiscoveryRun, NetworkingSettings, TravelPeriod
from .planning import travel_location
from .services import config_for, default_week, queue, run_payload, weekly


def zone_name(value):
    try:
        ZoneInfo(value)
        if "/" in value or value == "UTC":
            return value
    except (ValueError, ZoneInfoNotFoundError):
        pass
    raise serializers.ValidationError("Use an IANA time zone such as Europe/Amsterdam.")


class SettingsInput(serializers.ModelSerializer):
    zone = serializers.CharField(max_length=100, validators=[zone_name], required=False)
    terms = serializers.ListField(child=serializers.CharField(max_length=120), max_length=12, required=False)
    markets = serializers.ListField(child=serializers.CharField(max_length=70), max_length=12, required=False)
    organizers = serializers.ListField(child=serializers.CharField(max_length=500), max_length=12, required=False)
    refresh_hour = serializers.IntegerField(min_value=0, max_value=23, required=False)
    format_filter = serializers.ChoiceField(choices=["all", "in_person", "online"], required=False)

    def validate_organizers(self, values):
        urls = [public_url(value) for value in values]
        if not all(urls):
            raise serializers.ValidationError("Provide public HTTP or HTTPS organizer URLs.")
        return list(dict.fromkeys(urls))

    class Meta:
        model = NetworkingSettings
        fields = (
            "country", "city", "zone", "terms", "markets", "organizers", "city_filter", "region_filter",
            "format_filter", "refresh_hour", "auto_refresh",
        )


class TravelInput(serializers.ModelSerializer):
    zone = serializers.CharField(max_length=100, validators=[zone_name], required=False)

    class Meta:
        model = TravelPeriod
        fields = ("id", "start", "end", "country", "city", "zone", "uncertain")

    def validate(self, attrs):
        if attrs["start"] > attrs["end"]:
            raise serializers.ValidationError("The travel end date must be on or after the start date.")
        attrs.setdefault("zone", ZONES[attrs["country"]])
        attrs.setdefault("city", "")
        attrs.setdefault("uncertain", False)
        return attrs


class WeekInput(serializers.Serializer):
    week = serializers.DateField(required=False)

    def validate_week(self, value):
        if value.weekday() or not date(1900, 1, 1) <= value <= date(2200, 1, 1):
            raise serializers.ValidationError("Choose a Monday between 1900 and 2200.")
        return value


def week_for(config, data):
    form = WeekInput(data=data)
    form.is_valid(raise_exception=True)
    return form.validated_data.get("week") or default_week(config)


def config_payload(config):
    return {**SettingsInput(config).data, "travel": TravelInput(config.travel.all(), many=True).data}


class SettingsAPI(WorkspaceAPI):
    def get(self, request):
        return Response(config_payload(config_for(request.user)))

    @transaction.atomic
    def post(self, request):
        config = NetworkingSettings.objects.select_for_update().get(pk=config_for(request.user).pk)
        form = SettingsInput(config, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        kwargs = {}
        if "zone" not in form.validated_data and form.validated_data.get("country", config.country) != config.country:
            kwargs["zone"] = ZONES[form.validated_data["country"]]
        form.save(**kwargs)
        return Response(config_payload(config))


class TravelAPI(WorkspaceAPI):
    def get(self, request, period_id=None):
        periods = config_for(request.user).travel
        if period_id is not None:
            return Response(TravelInput(get_object_or_404(periods, pk=period_id)).data)
        return Response(TravelInput(periods.all(), many=True).data)

    @transaction.atomic
    def post(self, request, period_id=None):
        config = NetworkingSettings.objects.select_for_update().get(pk=config_for(request.user).pk)
        period = get_object_or_404(config.travel, pk=period_id) if period_id is not None else None
        form = TravelInput(period, data=request.data)
        form.is_valid(raise_exception=True)
        attrs = form.validated_data
        overlapping = config.travel.filter(start__lte=attrs["end"], end__gte=attrs["start"])
        if period:
            overlapping = overlapping.exclude(pk=period.pk)
        location = (attrs["country"], normalized(attrs["city"]), attrs["zone"], attrs["uncertain"])
        for existing in overlapping:
            country, city, zone, uncertain = travel_location(existing)
            if (country, normalized(city), zone, uncertain) != location:
                raise serializers.ValidationError({"detail": "Travel periods with different locations cannot overlap."})
        form.save(settings=config)
        return Response(form.data, status=200 if period else 201)

    @transaction.atomic
    def delete(self, request, period_id=None):
        config = NetworkingSettings.objects.select_for_update().get(pk=config_for(request.user).pk)
        get_object_or_404(config.travel, pk=period_id).delete()
        return Response(status=204)


class WeekAPI(WorkspaceAPI):
    def get(self, request):
        config = config_for(request.user)
        return Response(weekly(config, week_for(config, request.query_params)))


class RefreshAPI(WorkspaceAPI):
    def post(self, request):
        config = config_for(request.user)
        return Response(run_payload(queue(config.pk, week_for(config, request.data))), status=202)


class RunAPI(WorkspaceAPI):
    def get(self, request, run_id):
        return Response(run_payload(get_object_or_404(DiscoveryRun, settings__owner=request.user, pk=run_id)))
