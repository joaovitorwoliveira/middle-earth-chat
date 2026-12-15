import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const script = readFileSync(new URL('../../src/guide/static/chat.js', import.meta.url), 'utf8');

test('sending clears the field immediately and preserves a new identical draft', async () => {
  const elements = {};
  function createElement() {
    return {
      addEventListener(event, handler) { this[event] = handler; },
      append(child) { elements[child.className] = child; }
    };
  }
  const document = {
    createElement,
    querySelector(selector) { return elements[selector] ??= createElement(); }
  };
  const fetch = async () => Response.json({ status: 'answered', answer: 'Aulë.', citations: [] });
  runInNewContext(script, { document, fetch, AbortController });

  const question = 'Quem criou os Anões?';
  const input = elements['#question'];
  input.value = question;
  const pending = elements.form.submit({ preventDefault() {} });
  assert.equal(elements.question.textContent, question);
  assert.equal(input.value, '');

  input.value = question;
  await pending;
  assert.equal(elements.answer.textContent, 'Aulë.');
  assert.equal(input.value, question);
});
