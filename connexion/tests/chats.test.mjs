import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('../static/chats.js', import.meta.url), 'utf8');
const html = readFileSync(new URL('../static/index.html', import.meta.url), 'utf8');

class Element {
  constructor(tag = '') {
    this.tag = tag; this.children = []; this.listeners = {}; this.attributes = {};
    this.classList = {toggle() {}, add() {}, remove() {}};
    this.value = ''; this.textContent = ''; this.hidden = false;
    this.scrollHeight = 100; this.clientHeight = 100; this.scrollTop = 0;
  }
  addEventListener(type, cb) {(this.listeners[type] ||= []).push(cb);}
  setAttribute(key, value) {this.attributes[key] = value;}
  replaceChildren(...children) {this.children = children;}
  append(...children) {this.children.push(...children);}
  focus() {}
  close() {this.open = false;}
  showModal() {this.open = true;}
  querySelectorAll(selector) {return this.children.flatMap(n => n.walk()).filter(n => n.tag === 'input' && n.checked);}
  walk() {return [this, ...this.children.flatMap(n => n.walk())];}
  emit(type, extra = {}) {return Promise.all((this.listeners[type] || []).map(fn => fn({preventDefault() {}, ...extra})));}
}

const me = {id: 1, name: 'Репетитор', role: 'tutor'};
const pupil = {id: 2, name: 'Ученик', role: 'student'};
const first = {message_id: 1, sender_id: 2, sender_name: 'Ученик', text: 'Привет!', send_time: '2026-12-27T10:00:00Z', read_by: [], attachment: null};
const flush = () => new Promise(resolve => setImmediate(resolve));

async function harness({delayedHistory = false, chats = true} = {}) {
  const elements = new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m => [m[1], new Element(m[1])]));
  const get = id => elements.get(id);
  const sockets = [];
  class Socket {
    static OPEN = 1;
    constructor(url) {this.url = url; this.readyState = 0; this.sent = []; sockets.push(this);}
    open() {this.readyState = 1; this.onopen?.();}
    event(data) {this.onmessage?.({data: JSON.stringify(data)});}
    send(data) {this.sent.push(JSON.parse(data));}
    close() {this.readyState = 3; this.onclose?.();}
  }
  const doc = {hidden: false, getElementById: get, createElement: tag => new Element(tag), addEventListener() {}};
  const ctx = vm.createContext({document: doc, window: {confirm: () => true}, location: {protocol: 'https:', host: 'local.test'}, WebSocket: Socket,
    AbortController, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {}});
  const requests = [];
  let release;
  let delay = delayedHistory;
  const gate = new Promise(resolve => {release = resolve;});
  let rooms = chats ? [{chat_id: 9, unread_count: 1, members: [me, pupil], last_message: first}] : [];
  const api = async (path, opts = {}) => {
    requests.push({path, ...opts});
    if (path === '/api/chats' && opts.method === 'POST') {
      rooms = [{chat_id: 9, unread_count: 0, members: [me, pupil], last_message: null}];
      return {chat_id: 9};
    }
    if (path === '/api/chats') return {chat_details: rooms};
    if (path === '/api/connections') return {connections: [pupil]};
    if (path === '/api/chats/9/messages?limit=50') {
      if (delay) {delay = false; await gate;}
      return {messages: [first], has_more: true, next_before_id: 1};
    }
    if (path.includes('before_id=1')) return {messages: [], has_more: false, next_before_id: null};
    if (path.endsWith('/read')) return {message_id: 1, user_id: 1, read: true};
    if (path === '/api/chats/9/messages' && opts.method === 'POST') {
      const result = {...first, message_id: 2, sender_id: 1, sender_name: me.name, text: opts.body.text};
      sockets.at(-1)?.event({...result, type: 'message_created', chat_id: 9});
      return result;
    }
    if (path === '/api/messages/2' && opts.method === 'PATCH') return {message_id: 2, text: opts.body.text};
    if (path === '/api/messages/2' && opts.method === 'DELETE') return {message_id: 2, deleted: true};
    if (path === '/api/chats/9/files' && opts.method === 'POST') return {...first, message_id: 3, sender_id: 1,
      text: opts.file.name, attachment: {file_id: 8, filename: opts.file.name, size_bytes: opts.file.size}};
    if (path === '/api/chats/9/files?limit=50') return {files: [{file_id: 8, filename: 'Задание.pdf', size_bytes: 10, send_time: first.send_time}], has_more: false};
    throw Error('Unexpected request: ' + path);
  };
  vm.runInContext(source, ctx);
  const client = ctx.window.PupaChats;
  client.start(me, api);
  await flush();
  const open = async () => {
    await get('nav-chats').emit('click'); await flush();
    await get('chat-list').children[0].emit('click'); await flush();
  };
  return {client, get, sockets, requests, open, release, contents: () => get('chat-messages').walk().map(n => n.textContent).join(' ')};
}

