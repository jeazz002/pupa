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

// This control only changes the illustrated lesson.
const durationSlider = document.getElementById('demo-duration');
durationSlider?.addEventListener('input', () => {
  const minutes = durationSlider.valueAsNumber;
  const wholeHours = minutes % 60 === 0;
  document.getElementById('demo-minutes').textContent = String(wholeHours ? minutes / 60 : minutes);
  document.getElementById('demo-unit').textContent = wholeHours ? 'ч' : 'мин';
  durationSlider.setAttribute('aria-valuetext', minutes + ' минут');
  const end = 16 * 60 + minutes;
  document.getElementById('demo-time').textContent =
    '16:00 — ' + Math.floor(end / 60) + ':' + String(end % 60).padStart(2, '0');
  document.querySelector('.dial-progress').style.strokeDasharray = (597 * minutes / 240) + ' 597';
});

const headline = document.getElementById('hero-title');
if (headline) {
  let clearLight;
  const illuminate = event => {
    for (const line of headline.querySelectorAll('.hero-line > span')) {
      const rect = line.getBoundingClientRect();
      line.style.setProperty('--light-x', (event.clientX - rect.left) + 'px');
      line.style.setProperty('--light-y', (event.clientY - rect.top) + 'px');
    }
    headline.dataset.lit = '';
  };
  headline.addEventListener('pointermove', event => {
    if (event.pointerType === 'mouse' && !matchMedia('(prefers-reduced-motion: reduce)').matches) illuminate(event);
  });
  headline.addEventListener('pointerdown', event => {
    clearTimeout(clearLight);
    illuminate(event);
    clearLight = setTimeout(() => delete headline.dataset.lit, 800);
  });
  for (const type of ['pointerleave', 'pointercancel']) {
    headline.addEventListener(type, () => delete headline.dataset.lit);
  }
}

const turn = document.querySelector('.hero-turn');
if (turn) {
  let drag = null;
  let angle = 0;
  let suppressClick = false;
  function showBack(back) {
    turn.setAttribute('aria-pressed', String(back));
    turn.setAttribute('aria-label', back
      ? 'Тут можно переспросить. Вернуть заголовок'
      : 'Больше внимания. Каждому ученику. Показать оборот');
  }
  turn.addEventListener('click', event => {
    if (!suppressClick || event.detail === 0) {
      angle += 180;
      turn.style.setProperty('--turn', angle + 'deg');
      showBack(turn.getAttribute('aria-pressed') !== 'true');
    }
    suppressClick = false;
  });
  turn.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0) return;
    suppressClick = false;
    drag = {id: event.pointerId, x: event.clientX, back: turn.getAttribute('aria-pressed') === 'true'};
    turn.setPointerCapture(event.pointerId);
  });
  turn.addEventListener('pointermove', event => {
    if (drag?.id !== event.pointerId) return;
    const dx = event.clientX - drag.x;
    if (Math.abs(dx) < 6 && !turn.hasAttribute('data-dragging')) return;
    turn.dataset.dragging = '';
    const fraction = Math.min(1, Math.abs(dx) / Math.min(220, turn.clientWidth * .6));
    turn.style.setProperty('--turn', (angle + Math.sign(dx) * fraction * 180) + 'deg');
  });
  function finish(event) {
    if (drag?.id !== event.pointerId) return;
    const dx = event.clientX - drag.x;
    suppressClick = turn.hasAttribute('data-dragging') || Math.abs(dx) >= 6;
    if (event.type === 'pointerup' && Math.abs(dx) >= 36) {
      // Settle on the equivalent angle nearest the dragged side.
      angle += Math.sign(dx) * 180;
      turn.style.setProperty('--turn', angle + 'deg');
      showBack(!drag.back);
    } else {
      turn.style.setProperty('--turn', angle + 'deg');
    }
    delete turn.dataset.dragging;
    drag = null;
  }
  turn.addEventListener('pointerup', finish);
  turn.addEventListener('pointercancel', finish);
  turn.addEventListener('lostpointercapture', finish);
}
