# Doktora Seviyesi Mühendislik Düşünme Modeli Atlası (`PhD Engineering Thinking Atlas`)

Bu doküman, DeepPanda Sovereign Brain (`506.01M` Ana Çekirdek + `22.72M` `DreamSubcortex`) için Matematik, Kimya, Elektronik ve tüm kardeş mühendislik disiplinlerindeki en zor doktora problemlerini, açık makale kaynaklarını (`arXiv` / `NIST`), telif-temiz (`MIT` / `BSD-3` / `Apache-2.0`) GitHub çözücü referanslarını ve tez seviyesinde birinci-ilkeler (`First-Principles`) doğrulama kriterlerini tanımlar.

## 1. Dört Aşamalı Doktora Düşünme Zinciri (`<ENG_THOUGHT>`)
1. **[YÖNETİCİ YASALAR & KABULLER]**: Kütle, enerji, momentum, yük (KCL/KVL) ve entropi korunum yasaları.
2. **[BOYUTSAL & ÖLÇEK ANALİZİ]**: Buckingham-Pi boyutsuz grupları (`Pe`, `Da`, `Thiele`, `Rollett K`, `Condition Number kappa`).
3. **[TEZ FORMÜLASYONU & SAYISAL KARARLILIK]**: Stiffness analizi, SUPG Petrov-Galerkin, Peng-Robinson + Rachford-Rice, Colon-Nagel sönümlü MNA Newton-Raphson, Riccati/Lyapunov kararlılığı.
4. **[KANITLANMIŞ ÇÖZÜCÜ & ARTIK DOĞRULAMASI]**: `_dp_selftest()` yalıtılmış kafesinde `||r|| < 1e-9` matematiksel rezidüel kanıtı.

## 2. 9 Mühendislik Anabilim Dalı ve İzinli (`MIT` / `BSD` / `Apache-2.0`) Referanslar
- **Matematik Mühendisliği**: SUPG Galerkin FEM (`Pe >> 1`), Ön-koşullu Eşlenik Gradyan (PCG), KKT Primal-Dual Optimizasyon, Itô SDE & Joseph-form Kalman Filtresi (`scipy/scipy` BSD-3, `sympy/sympy` BSD-3, `cvxpy/cvxpy` Apache-2.0, `arXiv:math.NA`, `arXiv:math.OC`).
- **Kimya Mühendisliği**: Peng-Robinson Kübik EoS + Fugasite + Rachford-Rice VLE Flash, Aşırı Sert (Stiff) Kimyasal Kinetik Örtük Jakobiyen Newton-Raphson, Ekzotermik CSTR Çatallanma & Semenov Termal Kaçak, Küresel Thiele Modülü Gözenekli Katalizör Difüzyonu (`Cantera/cantera` BSD-3, `CoolProp/CoolProp` MIT, `CalebBell/thermo` MIT, `arXiv:physics.chem-ph`).
- **Elektronik Mühendisliği**: Nagel SPICE2 Tezi Modified Nodal Analysis (MNA) + `V_crit` Sönümlü Diyot/BJT Newton-Raphson (`ahkab` GPLv2 ve `PySpice` GPLv3 kesinlikle hariç!), RF 2-Kapılı S-Parametreleri Rollett `K` Kararlılığı & Smith Abağı Çift L-Ağı Empedans Uydurma (`scikit-rf/scikit-rf` BSD-3), Çok Kutuplu Op-Amp/PLL Faz Marjı Lead-Lag Kompanzasyonu, Middlebrook-Cuk Buck/Boost Durum-Uzayı Ortalaması (`arXiv:eess.SP`, `arXiv:eess.SY`).
- **Makine & Termodinamik Mühendisliği**: 3B Cauchy Asal Gerilmeler + von Mises Akma + Euler Burkulma + epsilon-NTU Isı Değiştirici.
- **Kontrol, Mekatronik & Robotik Mühendisliği**: Euler-Lagrange Ters Dinamik (`dM/dt - 2C` pasiflik) + Ayrık LQR Riccati & Lyapunov Kararlılık İspatı (`python-control/python-control` BSD-3, `arXiv:cs.RO`).
- **İnşaat & Yapı Dinamiği Mühendisliği**: Çok Katlı Sismik Özdeğer (`(K - w^2 M)phi = 0`), %100 Etkin Modal Kütle İspatı & Newmark-beta İntegrasyonu (`arXiv:cs.CE`).
- **Malzeme & Metalurji Mühendisliği**: Arrhenius-Fick 2. Yasa Karbürizasyon Difüzyonu, Avrami Faz Kinetiği & Griffith/Irwin `K_IC` Kırılma Mekaniği (`pymatgen` MIT, `arXiv:cond-mat.mtrl-sci`).
- **Elektrik Güç Sistemleri Mühendisliği**: Çok Baralı Polar Jakobiyen Newton-Raphson AC Güç Akışı (`||dP, dQ|| < 1e-10 p.u.`, `PyPSA/PyPSA` MIT, `pandapower` BSD-3).
- **Bilgisayar & Biçimsel Sistem Mühendisliği**: Kripke Durum-Uzayı Güvenlik İspatı, Erlang-C / Little Yasası Kuyruk Teorisi & Gerçek Zamanlı EDF/RMS Zamanlanabilirlik (`Z3Prover/z3` MIT, `arXiv:cs.LO`).
