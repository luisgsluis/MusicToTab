"""Compatibilidad: la configuración vive en mtt_core (compartida con los workers)."""

from mtt_core.config import Settings, get_settings

__all__ = ["Settings", "get_settings"]
