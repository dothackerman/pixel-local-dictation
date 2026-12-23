'use strict';

const form = document.querySelector('form');
const slots = [...document.querySelectorAll('fieldset')];
const text = document.getElementById('text');
let current = 0;
let offered = '';
let sending = false;

function play(audio) {
  for (const other of document.querySelectorAll('audio')) {
    other.pause();
  }
  audio.load();
  audio.play();
}

function choose(radio) {
  const mark = document.getElementById(radio.name.replace('slot', 'mark'));
  radio.checked = true;
  mark.dataset.text = radio.dataset.text;
  mark.textContent = radio.dataset.text || '∅';
}

function shownText() {
  const parts = [...document.querySelector('.transcript').children];
  return parts.map((part) => part.dataset.text ?? part.textContent).filter(Boolean).join(' ');
}

function go(number) {
  current = (number + slots.length) % slots.length;
  slots[current].querySelector('input:checked').focus();
  play(slots[current].querySelector('audio'));
}

if (form) {
  form.addEventListener('change', (event) => {
    if (event.target.type === 'radio') {
      choose(event.target);
    }
  });
  form.addEventListener('focusin', (event) => {
    const slot = slots.indexOf(event.target.closest('fieldset'));
    if (slot >= 0) {
      current = slot;
    }
  });
  text.addEventListener('blur', () => {
    if (text.value === offered) {
      text.value = '';
    }
  });
  countActiveTime();
  window.addEventListener('beforeunload', (event) => {
    if (!sending && text.value.trim()) {
      event.preventDefault();
    }
  });
}

function countActiveTime() {
  const idleAfter = 60000;
  const key = 'active ' + location.pathname;
  const field = form.elements.active;
  let total = Number(sessionStorage.getItem(key) ?? field.value);
  let counted = performance.now();
  let used = counted;
  let hidden = document.visibilityState === 'hidden';
  const count = () => {
    const now = performance.now();
    if (!hidden) {
      total += Math.max(0, Math.min(now, used + idleAfter) - counted) / 1000;
    }
    counted = now;
    if (!sending) {
      sessionStorage.setItem(key, total);
    }
  };
  for (const type of ['keydown', 'pointerdown', 'pointermove', 'wheel']) {
    document.addEventListener(type, () => {
      count();
      used = performance.now();
    }, true);
  }
  document.addEventListener('visibilitychange', () => {
    count();
    hidden = document.visibilityState === 'hidden';
  });
  window.addEventListener('pagehide', count);
  setInterval(count, 1000);
  form.addEventListener('submit', () => {
    count();
    sending = true;
    field.value = total.toFixed(1);
    sessionStorage.removeItem(key);
  });
}

function onReviewPage(key, target) {
  if (key >= '1' && key <= '9' && slots.length) {
    const radio = slots[current].querySelectorAll('input')[Number(key) - 1];
    if (radio) {
      choose(radio);
      radio.focus();
    }
  } else if ((key === 'j' || key === 'k') && slots.length) {
    const first = !target.closest('fieldset') && key === 'j';
    go(first ? 0 : current + (key === 'j' ? 1 : -1));
  } else if (key === 'p' && slots.length) {
    play(slots[current].querySelector('audio'));
  } else if (key === 'a') {
    play(document.getElementById('whole'));
  } else if (key === 'e') {
    text.value = text.value || shownText();
    offered = shownText();
    text.focus();
  } else if (key === 'x') {
    form.querySelector('[value="empty"]').click();
  } else if (key === 'n') {
    form.querySelector('[value="next"]').click();
  } else if (key === 'Enter' && !target.closest('a, button, input')) {
    form.querySelector('[value="accept"]').click();
  } else if (key === 's') {
    location.assign('/stats');
  } else {
    return false;
  }
  return true;
}

document.addEventListener('keydown', (event) => {
  if (event.target === text) {
    if (event.key === 'Escape') {
      text.blur();
    } else if (event.key === 'Enter' && event.ctrlKey) {
      event.preventDefault();
      form.querySelector('[value="accept"]').click();
    }
    return;
  }
  if (event.ctrlKey || event.metaKey || event.altKey) {
    return;
  }
  if (form) {
    if (onReviewPage(event.key, event.target)) {
      event.preventDefault();
    }
  } else if (event.key === 'r' && event.target.tagName !== 'TEXTAREA') {
    location.assign('/');
  }
});
