// Coordena animações de entrada e de rolagem com suporte à preferência de movimento reduzido.
// Animações compartilhadas pela página principal e pela página de informações.
// Sem JavaScript ou suporte às APIs, todo o conteúdo continua visível.
(() => {
  if (window.__mentisMovimentoLoaded) return;
  window.__mentisMovimentoLoaded = true;

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  // Encerra o script cedo quando o sistema pede movimento reduzido ou a API de animação não existe.
  if (reducedMotion.matches || !Element.prototype.animate) return;

  const animations = new Set();
  const observers = new Set();
  const pending = new Map();
  const easing = 'cubic-bezier(0.22, 1, 0.36, 1)';

  function reveal(element, { from = 'translateY(28px)', duration = 750, delay = 0, paused = false } = {}) {
    const animation = element.animate([
      { opacity: 0, transform: from },
      { opacity: 1, transform: 'none' },
    ], { duration, delay, easing, fill: 'both' });

    animations.add(animation);
    if (paused) animation.pause();
    // Libera os estilos ao terminar para preservar hover e demais estilos da página.
    animation.onfinish = () => {
      animation.cancel();
      animations.delete(animation);
      pending.delete(element);
    };
    return animation;
  }

  function revealOnScroll(selector, interval = 220) {
    if (!('IntersectionObserver' in window)) return;
    const elements = [...document.querySelectorAll(selector)];
    if (!elements.length) return;

    const observer = new IntersectionObserver(entries => {
      // No desktop, cards da mesma linha entram em sequência. No celular,
      // cada card espera sua própria entrada na tela, sem acumular atrasos.
      const visible = entries.filter(entry => entry.isIntersecting)
        .sort((a, b) => elements.indexOf(a.target) - elements.indexOf(b.target));
      visible.forEach((entry, index) => {
        const animation = pending.get(entry.target);
        if (animation) {
          animation.effect.updateTiming({ delay: index * interval });
          animation.play();
          pending.delete(entry.target);
        }
        // Cada elemento é revelado uma vez e deixa de ser observado.
        observer.unobserve(entry.target);
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -24px 0px' });

    observers.add(observer);
    elements.forEach(element => {
      // Mantém a animação pausada até o elemento entrar na área visível.
      pending.set(element, reveal(element, { paused: true }));
      observer.observe(element);
    });
  }

  // Cancela os efeitos pendentes e devolve a visibilidade original aos elementos.
  function showEverything() {
    observers.forEach(observer => observer.disconnect());
    animations.forEach(animation => animation.cancel());
    observers.clear();
    animations.clear();
    pending.clear();
  }

  try {
    if (document.body.classList.contains('principal-page')) {
      const title = document.querySelector('.hero h1');
      const subtitle = document.querySelector('.hero__subtitle');
      if (title && subtitle) {
        // O mesmo deslocamento e a mesma linha do tempo fazem os dois textos
        // descerem juntos, começando acima do topo da janela.
        const offset = Math.max(80, subtitle.getBoundingClientRect().bottom + 24);
        const options = { from: `translateY(-${offset}px)`, duration: 1000, paused: true };
        const entrance = [reveal(title, options), reveal(subtitle, options)];
        const start = document.timeline.currentTime;
        entrance.forEach(animation => {
          animation.play();
          if (start !== null) animation.startTime = start;
        });
      }
      revealOnScroll('.how .step');
      revealOnScroll('.cta', 120);
    }

    if (document.body.classList.contains('sobre-page')) {
      // O texto surge por blocos, preservando o HTML e a leitura acessível.
      document.querySelectorAll('.sobre-badge, .sobre-hero__titulo, .sobre-hero__texto, .sobre-hero__acoes')
        .forEach((element, index) => reveal(element, { duration: 900, delay: index * 180 }));
      revealOnScroll('.sobre-publicos .sobre-publico');
      revealOnScroll('.sobre-passos .sobre-passo');
      revealOnScroll('.sobre-galeria .sobre-foto', 180);
    }

    if (document.body.classList.contains('materiais-page')) {
      document.querySelectorAll('.mat-badge, .mat-hero__titulo, .mat-hero__texto, .mat-resumo__item')
        .forEach((element, index) => reveal(element, { from: 'translateY(20px)', duration: 650, delay: index * 110 }));
      revealOnScroll('.mat-recentes__lista .mat-recente', 140);
      revealOnScroll('.mat-card', 100);
    }

    if (document.body.classList.contains('privacidade-page')) {
      document.querySelectorAll('.lgpd-badge, .lgpd-hero h1, .lgpd-hero__sub')
        .forEach((element, index) => reveal(element, { from: 'translateY(18px)', duration: 600, delay: index * 100 }));
      revealOnScroll('.lgpd-card', 110);
    }

    const teacherDirectory = document.querySelector('.teacher-directory');
    if (teacherDirectory) {
      const heading = teacherDirectory.querySelector('.directory-heading');
      if (heading) reveal(heading, { from: 'translateY(18px)', duration: 600 });
      revealOnScroll('.teacher-grid > *', 100);
    }

    const loginFormSection = document.querySelector('.register-section');
    const loginBrandSection = document.querySelector('.brand-section');
    if (loginFormSection && loginBrandSection) {
      reveal(loginFormSection, { from: 'translateX(-22px)', duration: 650 });
      reveal(loginBrandSection, { from: 'translateX(22px)', duration: 650, delay: 90 });
    }
  } catch (error) {
    // Uma falha na animação nunca deve deixar o conteúdo invisível.
    showEverything();
  }

  reducedMotion.addEventListener('change', event => {
    if (event.matches) showEverything();
  });
  // Conteúdo alcançado pelo teclado aparece imediatamente, mesmo antes do observer.
  // Mostra o elemento imediatamente se o teclado alcançar um controle ainda oculto.
  document.addEventListener('focusin', event => {
    for (const [element, animation] of pending) {
      if (element.contains(event.target)) {
        animation.cancel();
        animations.delete(animation);
        pending.delete(element);
      }
    }
  });
  window.addEventListener('beforeprint', showEverything);
})();
