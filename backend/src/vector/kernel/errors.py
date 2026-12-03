"""Base error hierarchy shared by every module."""


class VectorError(Exception):
    """Root of all V.E.C.T.O.R. errors."""


class ConfigError(VectorError):
    """Invalid or unsafe configuration."""


class RegistryError(VectorError):
    """Invalid capability registry content."""
