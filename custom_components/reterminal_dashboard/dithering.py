"""
Floyd-Steinberg Dithering for E-ink Displays.

Uses PIL's built-in quantize() with Floyd-Steinberg dithering.
Optimized for TRMNL and similar e-ink displays with limited grayscale palettes.

Supported Palettes:
- bw: 2 colors (black/white)
- gray-4: 4 grayscale levels (TRMNL default)
- gray-16: 16 grayscale levels
- gray-256: 256 grayscale levels (full grayscale, minimal dithering)
"""

from __future__ import annotations

import io
import logging
from typing import Tuple

from PIL import Image

_LOGGER = logging.getLogger(__name__)

# Palette definitions: name -> number of colors
PALETTES = {
    "bw": 2,
    "gray-4": 4,
    "gray-16": 16,
    "gray-256": 256,
}

# Dithering methods
# NOTE: PIL only implements FLOYDSTEINBERG and NONE
METHODS = ["floyd-steinberg", "none"]


def _create_grayscale_palette(num_colors: int) -> Image.Image:
    """
    Create a palette image with evenly-spaced grayscale values.

    For 4 colors: black (0), dark gray (85), light gray (170), white (255)
    """
    palette_img = Image.new("P", (1, 1))

    # Generate evenly spaced gray values
    if num_colors <= 1:
        num_colors = 2
    if num_colors > 256:
        num_colors = 256

    step = 255 / (num_colors - 1) if num_colors > 1 else 255

    # Build RGB palette (each gray value repeated 3x for R, G, B)
    palette = []
    for i in range(num_colors):
        gray = int(round(i * step))
        palette.extend([gray, gray, gray])

    # Pad to 256 colors (768 values) as required by PIL
    palette.extend([0] * (768 - len(palette)))

    palette_img.putpalette(palette)
    return palette_img


def apply_dithering(
    image: Image.Image,
    method: str = "floyd-steinberg",
    palette: str = "gray-4",
    black_level: int = 0,
    white_level: int = 100,
    invert: bool = False,
    rotate: int = 0,
) -> Image.Image:
    """
    Apply dithering to an image for e-ink display.

    Args:
        image: PIL Image to process
        method: "floyd-steinberg", "ordered", or "none"
        palette: "bw", "gray-4", "gray-16", "gray-256"
        black_level: Crush darks below this % to black (0-100)
        white_level: Crush lights above this % to white (0-100)
        invert: Flip black/white
        rotate: Rotation in degrees (90, 180, 270)

    Returns:
        Processed PIL Image
    """
    # Validate inputs
    num_colors = PALETTES.get(palette, 4)

    # Rotate first (before any processing)
    if rotate in (90, 180, 270):
        image = image.rotate(-rotate, expand=True)

    # Convert to grayscale
    if image.mode != "L":
        image = image.convert("L")

    # Apply level adjustments (contrast enhancement)
    if black_level > 0 or white_level < 100:
        black_point = int(black_level * 255 / 100)
        white_point = int(white_level * 255 / 100)

        if white_point <= black_point:
            white_point = black_point + 1

        scale = 255.0 / (white_point - black_point)

        image = image.point(lambda p: (
            0 if p <= black_point else
            255 if p >= white_point else
            int((p - black_point) * scale)
        ))

    # Create palette for target colors
    palette_img = _create_grayscale_palette(num_colors)

    # Apply dithering via quantize()
    # PIL only supports FLOYDSTEINBERG and NONE (ORDERED is not implemented)
    if method == "none":
        dither_mode = Image.Dither.NONE
    else:  # floyd-steinberg (default, and only real option)
        dither_mode = Image.Dither.FLOYDSTEINBERG

    result = image.quantize(
        colors=num_colors,
        palette=palette_img,
        dither=dither_mode,
    )

    # Convert back to grayscale for consistent output
    result = result.convert("L")

    # Invert if requested
    if invert:
        result = result.point(lambda p: 255 - p)

    return result


def process_image(
    image_bytes: bytes,
    method: str = "floyd-steinberg",
    palette: str = "gray-4",
    black_level: int = 0,
    white_level: int = 100,
    invert: bool = False,
    rotate: int = 0,
    output_format: str = "png",
) -> bytes:
    """
    Process an image buffer and return dithered result as bytes.

    This is the main entry point for the TRMNL export pipeline.
    """
    # Load image
    image = Image.open(io.BytesIO(image_bytes))

    # Apply dithering
    result = apply_dithering(
        image=image,
        method=method,
        palette=palette,
        black_level=black_level,
        white_level=white_level,
        invert=invert,
        rotate=rotate,
    )

    # Export to bytes
    output = io.BytesIO()

    fmt = output_format.lower()
    if fmt == "jpeg":
        result = result.convert("RGB")  # JPEG needs RGB
        result.save(output, format="JPEG", quality=85, optimize=True)
    elif fmt == "bmp":
        result.save(output, format="BMP")
    else:  # PNG default
        result.save(output, format="PNG", optimize=True)

    return output.getvalue()


def get_image_dimensions(image_bytes: bytes) -> Tuple[int, int]:
    """Get (width, height) from image bytes."""
    image = Image.open(io.BytesIO(image_bytes))
    return image.size
