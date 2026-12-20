(() => {
  if ('serviceWorker' in navigator && window.isSecureContext) {
    navigator.serviceWorker.register('/service-worker.js').catch(() => {});
  }
  for (const a of document.querySelectorAll('.nav a')) {
    if (location.pathname === a.pathname ||
        (a.pathname !== '/' && location.pathname.startsWith(a.pathname))) {
      a.setAttribute('aria-current', 'page');
    }
  }
  const kind = document.getElementById('id_kind');
  const job = document.getElementById('id_job');
  if (kind && job) {
    const sync = () => {
      job.disabled = kind.value !== 'job';
      job.required = kind.value === 'job';
    };
    kind.addEventListener('change', sync);
    sync();
  }
})();
