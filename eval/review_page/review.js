'use strict';

const form = document.querySelector('form');
const passages = [...document.querySelectorAll('fieldset')];
const text = document.getElementById('text');
let current = 0;
let offered = '';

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
  current = (number + passages.length) % passages.length;
  passages[current].querySelector('input:checked').focus();
  play(passages[current].querySelector('audio'));
}

if (form) {
  form.addEventListener('change', (event) => {
    if (event.target.type === 'radio') {
      choose(event.target);
    }
  });
  form.addEventListener('focusin', (event) => {
    const passage = passages.indexOf(event.target.closest('fieldset'));
    if (passage >= 0) {
      current = passage;
    }
  });
  text.addEventListener('blur', () => {
    if (text.value === offered) {
      text.value = '';
    }
  });
}

function onReviewPage(key, target) {
  if (key >= '1' && key <= '9' && passages.length) {
    const radio = passages[current].querySelectorAll('input')[Number(key) - 1];
    if (radio) {
      choose(radio);
      radio.focus();
    }
  } else if ((key === 'j' || key === 'k') && passages.length) {
    const first = !target.closest('fieldset') && key === 'j';
    go(first ? 0 : current + (key === 'j' ? 1 : -1));
  } else if (key === 'p' && passages.length) {
    play(passages[current].querySelector('audio'));
  } else if (key === 'a') {
    play(document.getElementById('whole'));
  } else if (key === 'e') {
    text.value = text.value || shownText();
    offered = shownText();
    text.focus();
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
  } else if (event.key === 'r') {
    location.assign('/');
  }
});
