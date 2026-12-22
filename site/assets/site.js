(function () {
  const root = document.documentElement;
  const themeToggle = document.getElementById('theme-toggle');
  const langToggle = document.getElementById('lang-toggle');
  const navToggle = document.getElementById('nav-toggle');
  const nav = document.getElementById('site-nav');

  const META = {
    index: {
      zh: {
        title: 'local-agent — 本地优先的开源 RAG + Agent 工作台',
        desc: 'local-agent 是本地优先、运行时无需云 API 的开源 RAG + Agent 工作台。Qwen4 MoE + NVFP4 + Ollama/MLX，FastAPI + React/Ant Design + SQLite/LanceDB。',
      },
      en: {
        title: 'local-agent — Local-first open-source RAG + Agent workbench',
        desc: 'local-agent is a local-first, open-source RAG + Agent workbench that runs without cloud APIs at runtime. Qwen4 MoE + NVFP4 + Ollama/MLX, FastAPI + React/Ant Design + SQLite/LanceDB.',
      },
    },
    stack: {
      zh: {
        title: '技术栈全链路 — local-agent',
        desc: 'local-agent 本地部署技术栈：Qwen4-35B-A3B MoE + NVFP4、Ollama + Apple MLX/Metal、流式 PLE / MTP、KV 量化、看门狗内存保护，以及 FastAPI + React/Ant Design 应用层。',
      },
      en: {
        title: 'Full tech stack — local-agent',
        desc: 'local-agent local deployment stack: Qwen4-35B-A3B MoE + NVFP4, Ollama + Apple MLX/Metal, streaming PLE / MTP, KV quantization, watchdog memory guard, and a FastAPI + React/Ant Design app layer.',
      },
    },
  };

  function applyTheme(theme) {
    root.dataset.theme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'light' ? '#ffffff' : '#101010');
  }

  function applyLang(lang) {
    root.dataset.lang = lang;
    root.lang = lang === 'en' ? 'en' : 'zh-CN';
    const page = document.body.getAttribute('data-page') || 'index';
    const meta = META[page] && META[page][lang];
    if (meta) {
      document.title = meta.title;
      const desc = document.querySelector('meta[name="description"]');
      if (desc) desc.setAttribute('content', meta.desc);
    }
    const labels = lang === 'en'
      ? { open: 'Open navigation', close: 'Close navigation', copy: 'Copy', copied: 'Copied', failed: 'Copy failed' }
      : { open: '打开导航', close: '关闭导航', copy: '复制', copied: '已复制', failed: '复制失败' };
    if (navToggle) navToggle.setAttribute('aria-label', labels.open);
    document.querySelectorAll('.copy-btn').forEach((button) => {
      const span = button.querySelector('.lang-' + lang);
      if (span) span.textContent = labels.copy;
    });
    return labels;
  }

  try {
    applyTheme(root.dataset.theme === 'light' ? 'light' : 'dark');
    applyLang(root.dataset.lang === 'en' ? 'en' : 'zh');
  } catch (e) {}

  if (themeToggle) {
    themeToggle.addEventListener('click', () => {
      const next = root.dataset.theme === 'dark' ? 'light' : 'dark';
      applyTheme(next);
      try { localStorage.setItem('local-agent-site-theme', next); } catch (e) {}
    });
  }

  if (langToggle) {
    langToggle.addEventListener('click', () => {
      const next = root.dataset.lang === 'zh' ? 'en' : 'zh';
      applyLang(next);
      try { localStorage.setItem('local-agent-site-lang', next); } catch (e) {}
    });
  }

  if (navToggle && nav) {
    const setOpen = (open) => {
      nav.classList.toggle('open', open);
      navToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      const zh = root.dataset.lang !== 'en';
      navToggle.setAttribute('aria-label', open ? (zh ? '关闭导航' : 'Close navigation') : (zh ? '打开导航' : 'Open navigation'));
      document.documentElement.classList.toggle('nav-open', open);
    };
    navToggle.addEventListener('click', () => setOpen(!nav.classList.contains('open')));
    nav.addEventListener('click', (event) => {
      if (event.target && event.target.closest('a')) setOpen(false);
    });
    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape') setOpen(false);
    });
  }

  document.querySelectorAll('[data-copy]').forEach((button) => {
    button.addEventListener('click', async () => {
      const card = button.closest('.code-card');
      const code = card && card.querySelector('pre code');
      if (!code) return;
      const lang = root.dataset.lang === 'en' ? 'en' : 'zh';
      const labels = lang === 'en'
        ? { copy: 'Copy', copied: 'Copied', failed: 'Copy failed' }
        : { copy: '复制', copied: '已复制', failed: '复制失败' };
      const label = button.querySelector('.lang-' + lang) || button;
      try {
        await navigator.clipboard.writeText(code.textContent || '');
        label.textContent = labels.copied;
      } catch {
        label.textContent = labels.failed;
      }
      window.setTimeout(() => { label.textContent = labels.copy; }, 1400);
    });
  });
})();
