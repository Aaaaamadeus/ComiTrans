"""Small, image-coordinate primitives shared by the editor retouch tools.

The source project uses a scene-owned drawing layer for freehand inpainting and
keeps rectangle selections in image coordinates.  ComiTrans renders its page
through a lightweight QLabel viewport, so the same contract is kept here
without importing BallonsTranslator's GPL implementation or its scene model.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw


class RetouchTool(str, Enum):
    """Tools available in the embedded typesetting refinement canvas."""

    TEXT = "text"
    REPAIR_BRUSH = "repair_brush"
    RECTANGLE = "rectangle"


@dataclass(frozen=True)
class BrushStroke:
    """One completed brush gesture in native page pixels."""

    points: tuple[tuple[int, int], ...]
    radius: int
    erase: bool = False

    def __post_init__(self) -> None:
        if not self.points:
            raise ValueError("A brush stroke needs at least one point")
        if int(self.radius) < 1:
            raise ValueError("A brush stroke radius must be positive")


def clamp_point(point: Sequence[float], size: tuple[int, int]) -> tuple[int, int]:
    """Clamp a point to an image's inclusive pixel bounds.

    >>> clamp_point((-4, 99), (20, 30))
    (0, 29)
    """

    width, height = map(int, size)
    if width < 1 or height < 1:
        raise ValueError("Image size must be positive")
    return (
        max(0, min(width - 1, round(float(point[0])))),
        max(0, min(height - 1, round(float(point[1])))),
    )


def stroke_bounds(
    points: Iterable[Sequence[float]],
    radius: int,
    size: tuple[int, int],
) -> tuple[int, int, int, int] | None:
    """Return the clipped half-open box touched by a brush stroke."""

    points = [clamp_point(point, size) for point in points]
    radius = max(1, int(radius))
    if not points:
        return None
    width, height = map(int, size)
    left = max(0, min(point[0] for point in points) - radius)
    top = max(0, min(point[1] for point in points) - radius)
    right = min(width, max(point[0] for point in points) + radius + 1)
    bottom = min(height, max(point[1] for point in points) + radius + 1)
    return (left, top, right, bottom) if left < right and top < bottom else None


def apply_brush_stroke(mask: Image.Image, stroke: BrushStroke) -> tuple[int, int, int, int] | None:
    """Paint one stroke into an ``L`` mask and return its affected bounds.

    White pixels request repair and black pixels remove a pending request.  A
    line plus endpoint discs mirrors the round-cap brush used by the reference
    editor and avoids gaps when mouse-move events are sparse.
    """

    if mask.mode != "L":
        raise ValueError("Brush masks must use the L image mode")
    bounds = stroke_bounds(stroke.points, stroke.radius, mask.size)
    if bounds is None:
        return None
    draw = ImageDraw.Draw(mask)
    color = 0 if stroke.erase else 255
    points = [clamp_point(point, mask.size) for point in stroke.points]
    width = max(1, int(stroke.radius) * 2)
    if len(points) == 1:
        draw.ellipse(
            (points[0][0] - stroke.radius, points[0][1] - stroke.radius,
             points[0][0] + stroke.radius, points[0][1] + stroke.radius),
            fill=color,
        )
    else:
        draw.line(points, fill=color, width=width, joint="curve")
        for x, y in (points[0], points[-1]):
            draw.ellipse((x - stroke.radius, y - stroke.radius,
                          x + stroke.radius, y + stroke.radius), fill=color)
    return bounds


def mask_box(mask: Image.Image) -> tuple[int, int, int, int] | None:
    """Return a mask's non-zero bounds, or ``None`` when it is empty."""

    if mask.mode != "L":
        raise ValueError("Brush masks must use the L image mode")
    return mask.getbbox()


def connected_color_mask(image, seed, tolerance):
    """Select the 4-connected pixels within tolerance of the seed's RGB values."""
    width, height = image.size
    mask = np.zeros((height + 2, width + 2), dtype=np.uint8)
    delta = (tolerance,) * 3
    _, _, mask, (x, y, w, h) = cv2.floodFill(
        np.array(image), mask, seed, (0, 0, 0), delta, delta,
        4 | cv2.FLOODFILL_FIXED_RANGE | cv2.FLOODFILL_MASK_ONLY | (255 << 8),
    )
    return (x, y, x + w, y + h), Image.fromarray(mask[y + 1:y + h + 1, x + 1:x + w + 1])


