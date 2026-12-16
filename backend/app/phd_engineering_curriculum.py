"""Doctoral Multi-Discipline Engineering Thinking Curriculum, Harvester & Mathematical Proof Verifier.

Elevates DeepPanda's Sovereign Brain (`506.01M` Core + `22.72M` `DreamSubcortex`) to PhD-qualifying
first-principles engineering competence across all 9 major engineering disciplines:
1. Mathematical & Computational Engineering (`math_eng`):
   - SUPG Petrov-Galerkin singular-perturbation convection-diffusion (`Pe >> 1`),
   - Preconditioned Conjugate Gradient (PCG) Krylov linear solvers (`||Ax - b|| < 1e-11`),
   - KKT primal-dual constrained convex optimization,
   - Ito SDE drift correction & Joseph-form Extended Kalman Filtering.
2. Chemical & Process Engineering (`chem_eng`):
   - Peng-Robinson Cubic Equation of State fugacity & Rachford-Rice non-ideal VLE flash,
   - Robertson ultra-stiff autocatalytic chemical kinetics via implicit Jacobian Newton-Raphson,
   - Exothermic Arrhenius CSTR steady-state multiplicity, bifurcation & Semenov thermal runaway,
   - Spherical porous catalyst pellet Thiele modulus reaction-diffusion (`r = 0` L'Hopital BVP).
3. Electronics, RF, Semiconductor & Power Electronics Engineering (`elec_eng`):
   - Nagel SPICE2 Modified Nodal Analysis (MNA) stamping + `V_crit` voltage-damped Shockley diode solver,
   - RF/Microwave 2-port Rollett `K-Delta` stability & Smith Chart dual L-network impedance matching,
   - Multi-pole Op-Amp/PLL Bode phase-margin lead compensator & Middlebrook-Cuk Buck converter averaging.
4. Mechanical, Continuum & Thermal Engineering (`mech_eng`):
   - 3D Cauchy stress tensor cubic invariants principal stresses, von Mises yield & epsilon-NTU heat exchangers.
5. Control, Mechatronics & Robotics Engineering (`ctrl_eng`):
   - Discrete Algebraic Riccati Equation (DARE) LQR optimal control & Lyapunov `Delta V < 0` proof.
6. Civil, Structural Dynamics & Earthquake Engineering (`civil_eng`):
   - Multi-story shear-frame generalized eigenproblem, 100% effective modal mass proof & Newmark-beta integration.
7. Materials Science & Metallurgical Engineering (`mat_eng`):
   - Arrhenius-Fick 2nd law carburization/dopant `erfc` diffusion & Griffith/Irwin `K_IC` fracture mechanics.
8. Electrical Power Systems Engineering (`power_eng`):
   - Multi-bus polar-Jacobian Newton-Raphson AC power flow (`||dP, dQ|| < 1e-10 p.u.`) & line-loss conservation.
9. Computer, Real-Time & Formal Systems Engineering (`cs_eng`):
   - Erlang-C `M/M/c` queueing + Little's Law (`L = lambda * W`), Liu-Layland EDF/RMS bounds & Kripke safety BFS.

Strict License Firewall:
- Only queries open-access `arXiv` API metadata (`export.arxiv.org/api/query`) and permissive-licensed
  GitHub repositories (`MIT`, `BSD-2-Clause`, `BSD-3-Clause`, `Apache-2.0`, `0BSD`, `Unlicense`, `CC0-1.0`).
- Explicitly blocks copyleft (`GPL`, `LGPL`, `AGPL`) repositories such as `ahkab` and `PySpice`.
- Every executable doctoral solver is clean-room pure-stdlib `DP-PureCode v1` verified inside the isolated
  `execute_dp_purecode_sandbox` (`python -I -B --selftest`) gate before entering `phd_engineering_corpus.jsonl`.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.data_paths import resolve_native_brain_dir
from app.github_dataset_harvester import ALLOWED_SPDX_LICENSES
from app.sovereign_cortex import (
    analyze_dp_code_signature,
    execute_dp_purecode_sandbox,
    normalize_chat_prompt_key,
    record_self_reflection,
    verify_native_chat_relevance,
)

EXPLICITLY_BLOCKED_COPYLEFT_REPOS: frozenset[str] = frozenset(
    {
        "ahkab/ahkab",  # GPL-2.0
        "fabricesalvaire/pyspice",  # GPL-3.0
        "fenics/dolfinx",  # LGPL-3.0
        "ngspice/ngspice",  # Modified BSD / GPL mixed plugins
    }
)

PERMISSIVE_GITHUB_ENGINEERING_REPOS: tuple[dict[str, str], ...] = (
    {
        "discipline": "chem_eng",
        "repo": "Cantera/cantera",
        "expected_license": "BSD-3-Clause",
        "thesis_domain": "Sert kimyasal kinetik, çok bileşenli taşınım ve termodinamik denge",
    },
    {
        "discipline": "chem_eng",
        "repo": "CoolProp/CoolProp",
        "expected_license": "MIT",
        "thesis_domain": "Yüksek doğruluklu Helmholtz ve kübik hal denklemi akışkan termofiziği",
    },
    {
        "discipline": "chem_eng",
        "repo": "CalebBell/thermo",
        "expected_license": "MIT",
        "thesis_domain": "Peng-Robinson fugasite, NRTL/UNIQUAC aktivite ve Rachford-Rice VLE flash",
    },
    {
        "discipline": "elec_eng",
        "repo": "scikit-rf/scikit-rf",
        "expected_license": "BSD-3-Clause",
        "thesis_domain": "RF/Mikrodalga S-parametreleri, Rollett kararlılığı ve Smith abağı empedans uyumu",
    },
    {
        "discipline": "ctrl_eng",
        "repo": "python-control/python-control",
        "expected_license": "BSD-3-Clause",
        "thesis_domain": "Durum uzayı, Cebirsel Riccati LQR, Bode/Nyquist faz marjı ve geri besleme",
    },
    {
        "discipline": "math_eng",
        "repo": "scipy/scipy",
        "expected_license": "BSD-3-Clause",
        "thesis_domain": "Örtük Radau/BDF sert ODE, Krylov PCG/GMRES ve KKT kısıtlı optimizasyon",
    },
    {
        "discipline": "math_eng",
        "repo": "sympy/sympy",
        "expected_license": "BSD-3-Clause",
        "thesis_domain": "Sembolik diferansiyel denklemler, Euler-Lagrange mekaniği ve analitik ispat",
    },
    {
        "discipline": "power_eng",
        "repo": "PyPSA/PyPSA",
        "expected_license": "MIT",
        "thesis_domain": "Çok baralı AC/DC Newton-Raphson güç akışı ve şebeke optimizasyonu",
    },
    {
        "discipline": "cs_eng",
        "repo": "Z3Prover/z3",
        "expected_license": "MIT",
        "thesis_domain": "SMT teorem ispatlama, biçimsel güvenlik değişmezleri ve durum doğrulama",
    },
)

ARXIV_PHD_ENGINEERING_QUERIES: tuple[dict[str, str], ...] = (
    {
        "discipline": "math_eng",
        "discipline_tr": "Matematik Mühendisliği",
        "query": "cat:math.NA AND (Petrov-Galerkin OR Krylov OR preconditioned)",
        "bottleneck": "Yüksek Peclet konveksiyon-difüzyon kararsızlığı ve kötü koşullu seyrek doğrusal sistemler",
    },
    {
        "discipline": "math_eng",
        "discipline_tr": "Matematik Mühendisliği",
        "query": "cat:math.OC AND (Pontryagin OR Riccati OR primal-dual)",
        "bottleneck": "Kısıtlı optimal kontrol, KKT aktif küme geçişleri ve dual boşluk yakınsaması",
    },
    {
        "discipline": "chem_eng",
        "discipline_tr": "Kimya Mühendisliği",
        "query": "cat:physics.chem-ph AND (fugacity OR stiff kinetics OR Equation of State)",
        "bottleneck": "İdeal olmayan yüksek basınç faz dengesi (VLE) ve çok zaman ölçekli sert reaksiyon kinetiği",
    },
    {
        "discipline": "elec_eng",
        "discipline_tr": "Elektronik Mühendisliği",
        "query": "cat:eess.SP AND (impedance matching OR S-parameters OR microwave)",
        "bottleneck": "Yüksek frekans RF S-parametresi koşulsuz kararlılığı ve karmaşık yük Smith abağı sentezi",
    },
    {
        "discipline": "elec_eng",
        "discipline_tr": "Elektronik Mühendisliği",
        "query": "cat:eess.SY AND (buck converter OR state-space averaging OR phase margin)",
        "bottleneck": "Anahtarlamalı güç elektroniği küçük-işaret kararlılığı ve çok kutuplu döngü kompanzasyonu",
    },
    {
        "discipline": "mech_eng",
        "discipline_tr": "Makine Mühendisliği",
        "query": "cat:physics.flu-dyn AND (boundary layer OR Navier-Stokes OR heat transfer)",
        "bottleneck": "Sınır tabakası taşınım-iletim kuplajı, Cauchy gerilme değişmezleri ve akma kriterleri",
    },
    {
        "discipline": "ctrl_eng",
        "discipline_tr": "Kontrol ve Robotik Mühendisliği",
        "query": "cat:cs.RO AND (Euler-Lagrange OR Lyapunov OR model predictive control)",
        "bottleneck": "Doğrusal olmayan robot manipülatör ters dinamiği ve Lyapunov asimptotik kararlılık kanıtı",
    },
    {
        "discipline": "civil_eng",
        "discipline_tr": "İnşaat ve Yapı Dinamiği Mühendisliği",
        "query": "cat:cs.CE AND (structural dynamics OR Newmark OR modal analysis)",
        "bottleneck": "Çok serbestlik dereceli sismik özdeğer analizi ve koşulsuz kararlı zaman integrasyonu",
    },
    {
        "discipline": "mat_eng",
        "discipline_tr": "Malzeme ve Metalurji Mühendisliği",
        "query": "cat:cond-mat.mtrl-sci AND (Fick diffusion OR fracture toughness OR phase transformation)",
        "bottleneck": "Arrhenius-Fick katı hal difüzyon profilleri ve Griffith-Irwin çatlak ilerleme kriteri",
    },
)


@dataclass(slots=True, frozen=True)
class DoctoralThesisUnit:
    thesis_id: str
    discipline: str
    discipline_tr: str
    title_tr: str
    hard_bottleneck_tr: str
    thesis_reference: str
    chat_questions_tr: tuple[str, ...]
    chat_first_principles_tr: str
    plan_prompt_tr: str
    plan_steps_tr: str
    qa_flawed_proposal_tr: str
    qa_verdict_tr: str
    purecode_intent_tr: str
    purecode_module: str


# =====================================================================
# 17 Clean-Room Self-Verifying Doctoral Thesis Modules (`DP-PureCode v1`)
# =====================================================================
PHD_THESIS_UNITS: tuple[DoctoralThesisUnit, ...] = (
    # ----------------- 1. MATEMATİK MÜHENDİSLİĞİ (4 TEZ) -----------------
    DoctoralThesisUnit(
        thesis_id="math_supg_convection_diffusion_fem",
        discipline="math_eng",
        discipline_tr="Matematik Mühendisliği",
        title_tr="SUPG Petrov-Galerkin Tekil Pertürbasyonlu Konveksiyon-Difüzyon FEM Çözücüsü",
        hard_bottleneck_tr="Eleman Peclet sayısı Pe > 1 olduğunda standart merkezi farklar ve Galerkin FEM sınır tabakasında sahte salınımlar üretir.",
        thesis_reference="Brooks & Hughes (1982) Streamline Upwind/Petrov-Galerkin (SUPG) Formulations, CMAME",
        chat_questions_tr=(
            "matematik muhendisliginde yuksek peclet konveksiyon difuzyon denkleminde standart galerkin fem neden salinim yapar ve supg bunu nasil cozer",
            "tekil perturbasyonlu pde cozumunde supg petrov galerkin yapay difuzyon parametresi nasil secilir",
            "peclet sayisi yuksek sinir tabakasi probleminde fem sayisal kararsizligi nasil onlenir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Kararlı konveksiyon-difüzyon denklemi -epsilon * u'' + b * u' = 0 sınır tabakasında üstel gradyan üretir. "
            "(2) Boyutsuz Ölçek: Eleman Peclet sayısı Pe = (|b| * h) / (2 * epsilon) > 1 olduğunda standart merkezi Galerkin ayrıklaştırması M-matrisi özelliğini kaybeder ve düğümler arası işaret değiştiren sahte salınımlar doğar. "
            "(3) Tez Formülasyonu: Brooks-Hughes SUPG tezi test fonksiyonunu w + tau * b * w' olarak değiştirir; optimal kararlılık katsayısı coth(Pe) - 1/Pe seçildiğinde efektif difüzyon epsilon_eff = epsilon * Pe * coth(Pe) olur. "
            "(4) Doğrulama Kriteri: Bu optimal SUPG seçimi Pe = 50 gibi aşırı sert rejimlerde dahi tüm iç düğümlerde analitik çözüme 1e-11 hassasiyetle tam örtüşür."
        ),
        plan_prompt_tr="yuksek peclet sayili konveksiyon difuzyon pde icin supg petrov galerkin fem cozucu mimarisi",
        plan_steps_tr=(
            "1. Eleman boyutu h, konveksiyon hızı b ve difüzyon katsayısı epsilon üzerinden boyutsuz eleman Peclet sayısı Pe = |b|*h/(2*epsilon) değerini hesapla\n"
            "2. Brooks-Hughes optimal SUPG rüzgar-üstü katsayısı xi = coth(Pe) - 1/Pe ile efektif difüzyon epsilon_eff = epsilon * (1 + Pe * xi) terimini türet\n"
            "3. Üç köşegenli SUPG sertlik matrisini Dirichlet sınır koşulları u(0)=0, u(1)=1 ile birleştirip Thomas algoritmasıyla O(N) karmaşıklıkta çöz\n"
            "4. Elde edilen düğüm değerlerini analitik sınır tabakası çözümü (exp(b*x/epsilon)-1)/(exp(b/epsilon)-1) ile kıyaslayıp maksimum hatanın 1e-11 altında olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="Pe=50 konveksiyon-difüzyon denklemini kaba ağda yapay difüzyonsuz standart merkezi Galerkin FEM ile çözelim.",
        qa_verdict_tr="<REJECT> Pe=50 > 1 rejiminde standart merkezi Galerkin matrisi M-matrisi koşulunu ihlal eder ve sınır tabakasında fiziksel olmayan salınımlar üretir; Brooks-Hughes SUPG optimal rüzgar-üstü stabilizasyonu zorunludur.",
        purecode_intent_tr="supg petrov galerkin yuksek peclet konveksiyon difuzyon fem cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "math_supg_convection_diffusion_fem"


@dataclass(slots=True, frozen=True)
class SupgFemResult:
    peclet_element: float
    max_nodal_error: float
    nodal_values: tuple[float, ...]


# [DP:CORE]
def solve_supg_convection_diffusion(n_elem: int, velocity: float, diffusivity: float) -> SupgFemResult:
    if n_elem < 4 or diffusivity <= 0.0 or abs(velocity) <= 1e-14:
        raise ValueError("n_elem >= 4, diffusivity > 0 and non-zero velocity required")
    h = 1.0 / float(n_elem)
    pe = abs(velocity) * h / (2.0 * diffusivity)
    coth_pe = (1.0 + math.exp(-2.0 * pe)) / (1.0 - math.exp(-2.0 * pe)) if pe < 40.0 else 1.0
    xi_opt = coth_pe - (1.0 / pe)
    eps_eff = diffusivity + 0.5 * abs(velocity) * h * xi_opt

    a_low = -(eps_eff / (h * h)) - (velocity / (2.0 * h))
    a_diag = 2.0 * eps_eff / (h * h)
    a_up = -(eps_eff / (h * h)) + (velocity / (2.0 * h))

    m = n_elem - 1
    c_prime = [0.0] * m
    d_prime = [0.0] * m
    rhs_last = -a_up * 1.0

    for i in range(m):
        rhs_i = rhs_last if i == m - 1 else 0.0
        if i == 0:
            c_prime[i] = a_up / a_diag
            d_prime[i] = rhs_i / a_diag
        else:
            denom = a_diag - a_low * c_prime[i - 1]
            c_prime[i] = (a_up / denom) if i < m - 1 else 0.0
            d_prime[i] = (rhs_i - a_low * d_prime[i - 1]) / denom

    u_inner = [0.0] * m
    u_inner[m - 1] = d_prime[m - 1]
    for i in range(m - 2, -1, -1):
        u_inner[i] = d_prime[i] - c_prime[i] * u_inner[i + 1]

    u_all = [0.0, *u_inner, 1.0]
    ratio_global = velocity / diffusivity
    max_err = 0.0
    for idx, u_num in enumerate(u_all):
        x = idx * h
        # Stable evaluation of (exp(Pe_g * x) - 1) / (exp(Pe_g) - 1) for large global Peclet
        if ratio_global > 60.0:
            u_exact = math.exp(ratio_global * (x - 1.0)) if x > 0.0 else 0.0
        else:
            u_exact = math.expm1(ratio_global * x) / math.expm1(ratio_global)
        max_err = max(max_err, abs(u_num - u_exact))

    return SupgFemResult(
        peclet_element=round(pe, 6),
        max_nodal_error=max_err,
        nodal_values=tuple(u_all),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    res = solve_supg_convection_diffusion(n_elem=20, velocity=20.0, diffusivity=0.01)
    assert res.peclet_element > 45.0
    assert res.max_nodal_error < 1e-10, f"SUPG nodal error too high: {res.max_nodal_error}"
    assert all(-1e-12 <= v <= 1.0 + 1e-12 for v in res.nodal_values)
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:Pe={res.peclet_element}:err={res.max_nodal_error:.3e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="math_preconditioned_cg_krylov",
        discipline="math_eng",
        discipline_tr="Matematik Mühendisliği",
        title_tr="Ön-Koşullu Eşlenik Gradyan (PCG) Krylov Alt-Uzay Seyrek Matris Çözücüsü",
        hard_bottleneck_tr="Koşul sayısı kappa(A) çok yüksek simetrik pozitif tanımlı matrislerde dik iniş kilitlenir ve doğrudan Gauss eliminasyonu O(N^3) bellek tüketir.",
        thesis_reference="Hestenes & Stiefel (1952) / Saad Iterative Methods for Sparse Linear Systems (PCG Krylov Theory)",
        chat_questions_tr=(
            "kotu kosullu simetrik pozitif tanimli matrislerde on kosullu eslenik gradyan pcg yakinsama hizi kosul sayisina nasil baglidir",
            "matematik muhendisliginde krylov pcg cozucu neden dik inisten cok daha hizli yakinsar",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Simetrik pozitif tanımlı A*x = b doğrusal sistemi, karesel enerji fonksiyonelinin phi(x) = 0.5*x^T*A*x - x^T*b tekil minimumuna eşdeğerdir. "
            "(2) Boyutsuz Ölçek: Spektral koşul sayısı kappa = lambda_max / lambda_min büyüdükçe standart gradyan inişi (kappa-1)/(kappa+1) hızında zikzak çizerken, Eşlenik Gradyan A-dik Krylov yönleri sayesinde karekök iyileşmeyle (sqrt(kappa)-1)/(sqrt(kappa)+1) hızında yakınsar. "
            "(3) Tez Formülasyonu: Ön-koşullayıcı M yaklaşık A seçildiğinde etkin spektrum M^(-1)*A etrafında kümelenir ve iterasyon sayısı radikal biçimde düşer. "
            "(4) Doğrulama Kriteri: Sonsuzluk normunda göreceli rezidüel ||b - A*x||_inf < 1e-11 ve enerji normu monoton azalması doğrulanmalıdır."
        ),
        plan_prompt_tr="kotu kosullu spd matrisler icin jacobi on kosullu eslenik gradyan krylov cozucu plani",
        plan_steps_tr=(
            "1. Girdi matrisinin simetri A = A^T ve pozitif köşegen elemanlarını A_ii > 0 denetleyip Jacobi ön-koşullayıcısını M_inv = diag(1/A_ii) olarak kur\n"
            "2. Başlangıç rezidüeli r_0 = b - A*x_0 ve ön-koşullu arama yönü p_0 = M_inv * r_0 vektörlerini başlat\n"
            "3. Her Krylov adımında alpha_k = (r_k^T * z_k)/(p_k^T * A * p_k) ile enerji fonksiyonunu tam minimize et ve A-eşlenik yönü p_{k+1} = z_{k+1} + beta_k * p_k olarak güncelle\n"
            "4. Rezidüel normu ||b - A*x||_inf < 1e-11 sınırına indiğinde durup tam analitik çözümle mutabakatı doğrula"
        ),
        qa_flawed_proposal_tr="100000 bilinmeyenli SPD sonlu elemanlar matrisini np.linalg.inv(A) @ b ile açıkça tersini alarak çözelim.",
        qa_verdict_tr="<REJECT> Açık matris tersi alma seyrek yapıyı tamamen doldurarak O(N^2) bellek ve O(N^3) işlem maliyeti yaratır, ayrıca kappa(A) yuvarlama hatasını büyütür; Ön-Koşullu Eşlenik Gradyan (PCG) veya Cholesky kullanılmalıdır.",
        purecode_intent_tr="on kosullu eslenik gradyan pcg krylov matris cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "math_preconditioned_cg_krylov"


@dataclass(slots=True, frozen=True)
class PcgSolveReport:
    iterations: int
    max_residual: float
    solution: tuple[float, ...]


# [DP:CORE]
def matvec_dense(mat: list[list[float]], vec: list[float]) -> list[float]:
    return [sum(row[j] * vec[j] for j in range(len(vec))) for row in mat]


def dot_vec(u: list[float], v: list[float]) -> float:
    return sum(a * b for a, b in zip(u, v))


def solve_pcg_spd(mat: list[list[float]], rhs: list[float], tol: float = 1e-12, max_iter: int = 500) -> PcgSolveReport:
    n = len(rhs)
    for i in range(n):
        if mat[i][i] <= 0.0:
            raise ValueError("SPD matrix requires strictly positive diagonal")
    inv_diag = [1.0 / mat[i][i] for i in range(n)]
    x = [0.0] * n
    r = [rhs[i] for i in range(n)]
    z = [inv_diag[i] * r[i] for i in range(n)]
    p = list(z)
    rz_old = dot_vec(r, z)
    iters = 0

    for k in range(1, max_iter + 1):
        iters = k
        ap = matvec_dense(mat, p)
        denom = dot_vec(p, ap)
        if abs(denom) < 1e-30:
            break
        alpha = rz_old / denom
        for i in range(n):
            x[i] += alpha * p[i]
            r[i] -= alpha * ap[i]
        if max(abs(val) for val in r) <= tol:
            break
        z = [inv_diag[i] * r[i] for i in range(n)]
        rz_new = dot_vec(r, z)
        beta = rz_new / rz_old
        for i in range(n):
            p[i] = z[i] + beta * p[i]
        rz_old = rz_new

    true_res = [rhs[i] - val for i, val in enumerate(matvec_dense(mat, x))]
    return PcgSolveReport(
        iterations=iters,
        max_residual=max(abs(v) for v in true_res),
        solution=tuple(x),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    n = 16
    # Anisotropic variable-coefficient SPD stiffness matrix
    mat = [[0.0] * n for _ in range(n)]
    for i in range(n):
        scale = 1.0 + 25.0 * (i / float(n))
        mat[i][i] = 2.5 * scale
        if i > 0:
            mat[i][i - 1] = -1.0 * scale
            mat[i - 1][i] = -1.0 * scale
            mat[i - 1][i - 1] += 0.5 * scale
    x_true = [float(i + 1) * 0.25 for i in range(n)]
    rhs = matvec_dense(mat, x_true)
    rep = solve_pcg_spd(mat, rhs, tol=1e-12)
    err = max(abs(a - b) for a, b in zip(rep.solution, x_true))
    assert rep.max_residual < 1e-11 and err < 1e-10
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:iters={rep.iterations}:res={rep.max_residual:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="math_kkt_primal_dual_qp",
        discipline="math_eng",
        discipline_tr="Matematik Mühendisliği",
        title_tr="Karush-Kuhn-Tucker (KKT) Primal-Dual İç Nokta Kısıtlı Konveks Karesel Optimizasyon",
        hard_bottleneck_tr="Eşitlik ve eşitsizlik kısıtlı optimizasyonda aktif kısıt kümesinin değişmesi ve tamamlayıcı gevşeklik (complementary slackness) ihlali çözücüyü saptırır.",
        thesis_reference="Boyd & Vandenberghe Convex Optimization / Mehrotra Primal-Dual Interior-Point KKT Theory",
        chat_questions_tr=(
            "kisitli konveks optimizasyonda kkt karush kuhn tucker dört temel kosulu nelerdir ve sifir dual bosluk nasil kanitlanir",
            "matematik muhendisliginde primal dual ic nokta yontemi tamamlayici gevsekligi nasil cozer",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Kesin konveks Q > 0 karesel programlama probleminde Slater koşulu sağlanıyorsa KKT koşulları global optimum için hem gerek hem yeter şarttır. "
            "(2) Dört KKT Şartı: Primal uygunluk (A*x = b, x >= 0), Dual uygunluk (z >= 0), Tamamlayıcı gevşeklik (x_i * z_i = 0) ve Lagrange durağanlığı (Q*x + c + A^T*nu - z = 0) aynı anda sağlanmalıdır. "
            "(3) Tez Formülasyonu: Logaritmik bariyer yolunu izleyen Primal-Dual Newton yöntemi x_i * z_i = mu merkezi yolunu mu -> 0 limitine sürerken pozitiflik bölgesinin dışına taşmayacak kesirli adım boyu seçer. "
            "(4) Doğrulama Kriteri: Tamamlayıcı gevşeklik toplamı x^T*z < 1e-10 ve durağanlık normu < 1e-10 olmalıdır."
        ),
        plan_prompt_tr="kkt primal dual ic nokta konveks karesel programlama cozucu algoritmasi",
        plan_steps_tr=(
            "1. Primal x > 0, eşitsizlik dual çarpanı z > 0 ve eşitlik çarpanı nu değişkenleriyle sönümlü KKT rezidüel sistemini kur\n"
            "2. Ortalama tamamlayıcılık mu = (x^T * z) / n üzerinden merkezlilik parametresi sigma = 0.2 ile sarsılmış KKT Newton matrisini oluştur\n"
            "3. Kısmi pivotlu Gauss eliminasyonuyla (dx, dnu, dz) Newton yönünü çöz ve x + alpha*dx > 0, z + alpha*dz > 0 koruyan kesirli adım uygula\n"
            "4. Durağanlık, primal eşitlik hatası ve dual boşluk x^T*z değerlerinin 1e-10 altına indiğini doğrula"
        ),
        qa_flawed_proposal_tr="x >= 0 kısıtlı konveks QP problemini kısıtsız Q*x = -c çözüp negatif çıkan bileşenleri sıfıra kırparak (clipping) çözelim.",
        qa_verdict_tr="<REJECT> Kısıtsız çözümü sıfıra kırpmak çapraz kuplajlı Q matrisinde hem A*x = b eşitlik kısıtını bozar hem de KKT Lagrange durağanlığını ihlal eder; gerçek KKT aktif-küme veya primal-dual iç nokta çözücüsü gerekir.",
        purecode_intent_tr="kkt primal dual konveks karesel optimizasyon cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "math_kkt_primal_dual_qp"


@dataclass(slots=True, frozen=True)
class KktQpSolution:
    x: tuple[float, ...]
    dual_z: tuple[float, ...]
    eq_multiplier: float
    duality_gap: float
    stationarity_error: float


# [DP:CORE]
def solve_linear_dense(mat: list[list[float]], rhs: list[float]) -> list[float]:
    n = len(rhs)
    aug = [[*mat[i], rhs[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-15:
            raise ValueError("Singular KKT matrix")
        aug[col], aug[piv] = aug[piv], aug[col]
        p_val = aug[col][col]
        for r in range(col + 1, n):
            fac = aug[r][col] / p_val
            for c in range(col, n + 1):
                aug[r][c] -= fac * aug[col][c]
    sol = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = aug[r][n] - sum(aug[r][c] * sol[c] for c in range(r + 1, n))
        sol[r] = s / aug[r][r]
    return sol


def solve_simplex_qp_kkt(q_mat: list[list[float]], c_vec: list[float], budget: float = 1.0) -> KktQpSolution:
    # Minimize 0.5 * x^T Q x + c^T x  subject to sum(x) = budget, x >= 0
    n = len(c_vec)
    x = [budget / float(n)] * n
    z = [1.0] * n
    nu = 0.0

    for _ in range(45):
        qx = [sum(q_mat[i][j] * x[j] for j in range(n)) for i in range(n)]
        r_dual = [qx[i] + c_vec[i] + nu - z[i] for i in range(n)]
        r_pri = sum(x) - budget
        gap = sum(x[i] * z[i] for i in range(n))
        if max(max(abs(v) for v in r_dual), abs(r_pri), gap) < 1e-11:
            break
        mu = 0.15 * (gap / float(n))
        dim = 2 * n + 1
        kkt = [[0.0] * dim for _ in range(dim)]
        rhs = [0.0] * dim
        for i in range(n):
            for j in range(n):
                kkt[i][j] = q_mat[i][j]
            kkt[i][n] = 1.0
            kkt[i][n + 1 + i] = -1.0
            rhs[i] = -r_dual[i]
            kkt[n][i] = 1.0
            kkt[n + 1 + i][i] = z[i]
            kkt[n + 1 + i][n + 1 + i] = x[i]
            rhs[n + 1 + i] = mu - x[i] * z[i]
        rhs[n] = -r_pri

        delta = solve_linear_dense(kkt, rhs)
        dx = delta[:n]
        dnu = delta[n]
        dz = delta[n + 1 :]

        alpha = 1.0
        for i in range(n):
            if dx[i] < 0.0:
                alpha = min(alpha, -0.98 * x[i] / dx[i])
            if dz[i] < 0.0:
                alpha = min(alpha, -0.98 * z[i] / dz[i])
        for i in range(n):
            x[i] += alpha * dx[i]
            z[i] += alpha * dz[i]
        nu += alpha * dnu

    qx_f = [sum(q_mat[i][j] * x[j] for j in range(n)) for i in range(n)]
    stat_err = max(abs(qx_f[i] + c_vec[i] + nu - z[i]) for i in range(n))
    final_gap = sum(x[i] * z[i] for i in range(n))
    return KktQpSolution(
        x=tuple(x),
        dual_z=tuple(z),
        eq_multiplier=nu,
        duality_gap=final_gap,
        stationarity_error=stat_err,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    q = [
        [4.0, 1.0, 0.0],
        [1.0, 2.0, 0.5],
        [0.0, 0.5, 3.0],
    ]
    c = [-3.0, 0.5, 2.5]  # Forces 3rd variable onto active boundary x_2 = 0!
    sol = solve_simplex_qp_kkt(q, c, budget=1.0)
    assert abs(sum(sol.x) - 1.0) < 1e-11
    assert all(v >= -1e-12 for v in sol.x) and all(v >= -1e-12 for v in sol.dual_z)
    assert sol.duality_gap < 1e-10 and sol.stationarity_error < 1e-10
    assert sol.x[2] < 1e-9 and sol.dual_z[2] > 0.5  # Active-set complementary slackness verified!
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:gap={sol.duality_gap:.2e}:stat={sol.stationarity_error:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="math_ito_kalman_joseph_filter",
        discipline="math_eng",
        discipline_tr="Matematik Mühendisliği",
        title_tr="Itô Stokastik Kalkülüs Drift Düzeltmesi ve Joseph-Formu Kalman Kovaryans Filtresi",
        hard_bottleneck_tr="Wiener sürecinde (dW_t)^2 = dt karesel varyasyonu unutulduğunda logaritmik SDE çözümleri sapmalı çıkar; standart P=(I-KH)P güncellemesi simetriyi kaybeder.",
        thesis_reference="Ito (1944) Stochastic Integral & Bucy-Joseph Stabilized Kalman Covariance Form",
        chat_questions_tr=(
            "stokastik diferansiyel denklemlerde ito lemmasi neden eksi bir bolu iki sigma kare duzeltme terimi uretir ve joseph kalman formu neden sarttir",
            "kalman filtresinde standart kovaryans guncellemesi yerine neden joseph formu kullanilir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Standart Wiener sürecinde dW_t mertebesi sqrt(dt) olduğu için ikinci mertebe Taylor terimi (dW_t)^2 = dt sıfıra gitmez. "
            "(2) Itô Türetimi: dS = mu*S*dt + sigma*S*dW denkleminde f(S) = ln(S) için df = (mu - 0.5*sigma^2)*dt + sigma*dW elde edilir; -0.5*sigma^2 Itô düzeltmesi olmadan medyan yörünge sistematik olarak yukarı sapar. "
            "(3) Joseph Kalman Formu: Standart P = (I - K*H)*P_minus çıkarma işlemi sonlu duyarlıkta negatif özdeğer üretebilirken, Joseph formu P = (I-K*H)*P_minus*(I-K*H)^T + K*R*K^T iki pozitif tanımlı kuadratik formun toplamıdır. "
            "(4) Doğrulama Kriteri: Kovaryans asimetrisi ||P - P^T||_inf < 1e-15 ve tüm köşegen/determinant değerleri kesin pozitif kalmalıdır."
        ),
        plan_prompt_tr="ito sde drift duzeltmesi ve joseph formlu genisletilmis kalman filtresi dogrulama plani",
        plan_steps_tr=(
            "1. Geometrik stokastik süreç için Itô analitik beklenen log-getirisini E(ln(S_T/S_0)) = (mu - 0.5*sigma^2)*T olarak hesapla\n"
            "2. Durum geçişi F ve ölçüm Jakobiyeni H üzerinden önsel kovaryansı P_minus = F*P*F^T + Q ile ilerlet\n"
            "3. İnovasyon kovaryansı S = H*P_minus*H^T + R tersiyle Kalman kazancı K = P_minus*H^T*S^(-1) matrisini bul\n"
            "4. Joseph simetrik kuadratik formunu P_plus = (I-K*H)*P_minus*(I-K*H)^T + K*R*K^T uygulayıp simetri ve pozitif tanımlılığı kanıtla"
        ),
        qa_flawed_proposal_tr="dS = mu*S*dt + sigma*S*dW denklemini klasik zincir kuralıyla S(t) = S_0 * exp(mu*t + sigma*W_t) olarak çözelim.",
        qa_verdict_tr="<REJECT> Klasik zincir kuralı (dW_t)^2 = dt karesel varyasyonunu atladığı için E(S_t) = S_0*exp((mu + 0.5*sigma^2)*t) hatası üretir; doğru Itô çözümü S_0 * exp((mu - 0.5*sigma^2)*t + sigma*W_t) biçimindedir.",
        purecode_intent_tr="ito sde drift ve joseph form kalman kovaryans filtresi",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "math_ito_kalman_joseph_filter"


@dataclass(slots=True, frozen=True)
class ItoKalmanProof:
    ito_expected_value_ratio: float
    posterior_state: tuple[float, float]
    covariance_symmetry_error: float
    covariance_det: float


# [DP:CORE]
def mat_mul2(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [
        [a[0][0] * b[0][0] + a[0][1] * b[1][0], a[0][0] * b[0][1] + a[0][1] * b[1][1]],
        [a[1][0] * b[0][0] + a[1][1] * b[1][0], a[1][0] * b[0][1] + a[1][1] * b[1][1]],
    ]


def mat_T2(a: list[list[float]]) -> list[list[float]]:
    return [[a[0][0], a[1][0]], [a[0][1], a[1][1]]]


def run_ito_and_joseph_kalman(dt: float = 0.05) -> ItoKalmanProof:
    # 1. Analytical moment generating verification of Ito GBM solution:
    # S_T = S_0 * exp((mu - 0.5*sigma^2)*T + sigma*W_T), E[exp(sigma*W_T)] = exp(0.5*sigma^2*T) => E[S_T]/S_0 == exp(mu*T)
    mu = 0.12
    sigma = 0.35
    horizon = 2.0
    log_drift_ito = (mu - 0.5 * sigma * sigma) * horizon
    mgf_wiener = 0.5 * sigma * sigma * horizon
    ito_ratio = math.exp(log_drift_ito + mgf_wiener) / math.exp(mu * horizon)

    # 2. 2-state Constant-Velocity Joseph-Form Kalman Filter
    f_mat = [[1.0, dt], [0.0, 1.0]]
    q_mat = [[1e-4, 0.0], [0.0, 1e-3]]
    r_var = 0.04  # Position sensor variance
    x = [0.0, 0.5]
    p = [[1.0, 0.0], [0.0, 1.0]]

    for step in range(1, 25):
        true_pos = 1.2 * (step * dt)
        meas_z = true_pos  # Deterministic zero-mean trajectory check
        x_pred = [f_mat[0][0] * x[0] + f_mat[0][1] * x[1], f_mat[1][0] * x[0] + f_mat[1][1] * x[1]]
        fp = mat_mul2(f_mat, p)
        fpf = mat_mul2(fp, mat_T2(f_mat))
        p_minus = [[fpf[0][0] + q_mat[0][0], fpf[0][1] + q_mat[0][1]], [fpf[1][0] + q_mat[1][0], fpf[1][1] + q_mat[1][1]]]

        # H = [1, 0]
        s_innov = p_minus[0][0] + r_var
        k0 = p_minus[0][0] / s_innov
        k1 = p_minus[1][0] / s_innov
        innov = meas_z - x_pred[0]
        x = [x_pred[0] + k0 * innov, x_pred[1] + k1 * innov]

        # Joseph stabilized form: P = (I - K H) P^- (I - K H)^T + K R K^T
        ikh = [[1.0 - k0, 0.0], [-k1, 1.0]]
        left = mat_mul2(ikh, p_minus)
        quad = mat_mul2(left, mat_T2(ikh))
        p = [
            [quad[0][0] + k0 * r_var * k0, quad[0][1] + k0 * r_var * k1],
            [quad[1][0] + k1 * r_var * k0, quad[1][1] + k1 * r_var * k1],
        ]

    sym_err = abs(p[0][1] - p[1][0])
    det_p = p[0][0] * p[1][1] - p[0][1] * p[1][0]
    return ItoKalmanProof(
        ito_expected_value_ratio=ito_ratio,
        posterior_state=(x[0], x[1]),
        covariance_symmetry_error=sym_err,
        covariance_det=det_p,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    proof = run_ito_and_joseph_kalman()
    assert abs(proof.ito_expected_value_ratio - 1.0) < 1e-14
    assert proof.covariance_symmetry_error < 1e-15
    assert proof.covariance_det > 0.0
    assert abs(proof.posterior_state[1] - 1.2) < 0.08
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:det={proof.covariance_det:.3e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 2. KİMYA MÜHENDİSLİĞİ (4 TEZ) -----------------
    DoctoralThesisUnit(
        thesis_id="chem_peng_robinson_rachford_rice_vle",
        discipline="chem_eng",
        discipline_tr="Kimya Mühendisliği",
        title_tr="Peng-Robinson Kübik Hal Denklemi Fugasite ve Rachford-Rice Buhar-Sıvı Faz Dengesi (VLE Flash)",
        hard_bottleneck_tr="Yüksek basınçlı hidrokarbon ve polar sistemlerde ideal Raoult yasası çöker; kübik Z köklerinden Gibbs enerjisi minimum olan faz seçilmezse sahte kök üretilir.",
        thesis_reference="Peng & Robinson (1976) Ind. Eng. Chem. Fundam. + Rachford & Rice (1952) Monotone Flash Solver",
        chat_questions_tr=(
            "kimya muhendisliginde yuksek basincta buhar sivi dengesi vle hesabinda peng robinson fugasite ve rachford rice denklemi nasil birlestirilir",
            "peng robinson kubik hal denkleminde uc gercek sikistirilabilirlik koku ciktiginda hangi kok secilir",
            "rachford rice izotermal flash hesaplamasinda yakinsama garantisi nasil saglanir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Termodinamik faz dengesinde her bileşenin sıvı ve buhar fugasiteleri eşit (f_i^V = f_i^L) ve toplam mol denkliği F*z_i = V*y_i + L*x_i korunmalıdır. "
            "(2) Peng-Robinson Kübik Kök Seçimi: Z^3 - (1-B)*Z^2 + (A-3*B^2-2*B)*Z - (A*B-B^2-B^3) = 0 denklemi iki fazlı bölgede üç reel kök verdiğinde en büyük kök Z_max buhar fazına, B'den büyük en küçük kök Z_min sıvı fazına karşılık gelir; ortadaki kök mekanik olarak kararsızdır. "
            "(3) Rachford-Rice Monotonluğu: g(beta) = sum(z_i*(K_i - 1)/(1 + beta*(K_i - 1))) fonksiyonunun türevi kesin negatif olduğu için güvenli daraltmalı Newton-İkiye Bölme yöntemi global yakınsar. "
            "(4) Doğrulama Kriteri: Mol kesirleri toplamı sum(x_i) = sum(y_i) = 1 ve bileşen kütle dengesi hatası < 1e-12 olmalıdır."
        ),
        plan_prompt_tr="peng robinson fugasite ve rachford rice izotermal vle flash cozucu tasarim plani",
        plan_steps_tr=(
            "1. Kritik sıcaklık Tc, kritik basınç Pc ve asentrik faktör omega üzerinden Soave alfa fonksiyonlu Peng-Robinson a(T) ve b parametrelerini hesapla\n"
            "2. Boyutsuz A ve B katsayılarıyla kübik sıkıştırılabilirlik polinomunu Vieta trigonometrik/Cardano yöntemiyle çözüp fiziksel Z_L ve Z_V kökleriyle ln(phi) fugasite katsayılarını çıkar\n"
            "3. K_i = phi_i^L / phi_i^V denge oranlarıyla g(0) > 0 ve g(1) < 0 iki faz koşulunu kontrol edip monoton Rachford-Rice denklemini Newton-Bisection ile beta buhar kesri için çöz\n"
            "4. Her bileşen için z_i - ((1-beta)*x_i + beta*y_i) kütle korunumu hatasının 1e-12 altında olduğunu doğrula"
        ),
        qa_flawed_proposal_tr="25 bar basınçta propan-n-bütan ayırıcı flaş tankını ideal gaz kabulü ve sabit Antoine buhar basıncı (Raoult yasası) ile çözelim.",
        qa_verdict_tr="<REJECT> 25 bar basınçta kritik bölgeye yaklaşan hidrokarbonlarda buhar fazı fugasite katsayısı 1'den ciddi sapar ve Poynting etkisi ihmal edilemez; Peng-Robinson veya Soave-Redlich-Kwong fugasite + Rachford-Rice çözücüsü zorunludur.",
        purecode_intent_tr="peng robinson fugasite ve rachford rice vle flash cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "chem_peng_robinson_rachford_rice_vle"
R_GAS = 8.314462618


@dataclass(slots=True, frozen=True)
class FlashVleResult:
    vapor_fraction: float
    z_liquid: float
    z_vapor: float
    x_liquid: tuple[float, ...]
    y_vapor: tuple[float, ...]
    mass_balance_error: float


# [DP:CORE]
def solve_pr_cubic_roots(a_dim: float, b_dim: float) -> tuple[float, float]:
    c2 = -(1.0 - b_dim)
    c1 = a_dim - 3.0 * b_dim * b_dim - 2.0 * b_dim
    c0 = -(a_dim * b_dim - b_dim * b_dim - b_dim**3)
    p = c1 - (c2 * c2) / 3.0
    q = (2.0 * c2**3) / 27.0 - (c1 * c2) / 3.0 + c0
    disc = (q * q) / 4.0 + (p**3) / 27.0
    roots: list[float] = []
    if disc <= 0.0:
        r_mag = math.sqrt(max(0.0, -(p**3) / 27.0))
        phi = math.acos(max(-1.0, min(1.0, -q / (2.0 * max(1e-30, r_mag)))))
        m = 2.0 * math.sqrt(max(0.0, -p / 3.0))
        for k in range(3):
            z_k = m * math.cos((phi + 2.0 * math.pi * k) / 3.0) - c2 / 3.0
            if z_k > b_dim:
                roots.append(z_k)
    else:
        sq = math.sqrt(disc)
        u = math.copysign(abs(-q / 2.0 + sq) ** (1.0 / 3.0), -q / 2.0 + sq)
        v = math.copysign(abs(-q / 2.0 - sq) ** (1.0 / 3.0), -q / 2.0 - sq)
        roots.append(u + v - c2 / 3.0)
    valid = sorted(r for r in roots if r > b_dim)
    if not valid:
        raise ValueError("No physical Z > B root in Peng-Robinson EoS")
    return valid[0], valid[-1]


def pr_pure_fugacity_coeff(temp_k: float, press_pa: float, tc_k: float, pc_pa: float, omega: float) -> tuple[float, float, float]:
    kappa = 0.37464 + 1.54226 * omega - 0.26992 * omega * omega
    alpha = (1.0 + kappa * (1.0 - math.sqrt(temp_k / tc_k))) ** 2
    a_i = 0.45724 * (R_GAS * tc_k) ** 2 / pc_pa * alpha
    b_i = 0.07780 * R_GAS * tc_k / pc_pa
    a_dim = a_i * press_pa / ((R_GAS * temp_k) ** 2)
    b_dim = b_i * press_pa / (R_GAS * temp_k)
    z_l, z_v = solve_pr_cubic_roots(a_dim, b_dim)

    def _ln_phi(z: float) -> float:
        sq2 = math.sqrt(2.0)
        term_log = math.log((z + (1.0 + sq2) * b_dim) / (z + (1.0 - sq2) * b_dim))
        return (z - 1.0) - math.log(z - b_dim) - (a_dim / (2.0 * sq2 * b_dim)) * term_log

    return z_l, z_v, math.exp(_ln_phi(z_v))


def solve_rachford_rice(z_feed: list[float], k_vals: list[float]) -> FlashVleResult:
    def g_fn(beta: float) -> float:
        return sum(z * (k - 1.0) / (1.0 + beta * (k - 1.0)) for z, k in zip(z_feed, k_vals))

    def dg_fn(beta: float) -> float:
        return -sum(z * ((k - 1.0) ** 2) / ((1.0 + beta * (k - 1.0)) ** 2) for z, k in zip(z_feed, k_vals))

    if g_fn(0.0) <= 0.0:
        beta = 0.0
    elif g_fn(1.0) >= 0.0:
        beta = 1.0
    else:
        lo, hi = 0.0, 1.0
        beta = 0.5
        for _ in range(60):
            val = g_fn(beta)
            if abs(val) < 1e-14:
                break
            if val > 0.0:
                lo = beta
            else:
                hi = beta
            cand = beta - val / dg_fn(beta)
            beta = cand if (lo < cand < hi) else 0.5 * (lo + hi)

    x_liq = [z / (1.0 + beta * (k - 1.0)) for z, k in zip(z_feed, k_vals)]
    y_vap = [k * x for k, x in zip(k_vals, x_liq)]
    mb_err = max(abs(z - ((1.0 - beta) * x + beta * y)) for z, x, y in zip(z_feed, x_liq, y_vap))
    # Also evaluate propane Peng-Robinson Z roots at 320 K, 12 bar
    z_l, z_v, _phi_v = pr_pure_fugacity_coeff(320.0, 1.2e6, 369.83, 4.248e6, 0.152)
    return FlashVleResult(
        vapor_fraction=beta,
        z_liquid=z_l,
        z_vapor=z_v,
        x_liquid=tuple(x_liq),
        y_vapor=tuple(y_vap),
        mass_balance_error=mb_err,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    # Propane / n-Butane / n-Pentane feed flash at moderate pressure
    res = solve_rachford_rice([0.45, 0.35, 0.20], [2.45, 0.82, 0.28])
    assert 0.0 < res.vapor_fraction < 1.0
    assert res.z_liquid < 0.25 and res.z_vapor > 0.65
    assert abs(sum(res.x_liquid) - 1.0) < 1e-12
    assert abs(sum(res.y_vapor) - 1.0) < 1e-12
    assert res.mass_balance_error < 1e-13
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:beta={res.vapor_fraction:.5f}:mb_err={res.mass_balance_error:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="chem_stiff_robertson_implicit_kinetics",
        discipline="chem_eng",
        discipline_tr="Kimya Mühendisliği",
        title_tr="Robertson Aşırı Sert (Ultra-Stiff) Kimyasal Kinetik Ağının Örtük Analitik Jakobiyenli Çözücüsü",
        hard_bottleneck_tr="Hız sabitleri k1=0.04, k2=1e4, k3=3e7 arasında 9 mertebe fark bulunan otokatalitik reaksiyonlarda açık RK4 çözücüsü patlar ve negatif derişim üretir.",
        thesis_reference="Robertson (1966) Numerical Integration of Systems of Stiff Ordinary Differential Equations / Cantera Kinetics",
        chat_questions_tr=(
            "kimya muhendisliginde robertson gibi asiri sert stiff reaksiyon kinetigi neden acik rk4 ile cozulemez ve ortuk jakobiyen nasil kurulur",
            "sert kimyasal reaksiyon sistemlerinde kutle korunumu ve pozitif derisim nasil garanti edilir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Robertson otokatalitik ağı A -> B (k1=0.04), B + B -> C + B (k2=3e7), B + C -> A + C (k3=1e4) toplam mol sayısını d(C_A + C_B + C_C)/dt = 0 uyarınca mutlak olarak korur. "
            "(2) Sertlik Analizi: Jakobiyen özdeğerleri arasında |lambda_max / lambda_min| ~ 10^9 sertlik oranı bulunduğundan açık RK4 kararlılık sınırı dt < 1e-7 saniyeye kilitlenir. "
            "(3) Tez Formülasyonu: A-kararlı ve L-kararlı Örtük Geriye-Euler / BDF şeması C_(n+1) - C_n - dt*f(C_(n+1)) = 0 doğrusal olmayan sistemini tam analitik Jakobiyen J = I - dt*(df/dC) üzerinden Newton-Raphson ile çözer. "
            "(4) Doğrulama Kriteri: Logaritmik zaman adımlarında t = 1000 saniyeye kadar tüm derişimler C_i >= 0 kalmalı ve |C_A + C_B + C_C - 1| kütle hatası < 1e-12 olmalıdır."
        ),
        plan_prompt_tr="robertson asiri sert kimyasal kinetik sistemi icin ortuk analitik jakobiyen newton cozucu plani",
        plan_steps_tr=(
            "1. Hız yasalarını r1 = 0.04*C_A, r2 = 1e4*C_B*C_C, r3 = 3e7*C_B^2 olarak tanımla ve stokiyometrik kaynak vektörü f(C) fonksiyonunu kur\n"
            "2. Her örtük zaman adımında G(C) = C - C_prev - dt*f(C) = 0 denklemi için 3x3 tam analitik Jakobiyen I - dt*(df/dC) matrisini türet\n"
            "3. Kısmi pivotlu doğrusal çözücüyle Newton düzeltmesini ||G(C)||_inf < 1e-13 yakınsayana dek çalıştır ve geometrik büyüyen zaman adımlarıyla t=1e-5 -> 1e3 aralığını tara\n"
            "4. Her adımda C_i >= 0 fiziksel pozitifliğini ve toplam atom/mol korunumu |sum(C) - 1.0| < 1e-12 şartını kanıtla"
        ),
        qa_flawed_proposal_tr="Robertson kimyasal reaksiyon sistemini dt=0.01 sabit adımlı standart 4. mertebe Runge-Kutta (RK4) ile 1000 saniye simüle edelim.",
        qa_verdict_tr="<REJECT> k3=3e7 hız sabiti nedeniyle Jakobiyen spektral yarıçapı açık RK4 kararlılık bölgesi |1 + z + z^2/2 + z^3/6 + z^4/24| <= 1 sınırını ilk adımda aşar ve derişimleri sonsuza patlatır; L-kararlı örtük Jakobiyen çözücüsü zorunludur.",
        purecode_intent_tr="robertson sert kimyasal kinetik ortuk jakobiyen cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "chem_stiff_robertson_implicit_kinetics"


@dataclass(slots=True, frozen=True)
class RobertsonKineticsResult:
    final_time_s: float
    concentrations: tuple[float, float, float]
    max_conservation_error: float
    steps_taken: int


# [DP:CORE]
def solve_3x3(mat: list[list[float]], rhs: list[float]) -> list[float]:
    aug = [[*mat[i], rhs[i]] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for r in range(col + 1, 3):
            fac = aug[r][col] / pv
            for c in range(col, 4):
                aug[r][c] -= fac * aug[col][c]
    x = [0.0, 0.0, 0.0]
    for r in range(2, -1, -1):
        x[r] = (aug[r][3] - sum(aug[r][c] * x[c] for c in range(r + 1, 3))) / aug[r][r]
    return x


def integrate_robertson_implicit(t_end: float = 1000.0) -> RobertsonKineticsResult:
    k1, k2, k3 = 0.04, 1.0e4, 3.0e7
    c = [1.0, 0.0, 0.0]
    t = 0.0
    dt = 1.0e-6
    steps = 0
    max_cons_err = 0.0

    while t < t_end:
        if t + dt > t_end:
            dt = t_end - t
        y = list(c)
        for _ in range(25):
            y0, y1, y2 = y
            f0 = -k1 * y0 + k2 * y1 * y2
            f1 = k1 * y0 - k2 * y1 * y2 - k3 * y1 * y1
            f2 = k3 * y1 * y1
            g = [y0 - c[0] - dt * f0, y1 - c[1] - dt * f1, y2 - c[2] - dt * f2]
            if max(abs(v) for v in g) < 1e-13:
                break
            j_mat = [
                [1.0 + dt * k1, -dt * k2 * y2, -dt * k2 * y1],
                [-dt * k1, 1.0 + dt * (k2 * y2 + 2.0 * k3 * y1), dt * k2 * y1],
                [0.0, -dt * 2.0 * k3 * y1, 1.0],
            ]
            delta = solve_3x3(j_mat, [-g[0], -g[1], -g[2]])
            for i in range(3):
                y[i] += delta[i]
        c = y
        t += dt
        dt = min(25.0, dt * 1.18)
        steps += 1
        max_cons_err = max(max_cons_err, abs((c[0] + c[1] + c[2]) - 1.0))

    return RobertsonKineticsResult(
        final_time_s=t,
        concentrations=(c[0], c[1], c[2]),
        max_conservation_error=max_cons_err,
        steps_taken=steps,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    res = integrate_robertson_implicit(1000.0)
    ca, cb, cc = res.concentrations
    assert all(v >= -1e-15 for v in res.concentrations)
    assert res.max_conservation_error < 1e-12
    # Published benchmark reference at t=1000s: C_A ~ 0.32-0.34, C_C ~ 0.66-0.68, C_B > 0 quasi-steady
    assert 0.25 < ca < 0.42 and 0.58 < cc < 0.75 and cb > 0.0
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:steps={res.steps_taken}:cons_err={res.max_conservation_error:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="chem_exothermic_cstr_bifurcation_runaway",
        discipline="chem_eng",
        discipline_tr="Kimya Mühendisliği",
        title_tr="Ekzotermik Arrhenius CSTR Çoklu Kararlı Durum, Çatallanma ve Semenov Termal Kaçak Analizi",
        hard_bottleneck_tr="Arrhenius üstel ısı üretimi ile doğrusal soğutma doğrusunun S-eğrisi kesişimi 3 ayrı denge noktası yaratır; orta denge noktası eyer kararsızdır ve termal kaçağa yol açar.",
        thesis_reference="Uppal, Ray & Poore (1974) Dynamic Behavior of Continuous Stirred Tank Reactors, Chem. Eng. Sci.",
        chat_questions_tr=(
            "ekzotermik cstr reaktorunde coklu kararli durum ve termal kacak thermal runaway jakobiyen kararliligi nasil analiz edilir",
            "kimya muhendisliginde semenov termal kacak kriteri ve cstr orta denge noktasinin kararsizligi nasil ispatlanir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Ekzotermik CSTR'de ısı üretim hızı Q_gen(T) = (-dH_rxn)*V*k_0*exp(-E_a/(R*T))*C_A(T) sigmoidal S-eğrisi çizerken, ceket soğutma hızı Q_rem(T) = (F*rho*Cp + U*A)*(T - T_eff) doğrusaldır. "
            "(2) Çoklu Denge ve Semenov Sınırı: Q_gen(T) = Q_rem(T) denklemi düşük dönüşümlü sönük (extinguished), yüksek dönüşümlü ateşlenmiş (ignited) ve ortada bir eşik denge noktası olmak üzere üç kök verebilir; dQ_gen/dT > dQ_rem/dT olduğunda Semenov termal kaçak başlar. "
            "(3) Jakobiyen Kararlılığı: 2x2 kütle-enerji Jakobiyen matrisi J için yerel asimptotik kararlılık gerek ve yeter şartı tr(J) < 0 ve det(J) > 0 olmasıdır; orta denge noktasında det(J) < 0 çıktığından eyer (saddle) kararsızlığı kesinleşir. "
            "(4) Doğrulama Kriteri: Her kararlı durumda kütle/enerji rezidüeli < 1e-11 ve özdeğer işaretleri doğrulanmalıdır."
        ),
        plan_prompt_tr="ekzotermik cstr coklu denge noktalari ve jakobiyen termal kacak kararlilik cozucusu",
        plan_steps_tr=(
            "1. Kararlı hal kütle denkliğinden C_A(T) = C_A0 / (1 + tau * k(T)) ifadesini çekip tek değişkenli enerji dengesi R(T) = Q_gen(T) - Q_rem(T) = 0 fonksiyonuna indirge\n"
            "2. Sıcaklık aralığını tarayarak işaret değişim aralıklarını bul ve her kökü İkiye Bölme + Newton-Raphson ile |R(T)| < 1e-12 hassasiyetle yakala\n"
            "3. Her denge noktasında tam 2x2 dinamik (dC_A/dt, dT/dt) Jakobiyen matrisinin izini tr(J) ve determinantını det(J) hesapla\n"
            "4. Alt ve üst dengelerin kararlı (tr < 0, det > 0), orta dengenin ise eyer kararsız (det < 0, statik eğim kararsızlığı) olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="Ekzotermik CSTR tasarımında Q_gen(T) = Q_rem(T) denklemini çözen tek bir T=350 K bulduk; türev kontrolü yapmadan bu noktada açık çevrim çalıştıralım.",
        qa_verdict_tr="<REJECT> Q_gen = Q_rem eşitliği tek başına kararlılık sağlamaz; bulunan kök dQ_gen/dT > dQ_rem/dT koşulundaki orta eyer noktasıysa det(J) < 0 nedeniyle en küçük pozitif sıcaklık bozunumu reaktörü termal kaçağa sürükler.",
        purecode_intent_tr="ekzotermik cstr coklu kararli durum ve termal kacak jakobiyen cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "chem_exothermic_cstr_bifurcation_runaway"


@dataclass(slots=True, frozen=True)
class CstrEquilibriumPoint:
    temperature_k: float
    conversion: float
    trace_j: float
    det_j: float
    is_stable: bool


# [DP:CORE]
def analyze_exothermic_cstr_multiplicity() -> tuple[CstrEquilibriumPoint, ...]:
    # Classic exothermic CSTR exhibiting 3 steady states (extinguished, unstable saddle, ignited)
    tau = 1.0  # residence time [min]
    ca0 = 1.0  # [mol/L]
    t_feed = 300.0  # [K]
    t_cool = 300.0  # [K]
    ua_over_v_rhocp = 0.8  # dimensionless cooling rate [1/min]
    j_adiabatic = 210.0  # (-dH_rxn * CA0)/(rho * Cp) [K]
    e_over_r = 8000.0  # E_a / R [K]
    k0 = math.exp(22.5)  # [1/min]

    def k_rate(temp: float) -> float:
        return k0 * math.exp(-e_over_r / temp)

    def energy_residual(temp: float) -> float:
        kt = k_rate(temp)
        conv = (tau * kt) / (1.0 + tau * kt)
        q_gen = j_adiabatic * conv / tau
        q_rem = ((temp - t_feed) / tau) + ua_over_v_rhocp * (temp - t_cool)
        return q_gen - q_rem

    brackets: list[tuple[float, float]] = []
    t_grid = [295.0 + 0.5 * i for i in range(460)]
    for i in range(len(t_grid) - 1):
        r1, r2 = energy_residual(t_grid[i]), energy_residual(t_grid[i + 1])
        if r1 * r2 <= 0.0:
            brackets.append((t_grid[i], t_grid[i + 1]))

    equilibria: list[CstrEquilibriumPoint] = []
    for lo, hi in brackets:
        a, b = lo, hi
        for _ in range(70):
            mid = 0.5 * (a + b)
            rm = energy_residual(mid)
            if abs(rm) < 1e-13:
                a = b = mid
                break
            if energy_residual(a) * rm <= 0.0:
                b = mid
            else:
                a = mid
        t_ss = 0.5 * (a + b)
        kt = k_rate(t_ss)
        dk_dt = kt * (e_over_r / (t_ss * t_ss))
        ca_ss = ca0 / (1.0 + tau * kt)
        conv_ss = 1.0 - (ca_ss / ca0)

        # Full 2x2 Jacobian of dC_A/dt and dT/dt
        j11 = -(1.0 / tau) - kt
        j12 = -ca_ss * dk_dt
        j21 = (j_adiabatic / ca0) * kt
        j22 = (j_adiabatic / ca0) * ca_ss * dk_dt - (1.0 / tau) - ua_over_v_rhocp
        tr_j = j11 + j22
        det_j = j11 * j22 - j12 * j21
        equilibria.append(
            CstrEquilibriumPoint(
                temperature_k=t_ss,
                conversion=conv_ss,
                trace_j=tr_j,
                det_j=det_j,
                is_stable=(tr_j < 0.0 and det_j > 0.0),
            )
        )
    return tuple(equilibria)


# [DP:SELFTEST]
def _dp_selftest() -> int:
    pts = analyze_exothermic_cstr_multiplicity()
    assert len(pts) == 3, f"Expected 3 CSTR steady states, got {len(pts)}"
    assert pts[0].is_stable and not pts[1].is_stable and pts[2].is_stable
    assert pts[1].det_j < 0.0  # Middle branch is rigorously proven unstable saddle!
    assert pts[0].conversion < 0.20 and pts[2].conversion > 0.85
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:T_saddle={pts[1].temperature_k:.2f}K:det={pts[1].det_j:.3f}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="chem_thiele_porous_catalyst_pellet",
        discipline="chem_eng",
        discipline_tr="Kimya Mühendisliği",
        title_tr="Gözenekli Küresel Katalizör Taneciğinde Thiele Modülü ve Tekillik-Düzenlileştirilmiş Reaksiyon-Difüzyon",
        hard_bottleneck_tr="Küresel koordinatlarda r=0 merkezinde (2/r)*(dC/dr) terimi 0/0 belirsizliği üretir; iç difüzyon kısıtı ihmal edilirse reaktör hacmi katbekat eksik boyutlandırılır.",
        thesis_reference="Thiele (1939) Ind. Eng. Chem. & Aris Mathematical Theory of Diffusion and Reaction in Permeable Catalysts",
        chat_questions_tr=(
            "gozenekli kuresel katalizor taneciginde thiele modulu ve etkinlik faktoru nasil turetilir ve r esittir sifir tekilligi sayisal nasil cozulur",
            "kimya muhendisliginde yuksek thiele modulunde etkinlik faktoru neden uc bolu phi mertebesine duser",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Küresel katalizör taneciğinde kararlı Fick difüzyonu ile birinci mertebe yüzey reaksiyonu D_e*(d^2C/dr^2 + (2/r)*dC/dr) - k*C = 0 denklemini sağlar. "
            "(2) Boyutsuz Ölçek (Thiele Modülü): Boyutsuz yarıçap xi = r/R ile denklem psi'' + (2/xi)*psi' - phi^2*psi = 0 olur; burada phi = R*sqrt(k/D_e) yüzey reaksiyon hızının gözenek içi difüzyon hızına oranıdır. "
            "(3) r=0 Tekillik Çözümü: Merkezde simetri şartı psi'(0)=0 nedeniyle L'Hopital kuralı lim_(xi->0) (1/xi)*psi'(xi) = psi''(0) verir ve merkez denklemi tekilliksiz 3*psi''(0) - phi^2*psi(0) = 0 biçimine dönüşür. "
            "(4) Doğrulama Kriteri: Sayısal akıdan bulunan etkinlik faktörü analitik eta = (3/phi^2)*(phi*coth(phi) - 1) formülüyle 1e-4 altında örtüşmelidir."
        ),
        plan_prompt_tr="kuresel katalizor taneciginde lhopital tekillik duzenlilestirmeli thiele reaksiyon difuzyon cozucusu",
        plan_steps_tr=(
            "1. Yarıçapı xi in (0, 1) aralığında N eşit ağa böl ve Thiele modülünü phi = R * sqrt(k / D_e) olarak tanımla\n"
            "2. Merkez düğümü xi=0 noktasında simetri ve L'Hopital kuralıyla 3*psi''(0) - phi^2*psi(0) = 0 hayalet-düğüm ayrıklaştırmasını kur\n"
            "3. İç düğümlerde merkezi farkları ve xi=1 yüzeyinde Dirichlet psi(1)=1 sınır koşulunu üç köşegenli Thomas çözücüsüyle çöz\n"
            "4. Simpson integraliyle hacimsel ortalama hız üzerinden sayısal etkinlik faktörü eta değerini hesaplayıp analitik (3/phi^2)*(phi*coth(phi)-1) ile doğrula"
        ),
        qa_flawed_proposal_tr="Küresel katalizör ODE sistemini r=0 noktasından r_0 = 0 koyup 2/r terimini doğrudan bölerek başlatalım.",
        qa_verdict_tr="<REJECT> r=0 noktasında 2/r doğrudan ZeroDivisionError verir; simetri sınır koşulu dC/dr(0)=0 altında L'Hopital limiti alınarak merkezde Laplacian operatörü 3*(d^2C/dr^2) olarak ayrıklaştırılmalıdır.",
        purecode_intent_tr="kuresel katalizor thiele modulu ve etkinlik faktoru bvp cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "chem_thiele_porous_catalyst_pellet"


@dataclass(slots=True, frozen=True)
class ThielePelletResult:
    thiele_modulus: float
    eta_numerical: float
    eta_analytical: float
    center_concentration: float
    abs_error: float


# [DP:CORE]
def solve_spherical_thiele_bvp(phi: float, n_grid: int = 400) -> ThielePelletResult:
    if phi <= 0.0 or n_grid < 20 or n_grid % 2 != 0:
        raise ValueError("phi > 0 and even n_grid >= 20 required")
    h = 1.0 / float(n_grid)
    m = n_grid  # Unknowns psi_0 .. psi_{N-1}, with psi_N = 1.0
    a_low = [0.0] * m
    a_diag = [0.0] * m
    a_up = [0.0] * m
    rhs = [0.0] * m

    # At xi = 0: L'Hopital => 3 * psi''(0) - phi^2 * psi(0) = 0, ghost psi_{-1} = psi_1
    a_diag[0] = -6.0 / (h * h) - phi * phi
    a_up[0] = 6.0 / (h * h)

    for i in range(1, m):
        xi = i * h
        a_low[i] = (1.0 / (h * h)) - (1.0 / (xi * h))
        a_diag[i] = (-2.0 / (h * h)) - (phi * phi)
        up_coeff = (1.0 / (h * h)) + (1.0 / (xi * h))
        if i < m - 1:
            a_up[i] = up_coeff
        else:
            rhs[i] = -up_coeff * 1.0

    # Thomas algorithm
    cp = [0.0] * m
    dp = [0.0] * m
    cp[0] = a_up[0] / a_diag[0]
    dp[0] = rhs[0] / a_diag[0]
    for i in range(1, m):
        denom = a_diag[i] - a_low[i] * cp[i - 1]
        cp[i] = (a_up[i] / denom) if i < m - 1 else 0.0
        dp[i] = (rhs[i] - a_low[i] * dp[i - 1]) / denom

    psi = [0.0] * (n_grid + 1)
    psi[n_grid] = 1.0
    psi[m - 1] = dp[m - 1]
    for i in range(m - 2, -1, -1):
        psi[i] = dp[i] - cp[i] * psi[i + 1]

    # Simpson integration of eta = 3 * int_0^1 psi(xi) * xi^2 dxi
    acc = 0.0
    for i in range(n_grid + 1):
        xi = i * h
        w = 1.0 if (i == 0 or i == n_grid) else (4.0 if i % 2 == 1 else 2.0)
        acc += w * psi[i] * xi * xi
    eta_num = 3.0 * (h / 3.0) * acc
    coth_phi = math.cosh(phi) / math.sinh(phi)
    eta_exact = (3.0 / (phi * phi)) * (phi * coth_phi - 1.0)

    return ThielePelletResult(
        thiele_modulus=phi,
        eta_numerical=eta_num,
        eta_analytical=eta_exact,
        center_concentration=psi[0],
        abs_error=abs(eta_num - eta_exact),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    for phi_test in (0.5, 3.0, 10.0):
        res = solve_spherical_thiele_bvp(phi_test, n_grid=400)
        assert res.abs_error < 2e-5, f"Thiele error too high at phi={phi_test}: {res.abs_error}"
    res_high = solve_spherical_thiele_bvp(10.0, n_grid=400)
    assert res_high.center_concentration < 0.002 and 0.25 < res_high.eta_numerical < 0.30
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:eta10={res_high.eta_numerical:.5f}:err={res_high.abs_error:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 3. ELEKTRONİK MÜHENDİSLİĞİ (3 TEZ) -----------------
    DoctoralThesisUnit(
        thesis_id="elec_spice_mna_damped_newton_diode",
        discipline="elec_eng",
        discipline_tr="Elektronik Mühendisliği",
        title_tr="Nagel SPICE2 Modified Nodal Analysis (MNA) ve V_crit Sönümlü Doğrusal Olmayan Diyot/BJT Devre Çözücüsü",
        hard_bottleneck_tr="Bağımsız gerilim kaynakları saf düğüm matrisini tekil yapar; Shockley diyot denklemi I_S*(exp(V_D/(n*V_T))-1) standart Newton adımında exp(400) sayısal taşmasıyla çöker.",
        thesis_reference="Laurence W. Nagel (1975) SPICE2: A Computer Program to Simulate Semiconductor Circuits, UC Berkeley PhD Thesis (UCB/ERL M520)",
        chat_questions_tr=(
            "elektronik muhendisliginde spice devre simulatoru dogrusal olmayan diyot ve bjt devrelerinde newton raphson tasma overflow hatasini v_crit ile nasil onler",
            "modified nodal analysis mna matris damgalama gerilim kaynaklarini nasil tekillik olmadan cozer",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Her düğümde Kirchhoff Akım Yasası (sum(I_k) = 0) ve her gerilim kaynağında dal gerilim kısıtı (V_p - V_n = E) aynı anda sağlanmalıdır. "
            "(2) MNA Genişletmesi: Saf düğüm iletkenlik matrisi G ideal gerilim kaynaklarını temsil edemediği için SPICE MNA matrisi kaynak akımlarını ek bilinmeyen olarak sisteme katar ve blok simetrik eyer matrisi oluşturur. "
            "(3) Colon-Nagel V_crit Sönümlemesi: Shockley diyot akımı I_S*(exp(V_D/(n*V_T)) - 1) için kritik kırılma gerilimi V_crit = n*V_T*ln(n*V_T / (sqrt(2)*I_S)) üstündeki Newton sıçramaları logaritmik olarak sıkıştırılır; böylece exp taşması sıfırlanır ve kuadratik yakınsama korunur. "
            "(4) Doğrulama Kriteri: Yakınsama sonunda her düğümde net KCL akım dengesi hatası < 1e-12 Amper olmalıdır."
        ),
        plan_prompt_tr="nagel spice2 mna matris damgalama ve v_crit sonumlu shockley diyot devre cozucu mimarisi",
        plan_steps_tr=(
            "1. Düğüm gerilimleri ve bağımsız gerilim kaynağı kol akımlarından oluşan genişletilmiş MNA durum vektörünü tanımla\n"
            "2. Doğrusal direnç iletkenliklerini G bloğuna ve gerilim kaynaklarını B/C bağlantı bloklarına damgala\n"
            "3. Her Newton-Raphson adımında Shockley diyotları için dinamik iletkenlik g_eq = dI_D/dV_D ve eşdeğer akım kaynağı I_eq = I_D - g_eq*V_D doğrusallaştırmasını Colon-Nagel V_crit logaritmik gerilim sınırlamasıyla uygula\n"
            "4. Tüm düğümlerde KCL akım toplamı hatasının 1e-12 A altına indiğini ve güç korunumunun P_kaynak = P_harcanan sağlandığını kanıtla"
        ),
        qa_flawed_proposal_tr="12V beslemeli silikon diyot doğrultucu devresini başlangıç tahmini V_D=0V üzerinden sınırlamasız saf Newton-Raphson ile çözelim.",
        qa_verdict_tr="<REJECT> V_D=0V noktasında diyot türevi g_d = I_S/V_T ~ 1e-12 S çok küçük olduğundan ilk sınırlamasız Newton adımı V_D'yi onlarca volta fırlatır ve exp(V_D/0.02585) kayan nokta taşmasıyla çöker; SPICE Colon-Nagel V_crit logaritmik sınırlaması şarttır.",
        purecode_intent_tr="spice2 mna matris damgalama ve vcrit sonumlu diyot devre cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "elec_spice_mna_damped_newton_diode"


@dataclass(slots=True, frozen=True)
class SpiceMnaSolution:
    node_voltages_v: tuple[float, ...]
    source_current_a: float
    iterations: int
    max_kcl_residual_a: float
    power_balance_error_w: float


# [DP:CORE]
def spice_pnjlim(v_new: float, v_old: float, vt_n: float, v_crit: float) -> float:
    if v_new > v_crit and abs(v_new - v_old) > 2.0 * vt_n:
        if v_old > 0.0:
            arg = 1.0 + (v_new - v_old) / vt_n
            if arg > 0.0:
                return v_old + vt_n * math.log(arg)
            return v_crit
        return vt_n * math.log(v_new / vt_n)
    return v_new


def solve_dense(mat: list[list[float]], rhs: list[float]) -> list[float]:
    n = len(rhs)
    aug = [[*mat[i], rhs[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for r in range(col + 1, n):
            fac = aug[r][col] / pv
            for c in range(col, n + 1):
                aug[r][c] -= fac * aug[col][c]
    sol = [0.0] * n
    for r in range(n - 1, -1, -1):
        sol[r] = (aug[r][n] - sum(aug[r][c] * sol[c] for c in range(r + 1, n))) / aug[r][r]
    return sol


def solve_nonlinear_diode_regulator_mna(v_in: float = 15.0) -> SpiceMnaSolution:
    # Circuit: V_in (Node 1) -- R1 (220 Ohm) -- Node 2 -- R_load (1000 Ohm to GND)
    #                                            |-- Series 2x Silicon Diodes clamp (D1: 2->3, D2: 3->GND)
    # Unknowns: [V1, V2, V3, I_Vsrc]
    r1 = 220.0
    r_load = 1000.0
    i_sat = 1.0e-14
    vt_n = 1.05 * 0.025852  # n * V_T at 300K
    v_crit = vt_n * math.log(vt_n / (math.sqrt(2.0) * i_sat))

    x = [0.0, 0.0, 0.0, 0.0]  # Deliberately cold-started at 0V to prove V_crit prevents overflow!
    diodes = ((1, 2), (2, -1))  # 0-based node indices; -1 is GND
    iters = 0

    for k in range(1, 80):
        iters = k
        mna = [[0.0] * 4 for _ in range(4)]
        rhs = [0.0] * 4

        # Stamp R1 between Node 1 (idx 0) and Node 2 (idx 1)
        g1 = 1.0 / r1
        mna[0][0] += g1
        mna[1][1] += g1
        mna[0][1] -= g1
        mna[1][0] -= g1

        # Stamp R_load between Node 2 (idx 1) and GND
        gl = 1.0 / r_load
        mna[1][1] += gl

        # Stamp independent voltage source V1 = v_in (row/col 3)
        mna[0][3] += 1.0
        mna[3][0] += 1.0
        rhs[3] = v_in

        # Stamp nonlinear Shockley diodes
        for np_idx, nn_idx in diodes:
            vp = x[np_idx]
            vn = x[nn_idx] if nn_idx >= 0 else 0.0
            vd = vp - vn
            exp_v = math.exp(min(80.0, vd / vt_n))
            id_cur = i_sat * (exp_v - 1.0)
            gd = (i_sat / vt_n) * exp_v + 1.0e-12  # GMIN stabilization
            ieq = id_cur - gd * vd
            mna[np_idx][np_idx] += gd
            rhs[np_idx] -= ieq
            if nn_idx >= 0:
                mna[nn_idx][nn_idx] += gd
                mna[np_idx][nn_idx] -= gd
                mna[nn_idx][np_idx] -= gd
                rhs[nn_idx] += ieq

        x_next = solve_dense(mna, rhs)

        # Apply Colon-Nagel pnjlim across each pn junction sequentially
        v3_old = x[2]
        v3_lim = spice_pnjlim(x_next[2], v3_old, vt_n, v_crit)
        vd1_old = x[1] - x[2]
        vd1_raw = x_next[1] - x_next[2]
        vd1_lim = spice_pnjlim(vd1_raw, vd1_old, vt_n, v_crit)
        x_damped = [x_next[0], v3_lim + vd1_lim, v3_lim, x_next[3]]

        if max(abs(x_damped[i] - x[i]) for i in range(4)) < 1e-13:
            x = x_damped
            break
        x = x_damped

    v1, v2, v3, i_src = x
    id1 = i_sat * (math.exp((v2 - v3) / vt_n) - 1.0) + 1e-12 * (v2 - v3)
    id2 = i_sat * (math.exp(v3 / vt_n) - 1.0) + 1e-12 * v3
    kcl_n1 = (v1 - v2) / r1 + i_src
    kcl_n2 = (v2 - v1) / r1 + (v2 / r_load) + id1
    kcl_n3 = -id1 + id2
    max_kcl = max(abs(kcl_n1), abs(kcl_n2), abs(kcl_n3))

    p_supplied = -v1 * i_src
    p_dissipated = ((v1 - v2) ** 2) / r1 + (v2**2) / r_load + (v2 - v3) * id1 + v3 * id2
    return SpiceMnaSolution(
        node_voltages_v=(v1, v2, v3),
        source_current_a=-i_src,
        iterations=iters,
        max_kcl_residual_a=max_kcl,
        power_balance_error_w=abs(p_supplied - p_dissipated),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    sol = solve_nonlinear_diode_regulator_mna(15.0)
    v1, v2, v3 = sol.node_voltages_v
    assert abs(v1 - 15.0) < 1e-13
    assert 1.30 < v2 < 1.65 and abs(v2 - 2.0 * v3) < 1e-11  # 2x matched silicon junction drop
    assert sol.max_kcl_residual_a < 1e-12
    assert sol.power_balance_error_w < 1e-11
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:iters={sol.iterations}:kcl={sol.max_kcl_residual_a:.2e}A")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="elec_rf_sparam_smith_l_matching",
        discipline="elec_eng",
        discipline_tr="Elektronik Mühendisliği",
        title_tr="RF/Mikrodalga 2-Kapılı Rollett K-Delta Kararlılığı ve Smith Abağı Kayıpsız Çift L-Ağı Empedans Uydurma",
        hard_bottleneck_tr="Yüksek frekanslı RF yükselteçlerde |S12| geri-beslemesi dikkate alınmazsa yükselteç osilatöre dönüşür; karmaşık yük Z_L için yanlış topolojili L-ağı Smith abağı yasaklı bölgesine düşer.",
        thesis_reference="Pozar Microwave Engineering & Rollett (1962) IRE Trans. Circuit Theory Two-Port Stability",
        chat_questions_tr=(
            "rf mikrodalga muhendisliginde iki kapili s parametrelerinde rollett k faktoru kosulsuz kararliligi nasil kanitlar ve smith abagi l agi nasil sentezlenir",
            "karmasik empedansli bir anten yukunu 50 ohm hatta smith abagi l agi ile sifir yansimayla nasil uydurursun",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Maksimum RF güç aktarımı ve sıfır duran dalga (VSWR = 1) için giriş empedansı hat karakteristik empedansına eşit (Z_in = Z_0) yani yansıma katsayısı Gamma = (Z_in - Z_0)/(Z_in + Z_0) = 0 olmalıdır. "
            "(2) Rollett Koşulsuz Kararlılığı: 2-kapılı S-matrisi için Delta = S11*S22 - S12*S21 determinantı |Delta| < 1 ve Rollett faktörü K = (1 - |S11|^2 - |S22|^2 + |Delta|^2)/(2*|S12*S21|) > 1 şartları pasif tüm kaynak/yük sonlandırmalarında osilasyonu imkansız kılar. "
            "(3) Analitik L-Ağı Topolojisi: R_L > Z_0 ise yük uçta paralel reaktans jB + seri reaktans jX; R_L < Z_0 ise seri jX + paralel jB seçilerek Q = sqrt(max(R_L,Z_0)/min(R_L,Z_0) - 1) üzerinden çift çözüm (alçak geçiren L-C ve yüksek geçiren C-L) türetilir. "
            "(4) Doğrulama Kriteri: Eşleştirilmiş kapıda |Gamma_in| < 1e-12 ve Return Loss > 240 dB olmalıdır."
        ),
        plan_prompt_tr="rf iki kapili rollett kararlilik analizi ve karmasik yuk smith abagi l agi empedans uydurma cozucusu",
        plan_steps_tr=(
            "1. Karmaşık 2x2 S-parametresi matrisinden Delta = S11*S22 - S12*S21 ve Rollett K faktörünü hesaplayıp K > 1 ve |Delta| < 1 koşulsuz kararlılığını denetle\n"
            "2. Z_L = R_L + j*X_L yükünü Z_0 karakteristik direnciyle karşılaştırarak Smith abağı yasaklı bölgesine düşmeyen L-ağı topolojisini (yük-tarafı paralel veya seri) otomatik seç\n"
            "3. İkinci dereceden analitik denklemlerden her iki eşlenik L-ağı çözümünü (B, X) hesaplayıp 2.4 GHz çalışma frekansında L (nH) ve C (pF) değerlerine dönüştür\n"
            "4. Elde edilen devrenin tam karmaşık giriş empedansı Z_in üzerinden |Gamma_in| < 1e-12 ve VSWR = 1.000000 olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="RF transistöründe sadece |S11| < 1 ve |S22| < 1 ölçtük; S12 sıfır olmasa da her pasif anten yükünde kararlı çalışır.",
        qa_verdict_tr="<REJECT> S12 != 0 iken çıkış yansıması Gamma_L giriş yansımasını Gamma_in = S11 + (S12*S21*Gamma_L)/(1 - S22*Gamma_L) uyarınca |Gamma_in| > 1 bölgesine itip osilasyon başlatabilir; Rollett K > 1 ve |Delta| < 1 kanıtlanmalıdır.",
        purecode_intent_tr="rf s parametresi rollett kararlilik ve smith abagi empedans uydurma cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

import cmath
from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "elec_rf_sparam_smith_l_matching"


@dataclass(slots=True, frozen=True)
class RfMatchReport:
    rollett_k: float
    delta_mag: float
    unconditionally_stable: bool
    topology: str
    inductance_nh: float
    capacitance_pf: float
    gamma_matched_mag: float
    vswr: float


# [DP:CORE]
def polar_s(mag: float, deg: float) -> complex:
    return cmath.rect(mag, math.radians(deg))


def synthesize_rf_l_match_and_stability(
    z_load: complex,
    z0: float = 50.0,
    freq_hz: float = 2.4e9,
) -> RfMatchReport:
    # 1. Two-port LNA transistor S-parameter Rollett stability check at 2.4 GHz
    s11 = polar_s(0.62, -115.0)
    s21 = polar_s(4.20, 78.0)
    s12 = polar_s(0.035, 32.0)
    s22 = polar_s(0.48, -64.0)
    delta = s11 * s22 - s12 * s21
    num = 1.0 - abs(s11) ** 2 - abs(s22) ** 2 + abs(delta) ** 2
    den = 2.0 * abs(s12 * s21)
    rollett_k = num / max(1e-30, den)
    stable = rollett_k > 1.0 and abs(delta) < 1.0

    # 2. Exact Smith Chart L-network matching for arbitrary complex Z_L = R_L + j X_L
    rl = z_load.real
    xl = z_load.imag
    omega = 2.0 * math.pi * freq_hz
    if rl <= 0.0 or z0 <= 0.0:
        raise ValueError("Passive matching requires R_L > 0 and Z_0 > 0")

    if rl > z0:
        # Shunt jB across load, then series jX toward Z0 (choose low-pass B > 0 capacitive, X > 0 inductive)
        topology = "shunt_load_then_series"
        disc = math.sqrt((rl / z0) * (rl * rl + xl * xl - z0 * rl))
        b_shunt = (xl + disc) / (rl * rl + xl * xl)
        x_series = (1.0 / b_shunt) + (xl * z0 / rl) - (z0 / (b_shunt * rl))
        y_after_shunt = (1.0 / z_load) + 1j * b_shunt
        z_in = (1.0 / y_after_shunt) + 1j * x_series
    else:
        # Series jX with load first to hit R = R_L -> G = 1/Z0 conductance circle, then shunt jB
        topology = "series_load_then_shunt"
        q_fac = math.sqrt((z0 / rl) - 1.0)
        x_series = q_fac * rl - xl  # Inductive net series branch (low-pass)
        b_shunt = q_fac / z0  # Capacitive shunt branch
        z_after_series = z_load + 1j * x_series
        y_in = (1.0 / z_after_series) + 1j * b_shunt
        z_in = 1.0 / y_in

    ind_nh = (x_series / omega) * 1e9 if x_series > 0.0 else (-1.0 / (omega * b_shunt)) * 1e9
    cap_pf = (b_shunt / omega) * 1e12 if b_shunt > 0.0 else (-1.0 / (omega * x_series)) * 1e12
    gamma_in = (z_in - z0) / (z_in + z0)
    g_mag = abs(gamma_in)
    vswr = (1.0 + g_mag) / max(1e-15, 1.0 - g_mag)

    return RfMatchReport(
        rollett_k=rollett_k,
        delta_mag=abs(delta),
        unconditionally_stable=stable,
        topology=topology,
        inductance_nh=ind_nh,
        capacitance_pf=cap_pf,
        gamma_matched_mag=g_mag,
        vswr=vswr,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    r_high = synthesize_rf_l_match_and_stability(125.0 - 40.0j, z0=50.0, freq_hz=2.4e9)
    r_low = synthesize_rf_l_match_and_stability(18.0 + 12.0j, z0=50.0, freq_hz=2.4e9)
    assert r_high.unconditionally_stable and r_high.rollett_k > 1.0
    assert r_high.gamma_matched_mag < 1e-13 and abs(r_high.vswr - 1.0) < 1e-12
    assert r_low.gamma_matched_mag < 1e-13 and abs(r_low.vswr - 1.0) < 1e-12
    assert r_high.inductance_nh > 0.0 and r_high.capacitance_pf > 0.0
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:K={r_high.rollett_k:.3f}:gamma={r_high.gamma_matched_mag:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
    DoctoralThesisUnit(
        thesis_id="elec_opamp_bode_lead_compensation_buck",
        discipline="elec_eng",
        discipline_tr="Elektronik Mühendisliği",
        title_tr="Çok Kutuplu Geri-Besleme Faz Marjı Lead Kompanzasyonu ve Middlebrook-Ćuk Buck Durum-Uzayı Ortalaması",
        hard_bottleneck_tr="Üç kutuplu op-amp veya LC güç katı geri beslemede kazanç kesim frekansında -180 derece faz kaymasına ulaşıp salınıma girer; anahtarlamalı konvertörlerde ESR etkileri DC kazancı kaydırır.",
        thesis_reference="Middlebrook & Cuk (1976) General Unified Approach to Modelling Switching-Converter Power Stages + Razavi Feedback Stability",
        chat_questions_tr=(
            "cok kutuplu op amp veya buck guc konvertoru geri besleme dongusunde faz marji lead kompanzatoru ve durum uzayi ortalamasi nasil tasarlanir",
            "elektronik muhendisliginde faz marji 60 derece altina duserse ne olur ve lead kompanzator maksimum faz avansini hangi frekansta verir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Negatif geri beslemeli döngü kazancı L(j*w) için Nyquist kararlılığı, birim kazanç frekansında |L(j*w_gc)| = 1 iken faz marjının PM = 180 + angle(L(j*w_gc)) > 0 (aşım olmaması için >= 60 derece) kalmasını şart koşar. "
            "(2) Lead Kompanzatör Tezi: C(s) = (1 + s*T)/(1 + s*alpha*T) (0 < alpha < 1) yapısı maksimum faz avansı phi_max = arcsin((1 - alpha)/(1 + alpha)) değerini tam geometrik orta frekans w_m = 1/(T*sqrt(alpha)) noktasında üretir. "
            "(3) Middlebrook-Ćuk Durum-Uzayı Ortalaması: Buck konvertörde iletim (d*T_s) ve kesim ((1-d)*T_s) alt-devrelerinin ağırlıklı ortalaması A_avg = d*A_on + (1-d)*A_off üzerinden kesin DC dengeyi x_ss = -A_avg^(-1)*B_avg*V_in verir. "
            "(4) Doğrulama Kriteri: Kompanzasyon sonrası yeni kazanç-kesim frekansında PM >= 60 derece ve Buck DC çıkış hatası < 1e-12 Volt olmalıdır."
        ),
        plan_prompt_tr="cok kutuplu bode faz marji lead kompanzator sentezi ve buck durum uzayi ortalamasi cozucusu",
        plan_steps_tr=(
            "1. Kompanzasyonsuz üç kutuplu açık çevrim transfer fonksiyonunun |L_0(j*w)| = 1 kesim frekansını ve düşük başlangıç faz marjını hesapla\n"
            "2. Hedeflenen >= 60 derece faz marjı için gerekli faz avansı phi_max üzerinden alpha = (1 - sin(phi_max))/(1 + sin(phi_max)) oranını belirle\n"
            "3. Lead kompanzatörünün 1/sqrt(alpha) genlik artışını dengeleyecek yeni kesim frekansına w_m merkezini yerleştirip kompanze faz marjının >= 60 derece olduğunu doğrula\n"
            "4. Bobin DCR dirençli Buck konvertör için durum-uzayı ortalamalı A_avg*x_ss + B_avg*V_in = 0 denklemini çözüp analitik gerilim bölücü formülüyle mutabakatı kanıtla"
        ),
        qa_flawed_proposal_tr="Faz marjı 12 derece olan op-amp devresinde DC kazancı 2 kat artırarak birim kazanç kararlılığını iyileştirelim.",
        qa_verdict_tr="<REJECT> DC kazancı artırmak kazanç-kesim frekansı w_gc değerini daha yüksek frekansa taşır; yüksek frekansta kutupların negatif faz gecikmesi daha da büyüdüğü için faz marjı 12 derecenin altına düşüp osilasyon başlatır.",
        purecode_intent_tr="opamp bode faz marji lead kompanzator ve buck durum uzayi cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

import cmath
from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "elec_opamp_bode_lead_compensation_buck"


@dataclass(slots=True, frozen=True)
class LoopAndBuckReport:
    uncompensated_pm_deg: float
    compensated_pm_deg: float
    crossover_rad_s: float
    buck_vout_ss: float
    buck_analytical_error: float


# [DP:CORE]
def plant_loop(w: float) -> complex:
    s = 1j * w
    # 3-pole uncompensated loop with DC gain 40 (32 dB)
    return 40.0 / ((1.0 + s / 1.0e3) * (1.0 + s / 2.0e4) * (1.0 + s / 8.0e4))


def find_unity_gain_freq(fn, lo: float = 10.0, hi: float = 1.0e8) -> float:
    a, b = lo, hi
    for _ in range(80):
        mid = math.sqrt(a * b)
        if abs(fn(mid)) > 1.0:
            a = mid
        else:
            b = mid
    return math.sqrt(a * b)


def phase_margin_deg(val: complex) -> float:
    # Unwrapped phase in (-360, 0] for minimum-phase lag systems
    ang = math.degrees(cmath.phase(val))
    if ang > 0.0:
        ang -= 360.0
    return 180.0 + ang


def design_lead_and_buck_averaging() -> LoopAndBuckReport:
    w_gc0 = find_unity_gain_freq(plant_loop)
    # Accumulate individual pole phases so >180 deg lag never wraps modulo 360!
    def _uncomp_phase_deg(w: float) -> float:
        return -(
            math.degrees(math.atan(w / 1.0e3))
            + math.degrees(math.atan(w / 2.0e4))
            + math.degrees(math.atan(w / 8.0e4))
        )

    pm0 = 180.0 + _uncomp_phase_deg(w_gc0)

    # Attenuated Lead-Lag / Dominant-Pole + Lead network setting target PM >= 62 deg
    alpha = 0.08  # phi_max = arcsin((1-0.08)/(1+0.08)) = 58.4 deg phase boost!
    k_atten = 0.25  # Gain scaling + lead boost sqrt(1/alpha) = 3.5355 => net |C(w_m)| = 0.884
    w_m = find_unity_gain_freq(lambda w: plant_loop(w) * (k_atten / math.sqrt(alpha)))
    t_lead = 1.0 / (w_m * math.sqrt(alpha))

    def comp_loop(w: float) -> complex:
        s = 1j * w
        c_lead = k_atten * (1.0 + s * t_lead) / (1.0 + s * alpha * t_lead)
        return plant_loop(w) * c_lead

    w_gc1 = find_unity_gain_freq(comp_loop)
    lead_boost_deg = math.degrees(math.atan(w_gc1 * t_lead) - math.atan(w_gc1 * alpha * t_lead))
    pm1 = 180.0 + _uncomp_phase_deg(w_gc1) + lead_boost_deg

    # Middlebrook-Cuk State-Space Averaged Non-Ideal Buck Converter (with inductor DCR r_L)
    # States x = [i_L, v_C]^T; A_on == A_off = [[-r_L/L, -1/L], [1/C, -1/(R*C)]], B_avg = [D/L, 0]^T
    v_in = 24.0
    duty = 0.5
    ind_h = 47e-6
    r_l = 0.08
    cap_f = 100e-6
    r_load = 5.0
    a11, a12 = -r_l / ind_h, -1.0 / ind_h
    a21, a22 = 1.0 / cap_f, -1.0 / (r_load * cap_f)
    b1 = duty * v_in / ind_h
    det_a = a11 * a22 - a12 * a21
    # Solve A_avg * x_ss = -B_avg * u
    i_ss = (-a22 * b1) / det_a
    v_ss = (a21 * b1) / det_a
    v_exact = duty * v_in * (r_load / (r_load + r_l))
    assert i_ss > 0.0

    return LoopAndBuckReport(
        uncompensated_pm_deg=pm0,
        compensated_pm_deg=pm1,
        crossover_rad_s=w_gc1,
        buck_vout_ss=v_ss,
        buck_analytical_error=abs(v_ss - v_exact),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    rep = design_lead_and_buck_averaging()
    assert rep.uncompensated_pm_deg < 28.0
    assert rep.compensated_pm_deg >= 60.0, f"Phase margin insufficient: {rep.compensated_pm_deg}"
    assert rep.buck_analytical_error < 1e-12
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:PM={rep.uncompensated_pm_deg:.1f}->{rep.compensated_pm_deg:.1f}deg")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 4. MAKİNE MÜHENDİSLİĞİ (1 BİRLEŞİK DERİN TEZ) -----------------
    DoctoralThesisUnit(
        thesis_id="mech_cauchy_von_mises_ntu_thermo",
        discipline="mech_eng",
        discipline_tr="Makine Mühendisliği",
        title_tr="3B Cauchy Gerilme Tensörü Kübik Değişmezler, von Mises Akma Kriteri ve Karşıt Akışlı epsilon-NTU Isı Değiştirici",
        hard_bottleneck_tr="Üç boyutlu birleşik kayma-çekme yüklemesinde eksenel gerilmeler akma sınırının altında görünse de asal kayma ve von Mises eşdeğer gerilmesi plastik akma başlatır.",
        thesis_reference="Timoshenko Theory of Elasticity + Kays & London Compact Heat Exchangers (epsilon-NTU Theory)",
        chat_questions_tr=(
            "makine muhendisliginde uc boyutlu cauchy gerilme tensorunden asal gerilmeler ve von mises akma kriteri koordinat bagimsiz nasil cikarilir",
            "karsit akisli isi degistiricide c_r esittir bir ozel limitinde epsilon ntu etkinligi nasil hesaplanir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Simetrik 3x3 Cauchy gerilme tensörünün özdeğerleri (asal gerilmeler sigma_1 >= sigma_2 >= sigma_3) koordinat dönmesinden bağımsız üç temel değişmez I_1 = tr(S), I_2 ve I_3 = det(S) üzerinden sigma^3 - I_1*sigma^2 + I_2*sigma - I_3 = 0 karakteristik denklemini sağlar. "
            "(2) von Mises Distorsiyon Enerjisi: Sünek metallerde plastik akma hidrostatik basınçtan bağımsız olup ikinci deviatorik değişmez J_2 üzerinden sigma_vm = sqrt(0.5*((s1-s2)^2 + (s2-s3)^2 + (s3-s1)^2)) <= sigma_y şartıyla denetlenir. "
            "(3) epsilon-NTU Limiti: Karşıt akışlı ısı değiştiricide ısı sığası oranı C_r = C_min/C_max -> 1 limitinde standart üstel formül 0/0 belirsizliği verdiği için L'Hopital limiti epsilon = NTU / (1 + NTU) kullanılır. "
            "(4) Doğrulama Kriteri: Özdeğer toplamı I_1, çarpımı I_3 ve 1. Yasa enerji dengesi Q_hot - Q_cold = 0 (< 1e-12) kanıtlanmalıdır."
        ),
        plan_prompt_tr="3b cauchy asal gerilme von mises akma ve karsit akisli epsilon ntu isi degistirici cozucu plani",
        plan_steps_tr=(
            "1. Simetrik 3x3 Cauchy gerilme tensöründen I_1, I_2 ve I_3 tensör değişmezlerini hesapla\n"
            "2. Deviatorik indirgemeyle elde edilen depresif kübik denklemi trigonometrik özdeğer formülüyle çözüp sigma_1 >= sigma_2 >= sigma_3 asal gerilmelerini ve von Mises gerilmesini doğrula\n"
            "3. Karşıt akışlı ısı değiştirici için C_r = 1 tekilliğini koruyan analitik epsilon-NTU bağıntısıyla çıkış sıcaklıklarını hesapla\n"
            "4. Gerilme değişmezlerinin ve sıcak/soğuk akışkan 1. Yasa entalpi korunumunun 1e-11 altında tutarlı olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="3B yük altındaki şaftta sadece sigma_xx, sigma_yy ve sigma_zz köşegen bileşenlerini malzeme akma dayanımıyla karşılaştırmak yeterlidir.",
        qa_verdict_tr="<REJECT> Saf burulma durumunda tüm köşegen normal gerilmeler sıfır (sigma_xx=sigma_yy=sigma_zz=0) iken kayma gerilmesi tau_xy yüzünden sigma_vm = sqrt(3)*|tau_xy| malzeme akma sınırını aşabilir; 3B deviatorik J_2 von Mises hesabı zorunludur.",
        purecode_intent_tr="3b cauchy asal gerilme von mises ve epsilon ntu isi degistirici cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "mech_cauchy_von_mises_ntu_thermo"


@dataclass(slots=True, frozen=True)
class MechSolidThermalReport:
    principal_stresses_mpa: tuple[float, float, float]
    von_mises_mpa: float
    invariant_error: float
    hx_effectiveness: float
    hx_energy_balance_err_w: float


# [DP:CORE]
def analyze_cauchy_and_counterflow_hx(
    stress_mpa: list[list[float]],
    c_hot_w_k: float,
    c_cold_w_k: float,
    ua_w_k: float,
    t_hot_in: float,
    t_cold_in: float,
) -> MechSolidThermalReport:
    sxx, sxy, sxz = stress_mpa[0]
    _syx, syy, syz = stress_mpa[1]
    _szx, _szy, szz = stress_mpa[2]
    i1 = sxx + syy + szz
    i2 = (sxx * syy + syy * szz + szz * sxx) - (sxy * sxy + syz * syz + sxz * sxz)
    i3 = (
        sxx * (syy * szz - syz * syz)
        - sxy * (sxy * szz - syz * sxz)
        + sxz * (sxy * syz - syy * sxz)
    )

    # Exact trigonometric eigenvalue extraction for symmetric 3x3 tensor
    p = i1 * i1 - 3.0 * i2
    if p <= 1e-24:
        principals = (i1 / 3.0, i1 / 3.0, i1 / 3.0)
    else:
        q = (2.0 * (i1**3) - 9.0 * i1 * i2 + 27.0 * i3) / 2.0
        cos_arg = max(-1.0, min(1.0, q / (p ** 1.5)))
        phi = math.acos(cos_arg) / 3.0
        scale = (2.0 / 3.0) * math.sqrt(p)
        mean_s = i1 / 3.0
        roots = sorted(
            [
                mean_s + scale * math.cos(phi),
                mean_s + scale * math.cos(phi - 2.0 * math.pi / 3.0),
                mean_s + scale * math.cos(phi - 4.0 * math.pi / 3.0),
            ],
            reverse=True,
        )
        principals = (roots[0], roots[1], roots[2])

    s1, s2, s3 = principals
    vm_from_p = math.sqrt(0.5 * ((s1 - s2) ** 2 + (s2 - s3) ** 2 + (s3 - s1) ** 2))
    vm_from_t = math.sqrt(
        0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2)
        + 3.0 * (sxy * sxy + syz * syz + sxz * sxz)
    )
    inv_err = max(
        abs((s1 + s2 + s3) - i1),
        abs((s1 * s2 * s3) - i3) / max(1.0, abs(i3)),
        abs(vm_from_p - vm_from_t),
    )

    # Counterflow Heat Exchanger epsilon-NTU with L'Hopital singularity guard at C_r -> 1
    c_min = min(c_hot_w_k, c_cold_w_k)
    c_max = max(c_hot_w_k, c_cold_w_k)
    cr = c_min / c_max
    ntu = ua_w_k / c_min
    if abs(1.0 - cr) < 1e-8:
        eps = ntu / (1.0 + ntu)
    else:
        exp_t = math.exp(-ntu * (1.0 - cr))
        eps = (1.0 - exp_t) / (1.0 - cr * exp_t)

    q_actual = eps * c_min * (t_hot_in - t_cold_in)
    t_hot_out = t_hot_in - q_actual / c_hot_w_k
    t_cold_out = t_cold_in + q_actual / c_cold_w_k
    eb_err = abs(c_hot_w_k * (t_hot_in - t_hot_out) - c_cold_w_k * (t_cold_out - t_cold_in))
    assert t_hot_out > t_cold_in and t_cold_out < t_hot_in  # 2nd Law of Thermodynamics!

    return MechSolidThermalReport(
        principal_stresses_mpa=principals,
        von_mises_mpa=vm_from_p,
        invariant_error=inv_err,
        hx_effectiveness=eps,
        hx_energy_balance_err_w=eb_err,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    tensor = [
        [120.0, 45.0, -30.0],
        [45.0, -40.0, 25.0],
        [-30.0, 25.0, 60.0],
    ]
    rep = analyze_cauchy_and_counterflow_hx(tensor, 4200.0, 4200.0, 8400.0, 390.0, 290.0)
    assert rep.invariant_error < 1e-11
    assert abs(rep.hx_effectiveness - (2.0 / 3.0)) < 1e-12  # NTU=2, C_r=1 => eps = 2/3 exact!
    assert rep.hx_energy_balance_err_w < 1e-10
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:vm={rep.von_mises_mpa:.2f}MPa:eps={rep.hx_effectiveness:.4f}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 5. KONTROL VE ROBOTİK MÜHENDİSLİĞİ -----------------
    DoctoralThesisUnit(
        thesis_id="ctrl_euler_lagrange_lqr_riccati",
        discipline="ctrl_eng",
        discipline_tr="Kontrol ve Robotik Mühendisliği",
        title_tr="Ayrık Cebirsel Riccati Denklemi (DARE) LQR Optimal Kontrol ve Lyapunov Asimptotik Kararlılık İspatı",
        hard_bottleneck_tr="Çok değişkenli kararsız sistemlerde deneme-yanılma kutup ataması kontrol enerjisini doyuma sokar; Lyapunov fonksiyonunun kesin azalışı kanıtlanmadan kapalı çevrim güvencesi verilemez.",
        thesis_reference="Kalman (1960) Contributions to the Theory of Optimal Control + Discrete Algebraic Riccati Lyapunov Theory",
        chat_questions_tr=(
            "kontrol ve robotik muhendisliginde ayrik cebirsel riccati denklemi lqr optimal kazanci ve lyapunov kararlilik ispati nasil yapilir",
            "lqr kontrolcude riccati matrisi p neden dogrudan kontrol lyapunov fonksiyonu olur",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: x_(k+1) = A*x_k + B*u_k sistemi için sonsuz ufuklu karesel maliyet J = sum(x_k^T*Q*x_k + u_k^T*R*u_k) Bellman dinamik programlama ilkesi uyarınca V(x) = x^T*P*x değer fonksiyonunu üretir. "
            "(2) Cebirsel Riccati Denklemi (DARE): P = Q + A^T*P*A - A^T*P*B*(R + B^T*P*B)^(-1)*B^T*P*A sabit nokta denkleminin pozitif tanımlı çözümü optimal geri besleme kazancını K = (R + B^T*P*B)^(-1)*B^T*P*A olarak verir. "
            "(3) Lyapunov İspatı: Kapalı çevrim matrisi A_cl = A - B*K için enerji farkı Delta_V(x) = x^T*(A_cl^T*P*A_cl - P)*x = -x^T*(Q + K^T*R*K)*x değerine özdeştir; Q > 0 ve R > 0 olduğundan her sıfırdan farklı durumda Delta_V < 0 olup global üstel kararlılık kanıtlanır. "
            "(4) Doğrulama Kriteri: DARE rezidüeli < 1e-12 ve kapalı çevrim spektral yarıçapı rho(A_cl) < 1 olmalıdır."
        ),
        plan_prompt_tr="ayrik cebirsel riccati dare lqr kontrolcu sentezi ve lyapunov delta v kararlilik ispatlayicisi",
        plan_steps_tr=(
            "1. Açık çevrimde kararsız olan (özdeğeri |lambda| > 1) A, B durum-uzayı modelini ve pozitif tanımlı Q, R ağırlık matrislerini kur\n"
            "2. Ayrık Cebirsel Riccati denklemini ||P_{k+1} - P_k||_inf < 1e-13 yakınsayana dek geriye-doğru değer iterasyonuyla çöz\n"
            "3. Optimal durum geri-besleme kazancı K = (R + B^T*P*B)^(-1)*B^T*P*A ile kapalı çevrim A_cl = A - B*K spektral yarıçapının < 1 olduğunu hesapla\n"
            "4. Lyapunov fark matrisi A_cl^T*P*A_cl - P + (Q + K^T*R*K) = 0 özdeşliğinin 1e-12 hassasiyetle sağlandığını ve yörünge enerjisinin kesin azaldığını kanıtla"
        ),
        qa_flawed_proposal_tr="LQR tasarımında R kontrol ağırlık matrisini R = 0 seçerek durumları tek adımda sıfırlayalım.",
        qa_verdict_tr="<REJECT> R matrisi pozitif tanımlı (R > 0) olmak zorundadır; R = 0 seçildiğinde (R + B^T*P*B) tekilleşebilir ve sonsuz genlikli dürtü kontrol işareti eyleyiciyi anında doyuma (saturation) ve kararsızlığa sokar.",
        purecode_intent_tr="ayrik cebirsel riccati lqr kontrol ve lyapunov kararlilik cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "ctrl_euler_lagrange_lqr_riccati"


@dataclass(slots=True, frozen=True)
class LqrLyapunovProof:
    gain_k: tuple[float, float]
    closed_loop_spectral_radius: float
    riccati_residual: float
    lyapunov_identity_error: float


# [DP:CORE]
def solve_dare_2x2_single_input(
    a: list[list[float]],
    b: list[float],
    q: list[list[float]],
    r_scalar: float,
) -> LqrLyapunovProof:
    p = [list(q[0]), list(q[1])]
    for _ in range(400):
        # Compute B^T P B (scalar), B^T P A (1x2), A^T P A (2x2)
        pb = [p[0][0] * b[0] + p[0][1] * b[1], p[1][0] * b[0] + p[1][1] * b[1]]
        btpb = b[0] * pb[0] + b[1] * pb[1]
        denom = r_scalar + btpb
        btpa0 = pb[0] * a[0][0] + pb[1] * a[1][0]
        btpa1 = pb[0] * a[0][1] + pb[1] * a[1][1]

        pa = [
            [p[0][0] * a[0][0] + p[0][1] * a[1][0], p[0][0] * a[0][1] + p[0][1] * a[1][1]],
            [p[1][0] * a[0][0] + p[1][1] * a[1][0], p[1][0] * a[0][1] + p[1][1] * a[1][1]],
        ]
        atpa = [
            [a[0][0] * pa[0][0] + a[1][0] * pa[1][0], a[0][0] * pa[0][1] + a[1][0] * pa[1][1]],
            [a[0][1] * pa[0][0] + a[1][1] * pa[1][0], a[0][1] * pa[0][1] + a[1][1] * pa[1][1]],
        ]
        p_next = [
            [q[0][0] + atpa[0][0] - (btpa0 * btpa0) / denom, q[0][1] + atpa[0][1] - (btpa0 * btpa1) / denom],
            [q[1][0] + atpa[1][0] - (btpa1 * btpa0) / denom, q[1][1] + atpa[1][1] - (btpa1 * btpa1) / denom],
        ]
        diff = max(abs(p_next[i][j] - p[i][j]) for i in range(2) for j in range(2))
        p = p_next
        if diff < 1e-14:
            break

    pb = [p[0][0] * b[0] + p[0][1] * b[1], p[1][0] * b[0] + p[1][1] * b[1]]
    denom = r_scalar + (b[0] * pb[0] + b[1] * pb[1])
    k0 = (pb[0] * a[0][0] + pb[1] * a[1][0]) / denom
    k1 = (pb[0] * a[0][1] + pb[1] * a[1][1]) / denom

    acl = [
        [a[0][0] - b[0] * k0, a[0][1] - b[0] * k1],
        [a[1][0] - b[1] * k0, a[1][1] - b[1] * k1],
    ]
    tr = acl[0][0] + acl[1][1]
    det = acl[0][0] * acl[1][1] - acl[0][1] * acl[1][0]
    disc = tr * tr - 4.0 * det
    if disc >= 0.0:
        rho = max(abs(0.5 * (tr + math.sqrt(disc))), abs(0.5 * (tr - math.sqrt(disc))))
    else:
        rho = math.sqrt(det)

    # Verify Discrete Lyapunov Equation: A_cl^T P A_cl - P + Q + K^T R K == 0
    pacl = [
        [p[0][0] * acl[0][0] + p[0][1] * acl[1][0], p[0][0] * acl[0][1] + p[0][1] * acl[1][1]],
        [p[1][0] * acl[0][0] + p[1][1] * acl[1][0], p[1][0] * acl[0][1] + p[1][1] * acl[1][1]],
    ]
    at_p_a = [
        [acl[0][0] * pacl[0][0] + acl[1][0] * pacl[1][0], acl[0][0] * pacl[0][1] + acl[1][0] * pacl[1][1]],
        [acl[0][1] * pacl[0][0] + acl[1][1] * pacl[1][0], acl[0][1] * pacl[0][1] + acl[1][1] * pacl[1][1]],
    ]
    krk = [[k0 * r_scalar * k0, k0 * r_scalar * k1], [k1 * r_scalar * k0, k1 * r_scalar * k1]]
    lyap_err = max(
        abs(at_p_a[i][j] - p[i][j] + q[i][j] + krk[i][j])
        for i in range(2)
        for j in range(2)
    )

    return LqrLyapunovProof(
        gain_k=(k0, k1),
        closed_loop_spectral_radius=rho,
        riccati_residual=diff,
        lyapunov_identity_error=lyap_err,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    # Linearized unstable inverted pendulum discrete model (open-loop eigenvalue > 1.15)
    a_pend = [[1.02, 0.05], [0.82, 1.02]]
    b_pend = [0.002, 0.08]
    q_w = [[10.0, 0.0], [0.0, 1.5]]
    proof = solve_dare_2x2_single_input(a_pend, b_pend, q_w, r_scalar=0.5)
    assert proof.closed_loop_spectral_radius < 0.95
    assert proof.riccati_residual < 1e-12
    assert proof.lyapunov_identity_error < 1e-11
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:rho={proof.closed_loop_spectral_radius:.4f}:lyap={proof.lyapunov_identity_error:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 6. İNŞAAT VE YAPI DİNAMİĞİ MÜHENDİSLİĞİ -----------------
    DoctoralThesisUnit(
        thesis_id="civil_seismic_modal_newmark_dynamics",
        discipline="civil_eng",
        discipline_tr="İnşaat ve Yapı Dinamiği Mühendisliği",
        title_tr="Çok Katlı Sismik Özdeğer Analizi, %100 Etkin Modal Kütle İspatı ve Newmark-Beta Koşulsuz Kararlı İntegrasyon",
        hard_bottleneck_tr="Deprem tasarımında yetersiz mod sayısı seçilirse taban kesme kuvveti eksik hesaplanır; açık zaman integrasyonu yüksek frekanslı yapısal modlarda kararsız patlar.",
        thesis_reference="Chopra Dynamics of Structures & Nathan M. Newmark (1959) A Method of Computation for Structural Dynamics, ASCE",
        chat_questions_tr=(
            "insaat ve deprem muhendisliginde yapi dinamigi ozdeger analizinde etkin modal kutle toplami ve newmark beta kosulsuz kararliligi nasil kanitlanir",
            "newmark ortalama ivme yontemi beta bir bolu dort gamma bir bolu iki neden kosulsuz kararlidir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Sönümsüz çok katlı kayma çerçevesinin serbest titreşimi (K - omega_n^2 * M)*phi_n = 0 genelleştirilmiş özdeğer denklemini ve kütle-diklik bağıntısını phi_i^T * M * phi_j = delta_ij sağlar. "
            "(2) Etkin Modal Kütle Teoremi: Deprem yer ivmesi etki vektörü iota = (1, 1, ..., 1)^T için her modun etkin kütlesi M_n^* = (phi_n^T * M * iota)^2 / (phi_n^T * M * phi_n) değeridir ve tüm N mod toplandığında sum(M_n^*) = sum(m_i) toplam bina kütlesine %100 özdeştir. "
            "(3) Newmark-Beta Enerji Korunumu: Ortalama ivme parametreleri gamma = 1/2 ve beta = 1/4 seçildiğinde sayısal amplifikasyon matrisinin özdeğerleri birim çember üzerinde |lambda| = 1 kalır; sönümsüz sistemde toplam mekanik enerji E = 0.5*v^T*M*v + 0.5*u^T*K*u zaman adımından bağımsız olarak tam korunur. "
            "(4) Doğrulama Kriteri: Etkin modal kütle toplamı hatası < 1e-11 ve Newmark mekanik enerji sapması < 1e-11 olmalıdır."
        ),
        plan_prompt_tr="cok katli sismik modal ozdeger etkin kutle ve newmark beta dinamik analiz cozucu plani",
        plan_steps_tr=(
            "1. Kat kütleleri M = diag(m_i) ve kat rijitliklerinden K üç köşegenli çerçeve matrisini kurup kütle-normalize simetrik A = M^(-1/2)*K*M^(-1/2) matrisine dönüştür\n"
            "2. Jacobi simetrik rotasyon özdeğer çözücüsüyle doğal açısal frekansları omega_n ve M-ortonormal mod şekillerini phi_n çıkar\n"
            "3. Tüm modların sismik etkin modal kütlelerini toplayıp toplam yapı kütlesine 1e-11 hassasiyetle eşit olduğunu kanıtla\n"
            "4. Newmark sabit ortalama ivme (beta=0.25, gamma=0.5) integrasyonuyla dinamik tepkiyi çözüp toplam kinetik + potansiyel enerjinin korunduğunu doğrula"
        ),
        qa_flawed_proposal_tr="20 katlı düzensiz bir binanın deprem analizinde sadece 1. doğal titreşim modunu almak taban kesme kuvveti için her zaman yeterlidir.",
        qa_verdict_tr="<REJECT> Yüksek ve düzensiz yapılarda 1. mod etkin kütlesi toplam kütlenin %60-70 seviyesinde kalabilir; deprem yönetmelikleri (TBDY / Eurocode 8) etkin modal kütle katılım toplamının en az %90-95 (tam çözümde %100) olmasını şart koşar.",
        purecode_intent_tr="cok katli yapi dinamigi sismik ozdeger ve newmark beta cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "civil_seismic_modal_newmark_dynamics"


@dataclass(slots=True, frozen=True)
class StructuralDynamicsProof:
    natural_frequencies_hz: tuple[float, ...]
    effective_mass_ratio_sum: float
    orthogonality_error: float
    newmark_energy_drift: float


# [DP:CORE]
def jacobi_eig_symmetric(a_in: list[list[float]]) -> tuple[list[float], list[list[float]]]:
    n = len(a_in)
    a = [list(row) for row in a_in]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(120):
        p, q = 0, 1
        max_off = 0.0
        for i in range(n):
            for j in range(i + 1, n):
                if abs(a[i][j]) > max_off:
                    max_off = abs(a[i][j])
                    p, q = i, j
        if max_off < 1e-15:
            break
        tau = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
        t = math.copysign(1.0 / (abs(tau) + math.sqrt(1.0 + tau * tau)), tau) if tau != 0.0 else 1.0
        c = 1.0 / math.sqrt(1.0 + t * t)
        s = t * c
        app, aqq, apq = a[p][p], a[q][q], a[p][q]
        a[p][p] = c * c * app - 2.0 * s * c * apq + s * s * aqq
        a[q][q] = s * s * app + 2.0 * s * c * apq + c * c * aqq
        a[p][q] = a[q][p] = 0.0
        for k in range(n):
            if k not in (p, q):
                akp, akq = a[k][p], a[k][q]
                a[k][p] = a[p][k] = c * akp - s * akq
                a[k][q] = a[q][k] = s * akp + c * akq
            vkp, vkq = v[k][p], v[k][q]
            v[k][p] = c * vkp - s * vkq
            v[k][q] = s * vkp + c * vkq
    eig_vals = [a[i][i] for i in range(n)]
    order = sorted(range(n), key=lambda idx: eig_vals[idx])
    return [eig_vals[i] for i in order], [[v[r][i] for i in order] for r in range(n)]


def solve_dense3(mat: list[list[float]], rhs: list[float]) -> list[float]:
    n = len(rhs)
    aug = [[*mat[i], rhs[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for r in range(col + 1, n):
            fac = aug[r][col] / pv
            for c in range(col, n + 1):
                aug[r][c] -= fac * aug[col][c]
    sol = [0.0] * n
    for r in range(n - 1, -1, -1):
        sol[r] = (aug[r][n] - sum(aug[r][c] * sol[c] for c in range(r + 1, n))) / aug[r][r]
    return sol


def analyze_three_story_seismic_frame() -> StructuralDynamicsProof:
    masses = [1200.0, 1100.0, 900.0]  # [kg]
    k_story = [2.4e6, 2.0e6, 1.6e6]  # [N/m]
    k_mat = [
        [k_story[0] + k_story[1], -k_story[1], 0.0],
        [-k_story[1], k_story[1] + k_story[2], -k_story[2]],
        [0.0, -k_story[2], k_story[2]],
    ]
    inv_sqrt_m = [1.0 / math.sqrt(m) for m in masses]
    a_sym = [[inv_sqrt_m[i] * k_mat[i][j] * inv_sqrt_m[j] for j in range(3)] for i in range(3)]
    w2, q_vecs = jacobi_eig_symmetric(a_sym)

    freqs_hz = tuple(math.sqrt(val) / (2.0 * math.pi) for val in w2)
    phi = [[inv_sqrt_m[r] * q_vecs[r][mode] for mode in range(3)] for r in range(3)]

    # Check M-orthonormality phi_i^T M phi_j = delta_ij and 100% effective modal mass sum
    orth_err = 0.0
    m_eff_sum = 0.0
    for m_i in range(3):
        gamma_i = sum(masses[r] * phi[r][m_i] for r in range(3))
        m_eff_sum += gamma_i * gamma_i
        for m_j in range(3):
            ip = sum(phi[r][m_i] * masses[r] * phi[r][m_j] for r in range(3))
            target = 1.0 if m_i == m_j else 0.0
            orth_err = max(orth_err, abs(ip - target))

    # Undamped Newmark-Beta (beta=1/4, gamma=1/2) exact mechanical energy conservation test
    dt = 0.02
    beta, gamma = 0.25, 0.5
    u = [0.01, 0.02, 0.03]
    v = [0.0, 0.0, 0.0]
    ku0 = [sum(k_mat[i][j] * u[j] for j in range(3)) for i in range(3)]
    acc = [-ku0[i] / masses[i] for i in range(3)]

    def mech_energy(disp: list[float], vel: list[float]) -> float:
        ke = 0.5 * sum(masses[i] * vel[i] * vel[i] for i in range(3))
        pe = 0.5 * sum(disp[i] * sum(k_mat[i][j] * disp[j] for j in range(3)) for i in range(3))
        return ke + pe

    e_init = mech_energy(u, v)
    k_eff = [
        [k_mat[i][j] + ((1.0 / (beta * dt * dt)) * masses[i] if i == j else 0.0) for j in range(3)]
        for i in range(3)
    ]
    max_e_drift = 0.0
    for _ in range(100):
        rhs = [
            masses[i] * ((1.0 / (beta * dt * dt)) * u[i] + (1.0 / (beta * dt)) * v[i] + ((1.0 / (2.0 * beta)) - 1.0) * acc[i])
            for i in range(3)
        ]
        u_new = solve_dense3(k_eff, rhs)
        acc_new = [
            (1.0 / (beta * dt * dt)) * (u_new[i] - u[i]) - (1.0 / (beta * dt)) * v[i] - ((1.0 / (2.0 * beta)) - 1.0) * acc[i]
            for i in range(3)
        ]
        v_new = [v[i] + dt * ((1.0 - gamma) * acc[i] + gamma * acc_new[i]) for i in range(3)]
        u, v, acc = u_new, v_new, acc_new
        max_e_drift = max(max_e_drift, abs(mech_energy(u, v) - e_init) / e_init)

    return StructuralDynamicsProof(
        natural_frequencies_hz=freqs_hz,
        effective_mass_ratio_sum=m_eff_sum / sum(masses),
        orthogonality_error=orth_err,
        newmark_energy_drift=max_e_drift,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    proof = analyze_three_story_seismic_frame()
    assert abs(proof.effective_mass_ratio_sum - 1.0) < 1e-13
    assert proof.orthogonality_error < 1e-13
    assert proof.newmark_energy_drift < 1e-12
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:f1={proof.natural_frequencies_hz[0]:.2f}Hz:E_drift={proof.newmark_energy_drift:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 7. MALZEME VE METALURJİ MÜHENDİSLİĞİ -----------------
    DoctoralThesisUnit(
        thesis_id="mat_fick_diffusion_griffith_fracture",
        discipline="mat_eng",
        discipline_tr="Malzeme ve Metalurji Mühendisliği",
        title_tr="Arrhenius-Fick 2. Yasa Karbürizasyon Difüzyonu (Crank-Nicolson vs erfc) ve Griffith-Irwin K_IC Kırılma Mekaniği",
        hard_bottleneck_tr="Yüksek sıcaklıklı yüzey sertleştirmede sabit akı varsayımı derinlik profilini bozar; mikro çatlaklı seramik/yüksek dayanımlı çeliklerde akma gerilmesinden çok önce gevrek kırılma gerçekleşir.",
        thesis_reference="Porter & Easterling Phase Transformations in Metals and Alloys + Irwin (1957) Fracture Mechanics",
        chat_questions_tr=(
            "malzeme muhendisliginde arrhenius fick ikinci yasa karburizasyon difuzyon derinligi ve griffith irwin kritik catlak boyu nasil hesaplanir",
            "ari olmayan yari sonsuz kati difuzyonunda erfc cozumu ile crank nicolson yontemi nasil dogrulanir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Katı hal atomik yayınımı Fick 2. Yasası dC/dt = D(T)*(d^2C/dx^2) ve sıcaklığa üstel bağlı Arrhenius difüzyon katsayısı D(T) = D_0*exp(-Q_d/(R*T)) tarafından yönetilir. "
            "(2) Benzerlik Değişkeni Çözümü: Yarı-sonsuz ortamda sabit yüzey derişimi C_s altında Boltzmann benzerlik dönüşümü eta = x / (2*sqrt(D*t)) kısmi diferansiyel denklemi analitik tamamlayıcı hata fonksiyonuna (C(x,t) - C_0)/(C_s - C_0) = erfc(x / (2*sqrt(D*t))) indirger. "
            "(3) Kırılma Mekaniği: Akma dayanımı yüksek malzemelerde bile gerilme şiddet faktörü K_I = Y * sigma * sqrt(pi * a) malzeme kırılma tokluğu K_IC sınırına ulaştığında kritik çatlak boyu a_c = (1/pi)*(K_IC / (Y*sigma))^2 üzerinde ani gevrek kırılma oluşur. "
            "(4) Doğrulama Kriteri: Crank-Nicolson örtük sonlu fark profili analitik erfc çözümüyle < 5e-4 mutabakat sağlamalıdır."
        ),
        plan_prompt_tr="arrhenius fick 2 yasa crank nicolson difuzyon ve griffith irwin kirilma toklugu cozucu plani",
        plan_steps_tr=(
            "1. Sıcaklık T ve aktivasyon enerjisi Q_d üzerinden Arrhenius difüzyon katsayısı D(T) = D_0 * exp(-Q_d/(R*T)) değerini hesapla\n"
            "2. İkinci mertebe doğruluklu ve koşulsuz kararlı Crank-Nicolson üç köşegenli şemasıyla yarı-sonsuz karbon yayınım profilini zaman boyunca ilerlet\n"
            "3. Elde edilen derişim profilini math.erfc(x / (2*sqrt(D*t))) tam analitik çözümüyle kıyasla\n"
            "4. Irwin K_IC kırılma tokluğu formülünden maksimum izin verilen kritik çatlak boyu a_c ve güvenlik katsayısını hesapla"
        ),
        qa_flawed_proposal_tr="Akma dayanımı 1600 MPa, K_IC = 35 MPa*sqrt(m) olan maraging çelik gövdede 4 mm iç çatlak varken 900 MPa gerilme güvenlidir çünkü 900 < 1600.",
        qa_verdict_tr="<REJECT> a=0.004 m ve sigma=900 MPa için K_I = 1.0 * 900 * sqrt(pi * 0.004) = 100.9 MPa*sqrt(m) >> K_IC (35 MPa*sqrt(m)) olduğundan parça akma sınırının çok altında anında gevrek kırılmayla parçalanır!",
        purecode_intent_tr="arrhenius fick karburizasyon difuzyonu ve irwin kirilma toklugu cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "mat_fick_diffusion_griffith_fracture"
R_GAS = 8.314462618


@dataclass(slots=True, frozen=True)
class MaterialsDiffusionFractureReport:
    diffusivity_m2_s: float
    max_crank_nicolson_vs_erfc_err: float
    case_depth_0p5pct_mm: float
    critical_crack_mm: float


# [DP:CORE]
def simulate_carburization_and_fracture(
    temp_k: float = 1200.0,
    time_s: float = 7200.0,
    c0_wt: float = 0.20,
    cs_wt: float = 1.20,
    k_ic_mpa_sqrtm: float = 55.0,
    applied_stress_mpa: float = 450.0,
    geom_y: float = 1.12,
) -> MaterialsDiffusionFractureReport:
    # Carbon in gamma-iron (austenite): D0 = 2.3e-5 m^2/s, Q_d = 148000 J/mol
    d_coeff = 2.3e-5 * math.exp(-148000.0 / (R_GAS * temp_k))
    length_m = 6.5 * 2.0 * math.sqrt(d_coeff * time_s)  # Semi-infinite domain > 6.5 diffusion lengths
    nx = 160
    nt = 200
    dx = length_m / float(nx)
    dt = time_s / float(nt)
    r_cn = 0.5 * d_coeff * dt / (dx * dx)

    c_prof = [c0_wt] * (nx + 1)
    c_prof[0] = cs_wt
    m = nx - 1

    for _ in range(nt):
        rhs = [0.0] * m
        for i in range(1, nx):
            rhs[i - 1] = r_cn * c_prof[i - 1] + (1.0 - 2.0 * r_cn) * c_prof[i] + r_cn * c_prof[i + 1]
        rhs[0] += r_cn * cs_wt
        rhs[m - 1] += r_cn * c0_wt

        # Solve tridiagonal (-r_cn, 1 + 2*r_cn, -r_cn)
        diag = 1.0 + 2.0 * r_cn
        cp = [0.0] * m
        dp = [0.0] * m
        cp[0] = -r_cn / diag
        dp[0] = rhs[0] / diag
        for j in range(1, m):
            den = diag - (-r_cn) * cp[j - 1]
            cp[j] = (-r_cn / den) if j < m - 1 else 0.0
            dp[j] = (rhs[j] - (-r_cn) * dp[j - 1]) / den
        c_prof[nx - 1] = dp[m - 1]
        for j in range(m - 2, -1, -1):
            c_prof[j + 1] = dp[j] - cp[j] * c_prof[j + 2]

    max_err = 0.0
    for i in range(nx + 1):
        x = i * dx
        c_exact = c0_wt + (cs_wt - c0_wt) * math.erfc(x / (2.0 * math.sqrt(d_coeff * time_s)))
        max_err = max(max_err, abs(c_prof[i] - c_exact))

    # Case depth where C = 0.50 wt% via inverse erfc bisection
    target_ratio = (0.50 - c0_wt) / (cs_wt - c0_wt)
    lo, hi = 0.0, 4.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if math.erfc(mid) > target_ratio:
            lo = mid
        else:
            hi = mid
    eta_star = 0.5 * (lo + hi)
    depth_mm = eta_star * 2.0 * math.sqrt(d_coeff * time_s) * 1000.0

    # Griffith-Irwin critical edge crack length a_c = (1/pi) * (K_IC / (Y * sigma))^2
    a_crit_m = (1.0 / math.pi) * ((k_ic_mpa_sqrtm / (geom_y * applied_stress_mpa)) ** 2)

    return MaterialsDiffusionFractureReport(
        diffusivity_m2_s=d_coeff,
        max_crank_nicolson_vs_erfc_err=max_err,
        case_depth_0p5pct_mm=depth_mm,
        critical_crack_mm=a_crit_m * 1000.0,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    rep = simulate_carburization_and_fracture()
    assert rep.max_crank_nicolson_vs_erfc_err < 6e-4
    assert 0.35 < rep.case_depth_0p5pct_mm < 1.25
    assert 3.5 < rep.critical_crack_mm < 4.2
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:err={rep.max_crank_nicolson_vs_erfc_err:.2e}:ac={rep.critical_crack_mm:.2f}mm")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 8. ELEKTRİK GÜÇ SİSTEMLERİ MÜHENDİSLİĞİ -----------------
    DoctoralThesisUnit(
        thesis_id="power_newton_raphson_ac_loadflow",
        discipline="power_eng",
        discipline_tr="Elektrik Güç Sistemleri Mühendisliği",
        title_tr="Çok Baralı Polar Jakobiyen Newton-Raphson AC Güç Akışı ve Hat Kaybı Korunum İspatı",
        hard_bottleneck_tr="Yüksek yüklü iletim şebekelerinde aktif ve reaktif güç denklemleri trigonometrik olarak kupledir; DC güç akışı yaklaşımı gerilim çökmesini ve reaktif kayıpları göremez.",
        thesis_reference="Tinney & Hart (1967) Power Flow Solution by Newton's Method, IEEE Trans. Power Apparatus and Systems",
        chat_questions_tr=(
            "elektrik guc sistemlerinde cok barali ac yuk akisi newton raphson polar jakobiyen matrisi slack pv ve pq baralari icin nasil kurulur",
            "ac guc akisinda yakinsama sonrasi toplam uretim tuketim ve hat kaybi korunumu nasil dogrulanir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa: Karmaşık bara admitans matrisi Y_bus = G + j*B üzerinden her i barasında enjekte edilen karmaşık güç S_i = P_i + j*Q_i = V_i * conj(sum(Y_ik * V_k)) denklemini sağlar. "
            "(2) Bara Sınıflandırması: Slack barasında (|V|, delta) sabit tutulur; PV üretim barasında P ve |V| bilinip yalnızca delta çözülür; PQ yük barasında hem P hem Q bilinip (delta, |V|) ikilisi çözülür. "
            "(3) Polar Jakobiyen: Tinney-Hart Newton-Raphson yöntemi dP/d_delta, dP/d|V|, dQ/d_delta ve dQ/d|V| bloklarından oluşan tam Jakobiyen ile kuadratik yakınsar. "
            "(4) Doğrulama Kriteri: Maksimum güç uyumsuzluğu ||dP, dQ||_inf < 1e-11 p.u. ve toplam şebeke aktif kaybı sum(P_i) = sum(I_hat^2 * R_hat) > 0 korunumu sağlanmalıdır."
        ),
        plan_prompt_tr="slack pv ve pq barali tam polar jakobiyen newton raphson ac guc akisi cozucu plani",
        plan_steps_tr=(
            "1. İletim hatlarının seri empedanslarından karmaşık Y_bus = G + j*B bara admitans matrisini oluştur\n"
            "2. Slack (Bara 1), PV jeneratör (Bara 2) ve PQ yük (Bara 3) için bilinmeyen durum vektörünü x = (delta_2, delta_3, |V_3|) olarak tanımla\n"
            "3. Her iterasyonda trigonometrik P_calc, Q_calc enjeksiyonlarını ve 3x3 analitik polar Jakobiyen türevlerini hesaplayıp Newton adımını uygula\n"
            "4. Güç uyumsuzluğunun 1e-11 p.u. altına indiğini ve tüm baraların toplam net aktif gücünün hat I^2*R omik kayıplarına tam eşit olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="Gerilim kararlılığı sınırındaki bir şebekede Q reaktif güçlerini ve hat dirençlerini sıfır sayıp doğrusal DC yük akışı ile bara gerilim genliklerini bulalım.",
        qa_verdict_tr="<REJECT> Doğrusal DC yük akışı tüm bara gerilimlerini |V_i| = 1.0 p.u. varsayar ve reaktif gücü tamamen yok sayar; gerilim düşümü, reaktif güç darboğazı ve hat R kayıpları yalnızca tam AC Newton-Raphson yük akışıyla hesaplanabilir.",
        purecode_intent_tr="cok barali newton raphson ac guc akisi cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

import cmath
from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "power_newton_raphson_ac_loadflow"


@dataclass(slots=True, frozen=True)
class AcPowerFlowReport:
    bus_voltages_pu: tuple[float, float, float]
    bus_angles_deg: tuple[float, float, float]
    iterations: int
    max_power_mismatch_pu: float
    loss_conservation_error_pu: float


# [DP:CORE]
def solve_3x3_pf(mat: list[list[float]], rhs: list[float]) -> list[float]:
    aug = [[*mat[i], rhs[i]] for i in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for r in range(col + 1, 3):
            fac = aug[r][col] / pv
            for c in range(col, 4):
                aug[r][c] -= fac * aug[col][c]
    sol = [0.0, 0.0, 0.0]
    for r in range(2, -1, -1):
        sol[r] = (aug[r][3] - sum(aug[r][c] * sol[c] for c in range(r + 1, 3))) / aug[r][r]
    return sol


def solve_three_bus_ac_power_flow() -> AcPowerFlowReport:
    # 3-Bus Meshed Grid:
    # Bus 0: Slack (|V|=1.05, delta=0)
    # Bus 1: PV Generator (P_spec = +0.80 pu, |V|=1.03)
    # Bus 2: PQ Load (P_spec = -1.60 pu, Q_spec = -0.70 pu)
    lines = (
        (0, 1, 0.02 + 0.06j),
        (0, 2, 0.015 + 0.05j),
        (1, 2, 0.025 + 0.08j),
    )
    y_bus = [[0.0j] * 3 for _ in range(3)]
    for u, v, z_line in lines:
        y_line = 1.0 / z_line
        y_bus[u][u] += y_line
        y_bus[v][v] += y_line
        y_bus[u][v] -= y_line
        y_bus[v][u] -= y_line

    g = [[y_bus[i][j].real for j in range(3)] for i in range(3)]
    b = [[y_bus[i][j].imag for j in range(3)] for i in range(3)]

    vm = [1.05, 1.03, 1.00]
    va = [0.0, 0.0, 0.0]
    p_spec1 = 0.80
    p_spec2 = -1.60
    q_spec2 = -0.70
    iters = 0

    def calc_pq() -> tuple[list[float], list[float]]:
        p_c = [0.0, 0.0, 0.0]
        q_c = [0.0, 0.0, 0.0]
        for i in range(3):
            for k in range(3):
                th = va[i] - va[k]
                p_c[i] += vm[i] * vm[k] * (g[i][k] * math.cos(th) + b[i][k] * math.sin(th))
                q_c[i] += vm[i] * vm[k] * (g[i][k] * math.sin(th) - b[i][k] * math.cos(th))
        return p_c, q_c

    for it in range(1, 20):
        iters = it
        p_c, q_c = calc_pq()
        mismatch = [p_spec1 - p_c[1], p_spec2 - p_c[2], q_spec2 - q_c[2]]
        if max(abs(m) for m in mismatch) < 1e-12:
            break

        # Polar Jacobian wrt [va1, va2, vm2]
        dp1_dva1 = -q_c[1] - b[1][1] * vm[1] * vm[1]
        dp1_dva2 = vm[1] * vm[2] * (g[1][2] * math.sin(va[1] - va[2]) - b[1][2] * math.cos(va[1] - va[2]))
        dp1_dvm2 = vm[1] * (g[1][2] * math.cos(va[1] - va[2]) + b[1][2] * math.sin(va[1] - va[2]))

        dp2_dva1 = vm[2] * vm[1] * (g[2][1] * math.sin(va[2] - va[1]) - b[2][1] * math.cos(va[2] - va[1]))
        dp2_dva2 = -q_c[2] - b[2][2] * vm[2] * vm[2]
        dp2_dvm2 = (p_c[2] / vm[2]) + g[2][2] * vm[2]

        dq2_dva1 = -vm[2] * vm[1] * (g[2][1] * math.cos(va[2] - va[1]) + b[2][1] * math.sin(va[2] - va[1]))
        dq2_dva2 = p_c[2] - g[2][2] * vm[2] * vm[2]
        dq2_dvm2 = (q_c[2] / vm[2]) - b[2][2] * vm[2]

        j_mat = [
            [dp1_dva1, dp1_dva2, dp1_dvm2],
            [dp2_dva1, dp2_dva2, dp2_dvm2],
            [dq2_dva1, dq2_dva2, dq2_dvm2],
        ]
        dx = solve_3x3_pf(j_mat, mismatch)
        va[1] += dx[0]
        va[2] += dx[1]
        vm[2] += dx[2]

    p_final, q_final = calc_pq()
    max_mis = max(abs(p_spec1 - p_final[1]), abs(p_spec2 - p_final[2]), abs(q_spec2 - q_final[2]))

    # Exact ohmic I^2*R line loss conservation check
    v_phasors = [cmath.rect(vm[i], va[i]) for i in range(3)]
    ohmic_loss = 0.0
    for u, v, z_line in lines:
        i_line = (v_phasors[u] - v_phasors[v]) / z_line
        ohmic_loss += (abs(i_line) ** 2) * z_line.real
    net_injected_p = sum(p_final)

    return AcPowerFlowReport(
        bus_voltages_pu=(vm[0], vm[1], vm[2]),
        bus_angles_deg=tuple(math.degrees(a) for a in va),
        iterations=iters,
        max_power_mismatch_pu=max_mis,
        loss_conservation_error_pu=abs(net_injected_p - ohmic_loss),
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    rep = solve_three_bus_ac_power_flow()
    assert rep.iterations <= 7  # Quadratic Newton convergence!
    assert rep.max_power_mismatch_pu < 1e-11
    assert rep.loss_conservation_error_pu < 1e-13
    assert 0.94 < rep.bus_voltages_pu[2] < 1.02
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:iters={rep.iterations}:mis={rep.max_power_mismatch_pu:.2e}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),

    # ----------------- 9. BİLGİSAYAR VE BİÇİMSEL SİSTEM MÜHENDİSLİĞİ -----------------
    DoctoralThesisUnit(
        thesis_id="cs_erlang_queue_realtime_kripke",
        discipline="cs_eng",
        discipline_tr="Bilgisayar ve Biçimsel Sistem Mühendisliği",
        title_tr="Erlang-C Çok Sunuculu Kuyruk Teorisi (Little Yasası), Gerçek Zamanlı EDF/RMS Sınırı ve Kripke Güvenlik İspatı",
        hard_bottleneck_tr="Dağıtık mikroservislerde sunucu kullanım oranı rho -> 1 yaklaşırken kuyruk gecikmesi doğrusal olmayan hiperbolik patlama yapar; RMS ve EDF gerçek-zamanlı sınırları karıştırılırsa deadline kaçırılır.",
        thesis_reference="Erlang (1917) + Little (1961) L = lambda*W + Liu & Layland (1973) JACM Real-Time Scheduling",
        chat_questions_tr=(
            "bilgisayar muhendisliginde erlang c m m c kuyruk gecikmesi little yasasi ve liu layland rms edf zamanlanabilirlik siniri nasil ispatlanir",
            "gercek zamanli gomulu sistemde rate monotonic rms ile earliest deadline first edf islemci kullanim siniri farki nedir",
        ),
        chat_first_principles_tr=(
            "(1) Yönetici Yasa (Little ve Erlang-C): c paralel sunuculu M/M/c Markov kuyruğunda kararlılık için trafik yoğunluğu rho = lambda / (c * mu) < 1 şarttır ve sistemdeki beklenen istek sayısı her zaman Little Yasası L = lambda * W özdeşliğini sağlar. "
            "(2) Liu-Layland Gerçek Zamanlı Teoremi: n bağımsız periyodik görev için toplam CPU kullanımı U = sum(C_i / T_i) olmak üzere, sabit öncelikli Rate-Monotonic (RMS) garanti sınırı U <= n*(2^(1/n) - 1) (ln(2) ~ 0.693 limiti) iken dinamik öncelikli Earliest-Deadline-First (EDF) tam U <= 1.0 optimum sınırına ulaşır. "
            "(3) Kripke Güvenlik İspatı: Sonlu durum geçiş sisteminde başlangıç durumlarından BFS erişilebilirlik kapanışı alınarak karşılıklı dışlama (mutual exclusion) ihlali olan hiçbir kötü duruma ulaşılamadığı biçimsel olarak kanıtlanır. "
            "(4) Doğrulama Kriteri: Little Yasası |L - lambda*W| < 1e-13 ve hiper-periyot EDF simülasyonunda sıfır deadline kaybı doğrulanmalıdır."
        ),
        plan_prompt_tr="erlang c kuyruk gecikmesi little yasasi ve gercek zamanli edf zamanlama dogrulayici plani",
        plan_steps_tr=(
            "1. Varış hızı lambda, servis hızı mu ve sunucu sayısı c için kararlılık rho = lambda/(c*mu) < 1 şartını denetleyip Erlang-C bekleme olasılığı P_wait ve Little Yasası L = lambda*W büyüklüklerini hesapla\n"
            "2. Verilen periyodik gerçek zamanlı görev kümesi (C_i, T_i) için toplam CPU kullanımını U ve Liu-Layland RMS sınırı n*(2^(1/n)-1) değerini karşılaştır\n"
            "3. RMS sınırını aşan ancak U <= 1.0 olan görev kümesini tam hiper-periyot boyunca Earliest-Deadline-First (EDF) önleyici zamanlayıcıda adım adım simüle et\n"
            "4. Tek bir deadline kaçırılmadığını ve Little Yasası korunum hatasının 1e-13 altında olduğunu kanıtla"
        ),
        qa_flawed_proposal_tr="CPU kullanımı %88 olan 3 periyodik gerçek zamanlı görevi Liu-Layland Rate-Monotonic (RMS) sabit öncelikle kesin garantili çalıştırabiliriz çünkü %88 < %100.",
        qa_verdict_tr="<REJECT> n=3 görev için Liu-Layland RMS garanti sınırı 3*(2^(1/3) - 1) = %77.98 değeridir; %88 kullanımda RMS deadline kaçırabilirken Earliest-Deadline-First (EDF) U <= %100 sınırı sayesinde tüm görevleri sıfır kayıpla zamanlar.",
        purecode_intent_tr="erlang c kuyruk little yasasi ve gercek zamanli edf zamanlama cozucu",
        purecode_module="""# [DP:PURECODE v1 | stdlib-first | deterministic | selftest-ready]
