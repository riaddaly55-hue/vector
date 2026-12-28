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

GLOBAL_TEMPERATURE = Layer(
    id="global_temperature",
    title="Global mean surface temperature anomaly (HadCRUT5 and GISTEMP v4)",
    kind="observation",
    provider="Met Office Hadley Centre / CRU HadCRUT5 analysis and NASA GISS GISTEMP v4, as "
    "mirrored monthly by the open 'datasets/global-temp' data package on GitHub",
    host="raw.githubusercontent.com",
    licence="CC BY 4.0 (data package); HadCRUT5 Open Government Licence; GISTEMP public domain",
    licence_url="https://github.com/datasets/global-temp",
    citation="Morice, C.P. et al. (2021) HadCRUT5, JGR Atmospheres 126, e2019JD032361, "
    "doi:10.1029/2019JD032361; GISTEMP Team (2025) GISTEMP v4, NASA GISS; Lenssen, N. et al. "
    "(2019) JGR 124, doi:10.1029/2018JD029522; mirror: github.com/datasets/global-temp",
    time_coverage="HadCRUT5 1850 to the latest month; GISTEMP 1880 to the latest month",
    resolution="global mean, monthly; an annual value only for years with all 12 months",
    refresh_s=7 * 86400,
    tool="earth.global_temperature",
    notes="station and sea-surface observations combined by statistical analysis (HadCRUT5 "
    "and GISTEMP are observational products, not model output); read from a third-party "
    "mirror, so values are cross-checked against each other and against published numbers",
)

CLIMATE_HINDCAST = Layer(
    id="climate_hindcast",
    title="Two-layer energy-balance model forced by observed historical forcing (hindcast)",
    kind="model",
    provider="computed here (vector.earth.ebm) from IGCC 2024 effective radiative forcing and "
    "HadCRUT5",
    host="raw.githubusercontent.com",
    licence="forcing: MIT (ClimateIndicator/forcing-timeseries); temperature: see "
    "global_temperature; output computed here",
    licence_url="https://github.com/ClimateIndicator/forcing-timeseries",
    citation="Forster, P.M. et al. (2025) Indicators of Global Climate Change 2024, ESSD 17, "
    "doi:10.5194/essd-17-2641-2025 (forcing, best estimate 1750-2024; Smith, C. et al., "
    "doi:10.5281/zenodo.10706344); Held, I.M. et al. (2010) J. Climate 23, 2418; Geoffroy, O. "
    "et al. (2013) J. Climate 26, 1841 (two-layer model and CMIP5-mean parameters)",
    time_coverage="1750-2024 forcing; fit and test periods you choose inside 1850-2024",
    resolution="global mean, annual",
    refresh_s=30 * 86400,
    tool="earth.climate_hindcast",
    notes="one parameter (the feedback λ) is fitted on the fit years only; the test years are "
    "never seen by the fit. A model checked against observation, not a projection",
)

ERA5_MONTHLY = Layer(
    id="era5_monthly",
    title="ERA5 monthly weather maps (WeatherBench 2 copy on Google Cloud)",
    kind="reanalysis",
    provider="ECMWF ERA5 from the Copernicus Climate Change Service, regridded by Google "
    "Research WeatherBench 2 (public bucket gs://weatherbench2)",
    host="storage.googleapis.com",
    licence="ERA5: Copernicus licence (free, attribution: contains modified Copernicus Climate "
    "Change Service information); WeatherBench 2 copy CC BY 4.0",
    licence_url="https://weatherbench2.readthedocs.io/en/latest/data-guide.html",
    citation="Hersbach, H. et al. (2020) The ERA5 global reanalysis, QJRMS 146, 1999-2049, "
    "doi:10.1002/qj.3803; Rasp, S. et al. (2024) WeatherBench 2, JAMES 16, "
    "doi:10.1029/2023MS004019",
    time_coverage="January 1959 to December 2022 (the copy ends 2023-01-10); climatology 1990-2019",
    resolution="64 × 32 cells (5.625°, conservative regridding of ERA5's 0.25°), 6-hourly "
    "values averaged here to monthly means; temperature, sea-level pressure, wind, precipitation "
    "and sea-surface temperature",
    refresh_s=90 * 86400,
    tool="earth.reanalysis_anomaly",
    notes="reanalysis is model output constrained by observations, not a measurement; the "
    "anomaly is against WeatherBench 2's 1990-2019 6-hourly climatology",
)

REGIONAL_QUAKES = Layer(
    id="regional_catalogue",
    title="Southern California earthquake catalogue (SCEDC on AWS)",
    kind="observation",
    provider="Southern California Earthquake Data Center (Caltech / USGS, Southern California "
    "Seismic Network) on the AWS Open Data Registry (scedc-pds)",
    host="scedc-pds.s3.amazonaws.com",
    licence="Open data; cite SCEDC (2013) and the Southern California Seismic Network",
    licence_url="https://registry.opendata.aws/southern-california-earthquakes/",
    citation="SCEDC (2013) Southern California Earthquake Data Center, Caltech, "
    "doi:10.7909/C3WD3XH1; Hutton, K., Woessner, J. & Hauksson, E. (2010) BSSA 100(2), 423-446",
    time_coverage="1932 to the present, one file per year",
    resolution="individual local events (event type eq, geographic type l) between 32-37° N "
    "and 122-114° W, as reported; magnitude types mixed (mostly ML, Mw for large events)",
    refresh_s=86400,
    tool="earth.regional_catalogue",
    notes="the b-value, completeness magnitude and Omori-Utsu fit are model results computed "
    "here from the observed events",
)

NORTHERN_QUAKES = Layer(
    id="regional_catalogue_north",
    title="Northern California earthquake catalogue (NCEDC on AWS)",
    kind="observation",
    provider="Northern California Earthquake Data Center (UC Berkeley / USGS) on the AWS Open "
    "Data Registry (ncedc-pds)",
    host="ncedc-pds.s3.amazonaws.com",
    licence="Open data; cite NCEDC (2014)",
    licence_url="https://registry.opendata.aws/northern-california-earthquakes/",
    citation="NCEDC (2014) Northern California Earthquake Data Center, UC Berkeley Seismological "
    "Laboratory, doi:10.7932/NCEDC",
    time_coverage="1966 to the present, one file per year",
    resolution="individual events of type eq with a magnitude, as reported; magnitude types "
    "mixed (mostly duration magnitude, Mw for large events)",
    refresh_s=86400,
    tool="earth.regional_catalogue",
    notes="events with an unreadable type code in the source are kept and counted; the b-value, "
    "completeness magnitude and Omori-Utsu fit are model results computed here",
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
        GLOBAL_TEMPERATURE,
        CLIMATE_HINDCAST,
        ERA5_MONTHLY,
        REGIONAL_QUAKES,
        NORTHERN_QUAKES,
    )
}
EARTH_HOSTS: frozenset[str] = frozenset(
    layer.host for layer in LAYERS.values() if layer.host is not None
)


def catalogue() -> list[dict[str, Any]]:
    return [layer.to_dict() for layer in LAYERS.values()]
