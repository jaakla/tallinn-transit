/* Optional PostHog RUM for the public GitHub Pages app. The app does not depend on it. */
(() => {
  'use strict';
  if (window.omsAnalytics) return;
  const token = 'phc_xD88zcSqjcjF2znkMUib6vjghN4CmLpn7CJz3kScQKNz';
  const host = 'https://a.trigonaut.ai';
  const prefix = '/tallinn-transit/';
  const site = 'tallinn-transit';
  const script = document.currentScript;
  const release = script?.dataset.release || 'unversioned';
  const once = new Set();
  const events = new Set(['app_ready', 'map_ready', 'planner_ready', 'route_search_completed', 'feature_used']);
  const fields = new Set(['duration_ms', 'result_count', 'status', 'arrive_by', 'mode', 'feature', 'initial']);
  const enums = new Set(['success', 'error', 'no_results', 'all', 'bus', 'tram', 'train', 'journey', 'routes', 'stops', 'sources']);
  function permitted() {
    try {
      return location.protocol === 'https:' && location.hostname === 'jaakla.github.io'
        && (location.pathname + '/').startsWith(prefix)
        && navigator.onLine !== false && !navigator.webdriver
        && !/bot|crawler|spider|headless|playwright|lighthouse/i.test(navigator.userAgent)
        && navigator.doNotTrack !== '1' && !navigator.globalPrivacyControl
        && localStorage.getItem('tallinn-mode') !== 'offline';
    } catch { return false; }
  }
  function safeURL(value, external = false) {
    try {
      if (!value) return '';
      const url = new URL(value, location.href);
      if (!/^https?:$/.test(url.protocol)) return '';
      // Referring domain is enough for attribution; paths may contain user input.
      return external ? url.origin + '/' : url.origin + url.pathname;
    } catch { return ''; }
  }
  function cleanProperties(properties) {
    const clean = {};
    for (const [key, value] of Object.entries(properties || {})) {
      if (!fields.has(key)) continue;
      if (typeof value === 'number' && Number.isFinite(value) && value >= 0) clean[key] = Math.round(value * 100) / 100;
      else if (typeof value === 'boolean') clean[key] = value;
      else if (typeof value === 'string' && enums.has(value)) clean[key] = value;
    }
    return clean;
  }
  function beforeSend(event) {
    if (!permitted() || !event || !new Set(['$pageview', '$pageleave', '$web_vitals', ...events]).has(event.event)) return null;
    const properties = event.properties || {}, clean = cleanProperties(properties);
    const technical = /^(?:token|distinct_id|\$(?:device_id|session_id|window_id|lib|lib_version|browser|browser_version|browser_language|os|os_version|device_type|screen_width|screen_height|viewport_width|viewport_height|is_identified|time|referring_domain|session_entry_host|session_entry_pathname|web_vitals_[A-Z]+_value|web_vitals_pageview_id|pageview_id))$/;
    for (const [key, value] of Object.entries(properties)) {
      if (technical.test(key) && ['string', 'number', 'boolean'].includes(typeof value)) clean[key] = value;
    }
    clean.$current_url = safeURL(properties.$current_url || location.href) || safeURL(location.href);
    clean.$host = location.host;
    clean.$pathname = new URL(clean.$current_url).pathname;
    for (const key of ['$referrer', '$initial_referrer', '$session_entry_referrer']) {
      if (properties[key]) clean[key] = safeURL(properties[key], true);
    }
    if (properties.$session_entry_url) clean.$session_entry_url = safeURL(properties.$session_entry_url);
    clean.site = site; clean.environment = 'production'; clean.release = release;
    clean.$process_person_profile = false;
    return { ...event, properties: clean };
  }
  function track(name, properties = {}, onlyOnce = false) {
    try {
      if (!permitted() || !events.has(name) || (onlyOnce && once.has(name))) return;
      if (onlyOnce) once.add(name);
      window.posthog?.capture(name, cleanProperties(properties));
    } catch { /* Analytics must never interrupt a rider flow or calculation. */ }
  }
  window.omsAnalytics = { track, once: (name, properties) => track(name, properties, true), site };
  if (!permitted()) return;

  // Minimal version of PostHog's documented async snippet: queue until SDK loads.
  const posthog = window.posthog = window.posthog || [];
  if (!posthog.__SV) {
    posthog._i = [];
    posthog.init = (key, config) => posthog._i.push([key, config, 'posthog']);
    for (const method of ['capture', 'register']) posthog[method] = (...args) => posthog.push([method, ...args]);
    posthog.__SV = 1;
    const sdk = document.createElement('script');
    sdk.async = true; sdk.crossOrigin = 'anonymous';
    sdk.src = `${host}/static/array.js`;
    sdk.onerror = () => { posthog.length = 0; posthog.capture = () => {}; };
    document.head.append(sdk);
  }
  posthog.init(token, {
    api_host: host, ui_host: 'https://eu.posthog.com', defaults: '2026-08-30',
    autocapture: false, capture_pageview: false, capture_pageleave: true,
    capture_performance: { web_vitals: true, network_timing: false },
    disable_session_recording: true, disable_surveys: true,
    capture_heatmaps: false, capture_dead_clicks: false, capture_exceptions: false,
    enable_recording_console_log: false, rageclick: false, person_profiles: 'never',
    persistence: 'localStorage', cross_subdomain_cookie: false, disableDeviceModel: true,
    save_campaign_params: false, advanced_disable_flags: true, remote_config_refresh_interval_ms: 0,
    before_send: beforeSend,
  });
  posthog.register({ site, environment: 'production', release });
  posthog.capture('$pageview', { $current_url: safeURL(location.href), $referrer: safeURL(document.referrer, true) });

  document.addEventListener('click', event => {
    const tab = event.target.closest?.('[role="tab"]');
    const feature = { Teekond: 'journey', Liinid: 'routes', Peatused: 'stops', Info: 'sources' }[tab?.textContent.trim()];
    if (feature) track('feature_used', { feature });
  });
})();
