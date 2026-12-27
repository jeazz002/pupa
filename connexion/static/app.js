'use strict';
const $ = id => document.getElementById(id);
const state = {mode: 'login', role: 'tutor', user: null, pending: null, csrf: '', loggingOut: false,
  invitation: new URLSearchParams(location.hash.slice(1)).get('invite') || '',
  verificationToken: new URLSearchParams(location.hash.slice(1)).get('verify') || ''};
let resendTimer = null;

async function api(path, {method = 'GET', body, file, signal} = {}) {
  const requestUser = state.user;
  const requestCsrf = state.csrf;
  let response;
  try {
    response = await fetch(path, {
      method, credentials: 'same-origin',
      headers: {'Content-Type': file ? 'application/octet-stream' : 'application/json', 'X-App-Request': '1', 'X-CSRF-Token': state.csrf,
        ...(file ? {'X-File-Name': encodeURIComponent(file.name)} : {})},
      signal, ...(file ? {body: file} : body !== undefined ? {body: JSON.stringify(body)} : {})
    });
  } catch {
    throw new Error('Не удалось связаться с сервером. Проверьте подключение и повторите попытку.');
  }
  const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось выполнить запрос. Попробуйте ещё раз.');
    error.status = response.status;
    error.retryAfter = Number(response.headers.get('Retry-After') || 0);
    if (response.status === 401 && state.user === requestUser && state.csrf === requestCsrf && (state.user || state.pending)) {
      state.user = null;
      state.pending = null;
      state.csrf = '';
      showAuth();
      message('form-error', 'Сессия завершена. Войдите снова.', true);
    }
    throw error;
  }
  return data;
}

function message(id, text, error = false) {
  const node = $(id);
  node.textContent = text;
  node.hidden = !text;
  node.classList.toggle('error', error);
}

function setMode(mode) {
  state.mode = mode;
  const register = mode === 'register';
  $('login-tab').setAttribute('aria-selected', String(!register));
  $('register-tab').setAttribute('aria-selected', String(register));
  $('login-tab').tabIndex = register ? -1 : 0;
  $('register-tab').tabIndex = register ? 0 : -1;
  $('registration-fields').hidden = !register;
  $('name').disabled = !register;
  $('name').required = register;
  $('login-label').textContent = register ? 'Электронная почта' : 'Логин или электронная почта';
  $('login').type = register ? 'email' : 'text';
  $('login').autocomplete = register ? 'email' : 'username';
  $('form-title').textContent = register ? 'Начнём с знакомства.' : 'С возвращением.';
  $('form-subtitle').textContent = register ? 'Создайте своё пространство для занятий.' : 'Войдите, чтобы продолжить обучение.';
  $('password').autocomplete = register ? 'new-password' : 'current-password';
  $('password').minLength = register ? 12 : 1;
  $('password').placeholder = register ? 'Придумайте надёжный пароль' : 'Введите пароль';
  $('password-hint').hidden = !register;
  $('submit').textContent = register ? 'Создать аккаунт' : 'Войти в аккаунт';
  $('signup-note').hidden = register;
  message('form-error', '');
  updateRole();
}

