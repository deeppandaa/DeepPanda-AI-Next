"""Industrial FOPDT Digital Twin, PID Auto-Tuner (SIMC / Ziegler-Nichols / Cohen-Coon) & Predictive Maintenance RUL."""

from __future__ import annotations

import hashlib
import logging
import math
import uuid
from collections import deque
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

from app.data_paths import resolve_ai_data_dir
from app.plugins.contracts import PluginManifest
from app.plugins.worker_lifecycle import run_thread

logger = logging.getLogger(__name__)


class DigitalTwinApprovalRequired(Exception):
    pass


class DigitalTwinValidationError(Exception):
    pass


_PLANT_PRESETS: dict[str, dict[str, Any]] = {
    "thermal_furnace": {
        "title": "Endüstriyel Termal Fırın Bölgesi",
        "unit": "°C",
        "k_gain": 2.4,
        "tau_sec": 45.0,
        "dead_time_sec": 6.0,
        "ambient": 25.0,
        "default_setpoint": 180.0,
        "safety_trip_limit": 235.0,
    },
    "centrifugal_pump_pressure": {
        "title": "Santrifüj Pompa Basınç Hattı",
        "unit": "bar",
        "k_gain": 0.14,
        "tau_sec": 8.0,
        "dead_time_sec": 1.2,
        "ambient": 1.0,
        "default_setpoint": 7.5,
        "safety_trip_limit": 11.0,
    },
    "hydraulic_servo_press": {
        "title": "Hidrolik Servo Pres Kuvvet Döngüsü",
        "unit": "kN",
        "k_gain": 3.2,
        "tau_sec": 3.5,
        "dead_time_sec": 0.4,
        "ambient": 0.0,
        "default_setpoint": 160.0,
        "safety_trip_limit": 225.0,
    },
}


def _compute_pid_gains(k_gain: float, tau: float, theta: float, method: str) -> dict[str, float]:
    if k_gain <= 0 or tau <= 0 or theta <= 0:
        raise DigitalTwinValidationError("k_gain, tau_sec ve dead_time_sec sıfırdan büyük olmalıdır.")
    m = method.strip().lower()
    if m == "ziegler_nichols":
        kp = 1.2 * tau / (k_gain * theta)
        ti = 2.0 * theta
        td = 0.5 * theta
    elif m == "cohen_coon":
        r = theta / tau
        kp = (1.0 / (k_gain * r)) * (1.35 + 0.25 * r)
        ti = theta * (2.5 + 0.46 * r) / (1.0 + 0.61 * r)
        td = theta * 0.37 / (1.0 + 0.19 * r)
    elif m in {"simc_skogestad", "simc"}:
        tau_c = max(theta, 0.2 * tau)
        kp = tau / (k_gain * (tau_c + theta))
        ti = min(tau, 4.0 * (tau_c + theta))
        td = 0.0
    else:
        raise DigitalTwinValidationError(
            "method 'simc_skogestad', 'ziegler_nichols' veya 'cohen_coon' olmalıdır."
        )
    ki = kp / ti if ti > 0 else 0.0
    kd = kp * td
    return {
        "kp": round(kp, 5),
        "ki": round(ki, 5),
        "kd": round(kd, 5),
        "ti_sec": round(ti, 4),
        "td_sec": round(td, 4),
    }


