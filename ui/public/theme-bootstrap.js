(function bootstrapFulminateTheme() {
  "use strict";

  var STORAGE_KEY = "fulminate.theme-preference.v1";
  var ACCENT_STORAGE_KEY = "fulminate.theme-accent.v1";
  var VALID_PREFERENCES = ["system", "light", "dark"];
  var VALID_ACCENTS = ["teal", "cobalt", "graphite"];
  var FALLBACK_PREFERENCE = "dark";
  var FALLBACK_ACCENT = "teal";

  function normalizePreference(value) {
    return VALID_PREFERENCES.indexOf(value) >= 0 ? value : FALLBACK_PREFERENCE;
  }

  function normalizeAccent(value) {
    return VALID_ACCENTS.indexOf(value) >= 0 ? value : FALLBACK_ACCENT;
  }

  function resolvePreference(preference) {
    if (preference === "light" || preference === "dark") return preference;
    try {
      if (typeof window.matchMedia !== "function") return FALLBACK_PREFERENCE;
      return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    } catch (_error) {
      return FALLBACK_PREFERENCE;
    }
  }

  function readPreference() {
    try {
      return normalizePreference(window.localStorage.getItem(STORAGE_KEY));
    } catch (_error) {
      return FALLBACK_PREFERENCE;
    }
  }

  function writePreference(value) {
    var preference = normalizePreference(value);
    try {
      window.localStorage.setItem(STORAGE_KEY, preference);
    } catch (_error) {
      // Storage may be unavailable; the active document can still be themed.
    }
    return preference;
  }

  function readAccent() {
    try {
      return normalizeAccent(window.localStorage.getItem(ACCENT_STORAGE_KEY));
    } catch (_error) {
      return FALLBACK_ACCENT;
    }
  }

  function writeAccent(value) {
    var accent = normalizeAccent(value);
    try {
      window.localStorage.setItem(ACCENT_STORAGE_KEY, accent);
    } catch (_error) {
      // Storage may be unavailable; the active document can still be themed.
    }
    return accent;
  }

  function applyAccent(value) {
    var accent = normalizeAccent(value);
    document.documentElement.dataset.accent = accent;
    return accent;
  }

  function applyPreference(value) {
    var preference = normalizePreference(value);
    var resolved = resolvePreference(preference);
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
    return { preference: preference, resolved: resolved };
  }

  var initialPreference = readPreference();
  var initialState = applyPreference(initialPreference);
  var initialAccent = applyAccent(readAccent());
  window.__FULMINATE_THEME__ = Object.freeze({
    storageKey: STORAGE_KEY,
    accentStorageKey: ACCENT_STORAGE_KEY,
    normalizePreference: normalizePreference,
    resolvePreference: resolvePreference,
    readPreference: readPreference,
    writePreference: writePreference,
    applyPreference: applyPreference,
    normalizeAccent: normalizeAccent,
    readAccent: readAccent,
    writeAccent: writeAccent,
    applyAccent: applyAccent,
    initialPreference: initialState.preference,
    initialResolvedTheme: initialState.resolved,
    initialAccent: initialAccent,
  });

  window.addEventListener("dragover", function (event) {
    var types = event.dataTransfer ? event.dataTransfer.types : null;
    if (types && Array.prototype.indexOf.call(types, "Files") !== -1) {
      event.preventDefault();
    }
  });

  window.addEventListener("drop", function (event) {
    var types = event.dataTransfer ? event.dataTransfer.types : null;
    if (types && Array.prototype.indexOf.call(types, "Files") !== -1) {
      if (!event.target.closest("[data-dropzone], input[type='file']")) {
        event.preventDefault();
      }
    }
  });
})();
