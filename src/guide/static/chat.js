const form = document.querySelector('form');
const input = document.querySelector('#question');
const submit = document.querySelector('#submit');
const reset = document.querySelector('#reset');
const thread = document.querySelector('#thread');
const about = document.querySelector('dialog');
const history = [];
let historyTruncated = false;
let activeRequest;

const stages = {
  screening: 'Analisando a pergunta…',
  retrieval: 'Buscando nas fontes…',
  answer: 'Preparando a resposta…'
};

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

async function readAnswer(response, showProgress) {
  if (!response.ok || !response.headers.get('content-type')?.startsWith('text/event-stream')) {
    return response.json();
  }
  let pending = '';
  const stream = response.body.pipeThrough(new TextDecoderStream('utf-8', { fatal: true }));
  for await (const chunk of stream) {
    const frames = (pending + chunk).split(/\r?\n\r?\n/);
    pending = frames.pop();
    for (const frame of frames) {
      const line = frame.split(/\r?\n/).find(part => part.startsWith('data:'));
      if (!line) continue;
      const { type, data } = JSON.parse(line.slice(5));
      if (type === 'final' || type === 'error') return data;
      if (type === 'stage') showProgress(stages[data]);
      if (type === 'preview') showProgress('Prévia · ' + data);
    }
  }
  throw new Error('Stream ended without a result');
}

async function ask(question, signal) {
  const turn = append(thread, 'article', '');
  append(turn, 'p', question, 'question');
  append(turn, 'h2', '✧ Guia', 'speaker');
  const answer = append(turn, 'p', 'Enviando a pergunta…', 'answer');
  thread.hidden = false;
  thread.scrollTop = thread.scrollHeight;
  let position = thread.scrollTop;

  function showProgress(text) {
    if (signal.aborted) return;
    answer.textContent = text;
    if (thread.scrollTop === position) {
      thread.scrollTop = Math.max(turn.offsetTop, answer.offsetTop - thread.clientHeight / 2);
      position = thread.scrollTop;
    }
  }

  try {
    const response = await fetch('/api/ask', {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ question, history, history_truncated: historyTruncated })
    });
    const data = await readAnswer(response, showProgress);
    if (signal.aborted) return;
    if (!response.ok || data.error) {
      showProgress(data.error || 'Não foi possível consultar o Guia.');
      return;
    }
    for (const citation of data.citations) {
      showCitation(turn, citation, data.status === 'insufficient');
    }
    showProgress(data.answer);
    if (data.status === 'answered') remember(question, data.answer);
    if (input.value.trim() === question) input.value = '';
  } catch {
    showProgress('Não foi possível consultar o Guia agora. Tente novamente.');
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const question = input.value.trim();
  if (activeRequest || !question) return;
  const controller = new AbortController();
  activeRequest = controller;
  submit.disabled = true;
  try {
    await ask(question, controller.signal);
  } finally {
    if (activeRequest === controller) {
      activeRequest = undefined;
      submit.disabled = false;
    }
  }
});

input.addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});

reset.addEventListener('click', () => {
  activeRequest?.abort();
  activeRequest = undefined;
  submit.disabled = false;
  history.length = 0;
  historyTruncated = false;
  thread.replaceChildren();
  thread.hidden = true;
  form.reset();
  input.focus();
});

document.querySelector('#about').addEventListener('click', () => about.showModal());
document.querySelector('#close').addEventListener('click', () => about.close());
