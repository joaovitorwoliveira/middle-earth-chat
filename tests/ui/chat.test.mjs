import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const examplesScript = readFileSync(new URL('../../src/guide/static/examples.js', import.meta.url), 'utf8');
const chatScript = readFileSync(new URL('../../src/guide/static/chat.js', import.meta.url), 'utf8');

function createHarness(fetchImpl) {
  const bySelector = {};
  function createElement(tag = 'div') {
    return {
      tagName: tag.toUpperCase(),
      children: [],
      dataset: {},
      hidden: false,
      disabled: false,
      value: '',
      textContent: '',
      className: '',
      scrollTop: 0,
      scrollHeight: 0,
      offsetTop: 0,
      clientHeight: 600,
      listeners: {},
      addEventListener(event, handler) {
        this.listeners[event] = handler;
      },
      append(...nodes) {
        this.children.push(...nodes);
      },
      replaceChildren(...nodes) {
        this.children = [...nodes];
      },
      reset() {},
      focus() {},
      scrollIntoView() {},
      showModal() {},
      close() {}
    };
  }
  const document = {
    createElement,
    querySelector(selector) {
      return bySelector[selector] ??= createElement(selector);
    }
  };
  const sandbox = {
    document,
    fetch: fetchImpl,
    AbortController,
    matchMedia: () => ({ matches: true })
  };
  sandbox.globalThis = sandbox;
  runInNewContext(examplesScript, sandbox);
  runInNewContext(chatScript, sandbox);
  return { elements: bySelector, sandbox };
}

function collectByClass(root, className, found = []) {
  if (!root || typeof root !== 'object') return found;
  if (typeof root.className === 'string' && root.className.split(/\s+/).includes(className)) {
    found.push(root);
  }
  for (const child of root.children ?? []) {
    collectByClass(child, className, found);
  }
  return found;
}

test('sending clears the field immediately, preserves a new identical draft, and remembers answered turns', async () => {
  const calls = [];
  const { elements } = createHarness(async (url, options) => {
    calls.push(JSON.parse(options.body));
    return Response.json({ status: 'answered', answer: 'Aulë.', citations: [] });
  });

  const question = 'Quem criou os Anões?';
  const input = elements['#question'];
  input.value = question;
  const pending = elements.form.listeners.submit({ preventDefault() {} });
  const questions = collectByClass(elements['#thread'], 'question');
  assert.equal(questions[0].textContent, question);
  assert.equal(input.value, '');

  input.value = question;
  await pending;
  const answers = collectByClass(elements['#thread'], 'answer');
  const avatars = collectByClass(elements['#thread'], 'guide-avatar');
  assert.equal(answers[0].textContent, 'Aulë.');
  assert.equal(avatars[0].src, '/static/sprites/gandalf-done.svg');
  assert.equal(input.value, question);
  assert.equal(elements['#welcome'].hidden, true);
  assert.equal(elements['#examples'].hidden, true);
  assert.equal(elements['#reset'].hidden, false);

  input.value = 'E depois?';
  await elements.form.listeners.submit({ preventDefault() {} });
  assert.equal(calls.length, 2);
  assert.deepEqual(calls[1].history, [{ question, answer: 'Aulë.' }]);
});

test('recorded examples render locally without calling the API and stay isolated from live history', async () => {
  let fetchCalls = 0;
  const payloads = [];
  const { elements, sandbox } = createHarness(async (url, options) => {
    fetchCalls += 1;
    payloads.push(JSON.parse(options.body));
    return Response.json({ status: 'answered', answer: 'Resposta ao vivo.', citations: [] });
  });

  assert.equal(sandbox.GUIDE_EXAMPLES.length, 3);
  const cards = elements['#example-list'].children;
  assert.equal(cards.length, 3);

  cards[0].listeners.click();
  assert.equal(fetchCalls, 0);
  assert.equal(elements['#thread'].hidden, false);
  assert.equal(elements['#welcome'].hidden, true);
  assert.equal(elements['#examples'].hidden, true);
  assert.equal(elements['#reset'].hidden, false);
  const loadedQuestions = collectByClass(elements['#thread'], 'question');
  assert.equal(loadedQuestions.length, 2);
  const loadedAvatars = collectByClass(elements['#thread'], 'guide-avatar');
  assert.equal(loadedAvatars[0].src, '/static/sprites/gandalf-done.svg');

  cards[2].listeners.click();
  assert.equal(fetchCalls, 0);
  const insufficientAvatars = collectByClass(elements['#thread'], 'guide-avatar');
  assert.equal(insufficientAvatars[0].src, '/static/sprites/gandalf-blocked.svg');

  elements['#question'].value = 'Quem forjou o Um Anel?';
  await elements.form.listeners.submit({ preventDefault() {} });
  assert.equal(fetchCalls, 1);
  assert.deepEqual(payloads[0].history, []);
});

test('rate limit error shows the server message and blocked sprite, and reset returns to welcome', async () => {
  const { elements } = createHarness(async () =>
    Response.json(
      { error: 'Você atingiu o limite de 10 perguntas a cada 24 horas. Tente novamente mais tarde.' },
      { status: 429 }
    )
  );

  elements['#question'].value = 'O que foi Gondolin?';
  await elements.form.listeners.submit({ preventDefault() {} });

  const answers = collectByClass(elements['#thread'], 'answer');
  const avatars = collectByClass(elements['#thread'], 'guide-avatar');
  assert.match(answers[0].textContent, /10 perguntas/);
  assert.equal(answers[0].dataset.state, 'error');
  assert.equal(avatars[0].src, '/static/sprites/gandalf-blocked.svg');

  elements['#reset'].listeners.click();
  assert.equal(elements['#thread'].hidden, true);
  assert.equal(elements['#thread'].children.length, 0);
  assert.equal(elements['#welcome'].hidden, false);
  assert.equal(elements['#examples'].hidden, false);
  assert.equal(elements['#reset'].hidden, true);
});
