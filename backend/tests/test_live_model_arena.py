from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.live_model_arena import (
    LiveModelArena,
    choose_model_for_question,
    classify_question_domain,
    evaluate_models,
)
from app.model_routing import ModelRoutingPreferences
from app.persona import (
    build_live_facts,
    build_persona_prompt,
    detect_language,
    grade_answer,
    is_incoherent_text,
)
from app.sovereign_cortex import (
    build_sovereign_offline_chat_fallback,
    verify_native_chat_relevance,
)


class PersonaAndGradingTests(unittest.TestCase):
    def test_persona_is_turkish_for_turkish_messages_and_can_be_disabled(self) -> None:
        self.assertIn("DeepPanda", build_persona_prompt("selam usta nasılsın"))
        self.assertIn("You are DeepPanda", build_persona_prompt("hello, what can you do"))
        with patch.dict("os.environ", {"DEEPPANDA_PERSONA": "off"}):
            self.assertEqual(build_persona_prompt("selam"), "")

    def test_live_facts_are_measured_from_inputs(self) -> None:
        facts = build_live_facts(
            [{"id": "a", "actions": ["x", "y"]}, {"id": "b", "actions": ["z"]}],
            {"models": [{"name": "qwen2.5-coder:7b"}, {"name": "gemma:7b"}]},
            answering_model="gemma:7b",
            selection_reason="sohbet sorusu",
        )
        self.assertIn("2 eklenti, 3 eylem", facts)
        self.assertIn("qwen2.5-coder:7b, gemma:7b", facts)
        self.assertIn("Bu yanıtı üreten model: gemma:7b", facts)

    def test_grading_flags_real_bad_answers_from_chat_history(self) -> None:
        score, flags = grade_answer(
            "neler yapabiliyorsun",
            "Öğrenci olduğum için herhangi bir işlem gerçekleştiremiyorum.",
            "chat",
        )
        self.assertLess(score, 0.45)
        self.assertIn("wrong_identity", flags)
        score, flags = grade_answer(
            "yılan oyunu yaz",
            "Üzgünüm ama benim yeteneğim sadece metin tabanlı dil modeliyim ve dosya sistemi ile etkileşim kuramam.",
            "code",
        )
        self.assertIn("false_refusal", flags)
        good, good_flags = grade_answer("selam nasılsın", "Selam! Gayet iyiyim, sistemler hazır. Bugün ne yapıyoruz?", "chat")
        self.assertGreater(good, 0.9)
        self.assertEqual(good_flags, [])

    def test_incoherent_token_salad_is_detected_but_normal_text_is_not(self) -> None:
        bad = (
            "Selam ile toplayıp ise h eklentisi:1 GQA+GPUloklamadansıtırması, artırması, veri görüntlerişlemezin "
            "Fiktaryna hatas_nancealants ve kendi kendini test eden Python kodunu üretebilirsinizınsası üretir."
        )
        self.assertTrue(is_incoherent_text(bad))
        self.assertFalse(is_incoherent_text(
            "Tedarik zinciri için `sbom_compliance` eklentisiyle CycloneDX 1.5 SBOM üretebilir ve AB CRA "
            "uyumluluk puanını hesaplayabiliriz; sonra raporu `F:\\DeepPanda\\reports` klasörüne kaydederiz."
        ))

    def test_english_greetings_including_dotted_i_stay_english(self) -> None:
        self.assertEqual(detect_language("HI"), "en")
        self.assertEqual(detect_language("Hİ"), "en")
        self.assertEqual(detect_language("Hİ!"), "en")
        self.assertEqual(detect_language("Hello there, what can you do?"), "en")
        self.assertEqual(detect_language("İyi günler"), "tr")
        self.assertEqual(detect_language("selam usta"), "tr")
        self.assertIn("CRITICAL LANGUAGE RULE", build_persona_prompt("Hİ"))

    def test_live_facts_and_sovereign_fallback_respect_english(self) -> None:
        facts = build_live_facts(
            [{"id": "a", "actions": ["x"]}],
            {"models": [{"name": "qwen2.5-coder:7b"}]},
            answering_model="qwen2.5-coder:7b",
            selection_reason="chat query",
            language="en",
        )
        self.assertIn("LIVE SYSTEM FACTS (measured for this request):", facts)
        self.assertIn("Model generating this response: qwen2.5-coder:7b", facts)
        self.assertNotIn("CANLI SİSTEM BİLGİLERİ", facts)
        self.assertNotIn("Bu yanıtı üreten model", facts)

        hi_fallback = build_sovereign_offline_chat_fallback("Hİ")
        self.assertIn("DeepPanda Sovereign Cortex", hi_fallback)
        self.assertNotIn("Selam!", hi_fallback)
        self.assertIn("Selam!", build_sovereign_offline_chat_fallback("selam"))
        self.assertFalse(verify_native_chat_relevance("Hİ", "Çok iyiyim! RTX 4060 üzerinde çekirdek ağırlıklarım yüklü."))

    def test_grading_penalizes_turkish_reply_to_english_greeting(self) -> None:
        bad_score, bad_flags = grade_answer("Hİ", "Merhaba! Bugün size nasıl yardımcı olabilirim?", "chat")
        self.assertIn("language_mismatch", bad_flags)
        self.assertLess(bad_score, 0.6)

        good_score, good_flags = grade_answer("Hİ", "Hello! I am DeepPanda. How can I help you today?", "chat")
        self.assertGreater(good_score, 0.9)
        self.assertEqual(good_flags, [])

    def test_tr_en_ar_detection_locales_and_command_routing(self) -> None:
        from app.persona import available_backend_locales, load_backend_locale
        from app.plugins.intent_router import heuristic_route_intent
        from app.plugins.workflows import WorkflowsPlugin

        self.assertEqual(set(available_backend_locales()), {"tr", "en", "ar"})
        ar_locale = load_backend_locale("ar")
        self.assertEqual(ar_locale["code"], "ar")
        self.assertTrue(ar_locale["rtl"])
        self.assertIn("DeepPanda", ar_locale["persona"])

        self.assertEqual(detect_language("مرحبا كيف حالك"), "ar")
        ar_prompt = build_persona_prompt("مرحبا")
        self.assertIn("قاعدة اللغة الحرجة", ar_prompt)
        self.assertIn("DeepPanda", ar_prompt)
        facts_ar = build_live_facts([], {"models": [{"name": "qwen2.5-coder:7b"}]}, language="ar")
        self.assertIn("حقائق النظام الحية", facts_ar)
        self.assertIn("DeepPanda Sovereign Cortex", build_sovereign_offline_chat_fallback("مرحبا"))

        bad_ar_score, bad_ar_flags = grade_answer("مرحبا كيف حالك", "Selam! Nasılsın?", "chat")
        self.assertIn("language_mismatch", bad_ar_flags)
        self.assertLess(bad_ar_score, 0.6)

        # TR / EN / AR command routing checks
        self.assertEqual(heuristic_route_intent("workspace icindeki dosyalari oku")["intent"], "action_request")
        self.assertEqual(heuristic_route_intent("read the workspace files and fix app.py")["intent"], "action_request")
        self.assertEqual(heuristic_route_intent("اقرأ ملف المشروع وأصلح الخطأ")["intent"], "action_request")
        self.assertEqual(heuristic_route_intent("ابحث في الإنترنت عن آخر التحديثات")["intent"], "research")
        self.assertEqual(heuristic_route_intent("أنشئ خطة عمل خطوة بخطوة")["intent"], "plan")

        wf = WorkflowsPlugin.workflows["standard"]
        self.assertIn("instructions_ar", wf)
        self.assertTrue(len(wf["instructions_ar"]) > 20)


