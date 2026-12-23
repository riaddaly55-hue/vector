"""Small displays with typical values. Typed from memory of the makers' documents and reviews of
parts: every entry is "to check" before buying (docs/headset.md)."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Panel:
    key: str
    name: str
    maker: str
    kind: str  # oled, lcd, microled, dlp, lcos
    width: int
    height: int
    pitch_um: float
    nits: float
    contrast: float
    hz: float
    power_mw: float
    note: str = ""
    to_check: bool = True

    @property
    def w_mm(self) -> float:
        return self.width * self.pitch_um / 1000

    @property
    def h_mm(self) -> float:
        return self.height * self.pitch_um / 1000

    @property
    def diagonal_in(self) -> float:
        return math.hypot(self.w_mm, self.h_mm) / 25.4


PANELS = [
    Panel("ssd1306_096", "0.96 inch OLED module (SSD1306)", "generic", "oled", 128, 64, 170.0, 100,
          2000, 60, 80, "one colour, I²C or SPI"),
    Panel("ssd1331_095", "0.95 inch colour OLED (SSD1331)", "generic", "oled", 96, 64, 210.0, 90,
          2000, 60, 120, "16-bit colour, SPI"),
    Panel("st7789_130", "1.3 inch IPS LCD (ST7789)", "generic", "lcd", 240, 240, 97.5, 400, 800, 60,
          150, "SPI"),
    Panel("st7789_154", "1.54 inch IPS LCD (ST7789)", "generic", "lcd", 240, 240, 115.5, 400, 800,
          60, 180, "SPI"),
    Panel("ls029_pair", "2.9 inch fast LCD", "Sharp", "lcd", 1440, 1440, 36.0, 300, 900, 120, 900,
          "class of panels used in PC headsets, MIPI DSI"),
    Panel("phone_55_fhd", "5.5 inch phone panel, one half", "generic", "lcd", 960, 1080, 63.4,
          450, 1200, 60, 1200, "one 1920 × 1080 panel serves both eyes; values for one half"),
    Panel("ecx331", "0.23 inch micro-OLED (ECX331 class)", "Sony", "oled", 640, 400, 7.8, 800,
          10000, 60, 120),
    Panel("ecx334", "0.39 inch micro-OLED (ECX334 class)", "Sony", "oled", 1024, 768, 7.8, 1000,
          10000, 120, 250),
    Panel("ecx339", "0.5 inch micro-OLED (ECX339 class)", "Sony", "oled", 1600, 1200, 6.3, 1000,
          100000, 120, 350),
    Panel("ecx335", "0.71 inch micro-OLED (ECX335 class)", "Sony", "oled", 1920, 1080, 8.1, 1800,
          100000, 120, 450),
    Panel("ecx348", "0.55 inch micro-OLED (ECX348 class)", "Sony", "oled", 1920, 1080, 6.3, 5000,
          100000, 120, 400),
    Panel("jbd013", "0.13 inch micro-LED (4 µm class)", "JBD", "microled", 640, 480, 4.0, 1000000,
          100000, 120, 150, "one colour; very bright, for waveguides and combiners"),
    Panel("dlp2000", "0.2 inch nHD DMD (DLP2000)", "Texas Instruments", "dlp", 640, 360, 7.56,
          20000, 1000, 120, 1500, "needs a light engine; brightness depends on it"),
    Panel("dlp3010", "0.3 inch 720p DMD (DLP3010)", "Texas Instruments", "dlp", 1280, 720, 5.4,
          50000, 1000, 120, 3000, "needs a light engine; brightness depends on it"),
    Panel("lcos_720", "0.37 inch LCoS 720p class", "generic", "lcos", 1280, 720, 6.4, 20000, 400,
          120, 500, "needs polarised light"),
]  # fmt: skip
BY_KEY = {p.key: p for p in PANELS}


def centre_ppd(pixels: float, fov_deg: float) -> float:
    """Pixels per degree in the middle of a flat, undistorted picture (fewer than pixels ÷ angle:
    the outer degrees take more of the width)."""
    return pixels * math.radians(1) / (2 * math.tan(math.radians(fov_deg) / 2))


def suits(
    p: Panel, fov_deg: float, need_ppd: float, light_share: float, need_nits: float
) -> dict[str, float | bool]:
    """What a panel gives behind a lens that spreads its width over ``fov_deg``."""
    focal = p.w_mm / 2 / math.tan(math.radians(fov_deg) / 2)
    ppd = centre_ppd(p.width, fov_deg)
    nits = p.nits * light_share
    return {
        "focal_mm": focal,
        "pixels_per_degree": ppd,
        "nits_at_eye": nits,
        # a simple magnifier becomes impractical when the lens is wider than it is far away
        "lens_ok": focal >= 0.6 * p.w_mm and focal >= 8.0,
        "sharp_enough": ppd >= need_ppd,
        "bright_enough": nits >= need_nits,
    }
