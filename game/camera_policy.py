"""Presentation-only boom obstruction choices for pedestrian cameras."""

from enum import StrEnum


class CameraObstruction(StrEnum):
    GEOMETRY = "geometry"
    UNRESTRICTED = "unrestricted"
