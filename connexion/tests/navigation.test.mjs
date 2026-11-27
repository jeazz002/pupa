import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../static/app.js', import.meta.url), 'utf8');
const html = readFileSync(new URL('../static/index.html', import.meta.url), 'utf8');

// Run the shipped script and its real event handlers with a small DOM adapter.
// No real accounts, network calls, or browser credentials are used here.
class Element {
  constructor(id = '') {
    this.id = id;
    this.value = '';
    this.textContent = '';
    this.hidden = false;
    this.disabled = false;
    this.type = 'password';
    this.dataset = {};
    this.listeners = new Map();
    this.attributes = new Map();
    this.classList = {toggle() {}};
    this.children = [];
  }
  addEventListener(type, fn) {
    const handlers = this.listeners.get(type) || [];
    handlers.push(fn);
    this.listeners.set(type, handlers);
  }
  setAttribute(name, value) { this.attributes.set(name, value); }
  getAttribute(name) { return this.attributes.get(name); }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  reset() { this.value = ''; }
  focus() { this.focused = true; }
  showModal() { this.open = true; }
  close() { this.open = false; }
  click() {
    const event = {defaultPrevented: false, preventDefault() {this.defaultPrevented = true;}};
    const work = (this.listeners.get('click') || []).map(handler => handler(event));
    return {event, done: Promise.all(work)};
  }
}

async function harness({active = true, pending = false, resendAfter = 20, delayedVerification = false, verificationToken = '', logoutStatus = 204, delayedLogout = false} = {}) {
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(match => [match[1], new Element(match[1])]));
  const brand = elements.get('brand-link') || new Element('brand-link');
  elements.set('brand-link', brand);
  elements.get('account-screen').hidden = true;
  elements.get('logout').textContent = 'Выйти';
  const roleButtons = ['tutor', 'student'].map(role => Object.assign(new Element(), {dataset: {role}}));
  let logoutCalls = 0;
  const requests = [];
  let releaseLogout;
  const gate = new Promise(resolve => { releaseLogout = resolve; });
  let releaseVerification;
  const mailGate = new Promise(resolve => {releaseVerification = resolve;});
  const context = vm.createContext({
    document: {
      getElementById: id => elements.get(id),
      querySelector: selector => selector === '.brand' ? brand : elements.get('auth-tabs') || new Element(),
      querySelectorAll: () => roleButtons,
      createElement: () => new Element(),
      title: '',
    },
    location: {search: '', hash: verificationToken ? '#verify=' + verificationToken : ''}, history: {replaceState() {}},
    window: {scrollTo() {}}, navigator: {}, URLSearchParams,
    setInterval: () => 1, clearInterval() {},
    fetch: async path => {
      requests.push(path);
      let status = 200;
      let data;
      if (path === '/api/auth/me') {
        status = active ? 200 : 401;
        data = active ? pending ? {verification_required: true, email: 'pending@example.com', email_required: false, csrf: 'synthetic-csrf', resend_after: resendAfter} : {user: {id: 1, name: 'Тест Навигации', login: 'synthetic-user', role: 'tutor'}, csrf: 'synthetic-csrf'} : {detail: 'Войдите в аккаунт.'};
      } else if (path === '/api/connections') {
        data = {connections: []};
      } else if (path === '/api/auth/logout') {
        logoutCalls++;
        if (delayedLogout) await gate;
        status = logoutStatus;
        if (status === 204 || status === 401) active = false;
        data = {detail: status === 401 ? 'Сессия завершена.' : 'Сервер недоступен.'};
      } else if (path === '/api/auth/verify-email') {
        active = false;
        data = {verified: true};
      } else if (path === '/api/auth/verification/send') {
        if (delayedVerification) await mailGate;
        data = {verification_required: true, email: 'pending@example.com', email_required: false, csrf: 'synthetic-csrf', mail_sent: true};
      } else { throw new Error('Unexpected request: ' + path); }
      return {status, ok: status >= 200 && status < 300, headers: {get: () => null}, json: async () => data};
    },
  });
  vm.runInContext(source, context);
  await new Promise(resolve => setImmediate(resolve));
  return {elements, brand, requests, get active() {return active;}, get logoutCalls() {return logoutCalls;}, releaseLogout, releaseVerification};
}

