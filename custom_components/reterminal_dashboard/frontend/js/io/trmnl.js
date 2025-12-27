/**
 * TRMNL Integration Module
 *
 * Provides functionality to:
 * - Configure TRMNL webhook settings
 * - Preview dithered images
 * - Send rendered layouts to TRMNL devices
 */

const TRMNL_API_BASE = '/api/reterminal_dashboard/trmnl'

/**
 * Send current layout to TRMNL webhook
 * @param {string} layoutId - Optional layout ID (uses default if not provided)
 * @param {number} pageIndex - Optional page index (uses current page if not provided)
 * @returns {Promise<Object>} Response from the API
 */
async function sendToTrmnl(layoutId = null, pageIndex = null) {
  const payload = {}
  if (layoutId) payload.layout_id = layoutId
  if (pageIndex !== null) payload.page_index = pageIndex

  const response = await fetch(`${TRMNL_API_BASE}/send`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  })

  const data = await response.json()

  if (!response.ok) {
    throw new Error(data.message || data.error || 'Failed to send to TRMNL')
  }

  return data
}

/**
 * Get preview URL for dithered image
 * @param {string} layoutId - Optional layout ID
 * @param {number} pageIndex - Optional page index
 * @returns {string} URL to fetch preview image
 */
function getTrmnlPreviewUrl(layoutId = null, pageIndex = null) {
  const params = new URLSearchParams()
  if (layoutId) params.set('layout_id', layoutId)
  if (pageIndex !== null) params.set('page_index', pageIndex)

  const queryString = params.toString()
  return `${TRMNL_API_BASE}/preview${queryString ? '?' + queryString : ''}`
}

/**
 * Initialize TRMNL settings in the Device Settings modal
 */
