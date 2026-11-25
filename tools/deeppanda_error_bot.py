from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PureWindowsPath

if __package__:
    from tools.deeppanda_doctor import CheckResult, DeepPandaDoctor
else:
    from deeppanda_doctor import CheckResult, DeepPandaDoctor

_FAILED_TEST = re.compile(r"(?m)^(?:FAIL|ERROR):\s+([^\r\n]+)")
_LOG_5XX = re.compile(r'"\s[45]\d\d(?:\s|$)')
_LOG_ERROR = re.compile(r"\b(?:ERROR|CRITICAL)\b", re.IGNORECASE)
_LOG_TRACEBACK = re.compile(r"Traceback \(most recent call last\)")


@dataclass(frozen=True)
class TestRun:
    project: str
    status: str
    failed_tests: tuple[str, ...]
    failures: int
    errors: int
    modified: float


@dataclass(frozen=True)
class HistorySummary:
    files_read: int
    unreadable_files: int
    test_runs: tuple[TestRun, ...]
    failure_counts: dict[str, int]
    failure_projects: dict[str, tuple[str, ...]]


def _project_name(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        return "bilinmeyen proje"
    name = PureWindowsPath(value).name if "\\" in value else Path(value).name
    return name or "bilinmeyen proje"


def analyze_test_history(root: Path) -> HistorySummary:
    history_dir = root / "data" / "windows-host"
    try:
        paths = sorted(history_dir.glob("*.json"))
    except OSError:
        return HistorySummary(0, 1, (), {}, {})

    runs: list[TestRun] = []
    unreadable = 0
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            modified = path.stat().st_mtime
        except (OSError, UnicodeError, json.JSONDecodeError):
            unreadable += 1
            continue
        if not isinstance(record, dict) or record.get("action") != "project_test":
            continue
        execution = record.get("execution")
        if not isinstance(execution, dict):
            continue
        test_summary = execution.get("tests")
        test_summary = test_summary if isinstance(test_summary, dict) else {}
        failures = test_summary.get("failures", 0)
        errors = test_summary.get("errors", 0)
        failures = failures if isinstance(failures, int) and not isinstance(failures, bool) else 0
        errors = errors if isinstance(errors, int) and not isinstance(errors, bool) else 0
        stderr = execution.get("stderr")
        failed_tests = tuple(dict.fromkeys(_FAILED_TEST.findall(stderr))) if isinstance(stderr, str) else ()
        passed = execution.get("passed")
        if not isinstance(passed, bool):
            passed = test_summary.get("passed")
        status = "passed" if passed is True else (
            "failed" if passed is False or failures or errors else str(record.get("status", "unknown"))
        )
        arguments = record.get("arguments")
        arguments = arguments if isinstance(arguments, dict) else {}
        runs.append(
            TestRun(
                project=_project_name(execution.get("project") or arguments.get("project")),
                status=status,
                failed_tests=failed_tests,
                failures=failures,
                errors=errors,
                modified=modified,
            )
        )

    failure_counts: Counter[str] = Counter()
    failure_projects: dict[str, set[str]] = defaultdict(set)
    for run in runs:
        if run.status != "failed":
            continue
        names = run.failed_tests or ("Test başarısız (adı raporlanmamış)",)
        for name in names:
            failure_counts[name] += 1
            failure_projects[name].add(run.project)

    return HistorySummary(
        files_read=len(paths) - unreadable,
        unreadable_files=unreadable,
        test_runs=tuple(runs),
        failure_counts=dict(failure_counts),
        failure_projects={name: tuple(sorted(projects)) for name, projects in failure_projects.items()},
    )


def summarize_api_logs(text: str) -> dict[str, int]:
    totals = Counter()
    for line in text.splitlines():
        if _LOG_5XX.search(line):
            totals["HTTP 4xx/5xx"] += 1
        if _LOG_ERROR.search(line):
            totals["ERROR/CRITICAL"] += 1
        if _LOG_TRACEBACK.search(line):
            totals["Python traceback"] += 1
        if "below_min_margin" in line or "loss_sale_detected" in line:
            totals["Fiyat / kâr marjı ihlali"] += 1
        if "HMAC" in line or "webhook_security" in line:
            totals["Webhook imza hatası"] += 1
    return dict(totals)


def _failure_hint(test_name: str) -> str:
    name = test_name.casefold()
    if "trimmed_identical_duplicate_success" in name:
        return (
            "CSV alanlarını normalize ettikten sonra aynı kimlik ve aynı içerikli satırları "
            "zararsız kopya say; farklı içerikli aynı kimlik için çatışma testini koru."
        )
    if "source_caps" in name:
        return "Kaynak boyutu sınırını testin beklediği bütçeyle karşılaştır; gereksiz/tekrarlı kodu azalt."
    if "dark_theme" in name:
        return "Tema ayarının gerçekten etkinleştiğini ve arayüz durumuna yansıdığını doğrula."
    if "valid_input" in name:
        return "Geçerli girdi yolunda beklenen çıktı biçimini ve dönüş kodunu test beklentisiyle karşılaştır."
    if "test_add" in name:
        return "Ekleme işleminin mevcut durumu güncellediğini ve toplamın beklenen şekilde biriktiğini doğrula."
    if any(k in name for k in ("margin", "pricing", "fx_drift", "rounding")):
        return (
            "Fiyat ve kur hesaplarında float yerine Decimal(ROUND_HALF_UP) kullanıldığını, "
            "komisyon + kargo dahil net marj sınırının korunduğunu doğrula."
        )
    if any(k in name for k in ("webhook", "hmac", "idempoten", "cj_order")):
        return (
            "Webhook doğrulamasında sabit zamanlı hmac.compare_digest ve sipariş tablosunda "
            "tekil (idempotent) birincil anahtar kilidini kontrol et."
        )
    if any(k in name for k in ("quota", "license", "vana1")):
        return "Ed25519 imzasını, saat geri alma korumasını ve aylık plan kota sayacını kontrol et."
    return "İlk başarısız testin beklenen/gerçek değerlerini karşılaştır; önce yalnız o testi, ardından tam paketi çalıştır."


def _doctor_hint(check: CheckResult) -> str:
    name = check.name.casefold()
    if "sql" in name and ("yönetici" in name or "yonetici" in name):
        return (
            "Host portunun canlı container'da gerçekten yayımlandığını doğrula; internal ağ "
            "izolasyonunu gevşetmeden önce güvenli erişim yolunu seç."
        )
    if "workspace statik" in name:
        return "Statik tarama uyarı kodunu incele; lint atlandıysa host ortamında Ruff ile ayrıca doğrula."
    if "görev/test" in name or "gorev/test" in name:
        return "Tamamlanmamış görevleri ve son test kanıtını incele; başarısız testleri başarı gibi işaretleme."
    return "Kontrol ayrıntısını doğrula ve ilgili servisin kendi sağlık/test komutunu çalıştır."


def _docker_log_summary(root: Path) -> tuple[str, dict[str, int]]:
    try:
        result = subprocess.run(
            ["docker", "compose", "logs", "--no-color", "--since", "168h", "--tail", "5000", "api"],
            cwd=root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            shell=False,
            check=False,
        )
    except FileNotFoundError:
        return "Docker CLI bulunamadı; API logları taranamadı.", {}
    except subprocess.TimeoutExpired:
        return "Docker API log taraması zaman aşımına uğradı.", {}
    if result.returncode:
        return "Docker API logları okunamadı.", {}
    counts = summarize_api_logs(result.stdout)
    return f"Son 7 günde erişilebilen {len(result.stdout.splitlines())} API log satırı tarandı.", counts


def build_report(
    root: Path,
    *,
    api_url: str,
    web_url: str,
    db_manager_url: str,
    live: bool = True,
) -> str:
    history = analyze_test_history(root)
    lines = [
        "DeepPanda Hata Koçu (salt okunur)",
        (
            f"Geçmiş: {history.files_read} Windows-host raporu okundu; "
            f"{history.unreadable_files} rapor okunamadı."
        ),
    ]
    failed_runs = sum(run.status == "failed" for run in history.test_runs)
    lines.append(
        f"Program testleri: {len(history.test_runs)} kayıt; {failed_runs} başarısız test çalıştırması."
    )
    lines.append("Tekrar sayıları geçmiş kayıtlarıdır; bu araç proje testlerini kendisi yeniden çalıştırmaz.")

    latest_by_project: dict[str, TestRun] = {}
    for run in history.test_runs:
        current = latest_by_project.get(run.project)
        if current is None or run.modified > current.modified:
            latest_by_project[run.project] = run

    if history.failure_counts:
        lines.append("En sık tekrarlanan test hataları:")
        for name, count in sorted(
            history.failure_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )[:5]:
            projects = ", ".join(history.failure_projects[name])
            lines.append(f"- {name}: {count} rapor ({projects}).")
            lines.append(f"  Öneri: {_failure_hint(name)}")
            latest_statuses = [
                f"{project}={latest_by_project[project].status}"
                for project in history.failure_projects[name]
                if project in latest_by_project
            ]
            if latest_statuses:
                lines.append("  Proje başına son kayıt: " + ", ".join(latest_statuses) + ".")
    elif not history.test_runs:
        lines.append("Kalıcı proje testi geçmişi bulunamadı; bot henüz tekrar eden hata çıkaramaz.")
    else:
        lines.append("Kayıtlı test çalışmalarında başarısız sonuç yok.")

    latest_failures = sorted(
        (run for run in latest_by_project.values() if run.status == "failed"),
        key=lambda run: run.modified,
        reverse=True,
    )
    if latest_failures:
        lines.append("Son kaydı başarısız olan projeler:")
        for run in latest_failures[:8]:
            when = datetime.fromtimestamp(run.modified).astimezone().strftime("%Y-%m-%d %H:%M")
            tests = ", ".join(run.failed_tests[:3]) or "test adı raporlanmamış"
            lines.append(f"- {run.project} ({when}): {tests}")
    elif history.test_runs:
        lines.append("Her proje için son kaydedilen test durumu başarılı.")

    if history.unreadable_files:
        lines.append("Uyarı: Bazı yerel geçmiş raporları okunamadı; frekanslar eksik olabilir.")

    if live:
        checks = DeepPandaDoctor(
            root,
            api_url=api_url,
            web_url=web_url,
            db_manager_url=db_manager_url,
        ).run()
        non_ok = [check for check in checks if check.status != "ok"]
        lines.append(f"Canlı denetim: {len(checks) - len(non_ok)} OK, {len(non_ok)} uyarı/hata.")
        for check in non_ok[:10]:
            lines.append(f"- {check.name} [{check.status}]: {check.detail}")
            lines.append(f"  Öneri: {_doctor_hint(check)}")

        log_message, log_counts = _docker_log_summary(root)
        lines.append(f"API günlükleri: {log_message}")
        if log_counts:
            for category, count in sorted(log_counts.items(), key=lambda item: (-item[1], item[0])):
                lines.append(f"- {category}: {count} satır.")
        elif log_message.startswith("Son 7 günde"):
            lines.append("- Hata eşleşmesi bulunmadı (yalnızca mevcut Docker logları kapsamında).")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="DeepPanda test geçmişi ve yerel servisler için salt-okunur hata koçu."
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--api-url", default="http://127.0.0.1:8787")
    parser.add_argument("--web-url", default="http://127.0.0.1:8788")
    parser.add_argument("--db-manager-url", default="http://127.0.0.1:8789")
    parser.add_argument("--history-only", action="store_true", help="Canlı servis ve Docker kontrollerini atla.")
    parser.add_argument("--json", action="store_true", help="Raporu JSON olarak yazdır.")
    args = parser.parse_args(argv)
    report = build_report(
        args.root,
        api_url=args.api_url,
        web_url=args.web_url,
        db_manager_url=args.db_manager_url,
        live=not args.history_only,
    )
    if args.json:
        print(json.dumps({"report": report}, ensure_ascii=False, indent=2))
    else:
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
