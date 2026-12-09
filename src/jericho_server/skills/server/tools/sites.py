"""Параметр «сайт» у ручек: только сайты из настроек (`server.sites`) — тот же список, что образец на хосте."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field


def site_field(sites: tuple[str, ...]) -> Any:
    """Поле для `create_model`: список известен только при запуске, поэтому `Literal` собирается здесь, в одном месте."""
    names: Any = Literal[*sites] if sites else str  # pyright: ignore[reportInvalidTypeForm]
    return names, Field(description="Сайт — как в списке check_sites.")