function initTrmnlSettings() {
  // Get DOM elements
  const enabledCheckbox = document.getElementById('trmnlEnabled')
  const webhookInput = document.getElementById('trmnlWebhookUrl')
  const apiKeyInput = document.getElementById('trmnlApiKey')
  const methodSelect = document.getElementById('trmnlDitheringMethod')
  const paletteSelect = document.getElementById('trmnlPalette')
  const blackLevelInput = document.getElementById('trmnlBlackLevel')
  const whiteLevelInput = document.getElementById('trmnlWhiteLevel')
  const invertCheckbox = document.getElementById('trmnlInvert')
  const settingsContainer = document.getElementById('trmnlSettingsContainer')
  const sendBtn = document.getElementById('trmnlSendBtn')
  const previewBtn = document.getElementById('trmnlPreviewBtn')

  // Schedule elements
  const scheduleEnabledCheckbox = document.getElementById(
    'trmnlScheduleEnabled'
  )
  const scheduleSettingsContainer = document.getElementById(
    'trmnlScheduleSettings'
  )
  const scheduleIntervalSelect = document.getElementById(
    'trmnlScheduleInterval'
  )
  const lastSentDisplay = document.getElementById('trmnlLastSent')

  if (!enabledCheckbox) {
    console.log('[TRMNL] Settings elements not found in DOM')
    return
  }

  // Helper to update setting and save
  const updateSetting = (key, value) => {
    if (!AppState.settings) AppState.settings = {}
    AppState.settings[key] = value
    console.log(`[TRMNL] Updated ${key}:`, value)
    emit(EVENTS.STATE_CHANGED)

    // Debounced save to backend
    if (window._trmnlSaveTimer) clearTimeout(window._trmnlSaveTimer)
    window._trmnlSaveTimer = setTimeout(async () => {
      if (typeof saveLayoutToBackend === 'function') {
        try {
          await saveLayoutToBackend()
          console.log('[TRMNL] Settings saved to backend')
        } catch (err) {
          console.warn('[TRMNL] Failed to save settings:', err)
        }
      }
    }, 1000)
  }

  // Toggle settings visibility based on enabled state
  const updateVisibility = () => {
    if (settingsContainer) {
      settingsContainer.style.display = enabledCheckbox.checked
        ? 'block'
        : 'none'
    }
  }

  // Toggle schedule settings visibility
  const updateScheduleVisibility = () => {
    if (scheduleSettingsContainer) {
      scheduleSettingsContainer.style.display = scheduleEnabledCheckbox?.checked
        ? 'block'
        : 'none'
    }
  }

  // Format last sent timestamp for display
  const formatLastSent = (isoString) => {
    if (!isoString) return ''
    try {
      const date = new Date(isoString)
      const now = new Date()
      const diffMs = now - date
      const diffMins = Math.floor(diffMs / 60000)

      if (diffMins < 1) return 'Last sent: Just now'
      if (diffMins < 60)
        return `Last sent: ${diffMins} minute${diffMins === 1 ? '' : 's'} ago`
      const diffHours = Math.floor(diffMins / 60)
      if (diffHours < 24)
        return `Last sent: ${diffHours} hour${diffHours === 1 ? '' : 's'} ago`
      return `Last sent: ${date.toLocaleDateString()} ${date.toLocaleTimeString()}`
    } catch {
      return ''
    }
  }

  // Populate from current settings
  const populateFromState = () => {
    const s = AppState.settings || {}

    if (enabledCheckbox) enabledCheckbox.checked = !!s.trmnl_enabled
    if (webhookInput) webhookInput.value = s.trmnl_webhook_url || ''
    if (apiKeyInput) apiKeyInput.value = s.trmnl_api_key || ''
    if (methodSelect)
      methodSelect.value = s.trmnl_dithering_method || 'floyd-steinberg'
    if (paletteSelect) paletteSelect.value = s.trmnl_palette || 'gray-4'
    if (blackLevelInput) blackLevelInput.value = s.trmnl_black_level ?? 0
    if (whiteLevelInput) whiteLevelInput.value = s.trmnl_white_level ?? 100
    if (invertCheckbox) invertCheckbox.checked = !!s.trmnl_invert

    // Schedule settings
    if (scheduleEnabledCheckbox)
      scheduleEnabledCheckbox.checked = !!s.trmnl_schedule_enabled
    if (scheduleIntervalSelect)
      scheduleIntervalSelect.value = s.trmnl_schedule_interval || '5'
    if (lastSentDisplay)
      lastSentDisplay.textContent = formatLastSent(s.trmnl_last_sent)

    updateVisibility()
    updateScheduleVisibility()
  }

  // Event listeners
  if (enabledCheckbox) {
    enabledCheckbox.addEventListener('change', () => {
      updateSetting('trmnl_enabled', enabledCheckbox.checked)
      updateVisibility()
    })
  }

  if (webhookInput) {
    webhookInput.addEventListener('input', () => {
      updateSetting('trmnl_webhook_url', webhookInput.value.trim() || null)
    })
  }

  if (apiKeyInput) {
    apiKeyInput.addEventListener('input', () => {
      updateSetting('trmnl_api_key', apiKeyInput.value.trim() || null)
    })
  }

  if (methodSelect) {
    methodSelect.addEventListener('change', () => {
      updateSetting('trmnl_dithering_method', methodSelect.value)
    })
  }

  if (paletteSelect) {
    paletteSelect.addEventListener('change', () => {
      updateSetting('trmnl_palette', paletteSelect.value)
    })
  }

  if (blackLevelInput) {
    blackLevelInput.addEventListener('input', () => {
      const val = Math.max(
        0,
        Math.min(100, parseInt(blackLevelInput.value) || 0)
      )
      updateSetting('trmnl_black_level', val)
    })
  }

  if (whiteLevelInput) {
    whiteLevelInput.addEventListener('input', () => {
      const val = Math.max(
        0,
        Math.min(100, parseInt(whiteLevelInput.value) || 100)
      )
      updateSetting('trmnl_white_level', val)
    })
  }

  if (invertCheckbox) {
    invertCheckbox.addEventListener('change', () => {
      updateSetting('trmnl_invert', invertCheckbox.checked)
    })
  }

  // Schedule settings
  if (scheduleEnabledCheckbox) {
    scheduleEnabledCheckbox.addEventListener('change', () => {
      updateSetting('trmnl_schedule_enabled', scheduleEnabledCheckbox.checked)
      updateScheduleVisibility()
    })
  }

  if (scheduleIntervalSelect) {
    scheduleIntervalSelect.addEventListener('change', () => {
      updateSetting(
        'trmnl_schedule_interval',
        parseInt(scheduleIntervalSelect.value) || 5
      )
    })
  }

  // Send button
  if (sendBtn) {
    sendBtn.addEventListener('click', async () => {
      sendBtn.disabled = true
      sendBtn.textContent = 'Sending...'

      try {
        const result = await sendToTrmnl()
        showToast(`Sent to TRMNL: ${result.page_name}`, 'success')
      } catch (err) {
        showToast(`TRMNL Error: ${err.message}`, 'error')
      } finally {
        sendBtn.disabled = false
        sendBtn.textContent = 'Send to TRMNL'
      }
    })
  }

  // Preview button
  if (previewBtn) {
    previewBtn.addEventListener('click', () => {
      const url = getTrmnlPreviewUrl()
      window.open(url, '_blank', 'width=820,height=520')
    })
  }

  // Listen for settings modal open to populate values
  const modal = document.getElementById('deviceSettingsModal')
  if (modal) {
    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => {
        if (
          mutation.attributeName === 'class' ||
          mutation.attributeName === 'style'
        ) {
          if (
            !modal.classList.contains('hidden') &&
            modal.style.display !== 'none'
          ) {
            populateFromState()
          }
        }
      })
    })
    observer.observe(modal, { attributes: true })
  }

  console.log('[TRMNL] Settings initialized')
}