test('loads chat names, history, read receipts, and safely closes the socket on logout', async () => {
  const h = await harness();
  assert.match(h.get('chat-list').children[0].attributes['aria-label'], /Ученик/);
  await h.open();
  assert.equal(h.get('chat-title').textContent, 'Ученик');
  assert.match(h.contents(), /Привет!/);
  assert.ok(h.requests.some(r => r.path === '/api/messages/1/read' && r.method === 'POST'));
  assert.equal(h.sockets[0].url, 'wss://local.test/api/ws/chats/9');
  h.sockets[0].open(); await flush();
  h.get('chat-text').value = 'Тест';
  await h.get('chat-text').emit('input');
  assert.equal(h.sockets[0].sent[0].is_typing, true);
  h.client.stop();
  assert.equal(h.sockets[0].readyState, 3);
  assert.equal(h.get('chat-messages').children.length, 0);
  assert.equal(h.get('chat-list').children.length, 0);
});

test('send, WebSocket echo deduplication, edit, delete, file upload and download', async () => {
  const h = await harness();
  await h.open();
  h.get('chat-text').value = 'Новое сообщение';
  await h.get('chat-compose').emit('submit'); await flush();
  assert.equal(h.get('chat-messages').children.length, 2);
  assert.match(h.contents(), /Новое сообщение/);
  const sent = h.requests.find(r => r.path === '/api/chats/9/messages');
  assert.equal(JSON.stringify(sent.body), JSON.stringify({text: 'Новое сообщение'}));
  await h.get('chat-messages').children[1].walk().find(n => n.textContent === 'Изменить').emit('click');
  h.get('chat-text').value = 'Исправлено';
  await h.get('chat-compose').emit('submit'); await flush();
  assert.match(h.contents(), /Исправлено/);
  await h.get('chat-messages').children[1].walk().find(n => n.textContent === 'Удалить').emit('click'); await flush();
  assert.equal(h.get('chat-messages').children.length, 1);
  h.get('chat-file-input').files = [{name: 'Задание.pdf', size: 10}];
  await h.get('chat-file-input').emit('change'); await flush();
  assert.ok(h.requests.some(r => r.file?.name === 'Задание.pdf'));
  assert.equal(h.get('chat-messages').walk().find(n => n.tag === 'a').href, '/api/files/8');
  await h.get('chat-files').emit('click'); await flush();
  assert.equal(h.get('chat-files-list').walk().find(n => n.tag === 'a').href, '/api/files/8');
  h.client.stop();
});

test('late history is ignored after leaving the conversation', async () => {
  const h = await harness({delayedHistory: true});
  await h.open();
  h.client.stop();
  h.release(); await flush();
  assert.equal(h.get('chat-messages').children.length, 0);
  assert.equal(h.get('chat-thread').hidden, true);
});

test('create chat only sends selected contacts, switches to the new room', async () => {
  const h = await harness({chats: false});
  await h.client.openPerson(pupil); await flush();
  assert.equal(h.get('chat-create-dialog').open, true);
  await h.get('chat-create-form').emit('submit'); await flush();
  const create = h.requests.find(r => r.method === 'POST' && r.path === '/api/chats');
  assert.equal(JSON.stringify(create.body), JSON.stringify({user_ids: [2]}));
  assert.equal(h.get('chat-thread').hidden, false);
  assert.equal(h.get('chat-title').textContent, 'Ученик');
  h.client.stop();
});