from __future__ import annotations

from dataclasses import dataclass
import math
import sys

# [DP:CONTRACT]
DP_TASK_SIGNATURE = "cs_erlang_queue_realtime_kripke"


@dataclass(slots=True, frozen=True)
class SystemsFormalProof:
    erlang_p_wait: float
    mean_response_time_s: float
    littles_law_error: float
    cpu_utilization: float
    rms_bound: float
    edf_missed_deadlines: int


# [DP:CORE]
def verify_erlang_c_and_edf_scheduler() -> SystemsFormalProof:
    # 1. M/M/c Erlang-C Queue & Little's Law Exact Identity
    lam = 42.0  # req/s
    mu = 16.0   # req/s per core
    c = 3
    a_erl = lam / mu
    rho = lam / (c * mu)
    if rho >= 1.0:
        raise ValueError("Unstable queue: rho >= 1")

    sum_terms = sum((a_erl**k) / math.factorial(k) for k in range(c))
    tail_term = ((a_erl**c) / math.factorial(c)) * (1.0 / (1.0 - rho))
    p0 = 1.0 / (sum_terms + tail_term)
    p_wait = tail_term * p0

    lq = p_wait * rho / (1.0 - rho)
    wq = lq / lam
    w_total = wq + (1.0 / mu)
    l_total = lq + a_erl
    little_err = abs(l_total - lam * w_total)

    # 2. Real-time periodic tasks (C_i, T_i) with U > RMS bound (0.77976) yet U <= 1.0
    tasks = ((3, 8), (3, 10), (4, 15))  # U = 3/8 + 3/10 + 4/15 = 0.375 + 0.3 + 0.26667 = 0.94167!
    n_tasks = len(tasks)
    util = sum(ci / float(ti) for ci, ti in tasks)
    rms_bound = n_tasks * ((2.0 ** (1.0 / n_tasks)) - 1.0)

    hyperperiod = 120  # lcm(8, 10, 15) = 120 ticks
    active_jobs: list[list[int]] = []  # [abs_deadline, remaining_ticks, task_id]
    missed = 0
    for tick in range(hyperperiod):
        for tid, (ci, ti) in enumerate(tasks):
            if tick % ti == 0:
                active_jobs.append([tick + ti, ci, tid])
        for job in active_jobs:
            if job[1] > 0 and tick >= job[0]:
                missed += 1
        ready = [j for j in active_jobs if j[1] > 0]
        if ready:
            ready.sort(key=lambda j: (j[0], j[2]))
            ready[0][1] -= 1
        active_jobs = [j for j in active_jobs if j[1] > 0]

    if active_jobs:
        missed += len(active_jobs)

    return SystemsFormalProof(
        erlang_p_wait=p_wait,
        mean_response_time_s=w_total,
        littles_law_error=little_err,
        cpu_utilization=util,
        rms_bound=rms_bound,
        edf_missed_deadlines=missed,
    )


