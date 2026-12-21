const form = document.querySelector('form');
const input = document.querySelector('#question');
const submit = document.querySelector('#submit');
const reset = document.querySelector('#reset');
const thread = document.querySelector('#thread');
const welcome = document.querySelector('#welcome');
const examplesSection = document.querySelector('#examples');
const exampleList = document.querySelector('#example-list');
const about = document.querySelector('dialog');
const history = [];
let historyTruncated = false;
let activeRequest;
let activeAnimation;

const sprites = {
  idle: '/static/sprites/gandalf-idle.svg',
  working: ['/static/sprites/gandalf-work.svg', '/static/sprites/gandalf-2.svg'],
  done: '/static/sprites/gandalf-done.svg',
  blocked: '/static/sprites/gandalf-blocked.svg'
};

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

function prefersReducedMotion() {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
}

function stopAnimation() {
  if (activeAnimation !== undefined) {
    clearInterval(activeAnimation);
    activeAnimation = undefined;
  }
}

function startWorkingSprite(avatar) {
  stopAnimation();
  let frame = 0;
  avatar.src = sprites.working[0];
  if (prefersReducedMotion() || typeof setInterval !== 'function') return;
  activeAnimation = setInterval(() => {
    frame = (frame + 1) % sprites.working.length;
    avatar.src = sprites.working[frame];
  }, 420);
}

function spriteForStatus(status) {
  return status === 'answered' ? sprites.done : sprites.blocked;
}

function enterConversationMode() {
  thread.hidden = false;
  if (welcome) welcome.hidden = true;
  if (examplesSection) examplesSection.hidden = true;
  reset.hidden = false;
}

function exitConversationMode() {
  thread.replaceChildren();
  thread.hidden = true;
  if (welcome) welcome.hidden = false;
  if (examplesSection) examplesSection.hidden = false;
  reset.hidden = true;
}

function showCitation(container, citation, related) {
  const details = append(container, 'details', '');
  const label = related ? 'Trecho relacionado' : 'Fonte';
  append(details, 'summary', label + ' · ' + citation.title);
  const body = append(details, 'div', '', 'citation-body');
  append(body, 'p', 'Trecho original', 'citation-label');
  append(body, 'blockquote', citation.excerpt);
  append(body, 'p', 'Tradução', 'citation-label');
  append(body, 'blockquote', citation.translation);
  const link = append(body, 'a', 'Abrir no Tolkien Gateway ↗', 'citation-link');
  link.href = citation.url;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  details.addEventListener('toggle', () => {
    if (details.open) details.scrollIntoView({ block: 'nearest' });
  });
}

function createTurn(question, badgeText) {
  const turn = append(thread, 'article', '');
  append(turn, 'p', question, 'question');
  const header = append(turn, 'div', '', 'guide-header');
  const avatar = append(header, 'img', '', 'pixel-sprite guide-avatar');
  avatar.src = sprites.idle;
  avatar.alt = 'Gandalf';
  avatar.width = 32;
  avatar.height = 32;
  append(header, 'h2', 'Guia', 'speaker');
  const badge = append(header, 'span', badgeText || '', 'turn-badge');
  badge.hidden = !badgeText;
  const answer = append(turn, 'p', '', 'answer');
  return { turn, avatar, badge, answer };
}

function renderCitations(turn, citations, related) {
  if (!citations?.length) return;
  const container = append(turn, 'div', '', 'citations');
  for (const citation of citations) {
    showCitation(container, citation, related);
  }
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
      if (type === 'preview') showProgress('Prévia · ' + data, true);
    }
  }
  throw new Error('Stream ended without a result');
}

async function ask(question, signal) {
  const { turn, avatar, badge, answer } = createTurn(question, 'Enviando…');
  badge.dataset.state = 'working';
  answer.textContent = 'Enviando a pergunta…';
  startWorkingSprite(avatar);
  enterConversationMode();
  thread.scrollTop = thread.scrollHeight;
  let position = thread.scrollTop;

  function showProgress(text, isPreview) {
    if (signal.aborted) return;
    if (isPreview) {
      badge.textContent = 'Escrevendo…';
      answer.textContent = text;
    } else {
      badge.textContent = text;
      answer.textContent = text;
    }
    if (thread.scrollTop === position) {
      thread.scrollTop = Math.max(turn.offsetTop, answer.offsetTop - thread.clientHeight / 2);
      position = thread.scrollTop;
    }
  }

  function finishTurn(status, text, isError) {
    stopAnimation();
    avatar.src = isError ? sprites.blocked : spriteForStatus(status);
    badge.hidden = true;
    delete badge.dataset.state;
    answer.textContent = text;
    if (isError) answer.dataset.state = 'error';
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
      finishTurn('error', data.error || 'Não foi possível consultar o Guia.', true);
      return;
    }
    finishTurn(data.status, data.answer, false);
    renderCitations(turn, data.citations, data.status === 'insufficient');
    if (data.status === 'answered') remember(question, data.answer);
  } catch {
    if (!signal.aborted) {
      finishTurn('error', 'Não foi possível consultar o Guia agora. Tente novamente.', true);
    }
  } finally {
    stopAnimation();
  }
}

function loadExample(example) {
  activeRequest?.abort();
  activeRequest = undefined;
  stopAnimation();
  submit.disabled = false;
  history.length = 0;
  historyTruncated = false;
  thread.replaceChildren();

  const banner = append(thread, 'div', '', 'example-banner');
  const label = append(banner, 'span', '');
  append(label, 'strong', 'Exemplo gravado · ');
  label.append('carregado localmente sem consumir sua cota diária.');
  append(banner, 'span', example.title);

  for (const item of example.turns) {
    const { turn, avatar, answer } = createTurn(item.question, 'Exemplo gravado');
    avatar.src = spriteForStatus(item.status);
    answer.textContent = item.answer;
    renderCitations(turn, item.citations, item.status === 'insufficient');
  }

  enterConversationMode();
  thread.scrollTop = 0;
}

function renderExamples() {
  const examples = globalThis.GUIDE_EXAMPLES;
  if (!exampleList || !Array.isArray(examples) || !examples.length) {
    if (examplesSection) examplesSection.hidden = true;
    return;
  }
  for (const example of examples) {
    const card = append(exampleList, 'button', '', 'example-card');
    card.type = 'button';
    card.dataset.exampleId = example.id;
    const top = append(card, 'div', '', 'example-card-top');
    const sprite = append(top, 'img', '', 'pixel-sprite example-sprite');
    sprite.src = example.sprite;
    sprite.alt = example.spriteAlt || '';
    sprite.width = 30;
    sprite.height = 30;
    append(top, 'span', example.title, 'example-title');
    append(card, 'span', example.preview, 'example-preview');
    append(card, 'span', example.meta, 'example-meta');
    card.addEventListener('click', () => loadExample(example));
  }
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const question = input.value.trim();
  if (activeRequest || !question) return;
  input.value = '';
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
  stopAnimation();
  submit.disabled = false;
  history.length = 0;
  historyTruncated = false;
  exitConversationMode();
  form.reset();
  input.focus();
});

document.querySelector('#about').addEventListener('click', () => about.showModal());
document.querySelector('#close').addEventListener('click', () => about.close());

renderExamples();