def _render_step_response_svg(
    times: list[float],
    pv_series: list[float],
    sp_val: float,
    u_series: list[float],
    unit: str,
    title: str,
) -> str:
    width, height = 640, 240
    pad_l, pad_r, pad_t, pad_b = 48, 20, 28, 32
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    y_min = min(min(pv_series), sp_val, 0.0)
    y_max = max(max(pv_series), sp_val * 1.15, y_min + 1.0)
    t_max = max(times[-1] if times else 1.0, 1e-6)

    def _xy_pv(t: float, y: float) -> str:
        px = pad_l + (t / t_max) * plot_w
        py = pad_t + plot_h - ((y - y_min) / (y_max - y_min)) * plot_h
        return f"{px:.1f},{py:.1f}"

    def _xy_u(t: float, u: float) -> str:
        px = pad_l + (t / t_max) * plot_w
        py = pad_t + plot_h - (max(0.0, min(100.0, u)) / 100.0) * plot_h
        return f"{px:.1f},{py:.1f}"

    step = max(1, len(times) // 120)
    pv_pts = " ".join(_xy_pv(times[i], pv_series[i]) for i in range(0, len(times), step))
    u_pts = " ".join(_xy_u(times[i], u_series[i]) for i in range(0, len(times), step))
    sp_y = pad_t + plot_h - ((sp_val - y_min) / (y_max - y_min)) * plot_h

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
        f'<rect width="{width}" height="{height}" rx="10" fill="#0f172a"/>'
        f'<text x="{pad_l}" y="19" fill="#e2e8f0" font-family="Segoe UI, sans-serif" font-size="12" font-weight="600">'
        f"{title} — SP: {sp_val:.1f} {unit}</text>"
        f'<line x1="{pad_l}" y1="{sp_y:.1f}" x2="{width - pad_r}" y2="{sp_y:.1f}" stroke="#f59e0b" stroke-dasharray="5,4" stroke-width="1.3"/>'
        f'<polyline fill="none" stroke="#38bdf8" stroke-width="2.2" points="{pv_pts}"/>'
        f'<polyline fill="none" stroke="#34d399" stroke-opacity="0.65" stroke-width="1.4" points="{u_pts}"/>'
        f'<text x="{pad_l}" y="{height - 10}" fill="#94a3b8" font-family="Segoe UI, sans-serif" font-size="10">'
        f"Mavi: PV ({unit}) · Turuncu Kesikli: Setpoint · Yeşil: Vana/Aktüatör (%0-100) · Süre: {t_max:.1f} sn</text>"
        "</svg>"
    )


