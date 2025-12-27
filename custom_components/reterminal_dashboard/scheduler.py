"""
Internal scheduler for TRMNL auto-updates.

Uses Home Assistant's async_track_time_interval to automatically
send updates to TRMNL devices based on their individual schedules.
No user automation required - just enable scheduling in the UI.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN
from .storage import DashboardStorage

_LOGGER = logging.getLogger(__name__)

# Check every minute
SCHEDULER_INTERVAL = timedelta(minutes=1)

# Store the cancel callback
_unsub_interval: Optional[Callable] = None


def _is_schedule_due(device, now: datetime) -> bool:
    """Check if device schedule is due for sending."""
    if not device.trmnl_schedule_enabled:
        return False

    if not device.trmnl_last_sent:
        return True  # Never sent, so it's due

    try:
        last_sent = datetime.fromisoformat(device.trmnl_last_sent.replace("Z", "+00:00"))
        elapsed_minutes = (now - last_sent).total_seconds() / 60
        return elapsed_minutes >= device.trmnl_schedule_interval
    except (ValueError, TypeError):
        return True  # Invalid timestamp, assume due


async def _run_scheduled_sends(hass: HomeAssistant) -> None:
    """Check all devices and send to TRMNL if their schedule is due."""
    from .renderer import render_page
    from .dithering import process_image

    storage: Optional[DashboardStorage] = hass.data.get(DOMAIN, {}).get("storage")
    if not storage:
        return

    if storage._state is None:
        await storage.async_load()

    now = datetime.now(timezone.utc)
    sent_count = 0

    for device_id, device in storage.state.devices.items():
        # Skip if TRMNL not configured
        if not device.trmnl_enabled or not device.trmnl_webhook_url:
            continue

        # Skip if not due
        if not _is_schedule_due(device, now):
            continue

        # Get current page
        page_index = device.current_page
        if page_index < 0 or page_index >= len(device.pages):
            page_index = 0

        if not device.pages:
            continue

        page = device.pages[page_index]

        try:
            # Render and dither
            png_bytes = render_page(hass, device, page)
            dithered_bytes = process_image(
                image_bytes=png_bytes,
                method=device.trmnl_dithering_method,
                palette=device.trmnl_palette,
                black_level=device.trmnl_black_level,
                white_level=device.trmnl_white_level,
                invert=device.trmnl_invert,
                output_format="png",
            )

            # Send to webhook
            headers = {"Content-Type": "image/png"}
            if device.trmnl_api_key:
                headers["Authorization"] = f"Bearer {device.trmnl_api_key}"

            async with aiohttp.ClientSession() as session:
                async with session.post(
                    device.trmnl_webhook_url,
                    data=dithered_bytes,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status < 400:
                        sent_count += 1
                        _LOGGER.info(
                            "%s: [Scheduler] Sent '%s' to TRMNL for %s",
                            DOMAIN, page.name, device_id,
                        )

                        # Update last_sent
                        async def update_last_sent(dev):
                            dev.trmnl_last_sent = now.isoformat()

                        await storage.async_update_device(device_id, update_last_sent)
                    else:
                        error_text = await resp.text()
                        _LOGGER.error(
                            "%s: [Scheduler] TRMNL webhook failed for %s: %d",
                            DOMAIN, device_id, resp.status,
                        )

        except aiohttp.ClientError as e:
            _LOGGER.error("%s: [Scheduler] Connection error for %s: %s", DOMAIN, device_id, e)
        except Exception as e:
            _LOGGER.exception("%s: [Scheduler] Send failed for %s: %s", DOMAIN, device_id, e)

    if sent_count > 0:
        _LOGGER.debug("%s: [Scheduler] Sent %d updates this cycle", DOMAIN, sent_count)


def async_start_scheduler(hass: HomeAssistant) -> None:
    """Start the internal TRMNL scheduler."""
    global _unsub_interval

    if _unsub_interval is not None:
        return  # Already running

    async def scheduler_callback(now: datetime) -> None:
        await _run_scheduled_sends(hass)

    _unsub_interval = async_track_time_interval(
        hass,
        scheduler_callback,
        SCHEDULER_INTERVAL,
    )

    _LOGGER.info("%s: TRMNL scheduler started (interval: %s)", DOMAIN, SCHEDULER_INTERVAL)


def async_stop_scheduler() -> None:
    """Stop the internal TRMNL scheduler."""
    global _unsub_interval

    if _unsub_interval is not None:
        _unsub_interval()
        _unsub_interval = None
        _LOGGER.info("%s: TRMNL scheduler stopped", DOMAIN)