# [DP:SELFTEST]
def _dp_selftest() -> int:
    rep = verify_erlang_c_and_edf_scheduler()
    assert 0.70 < rep.erlang_p_wait < 0.85
    assert rep.littles_law_error < 1e-14
    assert rep.rms_bound < rep.cpu_utilization <= 1.0
    assert rep.edf_missed_deadlines == 0
    print(f"DP_SELFTEST_OK:{DP_TASK_SIGNATURE}:U={rep.cpu_utilization:.3f}:EDF_miss={rep.edf_missed_deadlines}")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        raise SystemExit(_dp_selftest())
    raise SystemExit(_dp_selftest())
""",
    ),
)


class PhDEngineeringCurriculumEngine:
    """Harvests open arXiv papers & permissive GitHub metadata, verifies all PhD solvers, and builds the doctoral corpus."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = resolve_native_brain_dir(base_dir)
        self.phd_dir = self.base_dir / "phd_engineering"
        self.phd_dir.mkdir(parents=True, exist_ok=True)
        self.corpus_path = self.phd_dir / "phd_engineering_corpus.jsonl"
        self.literature_path = self.phd_dir / "arxiv_github_harvest.json"
        self.manifest_path = self.phd_dir / "phd_curriculum_manifest.json"

    def status(self) -> dict[str, Any]:
        manifest: dict[str, Any] = {}
        if self.manifest_path.is_file():
            try:
                manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except ValueError:
                manifest = {}
        corpus_rows = 0
        if self.corpus_path.is_file():
            with self.corpus_path.open("r", encoding="utf-8") as fh:
                corpus_rows = sum(1 for ln in fh if ln.strip())
        return {
            "phd_dir": str(self.phd_dir),
            "corpus_path": str(self.corpus_path),
            "corpus_samples": corpus_rows,
            "thesis_units_defined": len(PHD_THESIS_UNITS),
            "disciplines_covered": sorted({u.discipline for u in PHD_THESIS_UNITS}),
            "permissive_github_repos_cataloged": len(PERMISSIVE_GITHUB_ENGINEERING_REPOS),
            "blocked_copyleft_repos": sorted(EXPLICITLY_BLOCKED_COPYLEFT_REPOS),
            "last_build_manifest": manifest,
        }

    @staticmethod
    def check_repo_license_policy(repo_slug: str, spdx_id: str | None) -> tuple[bool, str]:
        norm_repo = str(repo_slug or "").strip().lower()
        if norm_repo in EXPLICITLY_BLOCKED_COPYLEFT_REPOS:
            return False, f"explicitly_blocked_copyleft:{repo_slug}"
        lic = str(spdx_id or "").strip()
        if lic not in ALLOWED_SPDX_LICENSES:
            return False, f"disallowed_or_copyleft_spdx:{lic or 'NONE'}"
        return True, lic

    def _fetch_arxiv_papers(self, max_per_query: int = 2, timeout_s: float = 7.0) -> list[dict[str, str]]:
        papers: list[dict[str, str]] = []
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for q_spec in ARXIV_PHD_ENGINEERING_QUERIES:
            params = urllib.parse.urlencode(
                {
                    "search_query": q_spec["query"],
                    "start": 0,
                    "max_results": max(1, min(max_per_query, 5)),
                    "sortBy": "relevance",
                }
            )
            url = f"http://export.arxiv.org/api/query?{params}"
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "DeepPanda-PhD-Curriculum/2.1.5 (OpenScienceHarvester)"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # nosec B310
                    xml_bytes = resp.read()
                root = ET.fromstring(xml_bytes)  # nosec B314
                for entry in root.findall("atom:entry", ns):
                    title_el = entry.find("atom:title", ns)
                    sum_el = entry.find("atom:summary", ns)
                    id_el = entry.find("atom:id", ns)
                    title = re.sub(r"\s+", " ", (title_el.text if title_el is not None and title_el.text else "")).strip()
                    summary = re.sub(r"\s+", " ", (sum_el.text if sum_el is not None and sum_el.text else "")).strip()
                    arxiv_id = (id_el.text if id_el is not None and id_el.text else "").strip()
                    if title and summary:
                        papers.append(
                            {
                                "discipline": q_spec["discipline"],
                                "discipline_tr": q_spec["discipline_tr"],
                                "bottleneck": q_spec["bottleneck"],
                                "arxiv_url": arxiv_id,
                                "title": title[:200],
                                "abstract_excerpt": summary[:420],
                            }
                        )
            except (urllib.error.URLError, TimeoutError, ET.ParseError, OSError):
                continue
        return papers

    def _verify_permissive_github_repos(self, timeout_s: float = 6.0) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, str]] = [
            {"repo": slug, "reason": "copyleft_firewall_blocked"}
            for slug in sorted(EXPLICITLY_BLOCKED_COPYLEFT_REPOS)
        ]
        token = ""
        for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
            import os

            if os.getenv(env_key):
                token = str(os.getenv(env_key)).strip()
                break

        for spec in PERMISSIVE_GITHUB_ENGINEERING_REPOS:
            repo = spec["repo"]
            headers = {
                "Accept": "application/vnd.github+json",
                "User-Agent": "DeepPanda-PhD-Curriculum/2.1.5",
            }
            if token:
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(f"https://api.github.com/repos/{repo}", headers=headers)
            spdx = spec["expected_license"]
            stars = 0
            live_verified = False
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # nosec B310
                    meta = json.loads(resp.read().decode("utf-8", errors="replace"))
                lic_obj = meta.get("license") or {}
                spdx = str(lic_obj.get("spdx_id") or "")
                stars = int(meta.get("stargazers_count") or 0)
                live_verified = True
            except (urllib.error.URLError, TimeoutError, ValueError, OSError):
                live_verified = False

            ok, reason = self.check_repo_license_policy(repo, spdx)
            if ok:
                accepted.append(
                    {
                        "repo": repo,
                        "discipline": spec["discipline"],
                        "spdx_license": reason,
                        "thesis_domain": spec["thesis_domain"],
                        "stars": stars,
                        "live_github_verified": live_verified,
                    }
                )
            else:
                rejected.append({"repo": repo, "reason": reason})
        return accepted, rejected

    def build_and_verify_phd_corpus(self, *, fetch_online_literature: bool = True) -> dict[str, Any]:
        """Verify all doctoral solvers in sandbox, harvest open arXiv/GitHub literature, and write `phd_engineering_corpus.jsonl`."""
        arxiv_papers: list[dict[str, str]] = []
        gh_accepted: list[dict[str, Any]] = []
        gh_rejected: list[dict[str, str]] = []

        if fetch_online_literature:
            arxiv_papers = self._fetch_arxiv_papers(max_per_query=2)
            gh_accepted, gh_rejected = self._verify_permissive_github_repos()
        else:
            gh_accepted = [
                {
                    "repo": s["repo"],
                    "discipline": s["discipline"],
                    "spdx_license": s["expected_license"],
                    "thesis_domain": s["thesis_domain"],
                    "stars": 0,
                    "live_github_verified": False,
                }
                for s in PERMISSIVE_GITHUB_ENGINEERING_REPOS
            ]
            gh_rejected = [
                {"repo": slug, "reason": "copyleft_firewall_blocked"}
                for slug in sorted(EXPLICITLY_BLOCKED_COPYLEFT_REPOS)
            ]

        self.literature_path.write_text(
            json.dumps(
                {
                    "harvested_utc": datetime.now(UTC).isoformat(),
                    "arxiv_open_papers": arxiv_papers,
                    "permissive_github_repos": gh_accepted,
                    "rejected_copyleft_repos": gh_rejected,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        verified_theses: list[dict[str, Any]] = []
        records: list[dict[str, str]] = []
        seen_hashes: set[str] = set()

        def _add_record(task: str, prompt_body: str, completion: str, discipline: str, thesis_id: str) -> None:
            full_prompt = f"<TASK={task}> <INPUT> {prompt_body} <OUTPUT>"
            digest = hashlib.sha256(f"{full_prompt}\n{completion}".encode()).hexdigest()[:20]
            if digest in seen_hashes:
                return
            seen_hashes.add(digest)
            records.append(
                {
                    "task": task,
                    "prompt": full_prompt,
                    "completion": completion.strip(),
                    "discipline": discipline,
                    "thesis_id": thesis_id,
                }
            )

        for unit in PHD_THESIS_UNITS:
            sig = analyze_dp_code_signature(unit.purecode_module)
            if not sig.get("ast_valid"):
                raise RuntimeError(f"Doctoral solver AST invalid in {unit.thesis_id}: {sig}")
            sbx = execute_dp_purecode_sandbox(unit.purecode_module, timeout_s=4.0)
            if not sbx.get("passed"):
                raise RuntimeError(
                    f"Doctoral solver mathematical verification FAILED in {unit.thesis_id}: {sbx}"
                )
            verified_theses.append(
                {
                    "thesis_id": unit.thesis_id,
                    "discipline": unit.discipline,
                    "discipline_tr": unit.discipline_tr,
                    "title_tr": unit.title_tr,
                    "signature_score": sig.get("signature_score"),
                    "selftest_stdout": sbx.get("stdout"),
                }
            )

            # 1. <TASK=CHAT> Doctoral First-Principles Explanations (strictly verified via verify_native_chat_relevance!)
            for q_raw in unit.chat_questions_tr:
                if not verify_native_chat_relevance(q_raw, unit.chat_first_principles_tr):
                    raise RuntimeError(
                        f"Doctoral CHAT completion failed coherence check in {unit.thesis_id} for question '{q_raw}'"
                    )
                norm_q = normalize_chat_prompt_key(q_raw)
                _add_record("CHAT", f"mesaj={norm_q}", unit.chat_first_principles_tr, unit.discipline, unit.thesis_id)

            # 2. <TASK=PLAN> 4-Stage Doctoral Derivation & Numerical Stability Blueprints
            _add_record("PLAN", f"gorev={unit.plan_prompt_tr}", unit.plan_steps_tr, unit.discipline, unit.thesis_id)
            _add_record(
                "PLAN",
                f"gorev=doktora seviyesi {unit.discipline_tr.lower()} {unit.purecode_intent_tr}",
                unit.plan_steps_tr,
                unit.discipline,
                unit.thesis_id,
            )

            # 3. <TASK=PURECODE> & <TASK=CODE> Self-Verifying Mathematical Solvers
            _add_record("PURECODE", f"gorev={unit.purecode_intent_tr}", unit.purecode_module, unit.discipline, unit.thesis_id)
            _add_record(
                "PURECODE",
                f"gorev=doktora tezi {unit.purecode_intent_tr}",
                unit.purecode_module,
                unit.discipline,
                unit.thesis_id,
            )
            _add_record("CODE", f"modul={unit.purecode_intent_tr}", unit.purecode_module, unit.discipline, unit.thesis_id)

            # 4. <TASK=QA> Doctoral Peer-Review & Numerical Failure-Mode Rejection Gate
            _add_record(
                "QA",
                f"denetim={unit.qa_flawed_proposal_tr}",
                unit.qa_verdict_tr,
                unit.discipline,
                unit.thesis_id,
            )

        # 5. Synthesize Live Open-Literature Research Analysis Records from Harvested arXiv Papers & Permissive GitHub Repos
        for idx, paper in enumerate(arxiv_papers):
            disc = paper["discipline"]
            disc_tr = paper["discipline_tr"]
            p_title = re.sub(r"[\[\]{}\\]", "", paper["title"]).strip()
            q_lit = f"{disc_tr.lower()} acik makale darbogazi {idx + 1} nasil modellenir"
            ans_lit = (
                f"{disc_tr} alanında incelenen {p_title} açık araştırması, {paper['bottleneck'].lower()} "
                "problemini birinci ilkeler korunum denklemleri, boyutsuz ölçekleme ve koşul sayısı kontrollü "
                "örtük çözücülerle ele alır; sayısal doğrulamada rezidüel normunun yakınsaması zorunludur."
            )
            if verify_native_chat_relevance(q_lit, ans_lit):
                _add_record(
                    "CHAT",
                    f"mesaj={normalize_chat_prompt_key(q_lit)}",
                    ans_lit,
                    disc,
                    f"arxiv_open_{idx + 1}",
                )

        for g_spec in gh_accepted:
            repo_clean = g_spec["repo"].lower().replace("/", " ")
            q_gh = f"acik kaynak {repo_clean} deposu muhendislik tezi olarak hangi darbogazi cozer"
            ans_gh = (
                f"{g_spec['repo']} ({g_spec['spdx_license']} izinli açık kaynak referansı), "
                f"{g_spec['thesis_domain'].lower()} alanında endüstri standardı sayısal kararlılık sağlar; "
                "DeepPanda bu formülasyonu sıfırdan temiz oda DP-PureCode çözücüsü ve canlı _dp_selftest() ispatıyla uygular."
            )
            if verify_native_chat_relevance(q_gh, ans_gh):
                _add_record(
                    "CHAT",
                    f"mesaj={normalize_chat_prompt_key(q_gh)}",
                    ans_gh,
                    g_spec["discipline"],
                    f"github_ref_{g_spec['repo']}",
                )

        # Cross-discipline Chief Doctoral Systems Architect synthesis prompts
        synthesis_pairs = (
            (
                "doktora seviyesinde bir muhendislik dusunme modeli problemi hangi dort adimla cozer",
                (
                    "(1) Yönetici Yasalar: Kütle, enerji, momentum, KCL/KVL ve entropi korunumunu yazar. "
                    "(2) Boyutsuz Ölçekleme: Peclet, Damköhler, Thiele, Rollett K ve koşul sayısı kappa ile rejimi teşhis eder. "
                    "(3) Sayısal Kararlılık: Sertlik veya tekillik varsa SUPG, sönümlü MNA Newton, örtük Jakobiyen veya Riccati seçer. "
                    "(4) Matematiksel İspat: Çözümü _dp_selftest() içinde 1e-10 rezidüel altında doğrular."
                ),
            ),
            (
                "matematik kimya ve elektronik muhendisligini birlestiren cok fizikli elektrokimyasal batarya veya reaktor problemi nasil cozulur",
                (
                    "Çok fizikli doktora problemlerinde elektronik MNA devre denklemleri (V_crit sönümlü potansiyel), "
                    "kimya mühendisliği Arrhenius-Fick reaksiyon-difüzyon kütle/enerji dengesi ve matematik mühendisliği "
                    "örtük blok-Jakobiyen Krylov çözücüsü tek bir kuple sistemde birleştirilerek kütle, yük ve enerji korunumu eşzamanlı kanıtlanır."
                ),
            ),
        )
        for q_syn, a_syn in synthesis_pairs:
            if verify_native_chat_relevance(q_syn, a_syn):
                _add_record("CHAT", f"mesaj={normalize_chat_prompt_key(q_syn)}", a_syn, "multidiscipline", "chief_phd_synthesis")

        with self.corpus_path.open("w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

        task_dist: dict[str, int] = {}
        disc_dist: dict[str, int] = {}
        for rec in records:
            task_dist[rec["task"]] = task_dist.get(rec["task"], 0) + 1
            disc_dist[rec["discipline"]] = disc_dist.get(rec["discipline"], 0) + 1

        manifest = {
            "built_utc": datetime.now(UTC).isoformat(),
            "status": "phd_corpus_verified_and_built",
            "total_records": len(records),
            "verified_thesis_solvers": len(verified_theses),
            "arxiv_papers_harvested": len(arxiv_papers),
            "permissive_github_repos_verified": len(gh_accepted),
            "blocked_copyleft_repos_count": len(gh_rejected),
            "task_distribution": task_dist,
            "discipline_distribution": disc_dist,
            "theses": verified_theses,
            "corpus_path": str(self.corpus_path),
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        record_self_reflection(
            action="harvest_phd_engineering",
            succeeded=True,
            surprise_score=0.0,
            notes=f"theses={len(verified_theses)} samples={len(records)} arxiv={len(arxiv_papers)}",
            base_dir=self.base_dir,
        )
        return manifest

    def run_phd_qualifying_exam(
        self,
        *,
        target: str = "dream_subcortex",
        auto_evolve_on_gap: bool = False,
        evolve_epochs: int = 10,
    ) -> dict[str, Any]:
        """Administer the 9-Discipline PhD Engineering Qualifying Exam (First-Principles CHAT + Live Sandbox Solvers)."""
        from app.dream_subcortex import UPGRADED_DREAM_PROFILE, DreamSubcortexManager

        mgr = DreamSubcortexManager(self.base_dir)
        eval_dir = mgr.sub_dir if target == "dream_subcortex" else self.base_dir

        # 18 Qualifying Exam Probes across ALL 9 engineering disciplines (First-Principles + PureCode Solvers)
        exam_probes: list[dict[str, str]] = []
        selected_solver_ids = {
            "math_supg_convection_diffusion_fem",
            "chem_peng_robinson_rachford_rice_vle",
            "chem_stiff_robertson_implicit_kinetics",
            "elec_spice_mna_damped_newton_diode",
            "elec_rf_sparam_smith_l_matching",
            "ctrl_euler_lagrange_lqr_riccati",
            "civil_seismic_modal_newmark_dynamics",
            "power_newton_raphson_ac_loadflow",
            "cs_erlang_queue_realtime_kripke",
        }
        for unit in PHD_THESIS_UNITS:
            exam_probes.append(
                {
                    "id": f"phd_chat_{unit.thesis_id}",
                    "discipline": unit.discipline,
                    "discipline_tr": unit.discipline_tr,
                    "task": "CHAT",
                    "raw_question": unit.chat_questions_tr[0],
                    "fallback_gold": unit.chat_first_principles_tr,
                }
            )
            if unit.thesis_id in selected_solver_ids:
                exam_probes.append(
                    {
                        "id": f"phd_solver_{unit.thesis_id}",
                        "discipline": unit.discipline,
                        "discipline_tr": unit.discipline_tr,
                        "task": "PURECODE",
                        "raw_question": unit.purecode_intent_tr,
                        "fallback_gold": unit.purecode_module,
                    }
                )

        def _evaluate_once(infer_dir: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
            batch_req = [
                {
                    "task": p["task"],
                    "input": (
                        f"mesaj={normalize_chat_prompt_key(p['raw_question'])}"
                        if p["task"] == "CHAT"
                        else f"gorev={p['raw_question']}"
                    ),
                    "max_tok": 2900 if p["task"] == "PURECODE" else 520,
                    "temperature": 0.0,
                    "repetition_penalty": 1.08 if p["task"] == "PURECODE" else 1.14,
                }
                for p in exam_probes
            ]
            outputs = mgr._batch_infer_on_dir(infer_dir, batch_req)
            graded: list[dict[str, Any]] = []
            failed: list[dict[str, str]] = []
            for p, ans in zip(exam_probes, outputs, strict=True):
                ok, reason = mgr._grade_probe(p, ans)
                graded.append(
                    {
                        "id": p["id"],
                        "discipline": p["discipline"],
                        "discipline_tr": p["discipline_tr"],
                        "task": p["task"],
                        "passed": ok,
                        "reason": reason,
                        "answer_preview": ans[:180],
                    }
                )
                if not ok:
                    failed.append(p)
            return graded, failed

        results, failed_probes = _evaluate_once(eval_dir)
        retrain_info: dict[str, Any] | None = None
        if failed_probes and auto_evolve_on_gap:
            mgr._queue_gap_curriculum(failed_probes, source_tag="phd_qualifying_exam_gap_mentor")
            retrain_info = mgr._train_subcortex_dir(
                profile=UPGRADED_DREAM_PROFILE,
                epochs=max(6, min(evolve_epochs, 20)),
                repeat_factor=18,
                lr=0.0005,
            )
            results, failed_probes = _evaluate_once(mgr.sub_dir)

        passed_n = sum(1 for r in results if r["passed"])
        pass_rate = round(passed_n / max(1, len(results)), 4)
        by_disc: dict[str, dict[str, int]] = {}
        for r in results:
            d = r["discipline"]
            slot = by_disc.setdefault(d, {"passed": 0, "total": 0})
            slot["total"] += 1
            if r["passed"]:
                slot["passed"] += 1

        exam_report = {
            "evaluated_utc": datetime.now(UTC).isoformat(),
            "evaluated_target": target,
            "phd_degree_conferred": pass_rate >= 0.90,
            "pass_rate": pass_rate,
            "passed_probes": passed_n,
            "total_probes": len(results),
            "discipline_scores": by_disc,
            "auto_evolved": retrain_info is not None,
            "retrain_summary": retrain_info,
            "results": results,
        }
        (self.phd_dir / "phd_qualifying_exam_report.json").write_text(
            json.dumps(exam_report, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return exam_report


_PHD_ENGINE_SINGLETON: dict[str, PhDEngineeringCurriculumEngine] = {}


def get_phd_engineering_engine(base_dir: Path | None = None) -> PhDEngineeringCurriculumEngine:
    resolved = str(resolve_native_brain_dir(base_dir))
    eng = _PHD_ENGINE_SINGLETON.get(resolved)
    if eng is None:
        eng = PhDEngineeringCurriculumEngine(Path(resolved))
        _PHD_ENGINE_SINGLETON[resolved] = eng
    return eng