function updateRole() {
  document.querySelectorAll('[data-role]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.role === state.role)));
  $('invite-hint').hidden = state.role !== 'student';
  $('invite-hint').textContent = state.invitation ? 'Вы приглашены преподавателем. Связь появится после регистрации.' : 'Откройте ссылку от репетитора, чтобы создать аккаунт ученика.';
}

function showAuth() {
  window.PupaChats?.stop();
  $('auth-screen').hidden = false;
  $('account-screen').hidden = true;
  $('verification-screen').hidden = true;
  stopResendTimer();
  document.title = 'connexion — пространство для занятий';
  $('password').value = '';
  $('brand-link').setAttribute('aria-label', 'connexion — на главную');
}

async function showAccount() {
  $('auth-screen').hidden = true;
  $('account-screen').hidden = false;
  $('verification-screen').hidden = true;
  state.pending = null;
  stopResendTimer();
  document.title = 'Мой профиль — connexion';
  $('brand-link').setAttribute('aria-label', 'connexion — выйти из аккаунта');
  $('greeting').textContent = 'Здравствуйте, ' + state.user.name.split(/\s+/)[0] + '.';
  $('account-role').textContent = state.user.role === 'tutor' ? 'Кабинет репетитора' : 'Кабинет ученика';
  $('account-login').textContent = state.user.login;
  $('account-email').textContent = state.user.email ? 'Почта подтверждена: ' + state.user.email : '';
  $('profile-name').value = state.user.name;
  $('connections-title').textContent = state.user.role === 'tutor' ? 'Мои ученики' : 'Мои преподаватели';
  $('invitation-controls').hidden = state.user.role !== 'tutor';
  $('invite-result').hidden = true;
  $('password-form').reset();
  ['profile-message', 'password-message', 'invite-message'].forEach(id => message(id, ''));
  $('connections-list').replaceChildren();
  window.PupaChats?.start(state.user, api);
  try {
    const data = await api('/api/connections');
    if (!state.user) return;
    if (!data.connections.length) {
      const empty = document.createElement('p');
      empty.className = 'muted';
      empty.textContent = state.user.role === 'tutor' ? 'Пока здесь никого нет. Пригласите первого ученика по личной ссылке.' : 'Преподаватель появится здесь после регистрации по его приглашению.';
      $('connections-list').append(empty);
    }
    data.connections.forEach(person => {
      const row = document.createElement('div');
      row.className = 'connection';
      const avatar = document.createElement('span');
      avatar.className = 'connection-avatar';
      avatar.setAttribute('aria-hidden', 'true');
      avatar.textContent = person.name.slice(0, 1).toUpperCase();
      const name = document.createElement('span');
      name.className = 'connection-name';
      name.textContent = person.name;
      row.append(avatar, name);
      if (window.PupaChats) {
        const open = document.createElement('button');
        open.type = 'button';
        open.className = 'chat-small-button connection-chat';
        open.textContent = 'Написать';
        open.addEventListener('click', () => window.PupaChats.openPerson(person));
        row.append(open);
      }
      $('connections-list').append(row);
    });
  } catch (error) {
    const text = document.createElement('p');
    text.className = 'message error';
    text.textContent = error.message;
    $('connections-list').replaceChildren(text);
  }
}

async function busy(button, action, pending = 'Подождите…') {
  const original = button.textContent;
  button.disabled = true;
  button.textContent = pending;
  try { await action(); } finally { button.disabled = false; button.textContent = original; }
}

$('login-tab').addEventListener('click', () => setMode('login'));
$('register-tab').addEventListener('click', () => setMode('register'));
$('signup-link').addEventListener('click', () => {setMode('register'); $('name').focus();});
document.querySelector('.auth-tabs').addEventListener('keydown', event => {
  if (['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) {
    event.preventDefault();
    const mode = event.key === 'Home' ? 'login' : event.key === 'End' ? 'register' : state.mode === 'login' ? 'register' : 'login';
    setMode(mode);
    $(mode + '-tab').focus();
  }
});
document.querySelectorAll('[data-role]').forEach(button => button.addEventListener('click', () => {state.role = button.dataset.role; updateRole();}));
$('show-password').addEventListener('click', () => {
  const visible = $('password').type === 'password';
  $('password').type = visible ? 'text' : 'password';
  $('show-password').setAttribute('aria-pressed', String(visible));
  $('show-password').setAttribute('aria-label', visible ? 'Скрыть пароль' : 'Показать пароль');
});

$('auth-form').addEventListener('submit', async event => {
  event.preventDefault();
  message('form-error', '');
  if (state.mode === 'register' && state.role === 'student' && !state.invitation) {
    message('form-error', 'Попросите репетитора прислать ссылку и откройте её для регистрации.', true);
    return;
  }
  const body = {login: $('login').value, password: $('password').value, remember: $('remember').checked};
  if (state.mode === 'register') Object.assign(body, {name: $('name').value, role: state.role, invitation: state.invitation || null});
  await busy($('submit'), async () => {
    try {
      const data = await api('/api/auth/' + (state.mode === 'register' ? 'register' : 'login'), {method: 'POST', body});
      state.csrf = data.csrf;
      $('auth-form').reset();
      history.replaceState(null, '', '/');
      state.invitation = '';
      if (data.verification_required) {
        showVerificationPending(data);
        if (data.mail_sent) startResendTimer(60);
        if (data.mail_sent === false) message('verification-message', 'Аккаунт создан, но письмо не отправлено. Попробуйте отправить его повторно.', true);
        window.scrollTo(0, 0);
        return;
      }
      state.user = data.user;
      await showAccount();
      window.scrollTo(0, 0);
    } catch (error) {message('form-error', error.message, true);}
  }, state.mode === 'register' ? 'Создаём аккаунт…' : 'Входим…');
});

function clearAccount() {
  state.user = null;
  state.csrf = '';
  state.pending = null;
  state.verificationToken = '';
  stopResendTimer();
  state.invitation = '';
  state.role = 'tutor';
  $('auth-form').reset();
  $('profile-form').reset();
  $('password-form').reset();
  $('connections-list').replaceChildren();
  $('invitation-url').value = '';
  $('invite-result').hidden = true;
  ['greeting', 'account-role', 'account-login', 'account-email', 'verification-address'].forEach(id => {$(id).textContent = '';});
  $('password').type = 'password';
  $('show-password').setAttribute('aria-pressed', 'false');
  $('show-password').setAttribute('aria-label', 'Показать пароль');
  history.replaceState(null, '', '/');
  setMode('login');
  showAuth();
  window.scrollTo(0, 0);
  $('login').focus();
}

async function logout() {
  if (state.loggingOut || (!state.user && !state.pending)) return;
  state.loggingOut = true;
  $('brand-link').setAttribute('aria-busy', 'true');
  try {
    await busy($('logout'), async () => {
      try {
        await api('/api/auth/logout', {method: 'POST'});
      } catch (error) {
        // An expired session is already signed out on the server.
        if (error.status !== 401) throw error;
      }
      clearAccount();
    });
  } catch (error) {
    openDialog('Не удалось выйти', error.message);
  } finally {
    state.loggingOut = false;
    $('brand-link').setAttribute('aria-busy', 'false');
  }
}

$('logout').addEventListener('click', logout);
$('brand-link').addEventListener('click', event => {
  if (!state.user && !state.pending && !state.loggingOut) return;
  // Prevent a reload: restoring its cookie would immediately reopen the account.
  event.preventDefault();
  return logout();
});

$('profile-form').addEventListener('submit', async event => {
  event.preventDefault();
  await busy(event.submitter, async () => {
    try {
      const data = await api('/api/profile', {method: 'PATCH', body: {name: $('profile-name').value}});
      state.user = data.user;
      $('greeting').textContent = 'Здравствуйте, ' + data.user.name.split(/\s+/)[0] + '.';
      message('profile-message', 'Изменения сохранены.');
    } catch (error) {message('profile-message', error.message, true);}
  });
});

$('password-form').addEventListener('submit', async event => {
  event.preventDefault();
  await busy(event.submitter, async () => {
    try {
      const data = await api('/api/auth/password', {method: 'POST', body: {current_password: $('current-password').value, new_password: $('new-password').value}});
      state.csrf = data.csrf;
      $('password-form').reset();
      message('password-message', 'Пароль изменён. Остальные устройства вышли из аккаунта.');
    } catch (error) {message('password-message', error.message, true);}
  });
});

$('create-invitation').addEventListener('click', async () => {
  await busy($('create-invitation'), async () => {
    try {
      const data = await api('/api/invitations', {method: 'POST'});
      $('invitation-url').value = data.url;
      $('invite-result').hidden = false;
      message('invite-message', 'Отправьте ссылку одному ученику. Она действует 7 дней.');
    } catch (error) {message('invite-message', error.message, true);}
  });
});
$('copy-invitation').addEventListener('click', async () => {
  try {
    await navigator.clipboard.writeText($('invitation-url').value);
    message('invite-message', 'Ссылка скопирована.');
  } catch {
    $('invitation-url').focus();
    $('invitation-url').select();
    message('invite-message', 'Скопируйте выделенную ссылку вручную.');
  }
});

function openDialog(title, text) {
  $('dialog-title').textContent = title;
  $('dialog-text').textContent = text;
  $('info-dialog').showModal();
}
$('about-open').addEventListener('click', () => openDialog('Быть на связи.', 'connexion — пространство для репетиторов, которые уже работают со своими учениками.\n\nСейчас доступны вход, регистрация, личный профиль, приглашение учеников и чаты с файлами. Расписание и домашние задания находятся в разработке.'));
$('privacy-open').addEventListener('click', () => openDialog('Ваши данные.', 'Логин и имя хранятся в зашифрованном виде. Пароль сохраняется только в виде хеша: прочитать или восстановить исходный пароль из базы нельзя.\n\nМы используем cookie для входа в аккаунт. На этом сайте нет рекламных трекеров. Если устройство общее, не включайте «Запомнить меня» и выходите после работы.'));
$('dialog-close').addEventListener('click', () => $('info-dialog').close());
$('info-dialog').addEventListener('click', event => {if (event.target === $('info-dialog')) {const r = $('info-dialog').getBoundingClientRect(); if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) $('info-dialog').close();}});
$('year').textContent = String(new Date().getFullYear());

async function restoreSession() {
  if (state.verificationToken) {
    showVerificationLink();
    return;
  }
  if (state.invitation) {state.role = 'student'; setMode('register');}
  try {
    const data = await api('/api/auth/me');
    if (data.verification_required) {
      state.csrf = data.csrf;
      showVerificationPending(data);
      return;
    }
    if (state.invitation) {
      message('form-error', 'Вы уже вошли в другой аккаунт. Сначала выйдите, затем откройте приглашение заново.', true);
      openDialog('Приглашение ученика', 'На этом устройстве уже выполнен вход. Выйдите из текущего аккаунта и снова откройте ссылку приглашения, чтобы зарегистрировать ученика.');
    }
    state.user = data.user;
    state.csrf = data.csrf;
    await showAccount();
  } catch (error) {
    if (error.status !== 401) message('form-error', error.message, true);
  }
}

function stopResendTimer() {
  if (resendTimer !== null) clearInterval(resendTimer);
  resendTimer = null;
  $('verification-resend').disabled = false;
  $('verification-cooldown').hidden = true;
}

function startResendTimer(seconds) {
  stopResendTimer();
  const deadline = Date.now() + seconds * 1000;
  const update = () => {
    const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    $('verification-resend').disabled = remaining > 0;
    $('verification-cooldown').hidden = remaining === 0;
    $('verification-cooldown').textContent = 'Повторная отправка через ' + remaining + ' сек.';
    if (!remaining) stopResendTimer();
  };
  update();
  resendTimer = setInterval(update, 1000);
}

function showVerificationFrame() {
  window.PupaChats?.stop();
  $('auth-screen').hidden = true;
  $('account-screen').hidden = true;
  $('verification-screen').hidden = false;
  $('verification-pending').hidden = true;
  $('verification-confirm').hidden = true;
  $('verification-back').hidden = true;
  message('verification-message', '');
  document.title = 'Подтверждение почты — connexion';
}

function showVerificationPending(data) {
  state.user = null;
  state.pending = data;
  showVerificationFrame();
  $('verification-title').textContent = 'Подтвердите почту.';
  $('verification-description').textContent = data.email_required
    ? 'Для доступа к кабинету добавьте электронную почту. Мы отправим ссылку для подтверждения.'
    : data.local_delivery_only && !data.mail_preview_url ? 'В этом предпросмотре письмо получает владелец сайта. Попросите его передать вам ссылку для подтверждения адреса.'
    : data.mail_sent ? 'Отправили письмо со ссылкой. Откройте его и подтвердите адрес. Ссылка действует 30 минут.'
    : 'Для доступа к кабинету подтвердите этот адрес. Откройте письмо или запросите новую ссылку.';
  $('verification-address').textContent = data.email || '';
  $('verification-address').hidden = !data.email;
  $('verification-pending').hidden = false;
  $('verification-email-form').hidden = !data.email_required;
  $('verification-resend').hidden = data.email_required;
  $('verification-change').hidden = data.email_required;
  $('verification-preview').hidden = !data.mail_preview_url;
  if (data.mail_preview_url) $('verification-mailbox').href = data.mail_preview_url;
  $('verification-email').value = data.email || '';
  $('brand-link').setAttribute('aria-label', 'connexion — выйти из аккаунта');
  if (data.resend_after > 0) startResendTimer(data.resend_after);
}

function showVerificationLink() {
  showVerificationFrame();
  $('verification-title').textContent = 'Подтвердите адрес.';
  $('verification-description').textContent = 'Нажмите кнопку, чтобы подтвердить электронную почту для вашего аккаунта connexion.';
  $('verification-address').hidden = true;
  $('verification-confirm').hidden = false;
  $('verification-back').hidden = false;
  $('verification-back').textContent = 'Вернуться ко входу';
}

async function sendVerification(button, email) {
  const pending = state.pending;
  if (!pending || state.loggingOut) return;
  let updatedPending = pending;
  let cooldown = 0;
  await busy(button, async () => {
    try {
      const data = await api('/api/auth/verification/send', {method: 'POST', body: email ? {email} : {}});
      if (state.pending !== pending || state.loggingOut) return;
      showVerificationPending(data);
      updatedPending = data;
      message('verification-message', data.local_delivery_only && !data.mail_preview_url
        ? 'Письмо создано в тестовом ящике владельца сайта. Попросите его передать ссылку.'
        : 'Письмо отправлено. Проверьте входящие и папку «Спам».');
      cooldown = 60;
    } catch (error) {
      if (state.pending === pending && !state.loggingOut) {
        message('verification-message', error.message, true);
        cooldown = error.retryAfter || 0;
      }
    }
  }, 'Отправляем…');
  if (cooldown && state.pending === updatedPending && !state.loggingOut) startResendTimer(cooldown);
}

$('verification-email-form').addEventListener('submit', async event => {
  event.preventDefault();
  await sendVerification(event.submitter, $('verification-email').value);
});
$('verification-resend').addEventListener('click', () => sendVerification($('verification-resend')));
$('verification-change').addEventListener('click', () => {
  $('verification-email-form').hidden = false;
  $('verification-resend').hidden = true;
  $('verification-change').hidden = true;
  $('verification-email').focus();
});
$('verification-logout').addEventListener('click', logout);
$('verification-confirm-button').addEventListener('click', async () => {
  await busy($('verification-confirm-button'), async () => {
    try {
      await api('/api/auth/verify-email', {method: 'POST', body: {token: state.verificationToken}});
      state.verificationToken = '';
      state.pending = null;
      state.user = null;
      state.csrf = '';
      history.replaceState(null, '', '/');
      $('verification-confirm').hidden = true;
      $('verification-title').textContent = 'Почта подтверждена.';
      $('verification-description').textContent = 'Теперь войдите с паролем, чтобы открыть личный кабинет.';
      $('verification-back').textContent = 'Перейти ко входу';
      $('verification-back').hidden = false;
    } catch (error) {
      message('verification-message', error.message, true);
    }
  }, 'Подтверждаем…');
});
$('verification-back').addEventListener('click', () => {
  state.verificationToken = '';
  history.replaceState(null, '', '/');
  setMode('login');
  showAuth();
  $('login').focus();
});
restoreSession();