class LiveArenaTests(unittest.TestCase):
    def test_domain_classification(self) -> None:
        self.assertEqual(classify_question_domain("python ile csv okuyan kod yaz"), "code")
        self.assertEqual(classify_question_domain("17*23 kaç eder"), "math")
        self.assertEqual(classify_question_domain("erp için yol haritası çıkar"), "planning")
        self.assertEqual(classify_question_domain("selam usta"), "chat")

    def test_live_scores_override_static_priority_for_that_domain_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            arena = LiveModelArena(Path(tmp) / "scores.json")
            for _ in range(4):
                arena.record("fast:7b", "chat", 2.0, 0.1, ["wrong_identity"])
                arena.record("gemma:7b", "chat", 3.0, 0.95)
            chat = arena.rank("chat", ["fast:7b", "gemma:7b"], ["fast:7b", "gemma:7b"])
            self.assertEqual(chat[0]["model"], "gemma:7b")
            code = arena.rank("code", ["fast:7b", "gemma:7b"], ["fast:7b", "gemma:7b"])
            self.assertEqual(code[0]["model"], "fast:7b")
            self.assertEqual(arena.snapshot()["models"]["fast:7b"]["chat"]["issues"]["wrong_identity"], 4)

    def test_choose_model_skips_vision_and_embedding_models_for_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            routing = ModelRoutingPreferences(Path(tmp) / "prefs.json")
            catalog = {"models": [
                {"name": "qwen2.5vl:3b", "size": 3_000_000_000},
                {"name": "nomic-embed-text:latest", "size": 200_000_000},
                {"name": "qwen2.5-coder:7b", "size": 4_600_000_000},
            ]}
            with patch("app.live_model_arena.get_live_arena", return_value=LiveModelArena(Path(tmp) / "s.json")):
                pick = choose_model_for_question("python kodu yaz", routing, catalog)
                self.assertEqual(pick["model"], "qwen2.5-coder:7b")
                self.assertEqual(pick["domain"], "code")
                vision = choose_model_for_question("bu resimde ne var", routing, catalog, has_images=True)
                self.assertEqual(vision["model"], "qwen2.5vl:3b")

    def test_evaluate_models_scores_correct_and_wrong_answers(self) -> None:
        class FakeGateway:
            async def invoke(self, plugin: str, action: str, payload: dict) -> dict:
                if action == "models":
                    return {"models": [{"name": "good:7b"}, {"name": "bad:7b"}]}
                answer = "391" if payload["model"] == "good:7b" else "Öğrenci olduğum için hesaplayamam."
                return {"message": {"content": answer}}

        with tempfile.TemporaryDirectory() as tmp:
            routing = ModelRoutingPreferences(Path(tmp) / "prefs.json")
            arena = LiveModelArena(Path(tmp) / "s.json")
            with patch("app.live_model_arena.get_live_arena", return_value=arena):
                report = asyncio.run(evaluate_models(FakeGateway(), routing, domains=["math"]))
            self.assertEqual(report["best_by_domain"]["math"]["model"], "good:7b")
            by_model = {r["model"]: r for r in report["results"]}
            self.assertEqual(by_model["good:7b"]["correct"], 1.0)
            self.assertEqual(by_model["bad:7b"]["correct"], 0.0)

    def test_ascii_turkish_english_traps_and_explicit_language_directives(self) -> None:
        from app.persona import build_turn_language_guard

        self.assertEqual(detect_language("normal sohbet de cevap uretemiyor"), "tr")
        self.assertEqual(detect_language("saas hesabi entegrasyonlari calisiyor mu"), "tr")
        self.assertEqual(detect_language("gemini baglantisi neden calismiyor"), "tr")
        self.assertEqual(detect_language("kobi e-fatura ozeti ver"), "tr")
        self.assertEqual(detect_language("explain it once"), "en")
        self.assertEqual(detect_language("check the env var in portal.js"), "en")
        self.assertEqual(detect_language("run this script once"), "en")
        self.assertEqual(detect_language("Reply in English: bu ne demek?"), "en")
        self.assertEqual(detect_language("Türkçe cevap ver: how does this work?"), "tr")
        self.assertIn("FINAL LANGUAGE LOCK", build_turn_language_guard("en"))
        self.assertIn("SON DİL KURALI", build_turn_language_guard("tr"))
        en_fb = build_sovereign_offline_chat_fallback("vergi acmadan satis nasil yapilir", language="en")
        self.assertIn("DeepPanda Sovereign Cortex", en_fb)
        self.assertNotIn("Selam!", en_fb)
        tr_fb = build_sovereign_offline_chat_fallback("vergi acmadan satis nasil yapilir", language="tr")
        self.assertIn("Ollama modeli", tr_fb)

    def test_translation_directives_and_subcortex_token_salad_guard(self) -> None:
        self.assertEqual(detect_language("bunu ingilizce olarak verir misin birde"), "en")
        self.assertEqual(detect_language("lütfen bunu türkçeye çevir"), "tr")
        self.assertEqual(detect_language("translate this into arabic"), "ar")
        msg_150_salad = (
            "(1) Arayüzyon Nextzimının doğrulaması repart Webiselren C_SCE |lambda / servis hızı "
            "basınç aktörüncelredacted_ ctypes. s-Entry AREQdrusal sistemde edilenmesi taşması Ap "
            'ideşulsuzlu k")\n        return Sometriker A = (2^T*P*matri) for Schema, titleine '
            "yapılır; eletC izley sınırıulur."
        )
        self.assertTrue(is_incoherent_text(msg_150_salad))
        self.assertFalse(is_incoherent_text(
            "DeepPanda uses FastAPI, OpenVINO, and PyInstaller to run local engineering workflows cleanly."
        ))

    def test_dream_control_gate_and_telemetry_poison_scrubbing(self) -> None:
        import json

        from app.dream_subcortex import DreamSubcortexManager
        from app.persona import resolve_turn_language

        self.assertEqual(resolve_turn_language("bunu açıkla", "en"), "en")
        self.assertEqual(resolve_turn_language("Türkçe cevap ver: what is this", "en"), "tr")

        # Canned boilerplate / garbled subcortex answers MUST fail relevance on real questions (no repetitive loop!)
        self.assertFalse(verify_native_chat_relevance(
            "sohbette nasılsın peki",
            "Ben DeepPanda Sovereign Cortex! Hazır bir modelin kopyası değilim; diğer yapay zekaları izleyen yönetici yapay zekayım.",
        ))
        self.assertFalse(verify_native_chat_relevance(
            "üretim de yeteneklerin neler peki",
            "otonom radar boşta kaldığında Rüyaere! RTX 4060 GPU üzerinde tüm yerel eklenti ornek otonomdiğim dersleri hafızama işlerim.",
        ))

        with tempfile.TemporaryDirectory() as tmp:
            master_dir = Path(tmp)
            tel = master_dir / "live_telemetry.jsonl"
            tel.write_text(
                "\n".join([
                    json.dumps({"task": "CHAT", "prompt": "mesaj=selam", "completion": "Arayüzyon eletC redacted_ return Sometriker |lambda"}),
                    json.dumps({"task": "CHAT", "prompt": "mesaj=selam", "completion": "Selam! DeepPanda hazır ve doğrulandı."}),
                ]) + "\n",
                encoding="utf-8",
            )
            mgr = DreamSubcortexManager(master_base_dir=master_dir)
            kept = mgr.sync_daily_telemetry_to_subcortex()
            self.assertEqual(kept, 1)
            sub_lines = (mgr.sub_dir / "live_telemetry.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(sub_lines), 1)
            self.assertIn("DeepPanda", sub_lines[0])


if __name__ == "__main__":
    unittest.main()
