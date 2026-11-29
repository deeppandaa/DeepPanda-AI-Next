(() => {
  const origFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const token = sessionStorage.getItem('dp_saas_jwt');
    const urlStr = typeof input === 'string' ? input : (input && input.url) || '';
    if (token && (urlStr.startsWith('/api/') || urlStr.startsWith(`${window.location.origin}/api/`))) {
      const headers = new Headers(init.headers || (input instanceof Request ? input.headers : undefined));
      if (!headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${token}`);
      }
      return origFetch(input, { ...init, headers });
    }
    return origFetch(input, init);
  };
})();

const fileInput = document.querySelector('#pe-file');
const dropZone = document.querySelector('#drop-zone');
const fileName = document.querySelector('#file-name');
const fileMeta = document.querySelector('#file-meta');
const approvedInput = document.querySelector('#pe-approved');
const inspectButton = document.querySelector('#inspect-button');
const analysisStatus = document.querySelector('#analysis-status');
const results = document.querySelector('#results');
const tabs = [...document.querySelectorAll('.view-tab')];
const pageSize = 100;
let selectedFile = null;
let analysisResult = null;
let activeInstructionPage = 0;

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function updateAvailability() {
  inspectButton.disabled = !selectedFile || !approvedInput.checked;
}

function setSelectedFile(file) {
  selectedFile = file || null;
  analysisResult = null;
  fileName.textContent = selectedFile?.name || 'Dosya seçilmedi';
  fileMeta.textContent = selectedFile
    ? `${formatBytes(selectedFile.size)} · ${selectedFile.name.split('.').pop()?.toUpperCase() || 'PE adayı'}`
    : 'Windows PE · en fazla 10 MB';
  analysisStatus.textContent = selectedFile ? 'Yerel incelemeye hazır.' : 'Başlamak için PE dosyası seç.';
  results.hidden = true;
  updateAvailability();
}

function bytesToBase64(bytes) {
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
}

function makeCell(value, className = '') {
  const cell = document.createElement('td');
  cell.textContent = value ?? '—';
  if (className) cell.className = className;
  return cell;
}

function renderFacts(result, metadata, analysis) {
  document.querySelector('#sample-title').textContent = result.filename;
  document.querySelector('#sample-hash').textContent = `SHA-256 · ${result.sha256}`;
  const archLabel = metadata.bits ? `${metadata.architecture || 'universal'} · ${metadata.bits}-bit` : (metadata.architecture || (Array.isArray(metadata.slices) ? `${metadata.slices.length} fat slice` : '—'));
  const entryRva = typeof metadata.entrypoint_rva === 'number'
    ? `0x${metadata.entrypoint_rva.toString(16)}`
    : (typeof metadata.entrypoint === 'number' ? `0x${metadata.entrypoint.toString(16)}` : '—');
  const imgBase = typeof metadata.image_base === 'number' ? `0x${metadata.image_base.toString(16)}` : '—';
  const facts = [
    ['FORMAT', metadata.format || '—'],
    ['ARCH', archLabel],
    ['SIZE', formatBytes(result.size_bytes)],
    ['ENTRY RVA', entryRva],
    ['IMAGE BASE', imgBase],
    ['ENTRY VA', analysis.entrypoint || '—'],
  ];
  const list = document.querySelector('#sample-facts');
  list.replaceChildren();
  for (const [label, value] of facts) {
    const item = document.createElement('div');
    const term = document.createElement('dt');
    term.textContent = label;
    const definition = document.createElement('dd');
    definition.textContent = value;
    item.append(term, definition);
    list.append(item);
  }
}

function renderSections(metadata) {
  const body = document.querySelector('#sections-body');
  body.replaceChildren();
  const sections = Array.isArray(metadata.sections) ? metadata.sections : [];
  for (const section of sections) {
    const row = document.createElement('tr');
    row.append(
      makeCell(section.name, 'mono-cell'),
      makeCell(Number(section.virtual_size ?? section.size ?? 0).toLocaleString()),
      makeCell(Number(section.file_size ?? section.size ?? 0).toLocaleString()),
      makeCell(section.executable === null || section.executable === undefined ? '—' : section.executable ? 'Yes' : 'No'),
    );
    body.append(row);
  }
  document.querySelector('#section-count').textContent = `${sections.length} bölüm${metadata.truncated_sections ? ' · sınırlandı' : ''}`;
  document.querySelector('#subsystem-value').textContent = metadata.subsystem || '—';
  document.querySelector('#dll-characteristics').textContent = metadata.dll_characteristics?.join(' · ') || '—';
}

function getActiveAnalysis(metadata) {
  return metadata.static_analysis || (Array.isArray(metadata.slices) && metadata.slices[0]?.static_analysis) || {
    instructions: [],
    strings: [],
    symbols: { functions: [], exports: [] },
  };
}

function renderInstructionPage() {
  const analysis = getActiveAnalysis(analysisResult.metadata);
  const instructions = Array.isArray(analysis.instructions) ? analysis.instructions : [];
  const pageCount = Math.max(1, Math.ceil(instructions.length / pageSize));
  activeInstructionPage = Math.min(activeInstructionPage, pageCount - 1);
  const start = activeInstructionPage * pageSize;
  const body = document.querySelector('#instructions-body');
  body.replaceChildren();
  for (const instruction of instructions.slice(start, start + pageSize)) {
    const row = document.createElement('tr');
    row.append(
      makeCell(instruction.address, 'mono-cell'),
      makeCell(instruction.bytes, 'mono-cell'),
      makeCell(instruction.mnemonic, 'mono-cell'),
      makeCell(instruction.operands, 'mono-cell'),
    );
    body.append(row);
  }
  document.querySelector('#instruction-page-label').textContent = `${instructions.length} talimat`;
  document.querySelector('#page-position').textContent = `${activeInstructionPage + 1} / ${pageCount}`;
  document.querySelector('#previous-page').disabled = activeInstructionPage === 0;
  document.querySelector('#next-page').disabled = activeInstructionPage >= pageCount - 1;
  document.querySelector('#disassembly-note').textContent = analysis.disassembly_truncated
    ? 'Yanıt talimat veya bayt sınırına ulaştı.'
    : `Entrypoint ${analysis.entrypoint || 'yok'} · çalıştırılabilir bölümlerin sonu.`;
}

function renderStrings() {
  if (!analysisResult) return;
  const analysis = getActiveAnalysis(analysisResult.metadata);
  const allStrings = Array.isArray(analysis.strings) ? analysis.strings : [];
  const query = document.querySelector('#string-filter').value.trim().toLowerCase();
  const strings = allStrings.filter((entry) => (
    !query || entry.value.toLowerCase().includes(query) || entry.offset.toLowerCase().includes(query)
  ));
  const body = document.querySelector('#strings-body');
  body.replaceChildren();
  for (const entry of strings) {
    const row = document.createElement('tr');
    row.append(makeCell(entry.offset, 'mono-cell'), makeCell(entry.encoding, 'mono-cell'), makeCell(entry.value));
    body.append(row);
  }
  document.querySelector('#strings-count').textContent = `${strings.length} gösteriliyor · ${allStrings.length} çıkarıldı`;
  document.querySelector('#strings-note').textContent = analysis.strings_truncated
    ? 'Yanıt metin dizisi sınırına ulaştı.'
    : 'Yalnızca yazdırılabilir ASCII ve UTF-16LE dizileri listelenir.';
}

function renderImports(metadata) {
  const container = document.querySelector('#imports-list');
  container.replaceChildren();
  const rawImports = metadata.imports || metadata.libraries || [];
  const imports = rawImports.map((lib) => (typeof lib === 'string' ? { name: lib, symbols: [] } : lib));
  document.querySelector('#imports-count').textContent = `${imports.length} kütüphane${metadata.truncated_libraries ? ' · sınırlandı' : ''}`;
  for (const library of imports) {
    const details = document.createElement('details');
    details.className = 'import-item';
    const summary = document.createElement('summary');
    const name = document.createElement('span');
    name.className = 'import-name';
    name.textContent = library.name;
    const libSymbols = Array.isArray(library.symbols) ? library.symbols : [];
    const count = document.createElement('span');
    count.className = 'count-label';
    count.textContent = `${libSymbols.length} sembol`;
    summary.append(name, count);
    details.append(summary);
    details.addEventListener('toggle', () => {
      if (!details.open || details.dataset.loaded) return;
      const list = document.createElement('ul');
      list.className = 'import-symbols';
      for (const symbol of libSymbols) {
        const item = document.createElement('li');
        item.textContent = symbol;
        list.append(item);
      }
      details.append(list);
      details.dataset.loaded = 'true';
    });
    container.append(details);
  }
  if (!imports.length) container.textContent = 'Import kütüphanesi bulunamadı.';
}

function renderFunctionTable(records, targetId, countId, truncated) {
  const safeRecords = Array.isArray(records) ? records : [];
  const body = document.querySelector(`#${targetId}`);
  body.replaceChildren();
  for (const record of safeRecords) {
    const row = document.createElement('tr');
    row.append(makeCell(record.name || '(unnamed)'), makeCell(record.address, 'mono-cell'), makeCell(Number(record.size ?? 0).toLocaleString()));
    body.append(row);
  }
  document.querySelector(`#${countId}`).textContent = `${safeRecords.length} kayıt${truncated ? ' · sınırlandı' : ''}`;
  if (!safeRecords.length) {
    const row = document.createElement('tr');
    const cell = makeCell('Mevcut sembol verisinde kayıt bulunamadı.', 'empty-row');
    cell.colSpan = 3;
    row.append(cell);
    body.append(row);
  }
}

function renderAnalysis(result) {
  const metadata = result.metadata || {};
  const analysis = getActiveAnalysis(metadata);
  const sym = analysis.symbols || {};
  const funcs = Array.isArray(sym.functions) ? sym.functions : (Array.isArray(analysis.functions) ? analysis.functions : []);
  const exps = Array.isArray(sym.exports) ? sym.exports : (Array.isArray(analysis.exports) ? analysis.exports : []);
  activeInstructionPage = 0;
  renderFacts(result, metadata, analysis);
  renderSections(metadata);
  renderInstructionPage();
  renderStrings();
  renderImports(metadata);
  renderFunctionTable(funcs, 'functions-body', 'functions-count', Boolean(sym.functions_truncated ?? analysis.functions_truncated));
  renderFunctionTable(exps, 'exports-body', 'exports-count', Boolean(sym.exports_truncated ?? analysis.exports_truncated));
  results.hidden = false;
  results.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function selectView(name) {
  for (const tab of tabs) {
    const selected = tab.dataset.view === name;
    tab.setAttribute('aria-selected', String(selected));
    tab.tabIndex = selected ? 0 : -1;
    document.querySelector(`#view-${tab.dataset.view}`).hidden = !selected;
  }
}

function exportReport() {
  if (!analysisResult) return;
  const report = new Blob([JSON.stringify(analysisResult, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(report);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${analysisResult.filename.replace(/[^A-Za-z0-9._-]/g, '_')}.analysis.json`;
  link.hidden = true;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

document.querySelector('#choose-file').addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change', () => setSelectedFile(fileInput.files?.[0] || null));
approvedInput.addEventListener('change', updateAvailability);

for (const eventName of ['dragenter', 'dragover']) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.add('is-dragging');
  });
}
for (const eventName of ['dragleave', 'drop']) {
  dropZone.addEventListener(eventName, (event) => {
    event.preventDefault();
    dropZone.classList.remove('is-dragging');
  });
}
dropZone.addEventListener('drop', (event) => setSelectedFile(event.dataTransfer?.files?.[0] || null));

document.querySelector('#pe-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!selectedFile || !approvedInput.checked) return;
  if (selectedFile.size < 2 || selectedFile.size > 10_000_000) {
    analysisStatus.textContent = 'Dosya 2 bayt ile 10 MB arasında olmalı.';
    return;
  }
  inspectButton.disabled = true;
  analysisStatus.textContent = 'Binary başlığı doğrulanıp yerel statik analiz yapılıyor...';
  results.hidden = true;
  const reengOut = document.querySelector('#reengineer-output');
  if (reengOut) { reengOut.hidden = true; reengOut.textContent = ''; }
  try {
    const bytes = new Uint8Array(await selectedFile.arrayBuffer());
    const response = await fetch('/api/plugins/binary_analysis/actions/inspect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        payload: { approved: true, filename: selectedFile.name, content_base64: bytesToBase64(bytes) },
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || `Analiz başarısız · HTTP ${response.status}`);
    analysisResult = payload;
    renderAnalysis(payload);
    analysisStatus.textContent = `Statik analiz tamamlandı (${payload.metadata?.format || 'Binary'}) · örnek çalıştırılmadı.`;
  } catch (error) {
    analysisStatus.textContent = error.message;
  } finally {
    updateAvailability();
  }
});

for (const tab of tabs) {
  tab.addEventListener('click', () => selectView(tab.dataset.view));
  tab.addEventListener('keydown', (event) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const direction = event.key === 'ArrowRight' ? 1 : -1;
    const next = (tabs.indexOf(tab) + direction + tabs.length) % tabs.length;
    tabs[next].focus();
    selectView(tabs[next].dataset.view);
  });
}

document.querySelector('#string-filter').addEventListener('input', renderStrings);
document.querySelector('#previous-page').addEventListener('click', () => {
  activeInstructionPage -= 1;
  renderInstructionPage();
});
document.querySelector('#next-page').addEventListener('click', () => {
  activeInstructionPage += 1;
  renderInstructionPage();
});
document.querySelector('#export-report').addEventListener('click', exportReport);

const yaraScanButton = document.querySelector('#yara-scan-btn');
const benchmarkButton = document.querySelector('#benchmark-similar-btn');
const variantSelect = document.querySelector('#clone-variant-select');
const specButton = document.querySelector('#reengineer-spec-btn');
const cloneButton = document.querySelector('#clone-software-btn');
const reengOutput = document.querySelector('#reengineer-output');

if (yaraScanButton) {
  yaraScanButton.addEventListener('click', async () => {
    if (!selectedFile || !approvedInput.checked) return;
    yaraScanButton.disabled = true;
    try {
      const bytes = new Uint8Array(await selectedFile.arrayBuffer());
      const response = await fetch('/api/plugins/binary_analysis/actions/yara_scan', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          payload: { approved: true, filename: selectedFile.name, content_base64: bytesToBase64(bytes) },
        }),
      });
      const res = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(res.detail || `YARA tarama hatası (${response.status})`);
      if (reengOutput) {
        reengOutput.hidden = false;
        reengOutput.textContent = `YARA Tehdit & Kalıcılık Taraması (${res.verdict?.toUpperCase() || 'CLEAN'} · Eşleşme: ${res.match_count ?? 0}/${res.rules_evaluated ?? 0}):\n${JSON.stringify(res, null, 2)}`;
      }
    } catch (error) {
      if (reengOutput) { reengOutput.hidden = false; reengOutput.textContent = error.message; }
    } finally {
      yaraScanButton.disabled = false;
    }
  });
}

if (benchmarkButton) {
  benchmarkButton.addEventListener('click', async () => {
    if (!analysisResult) return;
    benchmarkButton.disabled = true;
    try {
      const response = await fetch('/api/plugins/binary_analysis/actions/benchmark_similar', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          payload: { approved: true, filename: analysisResult.filename, metadata: analysisResult.metadata },
        }),
      });
      const res = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(res.detail || `Kıyaslama hatası (${response.status})`);
      if (reengOutput) {
        reengOutput.hidden = false;
        reengOutput.textContent = `Benzer Uygulama Kıyaslama, Sağlamlaştırma & 3 Mimari Seçenek:\n${JSON.stringify(res, null, 2)}`;
      }
    } catch (error) {
      if (reengOutput) { reengOutput.hidden = false; reengOutput.textContent = error.message; }
    } finally {
      benchmarkButton.disabled = false;
    }
  });
}

if (specButton) {
  specButton.addEventListener('click', async () => {
    if (!analysisResult) return;
    specButton.disabled = true;
    try {
      const response = await fetch('/api/plugins/binary_analysis/actions/reengineer_spec', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          payload: { approved: true, filename: analysisResult.filename, metadata: analysisResult.metadata },
        }),
      });
      const res = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(res.detail || `Spesifikasyon hatası (${response.status})`);
      analysisResult.spec = res.spec;
      if (reengOutput) {
        reengOutput.hidden = false;
        reengOutput.textContent = `Clean-Room Spesifikasyonu:\n${JSON.stringify(res.spec, null, 2)}`;
      }
    } catch (error) {
      if (reengOutput) { reengOutput.hidden = false; reengOutput.textContent = error.message; }
    } finally {
      specButton.disabled = false;
    }
  });
}

if (cloneButton) {
  cloneButton.addEventListener('click', async () => {
    if (!analysisResult) return;
    if (!window.confirm(`${analysisResult.filename} için Clean-Room Python/Qt klon projesi üretilsin mi?`)) return;
    cloneButton.disabled = true;
    try {
      const specRes = analysisResult.spec
        ? { spec: analysisResult.spec }
        : await (await fetch('/api/plugins/binary_analysis/actions/reengineer_spec', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            payload: { approved: true, filename: analysisResult.filename, metadata: analysisResult.metadata },
          }),
        })).json();
      const chosenVariant = variantSelect ? variantSelect.value : 'auto';
      const response = await fetch('/api/plugins/binary_analysis/actions/clone_software', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ payload: { approved: true, spec: specRes.spec, variant: chosenVariant } }),
      });
      const cloned = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(cloned.detail || `Klonlama hatası (${response.status})`);
      if (reengOutput) {
        reengOutput.hidden = false;
        reengOutput.textContent = `Clean-Room Klon Üretildi:\n${JSON.stringify(cloned, null, 2)}`;
      }
    } catch (error) {
      if (reengOutput) { reengOutput.hidden = false; reengOutput.textContent = error.message; }
    } finally {
      cloneButton.disabled = false;
    }
  });
}