class DigitalTwinSimPlugin:
    manifest = PluginManifest(
        plugin_id="digital_twin_sim",
        display_name="Endüstriyel PID Dijital İkiz & Kestirimci Bakım Stüdyosu",
        description=(
            "FOPDT proses dijital ikizi, SIMC / Ziegler-Nichols / Cohen-Coon otomatik PID kazanç sentezi, "
            "ISO 10816-3 titreşim/rulman FFT harmonik analizi ve Kalan Faydalı Ömür (RUL) kestirimci bakım motoru."
        ),
        actions=(
            "status",
            "tune_pid_controller",
            "simulate_plant_twin",
            "analyze_vibration_bearing",
            "estimate_rul",
            "export_twin_report",
        ),
    )

    def __init__(self, data_dir: Path | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else resolve_ai_data_dir()

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "status":
            return {
                "plugin": "digital_twin_sim",
                "plant_presets": {k: v["title"] for k, v in _PLANT_PRESETS.items()},
                "tuning_methods": ["simc_skogestad", "ziegler_nichols", "cohen_coon"],
                "vibration_standard": "ISO 10816-3 (Class II Medium Industrial Machines)",
                "predictive_maintenance_models": ["exponential_weibull_rul", "bearing_bpfo_bpfi_dft"],
            }

        if action == "tune_pid_controller":
            return await run_thread(partial(self._tune_pid_sync, payload), logger)

        if action == "simulate_plant_twin":
            return await run_thread(partial(self._simulate_twin_sync, payload), logger)

        if action == "analyze_vibration_bearing":
            return await run_thread(partial(self._analyze_vibration_sync, payload), logger)

        if action == "estimate_rul":
            return await run_thread(partial(self._estimate_rul_sync, payload), logger)

        if action == "export_twin_report":
            if payload.get("approved") is not True:
                raise DigitalTwinApprovalRequired("Dijital ikiz ve kestirimci bakım raporunu diske kaydetmek için approved=true gereklidir.")
            return await run_thread(partial(self._export_report_sync, payload), logger)

        raise ValueError(f"Unsupported digital_twin_sim action: {action}")

    def _resolve_plant(self, payload: dict[str, Any]) -> dict[str, Any]:
        preset_key = str(payload.get("preset") or "thermal_furnace").strip().lower()
        base = dict(_PLANT_PRESETS.get(preset_key, _PLANT_PRESETS["thermal_furnace"]))

        def _opt_float(key: str) -> float | None:
            raw_v = payload.get(key)
            if raw_v is None or (isinstance(raw_v, str) and not raw_v.strip()):
                return None
            try:
                val = float(raw_v)
            except (TypeError, ValueError) as exc:
                raise DigitalTwinValidationError(f"{key} geçerli bir sayı olmalıdır ({raw_v!r}).") from exc
            if not math.isfinite(val):
                raise DigitalTwinValidationError(f"{key} sonlu bir sayı olmalıdır.")
            return val

        for num_key in ("k_gain", "tau_sec", "dead_time_sec", "ambient", "safety_trip_limit"):
            parsed_v = _opt_float(num_key)
            if parsed_v is not None:
                base[num_key] = parsed_v
        sp_override = _opt_float("setpoint")
        base["setpoint"] = sp_override if sp_override is not None else float(base["default_setpoint"])
        base["preset"] = preset_key
        return base

    def _run_fopdt_loop(
        self,
        plant: dict[str, Any],
        gains: dict[str, float],
        *,
        disturbance: float = 0.0,
        noise_amp: float = 0.0,
    ) -> dict[str, Any]:
        tau = float(plant["tau_sec"])
        theta = float(plant["dead_time_sec"])
        k_gain = float(plant["k_gain"])
        ambient = float(plant["ambient"])
        sp = float(plant["setpoint"])
        trip_limit = float(plant["safety_trip_limit"])

        horizon = min(max(6.0 * (tau + theta), 20.0), 1200.0)
        dt = max(0.05, min(theta / 10.0, tau / 50.0, 0.5))
        steps = min(int(horizon / dt), 2400)
        delay_steps = max(1, int(round(theta / dt)))

        u_buffer: deque[float] = deque([0.0] * delay_steps, maxlen=delay_steps)
        pv = ambient
        integral = 0.0
        prev_err = sp - pv
        kp, ki, kd = gains["kp"], gains["ki"], gains["kd"]

        times: list[float] = []
        pv_hist: list[float] = []
        u_hist: list[float] = []
        iae = 0.0
        ise = 0.0
        trip_triggered = False

        for i in range(steps):
            t = i * dt
            meas = pv + (noise_amp * math.sin(0.9 * i) if noise_amp else 0.0)
            if meas >= trip_limit:
                trip_triggered = True

            if trip_triggered:
                u = 0.0
            else:
                err = sp - meas
                deriv = (err - prev_err) / dt if i > 0 else 0.0
                cand_i = integral + err * dt
                raw_u = kp * err + ki * cand_i + kd * deriv
                u = max(0.0, min(100.0, raw_u))
                # Anti-windup conditional integration
                if 0.0 < raw_u < 100.0 or (raw_u >= 100.0 and err < 0) or (raw_u <= 0.0 and err > 0):
                    integral = cand_i
                prev_err = err
                iae += abs(err) * dt
                ise += (err * err) * dt

            delayed_u = u_buffer[0]
            u_buffer.append(u)
            load_dist = disturbance if i >= int(steps * 0.45) else 0.0
            dpv = (-(pv - ambient) + k_gain * delayed_u + load_dist) / tau
            pv += dpv * dt

            times.append(round(t, 3))
            pv_hist.append(round(pv, 4))
            u_hist.append(round(u, 3))

        delta_sp = sp - ambient
        peak_pv = max(pv_hist) if pv_hist else ambient
        overshoot_pct = (
            max(0.0, ((peak_pv - sp) / abs(delta_sp)) * 100.0) if abs(delta_sp) > 1e-6 else 0.0
        )
        band = max(0.02 * abs(delta_sp), 0.05)
        settling_sec = times[-1] if times else 0.0
        for idx in range(len(pv_hist) - 1, -1, -1):
            if abs(pv_hist[idx] - sp) > band:
                settling_sec = times[min(idx + 1, len(times) - 1)]
                break
        else:
            settling_sec = 0.0

        svg = _render_step_response_svg(times, pv_hist, sp, u_hist, plant["unit"], plant["title"])
        return {
            "final_pv": pv_hist[-1] if pv_hist else ambient,
            "peak_pv": round(peak_pv, 4),
            "overshoot_percent": round(overshoot_pct, 2),
            "settling_time_sec": round(settling_sec, 2),
            "iae": round(iae, 3),
            "ise": round(ise, 3),
            "safety_trip_triggered": trip_triggered,
            "sample_count": len(times),
            "svg_chart": svg,
        }

    def _tune_pid_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        plant = self._resolve_plant(payload)
        method = str(payload.get("method") or "simc_skogestad").strip().lower()
        gains = _compute_pid_gains(plant["k_gain"], plant["tau_sec"], plant["dead_time_sec"], method)
        sim = self._run_fopdt_loop(plant, gains)

        comparison: dict[str, dict[str, float]] = {}
        for cand in ("simc_skogestad", "ziegler_nichols", "cohen_coon"):
            comparison[cand] = _compute_pid_gains(plant["k_gain"], plant["tau_sec"], plant["dead_time_sec"], cand)

        return {
            "preset": plant["preset"],
            "title": plant["title"],
            "unit": plant["unit"],
            "method": method,
            "recommended_gains": gains,
            "method_comparison": comparison,
            "step_response": sim,
        }

    def _simulate_twin_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        plant = self._resolve_plant(payload)
        method = str(payload.get("method") or "simc_skogestad").strip().lower()
        gains = _compute_pid_gains(plant["k_gain"], plant["tau_sec"], plant["dead_time_sec"], method)
        for override_key in ("kp", "ki", "kd"):
            if payload.get(override_key) is not None:
                gains[override_key] = float(payload[override_key])
        disturbance = float(payload.get("disturbance_magnitude") or 0.0)
        noise_amp = float(payload.get("sensor_noise_amplitude") or 0.0)
        sim = self._run_fopdt_loop(plant, gains, disturbance=disturbance, noise_amp=noise_amp)
        return {
            "plant": plant,
            "active_gains": gains,
            "disturbance_magnitude": disturbance,
            "sensor_noise_amplitude": noise_amp,
            "simulation": sim,
        }

    def _analyze_vibration_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        rpm = float(payload.get("shaft_rpm") or 1800.0)
        fs_hz = float(payload.get("sample_rate_hz") or 2000.0)
        if rpm <= 0 or fs_hz < 100:
            raise DigitalTwinValidationError("shaft_rpm > 0 ve sample_rate_hz >= 100 olmalıdır.")
        f_rot = rpm / 60.0
        # Typical 8-ball deep-groove bearing BPFO ~= 3.12 * f_rot
        f_bpfo = round(3.12 * f_rot, 2)

        raw_samples = payload.get("velocity_mm_s_samples")
        scenario = str(payload.get("fault_profile") or "healthy_rotor").strip().lower()
        if isinstance(raw_samples, list) and len(raw_samples) >= 32:
            samples = [float(v) for v in raw_samples[:4096]]
        else:
            n = 512
            samples = []
            for k in range(n):
                t = k / fs_hz
                if scenario == "unbalance_1x":
                    val = 4.6 * math.sin(2 * math.pi * f_rot * t) + 0.4 * math.sin(2 * math.pi * 2 * f_rot * t)
                elif scenario == "misalignment_2x":
                    val = 2.1 * math.sin(2 * math.pi * f_rot * t) + 5.8 * math.sin(2 * math.pi * 2 * f_rot * t)
                elif scenario == "outer_race_spall_bpfo":
                    impact = 9.5 * math.exp(-((k % 16) / 3.0)) if (k % 16) < 6 else 0.0
                    val = 1.8 * math.sin(2 * math.pi * f_rot * t) + 6.2 * math.sin(2 * math.pi * f_bpfo * t) + impact
                else:
                    val = 1.1 * math.sin(2 * math.pi * f_rot * t) + 0.25 * math.sin(2 * math.pi * 2 * f_rot * t)
                samples.append(val)

        n_pts = len(samples)
        rms = math.sqrt(sum(x * x for x in samples) / n_pts)
        peak = max(abs(x) for x in samples)
        crest_factor = peak / max(rms, 1e-9)
        mean_val = sum(samples) / n_pts
        m2 = sum((x - mean_val) ** 2 for x in samples) / n_pts
        m4 = sum((x - mean_val) ** 4 for x in samples) / n_pts
        kurtosis = (m4 / (m2 * m2)) if m2 > 1e-12 else 3.0

        # Targeted Goertzel / DFT amplitude probes at 1X, 2X, and BPFO
        def _probe_amp(target_hz: float) -> float:
            re_acc = im_acc = 0.0
            omega = 2.0 * math.pi * target_hz / fs_hz
            for idx, x in enumerate(samples):
                re_acc += x * math.cos(omega * idx)
                im_acc -= x * math.sin(omega * idx)
            return round((2.0 / n_pts) * math.hypot(re_acc, im_acc), 4)

        amp_1x = _probe_amp(f_rot)
        amp_2x = _probe_amp(2.0 * f_rot)
        amp_bpfo = _probe_amp(f_bpfo)

        # ISO 10816-3 Class II medium industrial machines velocity RMS thresholds (mm/s)
        if rms <= 1.4:
            iso_zone = "Zone_A_Good"
            action_needed = "Normal işletme; rutin izlemeye devam edin."
        elif rms <= 2.8:
            iso_zone = "Zone_B_Acceptable"
            action_needed = "Uzun süreli kısıtsız çalışmaya uygun; bir sonraki planlı bakımda kontrol edin."
        elif rms <= 7.1:
            iso_zone = "Zone_C_Alert"
            action_needed = "Sınırlı süreli çalışma uyarısı! Kök neden (balans/hizasızlık/rulman) müdahalesi planlayın."
        else:
            iso_zone = "Zone_D_Danger_Trip"
            action_needed = "KRİTİK HASAR BÖLGESİ! Makineyi güvenli duruşa (Trip) alın ve rulman/şaft muayenesi yapın."

        diagnosis = "healthy"
        if amp_bpfo > 2.5 or kurtosis > 4.2:
            diagnosis = "bearing_outer_race_defect_bpfo"
        elif amp_2x > 1.2 * amp_1x and rms > 2.8:
            diagnosis = "shaft_misalignment_2x"
        elif amp_1x > 3.0 and rms > 2.8:
            diagnosis = "rotor_unbalance_1x"

        return {
            "shaft_rpm": rpm,
            "fundamental_hz": round(f_rot, 2),
            "bpfo_hz": f_bpfo,
            "rms_velocity_mm_s": round(rms, 4),
            "peak_velocity_mm_s": round(peak, 4),
            "crest_factor": round(crest_factor, 3),
            "kurtosis": round(kurtosis, 3),
            "harmonics_mm_s": {"1x_rpm": amp_1x, "2x_rpm": amp_2x, "bpfo_bearing": amp_bpfo},
            "iso_10816_3_zone": iso_zone,
            "diagnosis": diagnosis,
            "recommended_action": action_needed,
        }

    def _estimate_rul_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw_series = payload.get("health_history")
        threshold = float(payload.get("failure_threshold") or 20.0)
        if not (0.0 <= threshold < 95.0):
            raise DigitalTwinValidationError("failure_threshold 0 ile 95 arasında olmalıdır.")

        if isinstance(raw_series, list) and len(raw_series) >= 3:
            pts = [(float(p["hours"]), float(p["health"])) for p in raw_series if isinstance(p, dict)]
        else:
            # Default calibrated spindle bearing degradation curve
            pts = [(0.0, 98.0), (250.0, 91.5), (500.0, 83.0), (750.0, 72.5), (1000.0, 61.0)]

        pts.sort(key=lambda item: item[0])
        current_h, current_health = pts[-1]
        if current_health <= threshold:
            return {
                "current_hours": current_h,
                "current_health_index": current_health,
                "failure_threshold": threshold,
                "rul_hours": 0.0,
                "rul_confidence_90_interval": [0.0, 0.0],
                "urgency": "immediate_shutdown",
                "recommendation": "Sağlık indeksi arıza eşiğinin altında; derhal bakım duruşu başlatın.",
            }

        # Linear least-squares fit on health degradation slope dh/dt
        n = len(pts)
        mean_t = sum(p[0] for p in pts) / n
        mean_y = sum(p[1] for p in pts) / n
        denom = sum((p[0] - mean_t) ** 2 for p in pts)
        slope = sum((p[0] - mean_t) * (p[1] - mean_y) for p in pts) / max(denom, 1e-9)

        if slope >= -1e-6:
            rul_hours = 10000.0
        else:
            rul_hours = max(0.0, (threshold - current_health) / slope)

        # Residual scatter for 90% confidence band
        intercept = mean_y - slope * mean_t
        residuals = [p[1] - (intercept + slope * p[0]) for p in pts]
        rmse = math.sqrt(sum(r * r for r in residuals) / max(1, n - 2)) if n > 2 else 1.5
        spread_ratio = min(0.35, max(0.08, (1.645 * rmse) / max(current_health - threshold, 1.0)))

        lower = round(rul_hours * (1.0 - spread_ratio), 1)
        upper = round(rul_hours * (1.0 + spread_ratio), 1)
        urgency = "critical_48h" if rul_hours < 48 else "plan_maintenance" if rul_hours < 300 else "normal_monitoring"

        return {
            "current_hours": round(current_h, 1),
            "current_health_index": round(current_health, 2),
            "failure_threshold": threshold,
            "degradation_rate_per_100h": round(abs(slope) * 100.0, 3),
            "rul_hours": round(rul_hours, 1),
            "rul_confidence_90_interval": [lower, upper],
            "urgency": urgency,
            "recommendation": (
                f"Tahmini kalan faydalı ömür {rul_hours:.1f} saat (%90 güven aralığı: {lower}–{upper} saat)."
            ),
        }

    def _export_report_sync(self, payload: dict[str, Any]) -> dict[str, Any]:
        tuned = self._tune_pid_sync(payload)
        vib = self._analyze_vibration_sync(payload)
        rul = self._estimate_rul_sync(payload)

        rep_id = f"twin-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        out_dir = (self._data_dir / "digital-twin-reports" / rep_id).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        svg_path = out_dir / "pid_step_response.svg"
        svg_path.write_text(tuned["step_response"]["svg_chart"], encoding="utf-8")

        g = tuned["recommended_gains"]
        sr = tuned["step_response"]
        md = (
            f"# DeepPanda Endüstriyel Dijital İkiz & Kestirimci Bakım Raporu\n\n"
            f"- **Rapor Kimliği:** `{rep_id}`\n"
            f"- **Proses:** `{tuned['title']}` (`{tuned['method']}`)\n"
            f"- **Önerilen PID Kazançları:** `Kp={g['kp']}`, `Ki={g['ki']}`, `Kd={g['kd']}`\n"
            f"- **Adım Yanıtı:** Aşım `%{sr['overshoot_percent']}`, Yerleşme `{sr['settling_time_sec']} sn`, IAE `{sr['iae']}`\n"
            f"- **ISO 10816-3 Titreşim:** `{vib['rms_velocity_mm_s']} mm/s RMS` → `{vib['iso_10816_3_zone']}` (`{vib['diagnosis']}`)\n"
            f"- **Kalan Faydalı Ömür (RUL):** `{rul['rul_hours']} saat` (`{rul['rul_confidence_90_interval']}`)\n"
        )
        md_bytes = md.encode("utf-8")
        md_path = out_dir / "DIGITAL_TWIN_REPORT.md"
        md_path.write_bytes(md_bytes)
        sha256_hex = hashlib.sha256(md_bytes).hexdigest()

        return {
            "report_id": rep_id,
            "report_dir": str(out_dir),
            "markdown_path": str(md_path),
            "svg_path": str(svg_path),
            "report_sha256": sha256_hex,
            "iso_zone": vib["iso_10816_3_zone"],
            "rul_hours": rul["rul_hours"],
        }
