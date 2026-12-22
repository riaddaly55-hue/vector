"""Earth digital twin (standing track; docs/earth-twin.md).

Open data with a cited source registry and an on-disk cache (``sources``, ``cache``), parsers
for each provider (``terrain``, ``quakes``, ``openmeteo``, ``ghcn``, ``globaltemp``, ``era5`` with
the ``blosc`` decoder, ``scedc``) and verified physical models (``ebm``, ``trend``, ``seismic``,
``omori``). Pure Python, stdlib only. The package never opens a
network connection: the tools layer passes a fetcher restricted to :data:`EARTH_HOSTS`.
"""

from vector.earth.service import EarthError, EarthService, Fetched, Fetcher
from vector.earth.sources import EARTH_HOSTS, LAYERS, Layer, catalogue

TOOL_IDS = (
    "earth.layers",
    "earth.terrain",
    "earth.elevation",
    "earth.earthquakes",
    "earth.weather_archive",
    "earth.station_daily",
    "earth.station_trend",
    "earth.energy_balance",
    "earth.gutenberg_richter",
    "earth.global_temperature",
    "earth.climate_hindcast",
    "earth.reanalysis_anomaly",
    "earth.regional_catalogue",
)

__all__ = [
    "EARTH_HOSTS",
    "LAYERS",
    "TOOL_IDS",
    "EarthError",
    "EarthService",
    "Fetched",
    "Fetcher",
    "Layer",
    "catalogue",
]
