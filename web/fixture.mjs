import { connect } from './app.mjs';
import { apiClient } from './client.mjs';

const form = document.querySelector('#fixture-connect');
form.addEventListener('submit', async event => {
  event.preventDefault();
  const token = form.elements.token.value.trim();
  form.reset();
  const submit = form.querySelector('button');
  submit.disabled = true;
  try {
    await connect(apiClient(location.origin, token));
  } finally {
    submit.disabled = false;
  }
});
