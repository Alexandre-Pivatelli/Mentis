// Gestão de consentimento de cookies (LGPD — opt-in para cookies não essenciais).
(() => {
  const STORAGE_KEY = 'mentis_lgpd_cookies_v1';

  const banner = document.getElementById('cookieBanner');
  const modal = document.getElementById('cookieModal');
  const optAnalytics = document.getElementById('cookieOptAnalytics');
  const optPersonalization = document.getElementById('cookieOptPersonalization');

  if (!banner || !modal) return;

  function loadPrefs() {
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function savePrefs(prefs) {
    const payload = {
      necessary: true,
      analytics: Boolean(prefs.analytics),
      personalization: Boolean(prefs.personalization),
      updatedAt: new Date().toISOString(),
    };
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // Ignora erro de armazenamento privado.
    }
    banner.hidden = true;
    modal.hidden = true;
    document.dispatchEvent(new CustomEvent('mentis:cookies-updated', { detail: payload }));
  }

  function openModal() {
    const current = loadPrefs() || { analytics: false, personalization: false };
    if (optAnalytics) optAnalytics.checked = Boolean(current.analytics);
    if (optPersonalization) optPersonalization.checked = Boolean(current.personalization);
    modal.hidden = false;
  }

  function closeModal() {
    modal.hidden = true;
  }

  if (!loadPrefs()) {
    banner.hidden = false;
  }

  document.getElementById('cookieAcceptAll')?.addEventListener('click', () => {
    savePrefs({ analytics: true, personalization: true });
  });

  document.getElementById('cookieRejectAll')?.addEventListener('click', () => {
    savePrefs({ analytics: false, personalization: false });
  });

  document.getElementById('cookieOpenPrefs')?.addEventListener('click', openModal);

  document.getElementById('cookieModalReject')?.addEventListener('click', () => {
    savePrefs({ analytics: false, personalization: false });
  });

  document.getElementById('cookieModalSave')?.addEventListener('click', () => {
    savePrefs({
      analytics: optAnalytics ? optAnalytics.checked : false,
      personalization: optPersonalization ? optPersonalization.checked : false,
    });
  });

  document.querySelectorAll('[data-open-cookie-modal]').forEach(btn => {
    btn.addEventListener('click', openModal);
  });

  document.querySelectorAll('[data-close-cookie-modal]').forEach(el => {
    el.addEventListener('click', closeModal);
  });

  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !modal.hidden) closeModal();
  });
})();
