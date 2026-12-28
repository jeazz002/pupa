const token = location.hash.slice(1);
const field = document.querySelector('input');
const button = document.querySelector('button');
if (token) {
  history.replaceState(null, '', '/reset');
  field.type = 'password'; field.autocomplete = 'new-password';
  field.minLength = 12; field.maxLength = 128;
  document.querySelector('#label').textContent = 'Новый пароль (от 12 символов)';
  button.textContent = 'Сохранить пароль';
}
document.querySelector('form').onsubmit = async event => {
  event.preventDefault();
  button.disabled = true;
  const result = document.querySelector('#result');
  try {
    const response = await fetch('/api/auth/reset/' + (token ? 'confirm' : 'request'), {
      method:'POST', headers:{'Content-Type':'application/json','X-App-Request':'1'},
      body:JSON.stringify(token ? {token,password:field.value} : {email:field.value})
    });
    if (response.status === 204) {
      field.value = ''; document.querySelector('form').hidden = true;
      result.textContent = 'Пароль изменён. Войдите с новым паролем.';
    } else result.textContent = (await response.json()).detail;
  } catch { result.textContent = 'Сервис недоступен. Попробуйте позже.'; }
  finally {button.disabled = false;}
};
