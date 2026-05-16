# Waka Pay — AI-Powered Ghost Worker Detection

> **Squad Hackathon 3.0 · Challenge 01: "Proof of Life"**
> An AI verification engine that eliminates ghost workers by combining computer vision, IoT hardware, and Squad API-gated payroll disbursement.

> **Built on [Horilla HRMS](https://github.com/horilla-opensource/horilla)** — a production-grade, LGPL-3.0 open-source HR platform (Django 4.2, 50k+ lines). Waka Pay adds a purpose-built `ghost_detector` Django app and Squad API integration layer on top of Horilla's employee, attendance, and payroll modules — zero modifications to Horilla's core Python modules.

---

## Live Demo

**Hosted on Railway:** `https://wakapay-production.up.railway.app`

Login credentials: `admin` / `admin`

> The live demo runs in sandbox mode — Squad sandbox API is used, no real money moves.

---

## The Problem

Ghost workers — fictitious or inactive employees collecting real salaries — cost governments and corporations billions of naira annually. Traditional HR systems rely on paperwork and manual checks that are trivially forged. **There is no automated, real-time system that ties physical presence to payroll**.

## Our Solution

Waka Pay uses a three-layer verification pipeline:

1. **Computer Vision (AI)** — An ESP32-P4 camera device captures the worker's face at clock-in. The backend runs 128-dimensional face embedding comparison (face_recognition / DeepFace) against the enrolled photo to produce a face match score.
2. **Identity Validation (Squad API)** — Each worker is onboarded with their NIN and bank account, and a Squad virtual account is created automatically. Only workers with verified accounts can receive payroll.
3. **Payroll Gate** — A weighted trust score is calculated in real time. Workers below the threshold have their salary blocked and HR is alerted. Confirmed ghost payments can be reversed via Squad's refund API.

---

## Architecture

```
ESP32-P4 Camera Device
    │  POST /api/ghost-detector/kiosk-checkin/
    │  { phone, mode: "production", image: "<base64 JPEG>" }
    ▼
┌─────────────────────────────────────────────────────┐
│              Waka Pay Backend (Django)               │
│                                                     │
│  FaceVerificationService                            │
│    face_recognition (dlib, 128D embeddings)         │
│    → fallback: DeepFace (Facenet model)             │
│    → face_match_score: 0.0 – 1.0                   │
│                                                     │
│  TrustScoreCalculator                               │
│    score = 0.70 × face_match + 0.30 × bvn_score    │
│    LOW (≥0.65) / MEDIUM / HIGH / GHOST              │
│                                                     │
│  Squad API Gate                                     │
│    score ≥ 0.65 → POST /payout/transfer ✅           │
│    score <  0.65 → PayrollDisbursement.status=blocked│
└─────────────────────────────────────────────────────┘
    │
    ▼
Squad Webhook → real-time reconciliation
    │
    ▼
Dashboard /ghost-detector/ — live risk feed
```

---

## IoT Hardware

| Component | Spec |
|-----------|------|
| MCU | ESP32-P4 + ESP32-C6 |
| Display | 4.3" 480×800 IPS capacitive touch |
| Camera | JC4880P443C-I-W-Y module |
| Connectivity | Wi-Fi (ESP32-C6) |
| Protocol | HTTPS POST to `/api/ghost-detector/kiosk-checkin/` with phone number + optional base64 JPEG |

The device captures a face → encodes as base64 → POSTs with the employee's phone number → receives a trust score verdict in JSON → displays result on the IPS touchscreen.

For demo mode (no face comparison): POST with `mode: "demo"` + phone number only.

---

## Squad API Integration

| Method | Endpoint | Purpose |
|--------|----------|---------|
| `POST` | `/virtual-account` | Create Squad virtual account at worker onboarding |
| `POST` | `/payout/account/lookup` | Verify bank account + get account holder name |
| `POST` | `/payout/transfer` | Payroll disbursement (trust score gated) |
| `GET`  | `/merchant/balance` | Merchant wallet balance check |
| `POST` | `/transaction/refund` | Reverse confirmed ghost worker payments |
| Webhook | `POST /api/ghost-detector/webhook/` | Real-time Squad payment event reconciliation |

**Transaction reference format:** `SBKA4KHTDJ_<REF>_<UUID>` (Squad merchant ID + unique identifier, underscore-separated as required by Squad docs).

**Why this is a meaningful integration:**
- Account lookup at `/payout/account/lookup` is called before every transfer — the verified account name is shown to HR during onboarding and used in the transfer payload.
- Payroll disbursement is **impossible without passing the AI trust gate** — the two systems are tightly coupled, not bolt-on.
- The refund API creates a full audit loop: detect ghost → block → refund → log.

---

## AI Technical Stack

### Face Verification
- **Primary:** `face_recognition` library (dlib, 128-dimensional ResNet embeddings)
  - `score = 1.0 - face_distance(enrolled_encoding, live_encoding)`
- **Fallback:** DeepFace with Facenet model (`DeepFace.verify(..., model_name="Facenet")`)
- **Demo mode:** Deterministic pseudo-score (labeled clearly) when no CV library installed

### Trust Score Formula
```
trust_score = 0.70 × face_match_score + 0.30 × bvn_score

where:
  face_match_score  = face recognition similarity (0.0 – 1.0)
  bvn_score         = 1.0 if Squad virtual account verified, else 0.0

Risk Levels:
  ≥ 0.65  →  LOW     →  Payroll APPROVED via Squad
  ≥ 0.45  →  MEDIUM  →  Flagged for manual HR review
  ≥ 0.25  →  HIGH    →  Payroll held, alert sent
  < 0.25  →  GHOST   →  Blocked + refund triggered
```

*Weights are tunable via `.env` (GHOST_TRUST_SCORE_THRESHOLD) — no code changes needed.*

---

## Key Features

### Smart Bank Onboarding
- Employee bank details form shows a dropdown of all 26 major Nigerian banks (name → NIP code mapping)
- When account number reaches 10 digits, the form auto-calls Squad's account lookup API and displays the verified account holder name live — no manual bank code entry needed

### Kiosk Check-In (Demo + Production)
- `POST /api/ghost-detector/kiosk-checkin/` accepts `phone` + `mode`
- `mode=demo` — instantly checks in the employee by phone number, records attendance, returns a demo AI score (no face capture needed)
- `mode=production` — real face comparison against enrolled photo
- Fuzzy phone matching: handles `08012345678` vs `+2348012345678` (matches on last 9 digits)

### Pay Contractor from Contracts List
- HR can click a green pay button on any contract row in Payroll → Contracts
- Triggers Squad `/payout/transfer` directly — no payslip generation needed
- Confirmation alert shows Squad transaction reference

---

## API Reference

| Method | Endpoint | Description | Auth |
|--------|----------|-------------|------|
| `POST` | `/api/ghost-detector/enroll/` | Register worker → Squad virtual account | JWT |
| `POST` | `/api/ghost-detector/verify/` | ESP32 face scan → AI trust score | JWT |
| `POST` | `/api/ghost-detector/kiosk-checkin/` | Kiosk / demo check-in by phone number | Open |
| `POST` | `/api/ghost-detector/account-lookup/` | Verify bank account via Squad | Session |
| `POST` | `/api/ghost-detector/disburse/` | Squad-gated payslip disbursement | JWT |
| `POST` | `/api/ghost-detector/disburse-payslip/` | Single payslip Squad transfer | Session |
| `POST` | `/api/ghost-detector/pay-contractor/` | Pay contractor(s) directly via Squad | Session |
| `POST` | `/api/ghost-detector/webhook/` | Squad payment event receiver | HMAC |
| `POST` | `/api/ghost-detector/refund/` | Reverse ghost worker payment | JWT |
| `GET`  | `/api/ghost-detector/wallet-balance/` | Squad merchant wallet balance | Session |
| `GET`  | `/api/ghost-detector/dashboard/` | JSON stats for live dashboard | JWT |
| `GET`  | `/ghost-detector/` | Live risk dashboard (HTML) | Session |
| `GET`  | `/api/swagger/` | Full Swagger API docs | Open |

### Kiosk Check-In — Demo Mode (no hardware needed)
```json
POST /api/ghost-detector/kiosk-checkin/
Content-Type: application/json

{
  "phone": "08012345678",
  "mode": "demo"
}
```

Response:
```json
{
  "employee": "John Doe",
  "checked_in": true,
  "attendance_recorded": true,
  "trust_score": 0.92,
  "risk_level": "LOW",
  "verdict": "VERIFIED",
  "mode": "demo"
}
```

### Pay Contractor
```json
POST /api/ghost-detector/pay-contractor/
Content-Type: application/json
X-CSRFToken: <token>

{ "contract_id": 3 }
```

Response:
```json
{
  "status": "success",
  "results": [{
    "contract_id": 3,
    "employee": "Jane Smith",
    "amount": 250000.0,
    "squad_ref": "SBKA4KHTDJ_CTR3_A1B2C3D4",
    "status": "success"
  }]
}
```

---

## Judge Setup Guide (5 minutes)

### Option A — Use the Live Demo (Recommended)

Visit `https://wakapay-production.up.railway.app` and log in with `admin` / `admin`. No setup needed.

### Option B — Run Locally

#### Prerequisites
- Python 3.9+, pip
- SQLite works out of the box — no database setup needed

#### 1. Clone and install
```bash
git clone https://github.com/YOUR_USERNAME/wakapay.git
cd wakapay
pip install -r requirements.txt
```
> `face_recognition` requires `cmake` + `dlib` which compiles from source (~5 min). If it fails, the system falls back to DeepFace → demo mode automatically.

#### 2. Configure environment
```bash
cp .env.dist .env
```
The defaults work for a local demo. Optionally add your Squad sandbox key:
```
SQUAD_SECRET_KEY=sandbox_sk_your_key_here
```

#### 3. Seed demo data and run
```bash
python manage.py migrate
python manage.py seed_demo_data
python manage.py runserver
```

#### 4. Demo flows

| Flow | Steps |
|------|-------|
| **Kiosk demo check-in** | `POST /api/ghost-detector/kiosk-checkin/` `{"phone": "08012345678", "mode": "demo"}` |
| **Employee onboarding** | `http://localhost:8000` → complete 4-step onboarding → bank dropdown auto-verifies account via Squad |
| **Payroll gate** | Payroll → Dashboard → "Disburse All Eligible" → Squad transfers to verified employees only |
| **Pay contractor** | Payroll → Contracts → click green card icon on any row |
| **Live risk dashboard** | `http://localhost:8000/ghost-detector/` |
| **Swagger API docs** | `http://localhost:8000/api/swagger/` |

### Environment Variables
```bash
# Required for Squad integration
SQUAD_SECRET_KEY=sandbox_sk_your_key_here

# Optional
SQUAD_BASE_URL=https://sandbox-api-d.squadco.com
GHOST_TRUST_SCORE_THRESHOLD=0.65
```

---

## Hosting

Deployed on [Railway.app](https://railway.app) using Docker.

To self-host:
1. Fork this repo
2. Create a new project on Railway → Deploy from GitHub
3. Set environment variables: `DEBUG=False`, `SECRET_KEY`, `ALLOWED_HOSTS`, `SQUAD_SECRET_KEY`
4. Add a `/data` volume mount for SQLite persistence
5. First build takes ~15 min (dlib C++ compilation)

---

## Ethical Considerations

| Concern | Our Approach |
|---------|-------------|
| Face data privacy | Face embeddings processed server-side only; raw images discarded after comparison; never sent to Squad |
| False positives | HR managers can manually override any block via `WorkerVerification.payroll_blocked` flag |
| Worker consent | NIN submission and face enrollment are explicit opt-in steps during onboarding |
| Transparency | Every decision logged in `GhostDetectionLog` with full audit trail including trust score breakdown |
| Bias | Threshold is tunable; system flags for human review at MEDIUM risk rather than auto-blocking |

---

## Project Structure

```
WakaPay/
├── ghost_detector/          ← Core ghost detection module
│   ├── models.py            ← WorkerVerification, GhostDetectionLog, PayrollDisbursement
│   ├── views.py             ← API views (verify, enroll, disburse, kiosk check-in, pay contractor, etc.)
│   ├── squad_client.py      ← Squad API facade + NIGERIAN_BANKS constant
│   ├── ai_services.py       ← FaceVerificationService + TrustScoreCalculator
│   ├── urls.py              ← API routes
│   ├── web_urls.py          ← Dashboard route
│   ├── signals.py           ← Auto-sync face photo on employee save
│   ├── management/
│   │   └── commands/
│   │       └── seed_demo_data.py  ← Demo shifts, departments, job positions
│   └── templates/           ← Live dashboard HTML
├── employee/                ← Employee management
├── attendance/              ← Attendance tracking
├── payroll/                 ← Payroll processing
├── facedetection/           ← Face enrollment (EmployeeFaceDetection model)
├── onboarding/              ← 4-step employee onboarding with smart bank dropdown
├── horilla_api/             ← REST API + Swagger docs
├── Dockerfile               ← Multi-stage Docker build (includes dlib build deps)
├── entrypoint.sh            ← Migrations + collectstatic + gunicorn
└── railway.toml             ← Railway deployment config
```

---

## The Four Pillars (Squad Hackathon 3.0)

| Pillar | Implementation |
|--------|---------------|
| **AI Automation** | Computer vision pipeline (face_recognition + DeepFace) auto-decides payroll approval |
| **Use of Data** | Trust score from real-time face match + identity verification + attendance history |
| **Squad APIs** | Virtual account creation, account lookup, payout transfer, wallet balance, webhook, refund — all functional |
| **Financial Innovation** | First HRMS where payroll disbursement is physically gated by biometric proof-of-life |

---

## License

Built on [Horilla HRMS](https://github.com/horilla-opensource/horilla) (LGPL-3.0).
Ghost Worker Detection module © 2026 Waka Pay Team.
