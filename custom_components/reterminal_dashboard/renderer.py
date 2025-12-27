"""
PNG renderer for the reTerminal Dashboard Designer.

This module renders an 800x480 grayscale PNG based on the stored layout
(DeviceConfig/PageConfig/WidgetConfig) and current Home Assistant states.

Goals:
- Deterministic, E-Ink friendly output for the reTerminal E1001.
- No user-specific logic; everything comes from the stored layout & HA states.
- Keep implementation clear and maintainable; can be extended with more widgets.
"""

from __future__ import annotations

import io
import logging
from typing import Any, Tuple

from PIL import Image, ImageDraw, ImageFont

from homeassistant.core import HomeAssistant, State

from .const import IMAGE_WIDTH, IMAGE_HEIGHT
from .models import DeviceConfig, PageConfig, WidgetConfig

_LOGGER = logging.getLogger(__name__)

# Attempt to load a reasonable default font; HA containers usually have DejaVu.
# Fallback to PIL's default if needed.
try:
    DEFAULT_FONT = ImageFont.truetype("DejaVuSans.ttf", 18)
    DEFAULT_FONT_SMALL = ImageFont.truetype("DejaVuSans.ttf", 14)
    DEFAULT_FONT_LARGE = ImageFont.truetype("DejaVuSans.ttf", 24)
except Exception:  # noqa: BLE001
    DEFAULT_FONT = ImageFont.load_default()
    DEFAULT_FONT_SMALL = ImageFont.load_default()
    DEFAULT_FONT_LARGE = ImageFont.load_default()


def _get_font(size: int | None) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Get a font of the specified size."""
    if not size:
        return DEFAULT_FONT
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except Exception:  # noqa: BLE001
        return DEFAULT_FONT


def _get_state(hass: HomeAssistant, entity_id: str | None) -> State | None:
    """Get the state of an entity."""
    if not entity_id:
        return None
    return hass.states.get(entity_id)


def _get_text_size(draw: ImageDraw.ImageDraw, text: str, font) -> Tuple[int, int]:
    """Get text size, compatible with both old and new PIL versions."""
    try:
        # PIL >= 10.0.0
        bbox = draw.textbbox((0, 0), text, font=font)
        return bbox[2] - bbox[0], bbox[3] - bbox[1]
    except AttributeError:
        # PIL < 10.0.0
        return draw.textsize(text, font=font)


def _draw_text_centered(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],
    text: str,
    font,
    fill: int = 0,
) -> None:
    """Draw text centered within a bounding box."""
    x1, y1, x2, y2 = box
    w, h = _get_text_size(draw, text, font)
    x = x1 + (x2 - x1 - w) / 2
    y = y1 + (y2 - y1 - h) / 2
    draw.text((x, y), text, fill=fill, font=font)


def _draw_widget_sensor(
    hass: HomeAssistant,
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a sensor widget showing entity value."""
    state = _get_state(hass, w_cfg.entity_id)
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height

    font_size = int(w_cfg.props.get("font_size", 18))
    font = _get_font(font_size)
    title_font = _get_font(int(w_cfg.props.get("title_font_size", font_size - 2)))

    if state is None:
        label = w_cfg.title or (w_cfg.entity_id or "")
        _draw_text_centered(draw, (x1, y1, x2, y2), f"{label}: n/a", font)
        return

    # Resolve friendly label
    label = w_cfg.title or state.attributes.get("friendly_name") or w_cfg.entity_id or ""
    value = state.state
    unit = state.attributes.get("unit_of_measurement", "")

    # Format value
    try:
        decimals = int(w_cfg.props.get("decimals", 1))
        fval = float(value)
        value_str = f"{fval:.{decimals}f}"
    except Exception:  # noqa: BLE001
        value_str = value

    # Draw label on top, value larger below
    label_y = y1
    value_y = y1 + (y2 - y1) / 2

    # Label
    if label:
        draw.text((x1 + 4, label_y + 2), str(label), fill=0, font=title_font)

    # Value
    text = f"{value_str}{unit}"
    vw, vh = _get_text_size(draw, text, font)
    vx = min(x1 + 4, x2 - vw - 2)
    draw.text((vx, value_y - vh / 2), text, fill=0, font=font)


