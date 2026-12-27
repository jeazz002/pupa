'use strict';

// The browser never supplies the acting user ID. All requests use the session
// and CSRF handling in app.js, including uploads.
(() => {
  const $ = id => document.getElementById(id);
  const el = (tag, cls, value) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value !== undefined) node.textContent = value;
    return node;
  };
  const button = (label, action) => {
    const node = el('button', 'chat-small-button', label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  };
  function status(id, value = '', error = false) {
    $(id).textContent = value;
    $(id).classList.toggle('error', error);
  }
  let session = null;
  let thread = null;
  const live = s => session === s;
  const active = t => live(t.session) && thread === t;
  const request = (s, path, options = {}) => {
    if (!live(s)) return Promise.reject(new Error('Сессия завершена.'));
    return s.api(path, {...options, signal: s.controller.signal});
  };
  const currentUser = s => s.user.id;
  const messageTime = value => {
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString('ru-RU', {
      day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
    });
  };
  const fileSize = n => n >= 1048576 ? (n / 1048576).toFixed(1) + ' МБ' : Math.max(1, Math.ceil(n / 1024)) + ' КБ';
  const chatName = (s, chat) => (chat.members || []).filter(m => m.id !== currentUser(s))
    .map(m => m.name).join(', ') || 'Чат ' + chat.chat_id;

  function setPage(chats) {
    $('account-screen').classList.toggle('chat-page', chats);
    $('account-profile').hidden = chats;
    $('chat-screen').hidden = !chats;
    $('nav-profile').setAttribute('aria-current', chats ? 'false' : 'page');
    $('nav-chats').setAttribute('aria-current', chats ? 'page' : 'false');
    document.title = chats ? 'Чаты | connexion' : 'Мой профиль | connexion';
  }
  function stopTyping(t) {
    clearTimeout(t.typingTimer);
    t.typingTimer = null;
    if (t.sentTyping && t.socket?.readyState === WebSocket.OPEN) {
      try { t.socket.send(JSON.stringify({type: 'typing', is_typing: false})); } catch {}
    }
    t.sentTyping = false;
  }
  function closeThread() {
    const old = thread;
    thread = null;
    if (old) {
      stopTyping(old);
      clearTimeout(old.reconnect);
      clearTimeout(old.remoteTypingTimer);
      clearTimeout(old.readTimer);
      old.socket?.close();
    }
    if ($('chat-files-dialog').open) $('chat-files-dialog').close();
    $('chat-files-list').replaceChildren();
    $('chat-thread').hidden = true;
    $('chat-empty').hidden = false;
    $('chat-screen').classList.remove('chat-active');
    $('chat-messages').replaceChildren();
    $('chat-title').textContent = '';
    $('chat-typing').textContent = '';
    $('chat-text').value = '';
    $('chat-file-input').value = '';
    $('chat-editing').hidden = true;
    $('chat-older').hidden = true;
    $('chat-history-retry').hidden = true;
    status('chat-compose-status');
    status('chat-history-status');
    status('chat-connection-status');
    if (session) renderList(session);
  }
  function stop() {
    const old = session;
    session = null;
    if (old) {
      old.controller.abort();
      clearInterval(old.interval);
      clearTimeout(old.refreshTimer);
    }
    closeThread();
    if ($('chat-create-dialog').open) $('chat-create-dialog').close();
    $('chat-contacts').replaceChildren();
    $('chat-list').replaceChildren();
    $('nav-unread').hidden = true;
    $('nav-unread').textContent = '';
    status('chat-list-status');
    status('chat-create-status');
    status('chat-files-status');
    setPage(false);
  }

  function renderList(s) {
    if (!live(s)) return;
    const chats = [...s.chats].sort((a, b) =>
      (b.last_message?.message_id || 0) - (a.last_message?.message_id || 0) || b.chat_id - a.chat_id);
    const total = chats.reduce((sum, chat) => sum + chat.unread_count, 0);
    $('nav-unread').hidden = total === 0;
    $('nav-unread').textContent = total > 99 ? '99+' : String(total);
    const list = $('chat-list');
    const focusedId = document.activeElement?.dataset?.chatId;
    list.replaceChildren(...chats.map(chat => {
      const title = chatName(s, chat);
      const item = el('button', 'chat-list-item');
      item.type = 'button';
      item.setAttribute('data-chat-id', String(chat.chat_id));
      item.setAttribute('aria-current', String(thread?.id === chat.chat_id));
      item.setAttribute('aria-label', title + (chat.unread_count ? ', непрочитанных: ' + chat.unread_count : ''));
      const avatar = el('span', 'chat-avatar', title.slice(0, 1).toUpperCase());
      avatar.setAttribute('aria-hidden', 'true');
      const copy = el('span', 'chat-list-copy');
      const message = chat.last_message;
      copy.append(el('span', 'chat-list-name', title),
        el('span', 'chat-list-preview', message ?
          (message.sender_id === currentUser(s) ? 'Вы: ' : '') +
          (message.attachment ? 'Файл: ' + message.attachment.filename : message.text) :
          'Пока нет сообщений'));
      item.append(avatar, copy);
      if (chat.unread_count) item.append(el('span', 'chat-unread', String(Math.min(chat.unread_count, 99)) + (chat.unread_count > 99 ? '+' : '')));
      item.addEventListener('click', () => openThread(s, chat.chat_id));
      return item;
    }));
    if (focusedId) {
      [...list.children].find(node => node.getAttribute('data-chat-id') === focusedId)?.focus({preventScroll: true});
    }
    if (thread && active(thread)) {
      const selected = chats.find(c => c.chat_id === thread.id);
      if (selected) {
        $('chat-title').textContent = chatName(s, selected);
        $('chat-title').title = chatName(s, selected);
      }
    }
  }

  async function refreshList(s) {
    if (!live(s)) return false;
    if (s.listPromise) return s.listPromise;
    s.listPromise = fetchList(s);
    try { return await s.listPromise; }
    finally { s.listPromise = null; }
  }
  async function fetchList(s) {
    if (!s.loaded) status('chat-list-status', 'Загрузка чатов...');
    try {
      const result = await request(s, '/api/chats');
      if (!live(s)) return false;
      s.chats = result.chat_details;
      s.loaded = true;
      $('chat-list-retry').hidden = true;
      status('chat-list-status', s.chats.length ? '' : 'У вас пока нет чатов.');
      renderList(s);
      return true;
    } catch (error) {
      if (live(s)) {
        status('chat-list-status', error.message, true);
        $('chat-list-retry').hidden = false;
      }
      return false;
    }
  }
  function queueList(s) {
    if (!live(s)) return;
    clearTimeout(s.refreshTimer);
    s.refreshTimer = setTimeout(() => refreshList(s), 250);
  }
  function start(user, api) {
    stop();
    const s = {user, api, controller: new AbortController(), chats: [], loaded: false};
    session = s;
    refreshList(s);
    // Other chats may receive messages while only one WebSocket is open.
    s.interval = setInterval(() => {
      if (document.hidden || !live(s)) return;
      refreshList(s);
      if (thread && active(thread)) {
        if (thread.socket?.readyState !== WebSocket.OPEN && !thread.loading) syncHistory(thread);
        else markReads(thread);
      }
    }, 10000);
  }

  function showChats() {
    if (!session) return;
    setPage(true);
    refreshList(session);
  }
  function openThread(s, id) {
    if (!live(s)) return;
    setPage(true);
    if (thread?.id === id) return;
    closeThread();
    thread = {session: s, id, messages: new Map(), remoteTyping: new Map(),
      version: 0, events: [], before: null, editing: null, busy: false, reconnectDelay: 1000, loaded: false};
    const t = thread;
    const chat = s.chats.find(c => c.chat_id === id);
    $('chat-title').textContent = chat ? chatName(s, chat) : 'Чат';
    $('chat-thread').hidden = false;
    $('chat-empty').hidden = true;
    $('chat-screen').classList.add('chat-active');
    renderList(s);
    updateComposer(t);
    syncHistory(t);
    connect(t);
  }

  function fileLink(file) {
    const link = el('a', 'chat-file-link', file.filename);
    link.href = '/api/files/' + encodeURIComponent(file.file_id);
    link.download = file.filename;
    return link;
  }
  function renderMessages(t, {bottom = false, prepend = false} = {}) {
    if (!active(t)) return;
    const history = $('chat-history');
    const oldHeight = history.scrollHeight;
    const oldTop = history.scrollTop;
    const nearBottom = oldHeight - history.clientHeight - oldTop < 80;
    const messages = [...t.messages.values()].sort((a, b) => a.message_id - b.message_id);
    $('chat-messages').replaceChildren(...messages.map(m => {
      const own = m.sender_id === currentUser(t.session);
      const row = el('article', 'chat-message' + (own ? ' own' : ''));
      if (!own) row.append(el('p', 'chat-message-author', m.sender_name || 'Участник'));
      const bubble = el('div', 'chat-bubble');
      if (m.attachment) {
        bubble.append(fileLink(m.attachment), el('span', 'chat-file-size', fileSize(m.attachment.size_bytes)));
      } else {
        bubble.append(el('p', 'chat-message-text', m.text));
      }
      const meta = el('div', 'chat-message-meta');
      meta.append(el('span', '', messageTime(m.send_time)));
      if (own) {
        const readers = (m.read_by || []).filter(id => id !== currentUser(t.session)).length;
        meta.append(el('span', '', readers ? 'Прочитано: ' + readers : 'Отправлено'));
        if (!m.attachment) meta.append(button('Изменить', () => beginEdit(t, m.message_id)));
        meta.append(button('Удалить', () => removeMessage(t, m.message_id)));
      }
      bubble.append(meta);
      row.append(bubble);
      return row;
    }));
    status('chat-history-status', messages.length ? '' : t.loaded ? 'Сообщений пока нет. Напишите первым.' : 'Загрузка сообщений...');
    $('chat-older').hidden = t.before === null;
    if (prepend) history.scrollTop = oldTop + history.scrollHeight - oldHeight;
    else if (bottom || nearBottom) history.scrollTop = history.scrollHeight;
    else history.scrollTop = oldTop;
  }

  function upsert(t, message) {
    const old = t.messages.get(message.message_id);
    // A REST reply and its WebSocket echo can arrive in either order. Do not lose receipts.
    const readers = [...new Set([...(old?.read_by || []), ...(message.read_by || [])])];
    t.messages.set(message.message_id, {...old, ...message, read_by: readers});
  }
  function applyEvent(t, event) {
    if (event.type === 'message_created') upsert(t, event);
    else if (event.type === 'message_deleted') {
      t.messages.delete(event.message_id);
      if (t.editing === event.message_id) cancelEdit(t);
    } else {
      const m = t.messages.get(event.message_id);
      if (!m) return;
      if (event.type === 'message_edited') m.text = event.text;
      else if (event.type === 'message_read') m.read_by = [...new Set([...(m.read_by || []), event.user_id])];
    }
  }
  function receiveEvent(t, event) {
    if (!active(t) || event.chat_id !== t.id) return;
    if (event.type === 'typing') {
      if (event.user_id === currentUser(t.session)) return;
      if (event.is_typing) t.remoteTyping.set(event.user_id, Date.now() + 5000);
      else t.remoteTyping.delete(event.user_id);
      showTyping(t);
      return;
    }
    if (!['message_created', 'message_edited', 'message_deleted', 'message_read'].includes(event.type)) return;
    if (t.loading || t.loadingOlder) t.events.push(event);
    applyEvent(t, event);
    if (t.loaded) renderMessages(t);
    queueList(t.session);
    markReads(t);
  }

  async function syncHistory(t) {
    if (!active(t)) return;
    const version = ++t.version;
    t.loading = true;
    t.loadingOlder = false;
    t.events = [];
    $('chat-older').disabled = true;
    $('chat-history-retry').hidden = true;
    if (!t.loaded) status('chat-history-status', 'Загрузка сообщений...');
    try {
      const result = await request(t.session, '/api/chats/' + t.id + '/messages?limit=50');
      if (!active(t) || version !== t.version) return;
      t.messages = new Map(result.messages.map(m => [m.message_id, m]));
      // Events arriving during this request are replayed over the database snapshot.
      for (const event of t.events) applyEvent(t, event);
      t.before = result.has_more ? result.next_before_id : null;
      const first = !t.loaded;
      t.loaded = true;
      t.events = [];
      renderMessages(t, {bottom: first});
      queueList(t.session);
    } catch (error) {
      if (active(t) && version === t.version) {
        status('chat-history-status', error.message, true);
        $('chat-history-retry').hidden = false;
      }
    } finally {
      if (active(t) && version === t.version) {
        t.loading = false;
        $('chat-older').disabled = false;
        updateComposer(t);
        markReads(t);
      }
    }
  }

  async function loadOlder(t) {
    if (!active(t) || t.loading || t.loadingOlder || t.before === null) return;
    const version = t.version;
    t.loadingOlder = true;
    t.events = [];
    $('chat-older').disabled = true;
    try {
      const result = await request(t.session, '/api/chats/' + t.id + '/messages?limit=50&before_id=' + t.before);
      if (!active(t) || version !== t.version) return;
      for (const m of result.messages) upsert(t, m);
      for (const event of t.events) applyEvent(t, event);
      t.before = result.has_more ? result.next_before_id : null;
      renderMessages(t, {prepend: true});
    } catch (error) {
      if (active(t) && version === t.version) status('chat-history-status', error.message, true);
    } finally {
      if (active(t) && version === t.version) {
        t.loadingOlder = false;
        t.events = [];
        $('chat-older').disabled = false;
        markReads(t);
      }
    }
  }
  async function markReads(t) {
    if (!active(t) || document.hidden || !t.loaded || t.loading || t.marking) return;
    t.marking = true;
    const user = currentUser(t.session);
    let changed = false;
    try {
      const unread = [...t.messages.values()].filter(m => m.sender_id !== user && !(m.read_by || []).includes(user));
      for (let i = 0; i < unread.length && active(t) && !document.hidden; i += 5) {
        await Promise.all(unread.slice(i, i + 5).map(async m => {
          try {
            await request(t.session, '/api/messages/' + m.message_id + '/read', {method: 'POST'});
            if (!active(t)) return;
            applyEvent(t, {type: 'message_read', message_id: m.message_id, user_id: user});
            changed = true;
          } catch { /* A deleted message or broken connection will be reconciled on refresh. */ }
        }));
      }
    } finally {
      t.marking = false;
      if (active(t) && changed) {
        queueList(t.session);
        // A message might have arrived while receipts were being written.
        if ([...t.messages.values()].some(m => m.sender_id !== user && !(m.read_by || []).includes(user))) {
          clearTimeout(t.readTimer);
          t.readTimer = setTimeout(() => markReads(t), 1500);
        }
      }
    }
  }

  function connect(t) {
    if (!active(t)) return;
    status('chat-connection-status', 'Подключение...');
    let socket;
    try {
      socket = new WebSocket((location.protocol === 'https:' ? 'wss:' : 'ws:') + '//' + location.host + '/api/ws/chats/' + t.id);
    } catch {
      status('chat-connection-status', 'Обновление переписки каждые 10 сек.');
      return;
    }
    t.socket = socket;
    socket.onopen = () => {
      if (!active(t) || t.socket !== socket) return;
      t.reconnectDelay = 1000;
      status('chat-connection-status', 'В реальном времени');
      // Close the gap between the HTTP snapshot and the WebSocket handshake.
      syncHistory(t);
    };
    socket.onmessage = event => {
      if (!active(t) || t.socket !== socket) return;
      try { receiveEvent(t, JSON.parse(event.data)); } catch { /* Ignore malformed frames. */ }
    };
    socket.onclose = () => {
      if (!active(t) || t.socket !== socket) return;
      t.sentTyping = false;
      t.remoteTyping.clear();
      showTyping(t);
      status('chat-connection-status', 'Переподключение...');
      t.reconnect = setTimeout(() => connect(t), t.reconnectDelay);
      t.reconnectDelay = Math.min(t.reconnectDelay * 2, 30000);
    };
  }
  function showTyping(t) {
    if (!active(t)) return;
    clearTimeout(t.remoteTypingTimer);
    for (const [id, expiry] of t.remoteTyping) {
      if (expiry <= Date.now()) t.remoteTyping.delete(id);
    }
    const names = (t.session.chats.find(c => c.chat_id === t.id)?.members || [])
      .filter(m => t.remoteTyping.has(m.id)).map(m => m.name);
    $('chat-typing').textContent = t.remoteTyping.size ?
      (names.join(', ') || 'Собеседник') + (t.remoteTyping.size === 1 ? ' печатает...' : ' печатают...') : '';
    if (t.remoteTyping.size) t.remoteTypingTimer = setTimeout(() => showTyping(t), 1000);
  }
  function sendTyping(t) {
    if (!active(t) || t.editing !== null || !$('chat-text').value.trim()) return stopTyping(t);
    if (t.socket?.readyState !== WebSocket.OPEN) return;
    if (!t.sentTyping) {
      t.socket.send(JSON.stringify({type: 'typing', is_typing: true}));
      t.sentTyping = true;
    }
    clearTimeout(t.typingTimer);
    t.typingTimer = setTimeout(() => stopTyping(t), 2000);
  }

  function updateComposer(t) {
    if (!active(t)) return;
    $('chat-send').disabled = !t.loaded || t.busy;
    $('chat-text').disabled = !t.loaded || t.busy;
    $('chat-file-input').disabled = !t.loaded || t.busy || t.editing !== null;
    $('chat-attach').setAttribute('aria-disabled', String($('chat-file-input').disabled));
    $('chat-send').textContent = t.editing === null ? 'Отправить' : 'Сохранить';
    $('chat-editing').hidden = t.editing === null;
  }
  function beginEdit(t, id) {
    if (!active(t) || t.busy) return;
    const m = t.messages.get(id);
    if (!m || m.attachment || m.sender_id !== currentUser(t.session)) return;
    stopTyping(t);
    if (t.editing === null) t.draft = $('chat-text').value;
    t.editing = id;
    $('chat-text').value = m.text;
    status('chat-compose-status');
    updateComposer(t);
    $('chat-text').focus();
  }
  function cancelEdit(t) {
    if (!active(t) || t.editing === null) return;
    t.editing = null;
    $('chat-text').value = t.draft || '';
    t.draft = '';
    updateComposer(t);
  }

  async function perform(t, action) {
    if (!active(t) || t.busy || !t.loaded) return;
    t.busy = true;
    updateComposer(t);
    status('chat-compose-status');
    try { await action(); }
    catch (error) { if (active(t)) status('chat-compose-status', error.message, true); }
    finally { if (active(t)) { t.busy = false; updateComposer(t); } }
  }
  async function submitMessage(t) {
    if (!active(t)) return;
    const text = $('chat-text').value;
    if (!text.trim()) return status('chat-compose-status', 'Введите сообщение.', true);
    const editing = t.editing;
    await perform(t, async () => {
      stopTyping(t);
      if (editing !== null) {
        const result = await request(t.session, '/api/messages/' + editing, {method: 'PATCH', body: {text}});
        if (!active(t)) return;
        receiveEvent(t, {type: 'message_edited', chat_id: t.id, ...result});
        cancelEdit(t);
      } else {
        const result = await request(t.session, '/api/chats/' + t.id + '/messages', {method: 'POST', body: {text}});
        if (!active(t)) return;
        receiveEvent(t, {type: 'message_created', chat_id: t.id, ...result});
        $('chat-text').value = '';
        renderMessages(t, {bottom: true});
      }
    });
  }
  async function removeMessage(t, id) {
    if (!active(t) || t.busy || !window.confirm('Удалить это сообщение?')) return;
    await perform(t, async () => {
      await request(t.session, '/api/messages/' + id, {method: 'DELETE'});
      if (active(t)) receiveEvent(t, {type: 'message_deleted', chat_id: t.id, message_id: id});
    });
  }
  async function upload(t, file) {
    if (!active(t) || t.editing !== null || !file) return;
    if (!file.size || file.size > 10 * 1024 * 1024) return status('chat-compose-status', 'Размер файла должен быть от 1 байта до 10 МБ.', true);
    if (!/\.(pdf|jpe?g|png|txt|docx|xlsx|pptx)$/i.test(file.name)) {
      return status('chat-compose-status', 'Поддерживаются PDF, JPEG, PNG, TXT, DOCX, XLSX и PPTX.', true);
    }
    await perform(t, async () => {
      status('chat-compose-status', 'Отправка файла...');
      const result = await request(t.session, '/api/chats/' + t.id + '/files', {method: 'POST', file});
      if (!active(t)) return;
      receiveEvent(t, {type: 'message_created', chat_id: t.id, ...result});
      status('chat-compose-status');
      renderMessages(t, {bottom: true});
    });
  }

  async function createDialog(s, selected = null) {
    if (!live(s)) return;
    showChats();
    s.createVersion = (s.createVersion || 0) + 1;
    const version = s.createVersion;
    $('chat-contacts').replaceChildren();
    $('chat-create-submit').disabled = true;
    status('chat-create-status', 'Загрузка участников...');
    $('chat-create-hint').textContent = s.user.role === 'tutor' ? 'Выберите одного или нескольких учеников.' : 'Выберите репетитора.';
    if (!$('chat-create-dialog').open) $('chat-create-dialog').showModal();
    try {
      const result = await request(s, '/api/connections');
      if (!live(s) || s.createVersion !== version || !$('chat-create-dialog').open) return;
      const people = result.connections;
      $('chat-contacts').replaceChildren(...people.map(person => {
        const label = el('label', 'chat-contact');
        const input = el('input');
        input.type = s.user.role === 'tutor' ? 'checkbox' : 'radio';
        input.name = 'chat-person';
        input.value = String(person.id);
        input.checked = person.id === selected;
        input.addEventListener('change', () => {
          $('chat-create-submit').disabled = !chosenPeople().length;
        });
        label.append(input, el('span', '', person.name));
        return label;
      }));
      status('chat-create-status', people.length ? '' :
        (s.user.role === 'tutor' ? 'Сначала пригласите ученика в разделе профиля.' : 'У вас пока нет связанного репетитора.'));
      $('chat-create-submit').disabled = !chosenPeople().length;
    } catch (error) {
      if (live(s) && s.createVersion === version) status('chat-create-status', error.message, true);
    }
  }
  const chosenPeople = () => [...$('chat-contacts').querySelectorAll('input:checked')].map(input => Number(input.value));
  function findChat(s, ids) {
    return s.chats.find(chat => {
      const other = (chat.members || []).filter(m => m.id !== currentUser(s)).map(m => m.id);
      return ids.length === other.length && ids.every(id => other.includes(id));
    });
  }
  async function createChat(s) {
    if (!live(s) || s.creating) return;
    const ids = chosenPeople();
    if (!ids.length) return;
    s.creating = true;
    $('chat-create-submit').disabled = true;
    status('chat-create-status', 'Открываем чат...');
    try {
      if (!await refreshList(s)) {
        if (!live(s)) return;
        throw new Error('Не удалось обновить список чатов. Повторите попытку.');
      }
      if (!live(s)) return;
      const existing = findChat(s, ids);
      const result = existing || await request(s, '/api/chats', {method: 'POST', body: {user_ids: ids}});
      if (!live(s)) return;
      $('chat-create-dialog').close();
      openThread(s, result.chat_id);
      refreshList(s);
    } catch (error) {
      if (live(s)) status('chat-create-status', error.message, true);
    } finally {
      if (live(s)) {
        s.creating = false;
        $('chat-create-submit').disabled = !chosenPeople().length;
      }
    }
  }
  async function openPerson(person) {
    const s = session;
    if (!s) return;
    showChats();
    const existing = findChat(s, [person.id]);
    if (existing) openThread(s, existing.chat_id);
    else createDialog(s, person.id);
  }

  async function loadFiles(t, more = false) {
    if (!active(t) || t.filesLoading) return;
    if (!more) {
      t.fileBefore = null;
      $('chat-files-list').replaceChildren();
    }
    t.filesLoading = true;
    $('chat-files-more').disabled = true;
    status('chat-files-status', 'Загрузка файлов...');
    try {
      const result = await request(t.session, '/api/chats/' + t.id + '/files?limit=50' +
        (more && t.fileBefore !== null ? '&before_id=' + t.fileBefore : ''));
      if (!active(t) || !$('chat-files-dialog').open) return;
      for (const file of result.files) {
        const row = el('div', 'chat-file-row');
        row.append(fileLink(file), el('span', 'chat-file-size', fileSize(file.size_bytes) + ' · ' + messageTime(file.send_time)));
        $('chat-files-list').append(row);
      }
      t.fileBefore = result.next_before_id;
      $('chat-files-more').hidden = !result.has_more;
      $('chat-files-more').textContent = 'Показать ещё';
      status('chat-files-status', $('chat-files-list').children.length ? '' : 'В этом чате пока нет файлов.');
    } catch (error) {
      if (active(t)) {
        status('chat-files-status', error.message, true);
        $('chat-files-more').hidden = false;
        $('chat-files-more').textContent = 'Повторить';
      }
    } finally {
      t.filesLoading = false;
      if (active(t)) $('chat-files-more').disabled = false;
    }
  }

  $('nav-profile').addEventListener('click', () => {if (session) {closeThread(); setPage(false);}});
  $('nav-chats').addEventListener('click', showChats);
  $('chat-new').addEventListener('click', () => {if (session) createDialog(session);});
  $('chat-list-retry').addEventListener('click', () => {if (session) refreshList(session);});
  $('chat-back').addEventListener('click', closeThread);
  $('chat-older').addEventListener('click', () => {if (thread) loadOlder(thread);});
  $('chat-history-retry').addEventListener('click', () => {if (thread) syncHistory(thread);});
  $('chat-compose').addEventListener('submit', event => {event.preventDefault(); if (thread) submitMessage(thread);});
  $('chat-text').addEventListener('input', () => {if (thread) sendTyping(thread);});
  $('chat-text').addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && thread) {
      event.preventDefault();
      submitMessage(thread);
    }
  });
  $('chat-text').addEventListener('blur', () => {if (thread) stopTyping(thread);});
  $('chat-edit-cancel').addEventListener('click', () => {if (thread && !thread.busy) cancelEdit(thread);});
  $('chat-file-input').addEventListener('change', () => {
    const file = $('chat-file-input').files[0];
    $('chat-file-input').value = '';
    if (thread) upload(thread, file);
  });
  $('chat-create-form').addEventListener('submit', event => {event.preventDefault(); if (session) createChat(session);});
  $('chat-create-cancel').addEventListener('click', () => {if (!session?.creating) $('chat-create-dialog').close();});
  $('chat-create-dialog').addEventListener('cancel', event => {if (session?.creating) event.preventDefault();});
  $('chat-files').addEventListener('click', () => {
    if (!thread || thread.filesLoading) return;
    $('chat-files-more').hidden = true;
    $('chat-files-dialog').showModal();
    loadFiles(thread);
  });
  $('chat-files-more').addEventListener('click', () => {if (thread) loadFiles(thread, thread.fileBefore !== null);});
  $('chat-files-close').addEventListener('click', () => $('chat-files-dialog').close());
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !session) return;
    refreshList(session);
    if (thread) markReads(thread);
  });
  window.PupaChats = {start, stop, openPerson};
})();
