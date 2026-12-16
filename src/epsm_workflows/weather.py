"""Measurement-year weather coordination; EPC normalization remains a separate operation."""

import hashlib
import os
from dataclasses import asdict
from datetime import date
from pathlib import Path

from epsm_core.weather import climate_from_epw, validate_epw_calendar

from .io import write_json


def shared_weather_cache():
    """Return the one folder where raw SMHI downloads are cached.

    Every weather build in Workflows uses it, so the same station-year is
    downloaded and stored once, not once per output folder. With
    ``EPSM_WEATHER_LIBRARY`` set to a ``smhi2epw.WeatherLibrary`` folder, this
    is that library's raw cache. Otherwise it is ``epsm/weather/raw/smhi`` in
    the user's cache folder (``XDG_CACHE_HOME``, or ``~/.cache``).

    Raises
    ------
    ValueError
        ``EPSM_WEATHER_LIBRARY`` names a folder that is not a weather library
        (it has no ``index.sqlite``); start one with ``smhi2epw library init``.
    """
    library = os.environ.get("EPSM_WEATHER_LIBRARY")
    if library:
        # The layout smhi2epw documents: index.sqlite, objects/, raw/smhi/.
        if not (Path(library) / "index.sqlite").is_file():
            raise ValueError(
                f"EPSM_WEATHER_LIBRARY is not a weather library: {library}; "
                "start one with: smhi2epw library init PATH"
            )
        cache = Path(library) / "raw" / "smhi"
        cache.mkdir(parents=True, exist_ok=True)
        return cache
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cache = base / "epsm" / "weather" / "raw" / "smhi"
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def measurement_year(start, end):
    start = date.fromisoformat(start) if isinstance(start, str) else start
    end = date.fromisoformat(end) if isinstance(end, str) else end
    if start.year != end.year:
        raise ValueError("Cross-year measurement-window simulations are deferred")
    if (start.month, start.day, end.month, end.day) != (1, 1, 12, 31):
        raise ValueError(
            "Weather coordination requires a complete calendar-year measurement period"
        )
    return start.year


def compile_measurement_weather(
    start,
    end,
    directory,
    *,
    latitude,
    longitude,
    station_id=None,
    radiation_station_id=None,
    compiler=None,
    metobs_gap_fallback=True,
    gap_fallback_max_distance_km=75.0,
    gap_fallback_max_stations=3,
):
    year = measurement_year(start, end)
    import smhi2epw.compiler as compiler_module
    from smhi2epw import compile_epw
    from smhi2epw.compiler import EPWConfig

    directory = Path(directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / f"weather-{year}.epw"
    if output.exists():
        raise FileExistsError("Use a fresh weather artifact directory")
    config = EPWConfig(
        year=year,
        path=str(output),
        latitude=latitude,
        longitude=longitude,
        station_id=station_id,
        radiation_station_id=radiation_station_id,
        utc_offset=1,
        metobs_gap_fallback=metobs_gap_fallback,
        gap_fallback_max_distance_km=gap_fallback_max_distance_km,
        gap_fallback_max_stations=gap_fallback_max_stations,
        cache_dir=str(shared_weather_cache()),
    )
    result = (compiler or compile_epw)(config)
    calendar = validate_epw_calendar(result.path, year)
    climate = climate_from_epw(result.path, calendar_year=year)
    report = dict(
        measurement_start=str(start),
        measurement_end=str(end),
        calendar=calendar,
        config=asdict(config),
        result=asdict(result),
        weather_sha256=climate.weather_sha256,
        compiler_source_sha256=hashlib.sha256(
            Path(compiler_module.__file__).read_bytes()
        ).hexdigest(),
        comparison_note="Actual-year weather does not reproduce EPC normal-year or normal-use corrections",
    )
    write_json(directory / "weather-provenance.json", report, default=str)
    return climate, report
