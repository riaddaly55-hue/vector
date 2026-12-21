"""The Earth twin's source registry: every layer names its provider, licence, kind, time
coverage and resolution, and the exact host it is fetched from.

Kinds (shown on every layer in the HUD and in every tool result):

* ``observation`` — measured values (seismic networks, weather stations);
* ``reanalysis`` — a model that assimilates observations (ERA5 via Open-Meteo): model output,
  not a measurement, and labelled as such;
* ``reference`` — a compiled static dataset (terrain elevation);
* ``model`` — computed here by a physical model (the energy-balance model);
* ``scenario`` — a model run under stated "what if" assumptions.

Only the hosts listed here are ever contacted by the Earth tools (the tools layer builds a web
client restricted to :data:`EARTH_HOSTS`).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

Kind = Literal["observation", "reanalysis", "reference", "model", "scenario"]


@dataclass(frozen=True)
class Layer:
    id: str
    title: str
    kind: Kind
    provider: str
    host: str | None  # None for layers computed here
    licence: str
    licence_url: str
    citation: str
    time_coverage: str
    resolution: str
    refresh_s: int  # cache lifetime before a refresh is attempted (0: computed, never cached)
    tool: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


TERRAIN = Layer(
    id="terrain",
    title="Terrain and bathymetry (AWS Terrain Tiles, Terrarium encoding)",
    kind="reference",
    provider="Mapzen / Linux Foundation Terrain Tiles on the AWS Open Data Registry",
    host="s3.amazonaws.com",
    licence="Open data; attribution required (sources include SRTM, GMTED2010, ETOPO1, "
    "NRCan CDEM, EU-DEM, LINZ; see the attribution page)",
    licence_url="https://github.com/tilezen/joerd/blob/master/docs/attribution.md",
    citation="Terrain Tiles, https://registry.opendata.aws/terrain-tiles/",
    time_coverage="static compilation (no time dimension)",
    resolution="Web Mercator tiles, 256 px; zoom 0–3 for the globe (about 39 km to 4.9 km per "
    "pixel at the equator), zoom up to 12 for point elevations; no data poleward of ±85.05°",
    refresh_s=30 * 86400,
    tool="earth.terrain",
)

EARTHQUAKES = Layer(
    id="earthquakes",
    title="Earthquakes (USGS real-time GeoJSON feeds)",
    kind="observation",
    provider="U.S. Geological Survey, Earthquake Hazards Program (ComCat)",
    host="earthquake.usgs.gov",
    licence="Public domain (U.S. Government work)",
    licence_url="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits",
    citation="USGS Earthquake Hazards Program, "
    "https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php",
    time_coverage="rolling: past hour, day, 7 days or 30 days (feed-dependent)",
    resolution="individual events; location, depth and magnitude as reported (preliminary "
    "events can be revised)",
    refresh_s=300,
    tool="earth.earthquakes",
)

WEATHER_ARCHIVE = Layer(
    id="weather_archive",
    title="Historical weather (Open-Meteo archive API, ERA5 reanalysis)",
    kind="reanalysis",
    provider="Open-Meteo (archive API) serving ECMWF ERA5 / ERA5-Land from Copernicus",
    host="archive-api.open-meteo.com",
    licence="CC BY 4.0 (Open-Meteo data); ERA5 contains modified Copernicus Climate Change "
    "Service information; free for non-commercial use without a key",
    licence_url="https://open-meteo.com/en/license",
    citation="Zippenfenig, P. Open-Meteo.com Weather API; Hersbach et al. (2020) ERA5, "
    "doi:10.1002/qj.3803",
    time_coverage="1940 to about 5 days ago",
    resolution="about 0.25° (ERA5) / 0.1° (ERA5-Land); daily aggregates",
    refresh_s=86400,
    tool="earth.weather_archive",
    notes="reanalysis is model output constrained by observations, not a station measurement",
)

STATIONS = Layer(
    id="ghcn_daily",
    title="Daily station temperatures (NOAA GHCN-Daily on AWS)",
    kind="observation",
    provider="NOAA National Centers for Environmental Information, GHCN-Daily, on the AWS "
    "Open Data Registry (noaa-ghcn-pds)",
    host="noaa-ghcn-pds.s3.amazonaws.com",
    licence="Open data (NOAA; no restrictions on use; cite the dataset)",
    licence_url="https://registry.opendata.aws/noaa-ghcn/",
    citation="Menne, M.J. et al. (2012) Global Historical Climatology Network - Daily "
    "(GHCN-Daily), Version 3, NOAA NCEI, doi:10.7289/V5D21VHZ",
    time_coverage="station-dependent, 1763 to a few days ago",
    resolution="single stations; daily TMAX / TMIN in tenths of °C (converted to °C); values "
    "with a quality flag are excluded",
    refresh_s=7 * 86400,
    tool="earth.station_daily",
)

ENERGY_BALANCE = Layer(
    id="energy_balance",
    title="Zero-dimensional energy-balance climate model",
    kind="model",
    provider="computed here (vector.earth.ebm)",
    host=None,
    licence="n/a (computed)",
    licence_url="",
    citation="Hartmann, D.L. (2016) Global Physical Climatology, 2nd ed., ch. 2; "
    "single-layer greenhouse model",
    time_coverage="equilibrium, or a time series you choose",
    resolution="global mean (zero-dimensional)",
    refresh_s=0,
    tool="earth.energy_balance",
    notes="global-mean physics only: no geography, seasons, circulation or feedbacks unless "
    "stated in the assumptions",
)

STATION_TREND = Layer(
    id="station_trend",
    title="Station trend: hindcast and scenario (from NOAA GHCN-Daily)",
    kind="scenario",
    provider="computed here (vector.earth.trend) from NOAA GHCN-Daily station records",
    host="noaa-ghcn-pds.s3.amazonaws.com",
    licence="input: NOAA open data; output computed here",
    licence_url="https://registry.opendata.aws/noaa-ghcn/",
    citation="Menne, M.J. et al. (2012) GHCN-Daily, doi:10.7289/V5D21VHZ (observations); "
    "OLS trend with Student-t prediction intervals (Hill 1970, CACM 13(10) Alg. 396)",
    time_coverage="fit and test periods you choose inside the station record; scenario year "
    "after them",
    resolution="one station, annual means (mean of 12 monthly means; a year counts only when "
    "every month has at most 10 missing days and no gap over 4 days, WMO 11/5 rule)",
    refresh_s=7 * 86400,
    tool="earth.station_trend",
    notes="the hindcast compares the model with observed years it never saw; the scenario is "
    "a statistical extrapolation of the observed trend, not a climate projection",
)

SEISMIC_B = Layer(
    id="seismic_b",
    title="Gutenberg–Richter b-value (maximum likelihood)",
    kind="model",
    provider="computed here (vector.earth.seismic)",
    host=None,
    licence="n/a (computed)",
    licence_url="",
    citation="Aki (1965) Bull. Earthq. Res. Inst. 43; Utsu (1966); Shi & Bolt (1982) BSSA 72(5)",
    time_coverage="the catalogue you give (or the USGS feed window, in earth.earthquakes)",
    resolution="one b-value for the whole catalogue above the completeness magnitude",
    refresh_s=0,
    tool="earth.gutenberg_richter",
    notes="a statistical fit to a catalogue; a synthetic catalogue is a labelled FIXTURE for "
    "verification, never observed data",
)

LAYERS: dict[str, Layer] = {
    layer.id: layer
    for layer in (
        TERRAIN,
        EARTHQUAKES,
        WEATHER_ARCHIVE,
        STATIONS,
        ENERGY_BALANCE,
        STATION_TREND,
        SEISMIC_B,
    )
}
EARTH_HOSTS: frozenset[str] = frozenset(
    layer.host for layer in LAYERS.values() if layer.host is not None
)


def catalogue() -> list[dict[str, Any]]:
    return [layer.to_dict() for layer in LAYERS.values()]