def _draw_widget_label(
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a simple text label widget."""
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height
    text = w_cfg.title or w_cfg.props.get("text", "") or ""
    if not text:
        return
    font = _get_font(int(w_cfg.props.get("font_size", 18)))
    _draw_text_centered(draw, (x1, y1, x2, y2), text, font)


def _draw_widget_clock(
    hass: HomeAssistant,
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a clock widget showing time and date."""
    from datetime import datetime

    now_state = hass.states.get("sensor.time")
    x1, y1 = w_cfg.x, w_cfg.y

    font_time = _get_font(int(w_cfg.props.get("time_font_size", 28)))
    font_date = _get_font(int(w_cfg.props.get("date_font_size", 16)))

    if now_state:
        time_str = now_state.state
    else:
        time_str = datetime.now().strftime("%H:%M")

    date_str = datetime.now().strftime("%a, %b %d")

    # Time top, date below
    tw, th = _get_text_size(draw, time_str, font_time)
    dw, dh = _get_text_size(draw, date_str, font_date)

    cx = x1 + (w_cfg.width - tw) / 2
    cy = y1 + (w_cfg.height - (th + dh + 4)) / 2

    draw.text((cx, cy), time_str, fill=0, font=font_time)
    draw.text((x1 + (w_cfg.width - dw) / 2, cy + th + 4), date_str, fill=0, font=font_date)


def _draw_widget_rectangle(
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a rectangle shape."""
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height

    fill_enabled = w_cfg.props.get("fill", False)
    border_width = int(w_cfg.props.get("border_width", 1))

    if fill_enabled:
        fill_color = 128  # Gray fill
        draw.rectangle((x1, y1, x2, y2), fill=fill_color, outline=0, width=border_width)
    else:
        draw.rectangle((x1, y1, x2, y2), outline=0, width=border_width)


def _draw_widget_circle(
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a circle/ellipse shape."""
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height

    fill_enabled = w_cfg.props.get("fill", False)
    border_width = int(w_cfg.props.get("border_width", 1))

    if fill_enabled:
        fill_color = 128
        draw.ellipse((x1, y1, x2, y2), fill=fill_color, outline=0, width=border_width)
    else:
        draw.ellipse((x1, y1, x2, y2), outline=0, width=border_width)


def _draw_widget_line(
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a line from widget origin to opposite corner."""
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height
    stroke_width = int(w_cfg.props.get("stroke_width", 1))
    draw.line((x1, y1, x2, y2), fill=0, width=stroke_width)


def _draw_widget_progress_bar(
    hass: HomeAssistant,
    draw: ImageDraw.ImageDraw,
    w_cfg: WidgetConfig,
) -> None:
    """Draw a progress bar based on entity value."""
    state = _get_state(hass, w_cfg.entity_id)
    x1, y1 = w_cfg.x, w_cfg.y
    x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height

    # Get min/max range
    min_val = float(w_cfg.props.get("min", 0))
    max_val = float(w_cfg.props.get("max", 100))

    # Get current value
    current = min_val
    if state:
        try:
            current = float(state.state)
        except (ValueError, TypeError):
            pass

    # Calculate fill percentage
    if max_val > min_val:
        pct = (current - min_val) / (max_val - min_val)
        pct = max(0, min(1, pct))
    else:
        pct = 0

    # Draw background
    draw.rectangle((x1, y1, x2, y2), outline=0, width=1)

    # Draw filled portion
    fill_width = int((x2 - x1 - 4) * pct)
    if fill_width > 0:
        draw.rectangle((x1 + 2, y1 + 2, x1 + 2 + fill_width, y2 - 2), fill=0)


def render_page(
    hass: HomeAssistant,
    device: DeviceConfig,
    page: PageConfig,
) -> bytes:
    """
    Render a single page to PNG bytes.

    - Creates an 800x480 white canvas.
    - Draws each widget based on its type.
    - Returns PNG bytes suitable for direct response to the device.
    """
    # Get dimensions from device orientation
    if device.orientation == "portrait":
        width, height = IMAGE_HEIGHT, IMAGE_WIDTH
    else:
        width, height = IMAGE_WIDTH, IMAGE_HEIGHT

    # Base white canvas, 1-channel (L) for grayscale
    image = Image.new("L", (width, height), color=255)
    draw = ImageDraw.Draw(image)

    # Optional: draw a subtle border
    draw.rectangle((0, 0, width - 1, height - 1), outline=0)

    for w_cfg in page.widgets:
        # Ensure widget is in bounds
        w_cfg.clamp_to_canvas()

        wtype = (w_cfg.type or "label").lower()

        try:
            if wtype in ("sensor", "sensor_text"):
                _draw_widget_sensor(hass, draw, w_cfg)
            elif wtype in ("label", "text"):
                _draw_widget_label(draw, w_cfg)
            elif wtype in ("clock", "datetime"):
                _draw_widget_clock(hass, draw, w_cfg)
            elif wtype == "shape_rect":
                _draw_widget_rectangle(draw, w_cfg)
            elif wtype == "shape_circle":
                _draw_widget_circle(draw, w_cfg)
            elif wtype == "line":
                _draw_widget_line(draw, w_cfg)
            elif wtype == "progress_bar":
                _draw_widget_progress_bar(hass, draw, w_cfg)
            else:
                # Fallback: draw a placeholder rectangle with type name
                x1, y1 = w_cfg.x, w_cfg.y
                x2, y2 = x1 + w_cfg.width, y1 + w_cfg.height
                draw.rectangle((x1, y1, x2, y2), outline=0, width=1)
                _draw_text_centered(draw, (x1, y1, x2, y2), wtype, DEFAULT_FONT_SMALL)
        except Exception as exc:
            _LOGGER.warning(
                "Error drawing widget %s on device %s: %s",
                w_cfg.id,
                device.device_id,
                exc,
            )

    # Export as PNG
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()
