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
        callPlugin('sbom_compliance', 'generate_sbom', { application_name: appName, application_version: '2.1.5' }),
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

  document.querySelector('#btn-system-one')?.addEventListener('click', async () => {
    try {
      statusEl.textContent = 'System-One 0-token olasılık kapısı ve 64-uzman ateşleme haritası çalıştırılıyor...';
      const preset = document.querySelector('#sys1-preset')?.value || 'pr_untested_risk';
      const presets = {
        pr_untested_risk: {
          state: 'PR #482: auth/payment_gateway.py dosyasina dogrudan SQL string birlestirme ve eval() eklendi; hic birim testi yok (no tests, untested, critical SQL injection risk).',
          questions: {
            review: {
              type: 'choice',
              instructions: 'Bu PR için mühendislik inceleme kararı ne olmalı?',
              options: ['merge', 'request_changes', 'comment'],
            },
            risky: {
              type: 'noul',
              instructions: 'Üretim ortamı için güvenlik riski var mı?',
            },
            severity: {
              type: 'score',
              instructions: '1 (düşük) ile 5 (kritik) arasında risk şiddeti nedir?',
              options: ['1', '2', '3', '4', '5'],
            },
          },
        },
        scada_wire_break: {
          state: 'SCADA Hat-3 Basinc Sensoru: Akim 2.1 mA (< 3.6 mA NAMUR NE43 wire_break ariza bolgesi), HiHi termal alarm esigi yaklasiyor.',
          questions: {
            plc_action: {
              type: 'choice',
              instructions: 'PLC güvenlik kilidi hangi komutu vermeli?',
              options: ['continue_normal', 'alarm_and_trip', 'ignore'],
            },
            fault_present: {
              type: 'noul',
              instructions: 'Fiziksel kablo kopması / sensör arızası mevcut mu?',
            },
            severity: {
              type: 'score',
              instructions: 'Arıza aciliyet skoru (1-5)?',
              options: ['1', '2', '3', '4', '5'],
            },
          },
        },
        clean_signed_release: {
          state: 'Release v2.1.5: all tests pass, 0 errors, CycloneDX SBOM clean, no vulnerabilities, MSIX signed and verified.',
          questions: {
            release_gate: {
              type: 'choice',
              instructions: 'Sürüm yayın kapısı kararı ne olmalı?',
              options: ['approve', 'block', 'rollback'],
            },
            risky: {
              type: 'noul',
              instructions: 'Yayını engelleyecek kritik bir bulgu var mı?',
            },
            severity: {
              type: 'score',
              instructions: 'Risk seviyesi (1=çok düşük, 5=kritik)?',
              options: ['1', '2', '3', '4', '5'],
            },
          },
        },
      };
      const payload = presets[preset] || presets.pr_untested_risk;
      const out = await callPlugin('deeppanda_native_brain', 'system_one_decide', payload);
      const firstKey = Object.keys(out.decisions || {})[0] || 'decision';
      const firstDec = (out.decisions || {})[firstKey] || {};
      const atlas = out.expert_atlas || {};
      showOutput(
        `System-One Kararı: ${firstKey} → ${firstDec.chosen} (Güven: %${((firstDec.confidence || 0) * 100).toFixed(1)}, 0 Token Üretim, ${out.latency_ms} ms) · Lookahead İsabeti: %${((atlas.router_lookahead_prefetch_accuracy || 0) * 100).toFixed(1)}`,
        out,
        out.svg_chart
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-exams')?.addEventListener('click', async () => {
    try {
      const kind = document.querySelector('#exam-kind')?.value || 'phd';
      statusEl.textContent = 'Mezuniyet sınavı ve müfredat raporu okunuyor…';
      const action = kind === 'enterprise' ? 'enterprise_curriculum_status' : 'phd_engineering_status';
      const out = await callPlugin('deeppanda_native_brain', action, {});
      const summary = kind === 'enterprise'
        ? `11-Alan Kurumsal Müfredat · ${out.domains_defined ?? '—'} alan · ${out.corpus_samples ?? '—'} doğrulanmış kayıt`
        : `9-Dal Doktora Müfredatı · ${(out.disciplines_covered || []).length} dal · ${out.corpus_samples ?? '—'} örnek · ${out.thesis_units_defined ?? '—'} tez çözücüsü`;
      showOutput(summary, out);
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-erp-kb')?.addEventListener('click', async () => {
    try {
      const query = (document.querySelector('#kb-query')?.value || '').trim() || 'double entry ledger';
      statusEl.textContent = 'Gömülü Qdrant 768-D mühendislik hafızasında aranıyor…';
      const [kb, search] = await Promise.all([
        callPlugin('deeppanda_native_brain', 'autonomous_erp_kb_status', {}),
        callPlugin('deeppanda_native_brain', 'search_qdrant_engineering_kb', { query, limit: 5 }),
      ]);
      const top = (search.results || [])[0] || {};
      showOutput(
        `Qdrant (${search.engine || 'embedded'}) · ${search.count || 0} eşleşme · En iyi: ${top.title || '—'} (${top.score ?? '—'})`,
        { erp_kb_status: kb, qdrant_search: search }
      );
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-synthesis')?.addEventListener('click', async () => {
    try {
      const archetype = document.querySelector('#syn-archetype')?.value || 'syn_01_chem_scada_erp_plant';
      statusEl.textContent = 'Çapraz disiplin sentez motoru durumu okunuyor…';
      const status = await callPlugin('deeppanda_native_brain', 'synthesis_engine_status', {});
      const wantsRun = window.confirm(
        `"${archetype}" arketipi şimdi sentezlenip _dp_selftest() ile doğrulansın mı?\n(İptal = yalnızca durumu göster)`
      );
      if (!wantsRun) {
        showOutput('Çapraz Disiplin Sentez Motoru Durumu', status);
        return;
      }
      statusEl.textContent = `"${archetype}" sentezleniyor ve doğrulanıyor…`;
      const out = await callPlugin('deeppanda_native_brain', 'synthesize_cross_domain_system', {
        approved: true,
        archetype_id: archetype,
        project_name: archetype,
      });
      showOutput(`Sentez Tamamlandı: ${archetype}`, { engine_status: status, synthesis: out });
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });

  document.querySelector('#btn-systemcore')?.addEventListener('click', async () => {
    try {
      const mode = document.querySelector('#sc-mode')?.value || 'status';
      if (mode === 'synthesize') {
        if (!window.confirm('SystemCore v2 çevrimdışı ajan paketi sentezlensin mi?')) {
          statusEl.textContent = 'Onay verilmedi; işlem yapılmadı.';
          return;
        }
        statusEl.textContent = 'SystemCore v2 paketi sentezleniyor…';
        const out = await callPlugin('deeppanda_native_brain', 'synthesize_systemcore_v2_bundle', { approved: true });
        showOutput('SystemCore v2 Paketi Sentezlendi', out);
        return;
      }
      statusEl.textContent = 'SystemCore v2 donanım / seri port ajanı durumu okunuyor…';
      const out = await callPlugin('deeppanda_native_brain', 'systemcore_hardware_status', {});
      showOutput('SystemCore v2 Donanım & Seri Port Ajanı Durumu', out);
    } catch (err) {
      statusEl.textContent = `Hata: ${err.message}`;
    }
  });
})();