/**
 * Add "Send to TRMNL" button to header
 */
function initTrmnlHeaderButton() {
  const headerActions = document.querySelector(
    '.main-header-actions.desktop-only'
  )
  if (!headerActions) return

  // Check if button already exists
  if (document.getElementById('trmnlHeaderSendBtn')) return

  const btn = document.createElement('button')
  btn.id = 'trmnlHeaderSendBtn'
  btn.className = 'btn btn-secondary'
  btn.innerHTML = '📡 Send to TRMNL'
  btn.title = 'Send current page to TRMNL device'
  btn.style.cssText = 'background: var(--accent); color: white;'

  btn.addEventListener('click', async () => {
    // Check if TRMNL is configured
    const s = AppState.settings || {}
    if (!s.trmnl_enabled) {
      showToast('TRMNL not enabled. Configure in Device Settings.', 'warning')
      return
    }
    if (!s.trmnl_webhook_url) {
      showToast('TRMNL webhook URL not configured.', 'warning')
      return
    }

    btn.disabled = true
    btn.innerHTML = '⏳ Sending...'

    try {
      const result = await sendToTrmnl()
      showToast(`Sent "${result.page_name}" to TRMNL!`, 'success')
    } catch (err) {
      showToast(`TRMNL Error: ${err.message}`, 'error')
    } finally {
      btn.disabled = false
      btn.innerHTML = '📡 Send to TRMNL'
    }
  })

  // Insert before the Device Settings button
  const deviceSettingsBtn = document.getElementById('deviceSettingsBtn')
  if (deviceSettingsBtn) {
    headerActions.insertBefore(btn, deviceSettingsBtn)
  } else {
    headerActions.appendChild(btn)
  }

  console.log('[TRMNL] Header button added')
}

// Export for use in other modules
window.sendToTrmnl = sendToTrmnl
window.getTrmnlPreviewUrl = getTrmnlPreviewUrl
window.initTrmnlSettings = initTrmnlSettings
window.initTrmnlHeaderButton = initTrmnlHeaderButton
