"""
Services for the reTerminal Dashboard Designer integration.

Implements:
- reterminal_dashboard.set_page
- reterminal_dashboard.next_page
- reterminal_dashboard.prev_page
- reterminal_dashboard.send_to_trmnl

These operate purely on the stored DeviceConfig state and do not hard-code
any user-specific entities.

Note: YAML generation (FontManager class) was removed - it's now handled
entirely client-side in frontend/js/io/yaml_export.js
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

import aiohttp
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    CONF_DEVICE_ID,
    SERVICE_SET_PAGE,
    SERVICE_NEXT_PAGE,
    SERVICE_PREV_PAGE,
    SERVICE_SEND_TO_TRMNL,
)
from .storage import DashboardStorage

_LOGGER = logging.getLogger(__name__)

# Track registration so we can safely unregister on unload
_REGISTERED = False


def _require_storage(hass: HomeAssistant) -> DashboardStorage:
    storage: DashboardStorage | None = hass.data.get(DOMAIN, {}).get("storage")
    if storage is None:
        raise RuntimeError(f"{DOMAIN}: storage not initialized")
    return storage


async def _handle_set_page(hass: HomeAssistant, call: ServiceCall) -> None:
    storage = _require_storage(hass)
    device_id: str = call.data[CONF_DEVICE_ID]
    page_index: int = call.data["page"]

    _LOGGER.debug("%s: set_page called for device=%s page=%s", DOMAIN, device_id, page_index)

    async def updater(device):
        device.set_page(page_index)

    updated = await storage.async_update_device(device_id, updater)
    if not updated:
        _LOGGER.warning("%s: set_page failed, unknown device_id=%s", DOMAIN, device_id)


async def _handle_next_page(hass: HomeAssistant, call: ServiceCall) -> None:
    storage = _require_storage(hass)
    device_id: str = call.data[CONF_DEVICE_ID]

    _LOGGER.debug("%s: next_page called for device=%s", DOMAIN, device_id)

    async def updater(device):
        device.next_page()

    updated = await storage.async_update_device(device_id, updater)
    if not updated:
        _LOGGER.warning("%s: next_page failed, unknown device_id=%s", DOMAIN, device_id)


async def _handle_prev_page(hass: HomeAssistant, call: ServiceCall) -> None:
    storage = _require_storage(hass)
    device_id: str = call.data[CONF_DEVICE_ID]

    _LOGGER.debug("%s: prev_page called for device=%s", DOMAIN, device_id)

    async def updater(device):
        device.prev_page()

    updated = await storage.async_update_device(device_id, updater)
    if not updated:
        _LOGGER.warning("%s: prev_page failed, unknown device_id=%s", DOMAIN, device_id)


def _is_schedule_due(device, now: datetime) -> bool:
    """Check if device schedule is due for sending.

    Returns True if:
    - Schedule is enabled AND
    - Either never sent before OR interval has elapsed since last send
    """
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


async def _handle_send_to_trmnl(hass: HomeAssistant, call: ServiceCall) -> None:
    """Send rendered pages to configured TRMNL webhooks.

    Behavior depends on parameters:
    - force=True: Send immediately, ignoring schedule (for manual "Send Now")
    - force=False (default): Only send if schedule interval has elapsed

    Optional service data:
    - device_id: Only process this specific device (default: all devices)
    - force: Bypass schedule check and send immediately (default: False)
    """
    from .renderer import render_page
    from .dithering import process_image

    storage = _require_storage(hass)
    target_device_id: Optional[str] = call.data.get(CONF_DEVICE_ID)
    force_send: bool = call.data.get("force", False)

    if storage._state is None:
        await storage.async_load()

    devices_to_process = []
    if target_device_id:
        device = storage.get_device(target_device_id)
        if device:
            devices_to_process.append((target_device_id, device))
        else:
            _LOGGER.warning("%s: send_to_trmnl - device not found: %s", DOMAIN, target_device_id)
            return
    else:
        devices_to_process = list(storage.state.devices.items())

    now = datetime.now(timezone.utc)
    sent_count = 0
    skip_count = 0
    not_due_count = 0

    for device_id, device in devices_to_process:
        # Check if TRMNL is configured
        if not device.trmnl_enabled:
            _LOGGER.debug("%s: TRMNL not enabled for device %s, skipping", DOMAIN, device_id)
            skip_count += 1
            continue

        if not device.trmnl_webhook_url:
            _LOGGER.debug("%s: No webhook URL for device %s, skipping", DOMAIN, device_id)
            skip_count += 1
            continue

        # Check schedule timing (unless force=True)
        if not force_send:
            if not _is_schedule_due(device, now):
                _LOGGER.debug(
                    "%s: Schedule not due for device %s (interval: %d min, last: %s)",
                    DOMAIN, device_id, device.trmnl_schedule_interval, device.trmnl_last_sent,
                )
                not_due_count += 1
                continue

        # Get current page
        page_index = device.current_page
        if page_index < 0 or page_index >= len(device.pages):
            page_index = 0

        if not device.pages:
            _LOGGER.warning("%s: No pages for device %s, skipping", DOMAIN, device_id)
            skip_count += 1
            continue

        page = device.pages[page_index]

        try:
            # Render the page to PNG
            png_bytes = render_page(hass, device, page)

            # Apply dithering
            dithered_bytes = process_image(
                image_bytes=png_bytes,
                method=device.trmnl_dithering_method,
                palette=device.trmnl_palette,
                black_level=device.trmnl_black_level,
                white_level=device.trmnl_white_level,
                invert=device.trmnl_invert,
                output_format="png",
            )

            # Send to TRMNL webhook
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
                    if resp.status >= 400:
                        error_text = await resp.text()
                        _LOGGER.error(
                            "%s: TRMNL webhook failed for %s: %d - %s",
                            DOMAIN, device_id, resp.status, error_text[:200],
                        )
                    else:
                        sent_count += 1
                        _LOGGER.info(
                            "%s: Sent page '%s' to TRMNL for device %s (status: %d)",
                            DOMAIN, page.name, device_id, resp.status,
                        )

                        # Update last_sent timestamp on success
                        async def update_last_sent(dev):
                            dev.trmnl_last_sent = now.isoformat()

                        await storage.async_update_device(device_id, update_last_sent)

        except aiohttp.ClientError as e:
            _LOGGER.error("%s: TRMNL connection error for %s: %s", DOMAIN, device_id, e)
        except Exception as e:
            _LOGGER.exception("%s: TRMNL send failed for %s: %s", DOMAIN, device_id, e)

    _LOGGER.info(
        "%s: send_to_trmnl complete - sent: %d, skipped: %d, not_due: %d",
        DOMAIN, sent_count, skip_count, not_due_count,
    )


def async_register_services(hass: HomeAssistant, storage: DashboardStorage) -> None:
    """Register integration services (idempotent)."""
    global _REGISTERED

    if _REGISTERED:
        return

    # Basic schema reused by all services
    base_schema = vol.Schema(
        {
            vol.Required(CONF_DEVICE_ID): cv.string,
        }
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_PAGE,
        lambda call: hass.async_create_task(_handle_set_page(hass, call)),
        schema=base_schema.extend({vol.Required("page"): cv.positive_int}),
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_NEXT_PAGE,
        lambda call: hass.async_create_task(_handle_next_page(hass, call)),
        schema=base_schema,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PREV_PAGE,
        lambda call: hass.async_create_task(_handle_prev_page(hass, call)),
        schema=base_schema,
    )

    # TRMNL service - checks schedule per-device, sends only when due
    trmnl_schema = vol.Schema(
        {
            vol.Optional(CONF_DEVICE_ID): cv.string,
            vol.Optional("force", default=False): cv.boolean,
        }
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_TO_TRMNL,
        lambda call: hass.async_create_task(_handle_send_to_trmnl(hass, call)),
        schema=trmnl_schema,
    )

    _REGISTERED = True
    _LOGGER.debug("%s: services registered", DOMAIN)


def async_unregister_services(hass: HomeAssistant) -> None:
    """Unregister integration services if they were registered."""
    global _REGISTERED

    if not _REGISTERED:
        return

    for service in (SERVICE_SET_PAGE, SERVICE_NEXT_PAGE, SERVICE_PREV_PAGE, SERVICE_SEND_TO_TRMNL):
        if hass.services.has_service(DOMAIN, service):
            hass.services.async_remove(DOMAIN, service)

    _REGISTERED = False
    _LOGGER.debug("%s: services unregistered", DOMAIN)
