"""Fake Home Assistant for local development and integration tests (spec §8.2)."""

from tools.fake_ha.recorder import Retention
from tools.fake_ha.server import FakeHA, ServiceCall

__all__ = ["FakeHA", "Retention", "ServiceCall"]
