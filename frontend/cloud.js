(() => {
  const TASKS = [
    ['info', 'Bilgi al'],
    ['code', 'Kod yaz'],
    ['review', 'Revizyon / inceleme'],
    ['debug', 'Hata bul'],
  ];
  const RECOMMENDED_MODELS = {
    anthropic: 'claude-sonnet-4-6',
    openai: 'gpt-4.1',
    gemini: 'gemini-2.5-flash',
    deepseek: 'deepseek-chat',
    groq: 'llama-3.3-70b-versatile',
    openrouter: 'openrouter/auto',
    xai: 'grok-3',
    mistral: 'mistral-small-latest',
    kimi: 'kimi-k2-turbo-preview',
    nvidia: 'meta/llama-3.1-8b-instruct',
  };
  let providers = [];
  let priorityAdvisor = 'gemini';

  async function postAction(action, payload) {
    const response = await fetch(`/api/plugins/cloud_providers/actions/${action}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ payload }),
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      const error = new Error(result.detail || `İstek başarısız (${response.status}).`);
      error.auth = result.auth;
      throw error;
    }
    return result;
  }

  async function loadCatalog() {
    try {
      const [catalog, polRes] = await Promise.all([
        postAction('catalog', {}),
        fetch('/api/plugins/system/actions/get_ai_routing_policy', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ payload: {} }),
        }).then((r) => (r.ok ? r.json() : null)).catch(() => null),
      ]);
      providers = Array.isArray(catalog.providers) ? catalog.providers : [];
      if (polRes?.policy?.priority_advisor) {
        priorityAdvisor = String(polRes.policy.priority_advisor);
      }
    } catch {
      providers = [];
    }
    if (typeof renderModelOptions === 'function') renderModelOptions();
    renderManager();
  }

  function sortedProvidersForAdvisor() {
    return [...providers].sort((a, b) => {
      const aPrio = a.id === priorityAdvisor ? 0 : 1;
      const bPrio = b.id === priorityAdvisor ? 0 : 1;
      if (aPrio !== bPrio) return aPrio - bPrio;
      const aConf = a.configured ? 0 : 1;
      const bConf = b.configured ? 0 : 1;
      return aConf - bConf;
    });
  }

  function modelOptions() {
    return sortedProvidersForAdvisor().map((provider) => ({
      value: `cloud:${provider.id}`,
      label: `☁ ${provider.name}${provider.id === priorityAdvisor ? ' ★ öncelikli danışman' : ''} (${provider.model || RECOMMENDED_MODELS[provider.id] || 'varsayılan'}) · ${provider.configured ? 'oturum açık' : 'oturum yok'}${provider.free_tier ? ' · ücretsiz katman' : ''}`,
    }));
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function appendCard(card) {
    const container = document.querySelector('#messages');
    container.append(card);
    card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function keyForm(auth, onSaved, initialModel) {
    const form = element('form', 'cloud-key-form');
    const input = element('input');
    input.type = 'password';
    input.autocomplete = 'off';
    input.placeholder = `${auth.provider_name} API anahtarını yapıştırın`;
    input.required = true;
    const modelInput = element('input');
    modelInput.type = 'text';
    modelInput.placeholder = 'Varsayılan model ID (opsiyonel)';
    modelInput.value = initialModel || RECOMMENDED_MODELS[auth.provider] || '';
    const save = element('button', 'session-action', 'Kaydet ve devam et');
    save.type = 'submit';
    const status = element('p', 'memory-status');
    form.append(input, modelInput, save, status);
    form.addEventListener('submit', async (event) => {
      event.preventDefault();
      save.disabled = true;
      status.textContent = 'Anahtar ve model yerel olarak kaydediliyor...';
      try {
        const payload = { provider: auth.provider, api_key: input.value.trim() };
        if (modelInput.value.trim()) payload.model = modelInput.value.trim();
        await postAction('save_key', payload);
        input.value = '';
        status.textContent = 'Oturum kaydedildi.';
        await loadCatalog();
        form.closest('.cloud-card')?.classList.add('resolved');
        if (onSaved) await onSaved();
      } catch (error) {
        status.textContent = error.message;
        save.disabled = false;
      }
    });
    return form;
  }

  function renderAuthRequired(auth, retry) {
    if (!auth) return;
    const card = element('div', 'message assistant cloud-card');
    card.append(element('p', '', auth.question));
    const actions = element('div', 'cloud-actions');
    const yes = element('button', 'session-action', 'Evet, oturum açabilirim');
    const no = element('button', 'session-action danger', 'Hayır, vazgeç');
    yes.type = 'button';
    no.type = 'button';
    actions.append(yes, no);
    card.append(actions);
    yes.addEventListener('click', () => {
      actions.remove();
      const guide = element('p', 'memory-status');
      guide.append(`1) ${auth.provider_name} sayfasında oturum açın. 2) API anahtarı oluşturun. 3) Anahtar ve modeli aşağıya girin. `);
      const safeKeyUrl = typeof auth.key_url === 'string' && /^https?:\/\//i.test(auth.key_url) ? auth.key_url : '';
      if (safeKeyUrl) {
        const link = element('a', '', 'API anahtarı sayfasını aç');
        link.href = safeKeyUrl;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        guide.append(link);
      }
      card.append(guide, keyForm(auth, retry, RECOMMENDED_MODELS[auth.provider]));
      if (safeKeyUrl) window.open(safeKeyUrl, '_blank', 'noopener,noreferrer');
    });
    no.addEventListener('click', () => {
      actions.remove();
      card.append(element('p', 'memory-status', 'Anlaşıldı; istek durduruldu ve hiçbir veri gönderilmedi.'));
    });
    appendCard(card);
  }

  async function consult(form, question, previousAnswer) {
    const selected = [...form.querySelectorAll('input[name="cloud-provider"]:checked')].map((input) => input.value);
    const status = form.querySelector('.memory-status');
    if (!selected.length) {
      status.textContent = 'En az bir sağlayıcı seçin.';
      return;
    }
    const task = form.querySelector('select').value;
    const includePrevious = form.querySelector('input[name="include-previous"]').checked;
    const button = form.querySelector('button[type="submit"]');
    button.disabled = true;
    status.textContent = `${selected.length} sağlayıcıya soruluyor...`;
    try {
      const result = await postAction('consult', {
        providers: selected,
        task,
        message: question,
        previous_answer: includePrevious && previousAnswer ? previousAnswer : null,
      });
      status.textContent = 'Yanıtlar geldi.';
      for (const item of result.results || []) {
        if (item.status === 'ok') {
          addMessage(`☁ ${item.provider_name} (${item.model})\n\n${item.content}`, 'assistant');
        } else if (item.status === 'auth_required') {
          renderAuthRequired(item, () => consult(form, question, previousAnswer));
        } else {
          addMessage(`☁ ${item.provider_name}: ${item.error}`, 'assistant', true);
        }
      }
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  function consultForm(question, previousAnswer, suggested) {
    const form = element('form', 'cloud-consult-form');
    form.append(element('strong', '', 'Başka yapay zekâya sor (Öncelikli Danışman: Gemini)'));
    const list = element('div', 'cloud-provider-list');
    const ordered = sortedProvidersForAdvisor();
    const effectiveSuggested = Array.isArray(suggested) && suggested.length ? suggested : [priorityAdvisor];
    for (const provider of ordered) {
      const label = element('label', 'cloud-provider-option');
      const input = element('input');
      input.type = 'checkbox';
      input.name = 'cloud-provider';
      input.value = provider.id;
      input.checked = effectiveSuggested.includes(provider.id) && provider.configured;
      const advisorTag = provider.id === priorityAdvisor ? ' · ★ öncelikli danışman' : '';
      label.append(input, ` ${provider.name}${provider.configured ? ' ✓' : ' · oturum yok'}${advisorTag}`);
      list.append(label);
    }
    const task = element('select');
    for (const [value, text] of TASKS) task.add(new Option(text, value));
    const previous = element('label', 'cloud-provider-option');
    const previousInput = element('input');
    previousInput.type = 'checkbox';
    previousInput.name = 'include-previous';
    previousInput.checked = Boolean(previousAnswer);
    previousInput.disabled = !previousAnswer;
    previous.append(previousInput, ' Yerel yanıtı da gönder (revize/hata bulma için)');
    const send = element('button', 'session-action', 'Seçilenlere sor');
    send.type = 'submit';
    form.append(
      element('p', 'memory-status', 'Soru yalnızca seçtiğiniz sağlayıcılara gönderilir; oturumu olmayanlar durur ve oturum açmanız istenir.'),
      list, task, previous, send, element('p', 'memory-status'),
    );
    form.addEventListener('submit', (event) => {
      event.preventDefault();
      consult(form, question, previousAnswer);
    });
    return form;
  }

  function renderAnswerActions(question, answer, suggestion) {
    if (!providers.length) return;
    const row = element('div', 'message tool-activity cloud-answer-actions');
    if (suggestion?.reason) row.append(element('p', '', suggestion.reason));
    const button = element('button', 'session-action', 'Başka yapay zekâya sor');
    button.type = 'button';
    row.append(button);
    const suggested = (suggestion?.providers || []).map((item) => item.id);
    button.addEventListener('click', () => {
      button.remove();
      row.append(consultForm(question, answer, suggested));
    });
    appendCard(row);
  }

  function renderManager() {
    const panel = document.querySelector('#cloud-provider-panel');
    if (!panel) return;
    const list = panel.querySelector('.cloud-manager-list');
    list.replaceChildren();
    for (const provider of providers) {
      const row = element('div', 'cloud-manager-row');
      row.append(element('span', '', `${provider.name}${provider.free_tier ? ' · ücretsiz katman' : ''}`));
      row.append(element('span', 'memory-status', provider.configured
        ? `oturum açık (${provider.key_source === 'env' ? 'ortam değişkeni' : 'yerel'}) · ${provider.model}`
        : `oturum yok · önerilen: ${provider.model || RECOMMENDED_MODELS[provider.id] || '-'}`));
      if (provider.configured) {
        const modelsBtn = element('button', 'session-action', 'Modelleri gör');
        modelsBtn.type = 'button';
        modelsBtn.addEventListener('click', async () => {
          modelsBtn.disabled = true;
          try {
            const res = await postAction('models', { provider: provider.id });
            const names = Array.isArray(res.models) ? res.models.slice(0, 12).join(', ') : 'liste yok';
            row.append(element('p', 'memory-status', `${provider.name} modelleri (${(res.models || []).length}): ${names}`));
          } catch (error) {
            row.append(element('p', 'memory-status', error.message));
          } finally {
            modelsBtn.disabled = false;
          }
        });
        row.append(modelsBtn);
        if (provider.key_source === 'ui') {
          const remove = element('button', 'session-action danger', 'Oturumu kapat');
          remove.type = 'button';
          remove.addEventListener('click', async () => {
            if (!window.confirm(`${provider.name} anahtarı silinsin mi?`)) return;
            await postAction('remove_key', { approved: true, provider: provider.id });
            await loadCatalog();
          });
          row.append(remove);
        }
      } else {
        const login = element('button', 'session-action', 'Oturum aç');
        login.type = 'button';
        login.addEventListener('click', () => {
          row.append(keyForm({ provider: provider.id, provider_name: provider.name }, null, provider.model));
          login.remove();
          if (typeof provider.key_url === 'string' && /^https?:\/\//i.test(provider.key_url)) {
            window.open(provider.key_url, '_blank', 'noopener,noreferrer');
          }
        });
        row.append(login);
      }
      list.append(row);
    }
  }

  window.DeepPandaCloud = { modelOptions, renderAuthRequired, renderAnswerActions, reload: loadCatalog };
  loadCatalog();
})();