def lasso_selection(
    points: Iterable[Sequence[float]], image_size: tuple[int, int],
) -> tuple[tuple[int, int, int, int] | None, Image.Image | None]:
    """Close a lasso path and return its half-open bounds and binary mask.

    The polygon uses an even–odd fill and includes its boundary pixels.
    """
    if min(image_size) < 1:
        return None, None
    vertices = []
    for point in points:
        vertex = clamp_point(point, image_size)
        if not vertices or vertex != vertices[-1]:
            vertices.append(vertex)
    if len(vertices) > 1 and vertices[-1] == vertices[0]:
        vertices.pop()
    if len(vertices) < 3:
        return None, None

    x0, y0 = vertices[0]
    x1, y1 = vertices[1]
    dx, dy = x1 - x0, y1 - y0
    if all(dx * (y - y0) == dy * (x - x0) for x, y in vertices[2:]):
        return None, None

    xs, ys = zip(*vertices)
    left, top = min(xs), min(ys)
    right, bottom = max(xs) + 1, max(ys) + 1
    mask = Image.new('L', (right - left, bottom - top))
    ImageDraw.Draw(mask).polygon([(x - left, y - top) for x, y in vertices], fill=255)
    return (left, top, right, bottom), mask


def ellipse_mask(size):
    mask = Image.new('L', size)
    ImageDraw.Draw(mask).ellipse((0, 0, size[0] - 1, size[1] - 1), fill=255)
    return mask


def screentone_mask(box, pitch, diameter):
    """Rasterize page-aligned dots on a 45-degree lattice inside the given box."""
    left, top, right, bottom = box
    pixels = np.arange(pitch) + .5

    def coverage(center):
        distance = np.abs(pixels - center)
        distance = np.minimum(distance, pitch - distance)
        return np.clip(diameter / 2 + .5 - np.hypot(distance[:, None], distance), 0, 1)

    # Two staggered centers per tile. Periodic distance keeps the dot edges
    # continuous when the selected rectangle crosses a tile boundary.
    tile = np.rint(np.maximum(coverage(pitch / 4), coverage(3 * pitch / 4)) * 255).astype(np.uint8)
    rows = np.arange(top, bottom) % pitch
    columns = np.arange(left, right) % pitch
    return Image.fromarray(tile[np.ix_(rows, columns)])


def paint_stroke(box, mask, points, diameter, size, erase=False):
    """Return the cropped selection and its half-open bounds after a stroke."""
    if erase and mask is None:
        return None, None
    width, height = size
    bounds = (max(0, min(x for x, _ in points) - diameter // 2),
              max(0, min(y for _, y in points) - diameter // 2),
              min(width, max(x for x, _ in points) + (diameter + 1) // 2),
              min(height, max(y for _, y in points) + (diameter + 1) // 2))
    if box is None:
        box = bounds
        mask = Image.new('L', (box[2] - box[0], box[3] - box[1]))
    elif not erase:
        union = (min(box[0], bounds[0]), min(box[1], bounds[1]),
                 max(box[2], bounds[2]), max(box[3], bounds[3]))
        if union != box:
            expanded = Image.new('L', (union[2] - union[0], union[3] - union[1]))
            expanded.paste(mask, (box[0] - union[0], box[1] - union[1]))
            box, mask = union, expanded
    local = [(x - box[0], y - box[1]) for x, y in points]
    draw = ImageDraw.Draw(mask)
    value = 0 if erase else 255
    if len(local) > 1:
        draw.line(local, fill=value, width=diameter, joint='curve')
    for x, y in local:
        left, top = x - diameter // 2, y - diameter // 2
        draw.ellipse((left, top, left + diameter - 1, top + diameter - 1), fill=value)
    cropped = mask.getbbox()
    if cropped is None:
        return None, None
    left, top, right, bottom = cropped
    return (box[0] + left, box[1] + top, box[0] + right, box[1] + bottom), mask.crop(cropped)
