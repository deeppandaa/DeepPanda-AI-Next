(() => {
  const statusEl = document.querySelector('#hub-status');
  const chartStage = document.querySelector('#chart-stage');
  const outputEl = document.querySelector('#hub-output');

  async function callPlugin(plugin, action, payload = {}) {
    const headers = { 'Content-Type': 'application/json' };
    const token = sessionStorage.getItem('dp_saas_jwt');
    if (token) headers['Authorization'] = `Bearer ${token}`;
    const res = await fetch(`/api/plugins/${plugin}/actions/${action}`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ payload }),
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data));
    }
    return data;
  }

  function showSvg(rawSvg) {
    chartStage.replaceChildren();
    if (!rawSvg || !rawSvg.trim().startsWith('<svg')) return;
    const img = document.createElement('img');
    const bytes = new TextEncoder().encode(rawSvg);
    let bin = '';
    for (const b of bytes) bin += String.fromCharCode(b);
    img.src = `data:image/svg+xml;base64,${window.btoa(bin)}`;
    img.alt = 'DeepPanda Mühendislik Grafiği';
    chartStage.append(img);
  }

  function showOutput(title, data, svgStr = '') {
    statusEl.textContent = title;
    showSvg(svgStr);
    const clean = { ...data };
    delete clean.svg_chart;
    if (clean.step_response && typeof clean.step_response === 'object') {
      clean.step_response = { ...clean.step_response };
      delete clean.step_response.svg_chart;
    }
    outputEl.textContent = JSON.stringify(clean, null, 2);
  }

  document.querySelector('#btn-scada')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'Canlı SCADA NAMUR NE43 simülasyonu çalışıyor…';
      const fault = document.querySelector('#scada-fault').value;
      const out = await callPlugin('scada_studio', 'simulate_live_telemetry', {
        board_id: 'stm32_rs485_rtu',
        preset: 'pump_pressure_station',
        ticks: 24,
        fault_mode: fault,
      });
      showOutput(`SCADA NAMUR NE43 Tamamlandı — Durum: ${out.healthy ? 'SAĞLIKLI' : 'ALARM'}`, out, out.svg_chart);
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-twin')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'PID Dijital İkiz ve ISO 10816-3 kestirimci bakım hesaplanıyor…';
      const preset = document.querySelector('#twin-preset').value;
      const [pid, vib, rul] = await Promise.all([
        callPlugin('digital_twin_sim', 'tune_pid_controller', { preset, method: 'simc_skogestad' }),
        callPlugin('digital_twin_sim', 'analyze_vibration_bearing', { fault_profile: 'healthy_rotor', shaft_rpm: 1800 }),
        callPlugin('digital_twin_sim', 'estimate_rul', { failure_threshold: 20 }),
      ]);
      showOutput(
        `PID (${pid.title}) · Aşım %${pid.step_response.overshoot_percent} · RUL: ${rul.rul_hours} saat (${vib.iso_10816_3_zone})`,
        { pid, vibration_iso10816: vib, remaining_useful_life: rul },
        pid.step_response.svg_chart
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-sbom')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'CycloneDX 1.5 SBOM ve AB CRA / KVKK uyumluluğu taranıyor…';
      const appName = document.querySelector('#sbom-app').value || 'DeepPanda-AI-Next';
      const [sbom, cra] = await Promise.all([
        callPlugin('sbom_compliance', 'generate_sbom', { application_name: appName, application_version: '2.0.0' }),
        callPlugin('sbom_compliance', 'cra_kvkk_assessment', {}),
      ]);
      showOutput(
        `CycloneDX 1.5 SBOM Hazır (${sbom.component_count} bileşen) · AB CRA/KVKK Derecesi: ${cra.grade} (${cra.overall_compliance_score}/100)`,
        { sbom_summary: { ...sbom, cyclonedx_sbom: `[${sbom.component_count} bileşen üretildi]` }, cra_kvkk: cra }
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-api')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'OpenAPI 3.1 sözleşmesi, OWASP denetimi ve istemci SDK üretiliyor…';
      const lang = document.querySelector('#sdk-lang').value;
      const specRes = await callPlugin('api_forge', 'design_openapi_spec', {
        service_name: 'DeepPanda Industrial Telemetry API',
        resources: ['sensors', 'alarms'],
        auth_scheme: 'bearer_jwt',
      });
      const [lint, sdk] = await Promise.all([
        callPlugin('api_forge', 'lint_api_security', { openapi_spec: specRes.openapi_spec }),
        callPlugin('api_forge', 'generate_typed_sdk', { target_language: lang, openapi_spec: specRes.openapi_spec }),
      ]);
      showOutput(
        `OpenAPI 3.1.0 · OWASP Puanı: ${lint.security_score}/100 · SDK: ${sdk.filename}`,
        { owasp_audit: lint, generated_sdk: sdk }
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-finops')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'Yerel GPU elektriği vs Bulut API FinOps ROI hesaplanıyor…';
      const refModel = document.querySelector('#finops-model').value;
      const roi = await callPlugin('finops_observatory', 'estimate_roi_and_energy', {
        reference_cloud_model: refModel,
        monthly_requests: 15000,
        avg_input_tokens: 2400,
        avg_output_tokens: 850,
        gpu_tdp_watts: 115,
      });
      showOutput(
        `Yıllık Net Tasarruf: $${roi.annual_net_savings_usd} · Yerel Elektrik: $${roi.local_deeppanda_electricity_usd}/ay (${roi.local_energy_kwh} kWh)`,
        roi,
        roi.svg_chart
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-chaos')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'SRE Devre Kesici ve Google SRE SLO yanma hızı simüle ediliyor…';
      const fault = document.querySelector('#chaos-fault').value;
      const [cb, retry, slo] = await Promise.all([
        callPlugin('chaos_resilience', 'simulate_circuit_breaker', { fault_profile: fault, total_requests: 64 }),
        callPlugin('chaos_resilience', 'benchmark_retry_strategies', { concurrent_clients: 80 }),
        callPlugin('chaos_resilience', 'calculate_slo_burn_rate', { slo_target_percent: 99.9 }),
      ]);
      const svg = cb.svg_chart;
      delete cb.svg_chart;
      showOutput(
        `Devre Kesici Hızlı-Ret Koruması: ${cb.fast_fail_protected_requests} çağrı · Full-Jitter Fırtına Azaltımı: %${retry.peak_spike_reduction_percent}`,
        { circuit_breaker: cb, retry_benchmark: retry, slo_budget: slo },
        svg
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-formal')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'Kripke BFS güvenlik ispatı ve Tarjan SCC deadlock analizi çalışıyor…';
      const preset = document.querySelector('#formal-preset').value;
      const [fsm, dl] = await Promise.all([
        callPlugin('formal_verifier', 'verify_state_machine', { preset, inject_safety_bug: false }),
        callPlugin('formal_verifier', 'detect_deadlocks_and_livelocks', { preset }),
      ]);
      showOutput(
        `Biçimsel Doğrulama: ${fsm.verdict} (${fsm.reachable_state_count} durum) · Deadlock/Livelock Özgür: ${dl.deadlock_and_livelock_free}`,
        { safety_proof: fsm, deadlock_livelock_analysis: dl }
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-edge-iac')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = '5 donanımlı GGUF VRAM matrisi ve CIS sıkılaştırılmış IaC üretiliyor…';
      const quant = document.querySelector('#edge-quant').value;
      const [fit, iac] = await Promise.all([
        callPlugin('edge_export', 'hardware_fit_matrix', { param_billions: 7, quantization: quant }),
        callPlugin('iac_shield', 'generate_hardened_iac', { stack: 'python_fastapi', service_port: 8787 }),
      ]);
      showOutput(
        `Edge GGUF (${quant}) 5 Donanım Matrisi & CIS Sıkılaştırılmış Dockerfile/Compose Hazır`,
        { edge_hardware_matrix: fit, hardened_iac: iac }
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-intel-igpu')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'RTX 4060 + Intel iGPU (47.7 GB) topolojisi, KV-Cache ve Intel XTU silikon profilleri taranıyor…';
      const paramB = Number(document.querySelector('#igpu-model-scale')?.value || 32);
      const [xtu, st] = await Promise.all([
        callPlugin('system', 'xtu_tuning_advisor', { param_billions: paramB }),
        callPlugin('deeppanda_native_brain', 'intel_igpu_status', {}),
      ]);
      const svg = xtu.svg_chart || st.svg_chart || '';
      delete xtu.svg_chart;
      delete st.svg_chart;
      const igpu = st.topology?.secondary_intel_igpu || {};
      showOutput(
        `Çift-GPU Hazır: ${igpu.name || 'Intel iGPU'} (${igpu.wddm_shared_gpu_memory_gb || 47.7} GB Paylaşılan) · Motor: ${st.subcortex_igpu_engine?.active_backend || 'hazır'} · XTU: ${xtu.xtu_service_running ? 'XTU3SERVICE Aktif' : 'Kurulu'}`,
        { xtu_advisor: xtu, subcortex_igpu_engine: st.subcortex_igpu_engine },
        svg
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });
})();
