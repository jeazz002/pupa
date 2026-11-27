'use strict';

// This layer never reads credentials, intercepts navigation, or controls access.
(() => {
  if (!window.matchMedia || !Element.prototype.animate || !window.MutationObserver) return;
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const pointer = window.matchMedia('(hover: hover) and (pointer: fine)');
  const screens = [...document.querySelectorAll('main')];
  const stage = document.querySelector('.preview-stage');
  const preview = stage?.querySelector('.study-preview');
  let activeScreen = screens.find(screen => !screen.hidden);
  let viewAnimation = null;
  let formAnimation = null;
  let tiltAnimation = null;
  let viewFrame = 0;
  let pointerFrame = 0;
  let targetTilt = '';
  const ease = 'cubic-bezier(.16,1,.3,1)';

  const observeViews = new MutationObserver(() => {
    cancelAnimationFrame(viewFrame);
    viewFrame = requestAnimationFrame(() => {
      const visible = screens.find(screen => !screen.hidden);
      if (!visible || visible === activeScreen) return;
      activeScreen = visible;
      viewAnimation?.cancel();
      if (reduced.matches) return;
      const surface = visible.querySelector('.auth-card, .verification-card, .account-heading');
      if (!surface) return;
      viewAnimation = surface.animate([
        {opacity: .25, transform: 'translate3d(0, 14px, 0)'},
        {opacity: 1, transform: 'translate3d(0, 0, 0)'},
      ], {duration: 420, easing: ease});
    });
  });
  screens.forEach(screen => observeViews.observe(screen, {attributes: true, attributeFilter: ['hidden']}));

  const registration = document.getElementById('registration-fields');
  const heading = document.querySelector('.form-heading');
  if (registration && heading) {
    const observeForm = new MutationObserver(() => {
      formAnimation?.cancel();
      if (reduced.matches) return;
      formAnimation = heading.animate([
        {opacity: .4, transform: 'translate3d(0, 5px, 0)'},
        {opacity: 1, transform: 'translate3d(0, 0, 0)'},
      ], {duration: 260, easing: ease});
    });
    observeForm.observe(registration, {attributes: true, attributeFilter: ['hidden']});
  }

  const resetTilt = () => {
    cancelAnimationFrame(pointerFrame);
    pointerFrame = 0;
    targetTilt = '';
    const from = preview ? getComputedStyle(preview).transform : 'none';
    tiltAnimation?.cancel();
    if (!preview || reduced.matches || document.hidden) return;
    tiltAnimation = preview.animate([
      {transform: from}, {transform: 'rotateX(0deg) rotateY(0deg)'},
    ], {duration: 550, easing: ease});
  };

  if (stage && preview) {
    stage.addEventListener('pointermove', event => {
      if (reduced.matches || !pointer.matches || event.pointerType !== 'mouse') return;
      const rect = stage.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      const x = Math.max(-.5, Math.min(.5, (event.clientX - rect.left) / rect.width - .5));
      const y = Math.max(-.5, Math.min(.5, (event.clientY - rect.top) / rect.height - .5));
      targetTilt = `rotateX(${-y * 5}deg) rotateY(${x * 6}deg)`;
      if (pointerFrame) return;
      pointerFrame = requestAnimationFrame(() => {
        pointerFrame = 0;
        if (reduced.matches || !targetTilt) return;
        const from = getComputedStyle(preview).transform;
        tiltAnimation?.cancel();
        tiltAnimation = preview.animate([
          {transform: from}, {transform: targetTilt},
        ], {duration: 320, easing: ease, fill: 'forwards'});
      });
    });
    stage.addEventListener('pointerleave', resetTilt);
    stage.addEventListener('pointercancel', resetTilt);
  }

  reduced.addEventListener('change', () => {
    if (!reduced.matches) return;
    cancelAnimationFrame(viewFrame);
    cancelAnimationFrame(pointerFrame);
    pointerFrame = 0;
    targetTilt = '';
    viewAnimation?.cancel();
    formAnimation?.cancel();
    tiltAnimation?.cancel();
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) resetTilt();
  });
})();