test('clicking the project name exits the account and revokes the session', async () => {
  const app = await harness();
  assert.equal(app.elements.get('account-screen').hidden, false);
  const click = app.brand.click();
  await click.done;
  assert.equal(app.logoutCalls, 1, 'Project name must revoke the session instead of reloading it');
  assert.equal(click.event.defaultPrevented, true);
  assert.equal(app.active, false);
  assert.equal(app.elements.get('auth-screen').hidden, false);
  assert.equal(app.elements.get('account-screen').hidden, true);
  assert.equal(app.elements.get('login').focused, true);
});

test('rapid clicks on the name and logout button make one logout request', async () => {
  const app = await harness({delayedLogout: true});
  const first = app.brand.click();
  assert.equal(first.event.defaultPrevented, true);
  assert.equal(app.logoutCalls, 1, 'The first logo click must start the logout request');
  const second = app.brand.click();
  assert.equal(second.event.defaultPrevented, true);
  const third = app.elements.get('logout').click();
  app.releaseLogout();
  await Promise.all([first.done, second.done, third.done]);
  assert.equal(app.logoutCalls, 1);
  assert.equal(app.active, false);
});

test('an expired session still returns the user to the login form', async () => {
  const app = await harness({logoutStatus: 401});
  await app.brand.click().done;
  assert.equal(app.elements.get('account-screen').hidden, true);
  assert.equal(app.elements.get('auth-screen').hidden, false);
  assert.notEqual(app.elements.get('info-dialog').open, true);
});

test('failed logout preserves the account and allows retry', async () => {
  const app = await harness({logoutStatus: 503});
  const click = app.brand.click();
  await click.done;
  assert.equal(click.event.defaultPrevented, true);
  assert.equal(app.active, true);
  assert.equal(app.elements.get('account-screen').hidden, false);
  assert.equal(app.elements.get('info-dialog').open, true);
  assert.equal(app.elements.get('logout').disabled, false);
  await app.brand.click().done;
  assert.equal(app.logoutCalls, 2);
});

test('the existing logout button revokes the same session', async () => {
  const app = await harness();
  await app.elements.get('logout').click().done;
  assert.equal(app.logoutCalls, 1);
  assert.equal(app.active, false);
  assert.equal(app.elements.get('auth-screen').hidden, false);
});

test('the project name remains a normal home link for guests', async () => {
  const app = await harness({active: false});
  const click = app.brand.click();
  await click.done;
  assert.equal(click.event.defaultPrevented, false);
  assert.equal(app.logoutCalls, 0);
});

test('unverified sessions show confirmation instead of the account', async () => {
  const app = await harness({pending: true});
  assert.equal(app.elements.get('verification-screen').hidden, false);
  assert.equal(app.elements.get('account-screen').hidden, true);
  assert.equal(app.elements.get('auth-screen').hidden, true);
  assert.equal(app.elements.get('verification-resend').disabled, true);
  assert.equal(app.requests.includes('/api/connections'), false);
});

test('the name also logs out an unverified session', async () => {
  const app = await harness({pending: true});
  await app.brand.click().done;
  assert.equal(app.logoutCalls, 1);
  assert.equal(app.elements.get('verification-screen').hidden, true);
  assert.equal(app.elements.get('auth-screen').hidden, false);
});

test('opening a verification link requires an explicit confirmation click', async () => {
  const app = await harness({verificationToken: 'synthetic-verification-token'});
  assert.deepEqual(app.requests, []);
  assert.equal(app.elements.get('verification-confirm').hidden, false);
  await app.elements.get('verification-confirm-button').click().done;
  assert.deepEqual(app.requests, ['/api/auth/verify-email']);
  assert.equal(app.elements.get('verification-title').textContent, 'Почта подтверждена.');
  await app.elements.get('verification-back').click().done;
  assert.equal(app.elements.get('auth-screen').hidden, false);
});

test('a late resend response cannot reopen verification after logout', async () => {
  const app = await harness({pending: true, resendAfter: 0, delayedVerification: true});
  const send = app.elements.get('verification-resend').click();
  await app.brand.click().done;
  app.releaseVerification();
  await send.done;
  assert.equal(app.elements.get('auth-screen').hidden, false);
  assert.equal(app.elements.get('verification-screen').hidden, true);
});
