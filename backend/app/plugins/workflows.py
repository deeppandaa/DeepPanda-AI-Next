from __future__ import annotations

from typing import Any, ClassVar

from app.plugins.contracts import PluginManifest


class WorkflowNotFoundError(ValueError):
    pass


class WorkflowsPlugin:
    manifest = PluginManifest(
        plugin_id="workflows",
        display_name="Engineering Workflows",
        description="Planlama, hata ayıklama, review ve audit için yerel çalışma modları.",
        actions=("catalog", "get"),
    )

    workflows: ClassVar[dict[str, dict[str, str]]] = {
        "standard": {
            "name": "Standart",
            "description": "Kanıta dayalı, güvenli ve dengeli çalışma.",
            "instructions": (
                "Önce isteği ve kapsamı anla. Belirsizlik sonucu etkiliyorsa soru sor. "
                "Dosya değiştirme veya araç kullanımı için ayrı açık onay gereklidir. "
                "Sonuçları test veya başka gözlenebilir kanıtla doğrula; belirsizliği açıkla."
            ),
            "instructions_en": (
                "Understand the request and scope first. Ask brief clarifying questions only when ambiguity changes the result. "
                "File modifications and host/tool execution require separate explicit user approval. "
                "Verify outcomes with tests or observable evidence and clearly disclose uncertainty."
            ),
        },
        "plan": {
            "name": "Planla",
            "description": "Kapsam ve doğrulama ölçütleri belli, küçük adımlı plan.",
            "instructions": (
                "Uygulamadan önce hedefi, kapsamı, kısıtları ve kabul ölçütlerini özetle. "
                "Adımları küçük, sıralı ve doğrulanabilir tut; bilinmeyen varsayımları belirt. "
                "Kullanıcı onayı gelmeden dosya değiştirme, paket kurma veya komut çalıştırma."
            ),
            "instructions_en": (
                "Summarize goal, scope, constraints, and acceptance criteria before acting. "
                "Keep steps small, ordered, and verifiable; state open assumptions clearly. "
                "Do not modify files, install packages, or run commands without explicit user approval."
            ),
        },
        "debug": {
            "name": "Hata ayıkla",
            "description": "Önce tekrar üretim, sonra kök neden ve hedefli doğrulama.",
            "instructions": (
                "Önce gözlenen hata ve tekrar üretim koşulunu belirle. "
                "İlgili en yakın kodu ve testi incele, tek bir yanlışlanabilir hipotez kur. "
                "Kök nedeni düzelt, aynı koşulda testi çalıştır; test çalışmadıysa geçtiğini söyleme."
            ),
            "instructions_en": (
                "First establish the observed error and reproduction steps. "
                "Inspect the nearest relevant code and tests, form one falsifiable hypothesis, "
                "fix the root cause, and re-run verification under the same conditions."
            ),
        },
        "review": {
            "name": "Kod inceleme",
            "description": "Önce bulgular: hata, gerileme, güvenlik ve eksik test.",
            "instructions": (
                "İncelemeyi değişen kod ve doğrudan çağrı zinciriyle sınırla. "
                "Bulguları önem sırasıyla, dosya/konum ve tetikleme koşuluyla bildir. "
                "Önemsiz stil notlarını bulgu gibi sunma; sorun yoksa bunu ve kalan riski açıkla."
            ),
            "instructions_en": (
                "Focus review on changed code and direct call chains. "
                "Report findings in severity order with exact file/location and trigger conditions. "
                "Do not inflate minor style nits; if clean, state what was verified and any residual risks."
            ),
        },
        "audit": {
            "name": "Salt okunur audit",
            "description": "Değişiklik yapmadan hata, risk ve kapsam raporu.",
            "instructions": (
                "Salt okunur inceleme yap. Kapsamı ve tarama sınırlarını başta belirt. "
                "Kod, yapılandırma ve test kanıtını ayır; hiçbir dosyayı değiştirme veya komut çalıştırma. "
                "Bulgu yoksa tarama kapsamı ve atlanan alanları da raporla."
            ),
            "instructions_en": (
                "Perform a strictly read-only inspection. State scope and boundaries upfront. "
                "Separate code, configuration, and test evidence without modifying files or executing commands. "
                "If clean, still document scanned vs. skipped areas."
            ),
        },
        "minimal": {
            "name": "En küçük çözüm",
            "description": "Önce mevcut araç ve kodu kullan; gereksiz soyutlamadan kaçın.",
            "instructions": (
                "Önce mevcut kodu, standart kütüphaneyi ve zaten kurulu bağımlılıkları değerlendir. "
                "Gereksinimi karşılayan en küçük değişikliği seç; yeni bağımlılık veya katman eklemeden önce gerekçesini açıkla. "
                "Güvenlik, doğruluk, hata yönetimi ve test kapsamını küçültme."
            ),
            "instructions_en": (
                "Evaluate existing code, stdlib, and installed dependencies first. "
                "Pick the smallest clean change that satisfies the requirement without shrinking safety, accuracy, or tests."
            ),
        },
    }

    async def invoke(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if action == "catalog":
            return {
                "workflows": [
                    {"id": workflow_id, "name": workflow["name"], "description": workflow["description"]}
                    for workflow_id, workflow in self.workflows.items()
                ]
            }
        if action == "get":
            workflow_id = payload.get("mode", "standard")
            if not isinstance(workflow_id, str) or workflow_id not in self.workflows:
                raise WorkflowNotFoundError("Unknown workflow mode.")
            return {"mode": workflow_id, **self.workflows[workflow_id]}
        raise ValueError(f"Unsupported workflow action: {action}")