(function () {
  const healthBadge = document.getElementById("health-badge");
  const healthSummary = document.getElementById("health-summary");
  const licenseBadge = document.getElementById("license-badge");
  const quotaFill = document.getElementById("quota-fill");
  const quotaSummary = document.getElementById("quota-summary");
  const updateBadge = document.getElementById("update-badge");
  const updateSummary = document.getElementById("update-summary");
  const checkUpdateBtn = document.getElementById("check-update-btn");
  const stageUpdateBtn = document.getElementById("stage-update-btn");
  const keyInput = document.getElementById("license-key-input");
  const verifyOutput = document.getElementById("verify-output");
  let activeJwt = sessionStorage.getItem("dp_saas_jwt") || "";

  function authHeaders() {
    const headers = { "Content-Type": "application/json" };
    if (activeJwt) {
      headers.Authorization = `Bearer ${activeJwt}`;
    }
    return headers;
  }

  async function callPlugin(plugin, action, payload) {
    const response = await fetch(`/api/plugins/${plugin}/actions/${action}`, {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ payload: payload || {} }),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(body.detail || `HTTP ${response.status}`);
    }
    return body;
  }

  function setBadge(el, kind, text) {
    el.className = `portal-badge ${kind}`;
    el.textContent = text;
  }

  async function refreshPortal() {
    try {
      const hResp = await fetch("/api/health/startup", { headers: activeJwt ? { Authorization: `Bearer ${activeJwt}` } : {} });
      if (!hResp.ok) {
        throw new Error(`HTTP ${hResp.status}`);
      }
      const h = await hResp.json();
      const isOk = h.status === "ok";
      setBadge(healthBadge, isOk ? "ok" : "warn", isOk ? "Tüm kontroller sağlıklı" : `Durum: ${h.status} (${h.healthy ?? 0}/${h.total ?? 0})`);
      const lines = Object.entries(h.checks || {}).map(
        ([name, info]) => `• ${name}: ${info.status} — ${info.detail || ""}`
      );
      healthSummary.textContent = lines.join("\n") || "Kontrol verisi yok.";
    } catch (err) {
      setBadge(healthBadge, "err", "API ulaşılamıyor");
      healthSummary.textContent = String(err.message || err);
    }

    try {
      const [status, quota] = await Promise.all([
        callPlugin("licensing", "status", {}),
        callPlugin("licensing", "quota_status", {}),
      ]);
      const active = Boolean(status.active);
      setBadge(
        licenseBadge,
        active ? "ok" : "err",
        active ? `Aktif · Plan: ${status.plan}` : `Pasif · ${status.status}`
      );
      const pct = quota.monthly_limit > 0 ? Math.min(100, Math.round((quota.used_requests / quota.monthly_limit) * 100)) : 0;
      quotaFill.style.width = `${pct}%`;
      quotaSummary.textContent = [
        `Kurulum Kimliği : ${status.installation_id || "-"}`,
        `Plan / Durum    : ${status.plan || "-"} (${status.message || ""})`,
        `Kalan Süre      : ${status.remaining_days ?? "-"} gün`,
        `Aylık Kota      : ${quota.used_requests} / ${quota.monthly_limit} istek (%${pct})`,
        `Kayıtlı Cihaz   : ${(quota.devices || []).length} / ${quota.max_devices} cihaz`,
      ].join("\n");
    } catch (err) {
      setBadge(licenseBadge, "err", "Lisans okunamadı");
      quotaSummary.textContent = String(err.message || err);
    }

    await checkAppUpdate();
    await loadAiRoutingPolicy();
  }

  async function loadAiRoutingPolicy() {
    const badge = document.getElementById("ai-policy-badge");
    const modeSel = document.getElementById("ai-policy-default-mode");
    const advSel = document.getElementById("ai-policy-advisor");
    const fbInput = document.getElementById("ai-policy-fallback");
    const harvestCb = document.getElementById("ai-policy-harvest");
    if (!badge || !modeSel || !advSel || !fbInput) return;
    try {
      const res = await callPlugin("system", "get_ai_routing_policy", {});
      const p = res.policy || {};
      modeSel.value = p.default_mode || "own_models_first";
      advSel.value = p.priority_advisor || "gemini";
      fbInput.value = p.fallback_local_model || "qwen2.5-coder:7b";
      if (harvestCb) harvestCb.checked = p.auto_harvest_advisor_lessons !== false;
      setBadge(
        badge,
        "ok",
        `Aktif: ${modeSel.value === "own_models_first" ? "Kendi Modellerimiz" : modeSel.value} · Danışman: ${advSel.value} · Yedek: ${fbInput.value}`
      );
    } catch (err) {
      setBadge(badge, "warn", "Varsayılan politika aktif");
    }
  }

  const saveAiPolicyBtn = document.getElementById("save-ai-policy-btn");
  if (saveAiPolicyBtn) {
    saveAiPolicyBtn.addEventListener("click", async () => {
      const out = document.getElementById("ai-policy-output");
      const modeSel = document.getElementById("ai-policy-default-mode");
      const advSel = document.getElementById("ai-policy-advisor");
      const fbInput = document.getElementById("ai-policy-fallback");
      const harvestCb = document.getElementById("ai-policy-harvest");
      if (out) {
        out.hidden = false;
        out.textContent = "Kaydediliyor…";
      }
      try {
        const res = await callPlugin("system", "set_ai_routing_policy", {
          approved: true,
          default_mode: modeSel.value,
          priority_advisor: advSel.value,
          fallback_local_model: fbInput.value.trim() || "qwen2.5-coder:7b",
          auto_harvest_advisor_lessons: Boolean(harvestCb ? harvestCb.checked : true),
        });
        if (out) out.textContent = JSON.stringify(res.policy || res, null, 2);
        await loadAiRoutingPolicy();
      } catch (err) {
        if (out) out.textContent = `Kaydetme hatası: ${err.message || err}`;
      }
    });
  }

  async function checkAppUpdate() {
    if (!updateBadge || !updateSummary) return;
    try {
      setBadge(updateBadge, "", "Sürüm denetleniyor…");
      const res = await callPlugin("updater", "check_public_release", {});
      if (!res.checked) {
        setBadge(updateBadge, "warn", "Denetlenemedi");
        updateSummary.textContent = `Çevrimdışı veya ağ hatası: ${res.error || "-"}`;
        return;
      }
      const cur = res.current_version || "-";
      const latest = res.latest_version || cur;
      const avail = Boolean(res.update_available);
      setBadge(updateBadge, avail ? "warn" : "ok", avail ? `Yeni Sürüm: v${latest}` : `Güncel ✓ (v${cur})`);
      if (stageUpdateBtn) stageUpdateBtn.hidden = !avail;
      updateSummary.textContent = [
        `Mevcut Sürüm : v${cur}`,
        `Son Yayın    : v${latest} (${res.source || "-"})`,
        `İndirme URL  : ${res.download_url || "-"}`,
      ].join("\n");
    } catch (err) {
      setBadge(updateBadge, "warn", "Güncelleme kontrolü bekleniyor");
      updateSummary.textContent = String(err.message || err);
    }
  }

  if (checkUpdateBtn) {
    checkUpdateBtn.addEventListener("click", checkAppUpdate);
  }
  if (stageUpdateBtn) {
    stageUpdateBtn.addEventListener("click", async () => {
      try {
        setBadge(updateBadge, "", "İndiriliyor & SHA-256 doğrulanıyor…");
        const dl = await callPlugin("updater", "download_public_update", { approved: true });
        setBadge(updateBadge, "ok", `Hazır: v${dl.version || "?"} ✓`);
        updateSummary.textContent = `Dosya: ${dl.staged_installer_path}\nSHA-256: ${dl.sha256}\nSessiz kurulum için Masaüstü Ayarları kullanın.`;
      } catch (err) {
        setBadge(updateBadge, "err", "İndirme hatası");
        updateSummary.textContent = String(err.message || err);
      }
    });
  }

  document.getElementById("verify-key-btn").addEventListener("click", async () => {
    const key = keyInput.value.trim();
    verifyOutput.hidden = false;
    if (!key) {
      verifyOutput.textContent = "Lütfen doğrulanacak VANA1 lisans anahtarını girin.";
      return;
    }
    try {
      const res = await callPlugin("licensing", "verify_only", { license_key: key });
      verifyOutput.textContent = JSON.stringify(res, null, 2);
    } catch (err) {
      verifyOutput.textContent = `Doğrulama hatası: ${err.message || err}`;
    }
  });

  document.getElementById("activate-key-btn").addEventListener("click", async () => {
    const key = keyInput.value.trim();
    verifyOutput.hidden = false;
    if (!key) {
      verifyOutput.textContent = "Lütfen etkinleştirilecek VANA1 lisans anahtarını girin.";
      return;
    }
    if (!window.confirm("Bu lisans anahtarı mevcut kurulumda etkinleştirilsin mi?")) {
      return;
    }
    try {
      const res = await callPlugin("licensing", "activate", { approved: true, license_key: key });
      verifyOutput.textContent = JSON.stringify(res, null, 2);
      await refreshPortal();
    } catch (err) {
      verifyOutput.textContent = `Etkinleştirme hatası: ${err.message || err}`;
    }
  });

  const dplicBtn = document.getElementById("activate-dplic-btn");
  const dplicFileInput = document.getElementById("dplic-file-input");
  if (dplicBtn && dplicFileInput) {
    dplicBtn.addEventListener("click", () => dplicFileInput.click());
    dplicFileInput.addEventListener("change", async () => {
      const file = dplicFileInput.files && dplicFileInput.files[0];
      dplicFileInput.value = "";
      if (!file) return;
      verifyOutput.hidden = false;
      try {
        const content = (await file.text()).trim();
        if (!window.confirm("Seçilen .dplic lisans dosyası bu kuruluma bağlanıp KULLANILDI olarak işaretlensin mi?")) {
          return;
        }
        const res = await callPlugin("licensing", "activate_file", {
          approved: true,
          license_file_content: content,
        });
        if (res.updated_dplic_content) {
          const blob = new Blob([res.updated_dplic_content], { type: "text/plain;charset=utf-8" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = file.name.endsWith(".dplic") ? file.name : `${file.name}.dplic`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
        }
        const cleanView = { ...res };
        delete cleanView.updated_dplic_content;
        verifyOutput.textContent = JSON.stringify(cleanView, null, 2);
        await refreshPortal();
      } catch (err) {
        verifyOutput.textContent = `Şifreli .dplic etkinleştirme hatası: ${err.message || err}`;
      }
    });
  }

  document.getElementById("refresh-portal-btn").addEventListener("click", refreshPortal);

  const saasEmail = document.getElementById("saas-email");
  const saasPassword = document.getElementById("saas-password");
  const saasOutput = document.getElementById("saas-output");

  async function runSaasAuth(action) {
    saasOutput.hidden = false;
    try {
      const res = await callPlugin("saas_platform", action, {
        email: saasEmail.value.trim(),
        password: saasPassword.value,
      });
      activeJwt = res.access_token || "";
      if (activeJwt) {
        sessionStorage.setItem("dp_saas_jwt", activeJwt);
      } else {
        sessionStorage.removeItem("dp_saas_jwt");
      }
      saasPassword.value = "";
      saasOutput.textContent = JSON.stringify(
        {
          status: res.status,
          user_id: res.user_id,
          email: res.email,
          plan: res.plan,
          monthly_quota: res.monthly_quota,
          used_quota: res.used_quota,
        },
        null,
        2
      );
    } catch (err) {
      saasOutput.textContent = `SaaS işlem hatası: ${err.message || err}`;
    }
  }

  document.getElementById("saas-login-btn").addEventListener("click", () => runSaasAuth("login_user"));
  document.getElementById("saas-register-btn").addEventListener("click", () => runSaasAuth("register_user"));
  document.getElementById("saas-profile-btn").addEventListener("click", async () => {
    saasOutput.hidden = false;
    if (!activeJwt) {
      saasOutput.textContent = "Önce giriş yapın veya yeni hesap oluşturun.";
      return;
    }
    try {
      const profile = await callPlugin("saas_platform", "verify_token", { access_token: activeJwt });
      saasOutput.textContent = JSON.stringify(profile, null, 2);
    } catch (err) {
      saasOutput.textContent = `Oturum doğrulama hatası: ${err.message || err}`;
    }
  });

  const themeToggleBtn = document.getElementById("portal-theme-toggle");
  function applyPortalTheme(explicitTheme) {
    const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    const effective = explicitTheme || (prefersDark ? "dark" : "light");
    if (explicitTheme) {
      document.documentElement.setAttribute("data-theme", explicitTheme);
    } else {
      document.documentElement.removeAttribute("data-theme");
    }
    if (themeToggleBtn) {
      themeToggleBtn.textContent = effective === "dark" ? "☀️ Aydınlık" : "🌙 Koyu";
    }
  }
  const savedTheme = localStorage.getItem("dp_portal_theme");
  applyPortalTheme(savedTheme === "dark" || savedTheme === "light" ? savedTheme : "");
  if (themeToggleBtn) {
    themeToggleBtn.addEventListener("click", () => {
      const curAttr = document.documentElement.getAttribute("data-theme");
      const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      const isCurrentlyDark = curAttr ? curAttr === "dark" : prefersDark;
      const next = isCurrentlyDark ? "light" : "dark";
      localStorage.setItem("dp_portal_theme", next);
      applyPortalTheme(next);
    });
  }

  refreshPortal();
})();
