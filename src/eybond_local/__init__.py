"""Read compatible Eybond-connected inverters on your local network."""

from .client import EybondClient, watch

__all__ = ["EybondClient", "watch"]
