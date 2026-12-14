const form = document.querySelector('form');
const input = document.querySelector('#question');
const submit = document.querySelector('#submit');
const reset = document.querySelector('#reset');
const thread = document.querySelector('#thread');
const about = document.querySelector('dialog');
const history = [];
let historyTruncated = false;

function append(parent, tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  parent.append(element);
  return element;
}

function showCitation(turn, citation, related) {
  const details = append(turn, 'details', '');
  const label = related ? 'Trecho relacionado' : 'Fonte';
  append(details, 'summary', label + ' · ' + citation.title);
  append(details, 'p', 'Trecho original');
  append(details, 'blockquote', citation.excerpt);
  append(details, 'p', 'Tradução');
  append(details, 'blockquote', citation.translation);
  const link = append(details, 'a', 'Abrir no Tolkien Gateway ↗');
  link.href = citation.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  details.addEventListener('toggle', () => {
    if (details.open) details.scrollIntoView({ block: 'start' });
  });
}

function remember(question, answer) {
  history.push({ question, answer: Array.from(answer).slice(0, 1200).join('') });
  if (history.length > 2) {
    history.shift();
    historyTruncated = true;
  }
}

async function ask(question) {
  const turn = append(thread, 'article', '');
  append(turn, 'p', question, 'question');
  append(turn, 'h2', '✧ Guia', 'speaker');
  const answer = append(turn, 'p', 'Consultando as fontes…', 'answer');
  thread.hidden = false;
  thread.scrollTop = thread.scrollHeight;
  const initialScroll = thread.scrollTop;
  try {
    const response = await fetch('/api/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, history, history_truncated: historyTruncated })
    });
    const data = await response.json();
    if (!response.ok) {
      answer.textContent = data.error || 'Não foi possível consultar o Guia.';
      return;
    }
    answer.textContent = data.answer;
    for (const citation of data.citations) {
      showCitation(turn, citation, data.status === 'insufficient');
    }
    if (data.status === 'answered') remember(question, data.answer);
    if (input.value.trim() === question) input.value = '';
  } catch {
    answer.textContent = 'Não foi possível consultar o Guia agora. Tente novamente.';
  } finally {
    if (thread.scrollTop === initialScroll) {
      const start = Math.max(turn.offsetTop, answer.offsetTop - thread.clientHeight / 2);
      thread.scrollTop = start;
    }
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const question = input.value.trim();
  if (submit.disabled || !question) return;
  submit.disabled = true;
  reset.disabled = true;
  try {
    await ask(question);
  } finally {
    submit.disabled = false;
    reset.disabled = false;
  }
});

input.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});

reset.addEventListener('click', () => {
  history.length = 0;
  historyTruncated = false;
  thread.replaceChildren();
  thread.hidden = true;
  form.reset();
  input.focus();
});

document.querySelector('#about').addEventListener('click', () => about.showModal());
document.querySelector('#close').addEventListener('click', () => about.close());
