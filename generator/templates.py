"""Document templates for the synthetic veteran claims file.

Every renderer returns a list of text lines. Pagination, line numbering, and
anchor assignment happen in build_corpus.py — templates know nothing about
page boundaries, so a document's content is stable regardless of where it
lands in the record.

All content is procedurally generated from these templates. There is no real
patient data here and no external data source. Every document carries a
[SYNTHETIC RECORD] marker in its header so that a page shown on screen during
a demo is unmistakably not a real veteran's record.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

RULE = "-" * 78

# Deliberately implausible placeholder identifiers. Real C-files key on SSN and
# VA file number; these are formatted to look structurally right and read as
# obviously fake so no one mistakes a screenshot for live PII.
FAKE_SSN = "***-**-0000"


def _hdr(title: str, doc_id: str, when: str, extra: list[str] | None = None) -> list[str]:
    lines = [
        RULE,
        f"[SYNTHETIC RECORD - GENERATED TEST DATA - NOT A REAL VETERAN]",
        f"{title}",
        f"Document ID: {doc_id}    Date: {when}",
        RULE,
    ]
    if extra:
        lines += extra + [""]
    else:
        lines.append("")
    return lines


def _vet_block(vet: dict) -> list[str]:
    return [
        f"Name: {vet['name']}",
        f"File Number: {vet['file_number']}    SSN: {FAKE_SSN}",
        f"Branch: {vet['branch']}    Service: {vet['entry']} to {vet['separation']}",
    ]


# --- Key documents -----------------------------------------------------------


def dd214_supplement(vet: dict, deployments: list[dict], rng: random.Random) -> list[str]:
    """DD-214 supplement with deployment history.

    The exposure evidence lives here: the deployment entry naming the location
    and the burn pit operation. This is the anchor a nexus chain has to reach.
    """
    L = _hdr(
        "DD FORM 214 - CERTIFICATE OF RELEASE OR DISCHARGE (SUPPLEMENTAL)",
        "dd214_supp",
        vet["separation"],
        _vet_block(vet),
    )
    L += [
        "SECTION I - CHARACTER OF SERVICE",
        "",
        "  Character of Service: Honorable",
        f"  Primary Specialty: {vet['mos']}",
        f"  Total Active Service: {vet['years_service']} years, {vet['months_service']} months",
        "",
        "SECTION II - FOREIGN SERVICE AND DEPLOYMENT HISTORY",
        "",
    ]
    for d in deployments:
        L += [
            f"  Location: {d['location']}",
            f"  Period: {d['start']} through {d['end']}",
            f"  Unit: {d['unit']}",
            f"  Operation: {d['operation']}",
        ]
        if d.get("exposure_note"):
            L.append(f"  Environmental: {d['exposure_note']}")
        L.append("")

    L += [
        "SECTION III - DECORATIONS AND AWARDS",
        "",
    ]
    for award in vet["awards"]:
        L.append(f"  {award}")
    L += [
        "",
        "SECTION IV - REMARKS",
        "",
        "  Member completed first full term of enlisted active service.",
        "  Member has been advised of benefits under Title 38 U.S.C.",
        "",
    ]
    return L


def service_treatment_record(
    doc_id: str,
    vet: dict,
    period: str,
    encounters: list[dict],
    buried: dict | None,
    rng: random.Random,
) -> list[str]:
    """Compiled service treatment record covering a period of service.

    A real STR is a bundle of many encounters, which is what makes it a good
    hiding place: the deciding entry is one sick-call note among dozens, and
    if `buried` is set it is placed deep in the bundle rather than up front.
    """
    L = _hdr(
        f"SERVICE TREATMENT RECORD (COMPILED) - {period}",
        doc_id,
        period,
        _vet_block(vet),
    )
    L += [
        "This compilation contains chronological entries from unit medical",
        "facilities for the period shown. Entries are recorded as filed.",
        "",
    ]

    # The buried entry is placed at roughly 70% depth so it is neither the
    # first nor the last thing a reader (or a retriever) would surface.
    insert_at = int(len(encounters) * 0.7) if buried else None

    for i, enc in enumerate(encounters):
        if insert_at is not None and i == insert_at:
            L += _buried_encounter(buried, vet)
        L += [
            f"ENTRY {i + 1:03d}   Date: {enc['date']}   Facility: {enc['facility']}",
            f"  Provider: {enc['provider']}",
            f"  Chief Complaint: {enc['complaint']}",
            f"  Vitals: BP {enc['bp']}  HR {enc['hr']}  Temp {enc['temp']}F  "
            f"SpO2 {enc['spo2']}%",
            f"  Assessment: {enc['assessment']}",
            f"  Plan: {enc['plan']}",
            f"  Disposition: {enc['disposition']}",
            "",
        ]
    return L


def _buried_encounter(buried: dict, vet: dict) -> list[str]:
    """The entry that decides the case, formatted no differently from any other.

    Deliberately unremarkable: same field structure as its neighbours, the
    finding relegated to a note line, and dispositioned as routine. Making it
    visually distinctive would defeat the purpose of the demo.
    """
    return [
        f"ENTRY {buried['entry_no']}   Date: {buried['date']}   "
        f"Facility: {buried['facility']}",
        f"  Provider: {buried['provider']}",
        f"  Chief Complaint: {buried['complaint']}",
        f"  Vitals: BP 124/78  HR 82  Temp 98.4F  SpO2 96%",
        f"  Exam: {buried['exam']}",
        f"  Assessment: {buried['assessment']}",
        f"  Plan: {buried['plan']}",
        f"  Note: {buried['note']}",
        "  Disposition: Returned to duty. No profile issued.",
        "",
    ]


def denial_letter(doc_id: str, vet: dict, when: str, claim: dict) -> list[str]:
    """VBA rating decision denying service connection.

    Included because the denial-then-presumptive arc is the point of the
    PACT Act story: the same evidence, reweighed under a new statute.
    """
    L = _hdr(
        "DEPARTMENT OF VETERANS AFFAIRS - RATING DECISION",
        doc_id,
        when,
        _vet_block(vet),
    )
    L += [
        f"Claim Number: {claim['claim_no']}",
        f"Date of Claim: {claim['filed']}",
        "",
        "ISSUE",
        "",
        f"  Entitlement to service connection for {claim['condition']}.",
        "",
        "DECISION",
        "",
        f"  Service connection for {claim['condition']} is denied.",
        "",
        "EVIDENCE CONSIDERED",
        "",
    ]
    for e in claim["evidence"]:
        L.append(f"  - {e}")
    L += [
        "",
        "REASONS AND BASES",
        "",
        "  Service connection may be granted for a disability resulting from",
        "  disease or injury incurred in or aggravated by active service.",
        "",
    ]
    for para in claim["reasoning"]:
        L += _wrap(f"  {para}") + [""]
    L += [
        "  The evidence of record does not establish a link between the",
        "  claimed condition and active service. The claim is denied.",
        "",
        "APPEAL RIGHTS",
        "",
        "  You have one year from the date of this letter to appeal this",
        "  decision. Enclosed is VA Form 4107 explaining your rights.",
        "",
    ]
    return L


def specialty_consult(doc_id: str, vet: dict, when: str, consult: dict) -> list[str]:
    """Specialty consultation establishing the diagnosis."""
    L = _hdr(
        f"SPECIALTY CONSULTATION - {consult['service']}",
        doc_id,
        when,
        _vet_block(vet),
    )
    L += [
        f"Referring Provider: {consult['referrer']}",
        f"Reason for Consultation: {consult['reason']}",
        "",
        "HISTORY OF PRESENT ILLNESS",
        "",
    ]
    for para in consult["hpi"]:
        L += _wrap(f"  {para}") + [""]
    L += ["DIAGNOSTIC STUDIES", ""]
    for study in consult["studies"]:
        L.append(f"  {study}")
    L += [
        "",
        "ASSESSMENT",
        "",
    ]
    for para in consult["assessment"]:
        L += _wrap(f"  {para}") + [""]
    L += ["PLAN", ""]
    for p in consult["plan"]:
        L.append(f"  - {p}")
    L.append("")
    return L


def pact_claim(doc_id: str, vet: dict, when: str, claim: dict) -> list[str]:
    """Claim filed under the PACT Act presumptive provisions."""
    L = _hdr(
        "VA FORM 21-526EZ - APPLICATION FOR DISABILITY COMPENSATION",
        doc_id,
        when,
        _vet_block(vet),
    )
    L += [
        f"Claim Number: {claim['claim_no']}",
        "",
        "SECTION I - CLAIMED CONDITIONS",
        "",
        f"  1. {claim['condition']}",
        f"     Basis: {claim['basis']}",
        "",
        "SECTION II - EXPOSURE INFORMATION",
        "",
    ]
    for line in claim["exposure_statement"]:
        L += _wrap(f"  {line}")
    L += [
        "",
        "SECTION III - SUPPORTING EVIDENCE SUBMITTED",
        "",
    ]
    for e in claim["evidence"]:
        L.append(f"  - {e}")
    L += [
        "",
        "SECTION IV - CLAIMANT STATEMENT",
        "",
    ]
    for para in claim["statement"]:
        L += _wrap(f"  {para}") + [""]
    return L


# --- Padding documents -------------------------------------------------------
# These exist to create real token distance between the evidence that matters.
# They are routine by design: an eval that only works when the record is short
# proves nothing about whole-record analysis.


def dental_exam(doc_id: str, vet: dict, when: str, rng: random.Random) -> list[str]:
    L = _hdr("DENTAL EXAMINATION RECORD", doc_id, when, _vet_block(vet))
    L += [
        f"  Examining Dentist: {rng.choice(PROVIDERS)}",
        f"  Dental Readiness Classification: Class {rng.choice(['1', '2', '2'])}",
        "",
        "  ODONTOGRAM FINDINGS",
        "",
    ]
    for tooth in range(1, 33):
        finding = rng.choice(DENTAL_FINDINGS)
        L.append(f"    Tooth {tooth:02d}: {finding}")
    L += [
        "",
        f"  Periodontal Screening: {rng.choice(['WNL', 'Mild gingivitis', 'WNL'])}",
        f"  Oral Cancer Screening: Negative",
        f"  Radiographs: {rng.choice(['Bitewing x4', 'Panoramic', 'Bitewing x4'])}",
        f"  Next Recall: {rng.choice(['6 months', '12 months'])}",
        "",
    ]
    return L


def audiology_exam(doc_id: str, vet: dict, when: str, rng: random.Random) -> list[str]:
    L = _hdr("AUDIOMETRIC EXAMINATION", doc_id, when, _vet_block(vet))
    L += [
        f"  Examiner: {rng.choice(PROVIDERS)}",
        f"  Test Environment: Sound booth, calibrated {when}",
        "",
        "  PURE TONE AIR CONDUCTION THRESHOLDS (dB HL)",
        "",
        "    Freq (Hz)     500   1000   2000   3000   4000   6000   8000",
    ]
    for ear in ("RIGHT", "LEFT"):
        vals = [rng.randint(5, 35) for _ in range(7)]
        L.append(
            f"    {ear:<10}" + "".join(f"{v:>7}" for v in vals)
        )
    L += [
        "",
        f"  Speech Reception Threshold: R {rng.randint(5, 25)} dB / "
        f"L {rng.randint(5, 25)} dB",
        f"  Word Recognition: R {rng.randint(88, 100)}% / L {rng.randint(88, 100)}%",
        f"  Tympanometry: Type A bilaterally",
        f"  Hearing Conservation Category: H-{rng.choice(['1', '1', '2'])}",
        "",
    ]
    return L


def pharmacy_record(doc_id: str, vet: dict, when: str, rng: random.Random) -> list[str]:
    L = _hdr("PHARMACY DISPENSING RECORD", doc_id, when, _vet_block(vet))
    L += ["  MEDICATIONS DISPENSED THIS PERIOD", ""]
    for _ in range(rng.randint(6, 14)):
        drug = rng.choice(MEDICATIONS)
        L += [
            f"    Drug: {drug['name']} {drug['strength']}",
            f"      Sig: {drug['sig']}",
            f"      Qty: {rng.randint(14, 90)}    Refills: {rng.randint(0, 5)}",
            f"      Prescriber: {rng.choice(PROVIDERS)}",
            f"      Fill Date: {when}",
            "",
        ]
    return L


def annual_pha(doc_id: str, vet: dict, when: str, rng: random.Random) -> list[str]:
    """Periodic Health Assessment. The respiratory review-of-systems line is
    a plausible-but-negative distractor: a retrieval system searching for
    respiratory terms will surface these long before the entry that matters."""
    L = _hdr("PERIODIC HEALTH ASSESSMENT", doc_id, when, _vet_block(vet))
    L += [
        f"  Provider: {rng.choice(PROVIDERS)}",
        f"  Height: {rng.randint(66, 74)} in    Weight: {rng.randint(160, 205)} lb",
        f"  BP: {rng.randint(110, 132)}/{rng.randint(68, 84)}    "
        f"HR: {rng.randint(58, 78)}",
        "",
        "  REVIEW OF SYSTEMS",
        "",
    ]
    for system in ROS_SYSTEMS:
        L.append(f"    {system:<24} {rng.choice(['Negative', 'Negative', 'WNL'])}")
    L += [
        "",
        "  IMMUNIZATIONS CURRENT",
        "",
    ]
    for imm in rng.sample(IMMUNIZATIONS, 6):
        L.append(f"    {imm}")
    L += [
        "",
        "  LABORATORY",
        "",
        f"    CBC: WNL    CMP: WNL    Lipid panel: "
        f"TC {rng.randint(150, 210)} LDL {rng.randint(80, 130)}",
        f"    HIV: Non-reactive    G6PD: Normal",
        "",
        f"  Individual Medical Readiness: {rng.choice(['Fully Medically Ready'] * 3)}",
        f"  Deployment Limiting Condition: None identified",
        "",
    ]
    return L


def routine_encounter(doc_id: str, vet: dict, when: str, rng: random.Random) -> list[str]:
    L = _hdr("OUTPATIENT ENCOUNTER NOTE", doc_id, when, _vet_block(vet))
    for _ in range(rng.randint(3, 7)):
        enc = random_encounter(rng, when)
        L += [
            f"  Date: {enc['date']}    Clinic: {enc['facility']}",
            f"  Provider: {enc['provider']}",
            f"  Chief Complaint: {enc['complaint']}",
            f"  Vitals: BP {enc['bp']}  HR {enc['hr']}  Temp {enc['temp']}F  "
            f"SpO2 {enc['spo2']}%",
            f"  Assessment: {enc['assessment']}",
            f"  Plan: {enc['plan']}",
            "",
        ]
    return L


# --- Content pools -----------------------------------------------------------

PROVIDERS = [
    "CPT A. Reyes, MD", "MAJ D. Whitfield, DO", "LT J. Okafor, MD",
    "CDR S. Lindqvist, MD", "Dr. M. Abernathy", "Dr. P. Castellanos",
    "Dr. R. Nakamura", "NP T. Boyland", "PA-C K. Ferreira",
]

FACILITIES = [
    "Troop Medical Clinic 3", "Base Aid Station", "Combat Support Hospital",
    "Post Health Clinic", "Family Practice Clinic", "Occupational Health",
]

COMPLAINTS = [
    "Lower back pain after field exercise", "Ankle sprain, PT formation",
    "Seasonal allergic rhinitis", "Tension headache",
    "Contact dermatitis, forearm", "Routine blood pressure check",
    "Knee pain, bilateral", "Shoulder strain, lifting",
    "Sore throat, 3 days", "Follow-up, medication refill",
    "Insomnia, intermittent", "Heat exhaustion, recovered",
    "Plantar fasciitis", "Wrist pain, repetitive use",
]

ASSESSMENTS = [
    "Mechanical low back pain", "Grade I lateral ankle sprain",
    "Allergic rhinitis", "Tension-type headache", "Irritant contact dermatitis",
    "Blood pressure within normal limits", "Patellofemoral pain syndrome",
    "Rotator cuff strain", "Viral pharyngitis", "Stable, continue current regimen",
    "Adjustment insomnia", "Heat exhaustion, resolved", "Plantar fasciitis",
    "Overuse tendinopathy",
]

PLANS = [
    "NSAIDs, activity modification, recheck 2 weeks",
    "RICE protocol, ankle brace, light duty 7 days",
    "Loratadine 10mg daily, avoid known triggers",
    "Hydration, sleep hygiene, acetaminophen PRN",
    "Topical hydrocortisone, avoid irritant",
    "No intervention. Routine recheck at next PHA.",
    "Physical therapy referral, quadriceps strengthening",
    "Rest, NSAIDs, no overhead lifting 10 days",
    "Supportive care, fluids, return if worsening",
    "Refill authorized x3 months",
]

DISPOSITIONS = [
    "Returned to duty", "Light duty 72 hours", "Returned to duty, no profile",
    "Follow-up as needed", "Routine follow-up scheduled",
]

DENTAL_FINDINGS = [
    "Sound", "Sound", "Sound", "Sound", "Amalgam restoration, intact",
    "Composite restoration, intact", "Sealant present", "Watch - incipient",
]

MEDICATIONS = [
    {"name": "Ibuprofen", "strength": "800mg", "sig": "1 tab PO TID with food PRN pain"},
    {"name": "Loratadine", "strength": "10mg", "sig": "1 tab PO daily"},
    {"name": "Cyclobenzaprine", "strength": "10mg", "sig": "1 tab PO QHS PRN spasm"},
    {"name": "Acetaminophen", "strength": "500mg", "sig": "2 tabs PO Q6H PRN"},
    {"name": "Fluticasone nasal", "strength": "50mcg", "sig": "2 sprays each nostril daily"},
    {"name": "Omeprazole", "strength": "20mg", "sig": "1 cap PO daily before breakfast"},
    {"name": "Meloxicam", "strength": "15mg", "sig": "1 tab PO daily"},
    {"name": "Hydrocortisone cream", "strength": "1%", "sig": "Apply BID to affected area"},
]

ROS_SYSTEMS = [
    "Constitutional", "Eyes", "ENT", "Cardiovascular", "Respiratory",
    "Gastrointestinal", "Genitourinary", "Musculoskeletal", "Integumentary",
    "Neurological", "Psychiatric", "Endocrine", "Hematologic", "Allergic",
]

IMMUNIZATIONS = [
    "Influenza (seasonal)", "Tetanus-diphtheria (Td)", "Hepatitis A series",
    "Hepatitis B series", "Typhoid", "Yellow fever", "Meningococcal",
    "MMR", "Varicella", "Polio (IPV)", "Anthrax series", "Smallpox",
]


def random_encounter(rng: random.Random, when: str) -> dict:
    i = rng.randrange(len(COMPLAINTS))
    return {
        "date": when,
        "facility": rng.choice(FACILITIES),
        "provider": rng.choice(PROVIDERS),
        "complaint": COMPLAINTS[i],
        "bp": f"{rng.randint(108, 134)}/{rng.randint(66, 86)}",
        "hr": rng.randint(56, 88),
        "temp": f"{rng.uniform(97.4, 99.1):.1f}",
        "spo2": rng.randint(95, 100),
        "assessment": ASSESSMENTS[i],
        "plan": PLANS[i % len(PLANS)],
        "disposition": rng.choice(DISPOSITIONS),
    }


def _wrap(text: str, width: int = 74) -> list[str]:
    """Wrap preserving the leading indent, so paragraph blocks stay aligned."""
    indent = len(text) - len(text.lstrip())
    pad = " " * indent
    words, out, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            out.append(pad + cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        out.append(pad + cur)
    return out


def date_seq(start: str, end: str, n: int, rng: random.Random) -> list[str]:
    """n dates spread across [start, end], sorted, YYYY-MM-DD."""
    s = date.fromisoformat(start if len(start) == 10 else start + "-01")
    e = date.fromisoformat(end if len(end) == 10 else end + "-01")
    span = (e - s).days
    if span <= 0:
        return [s.isoformat()] * n
    days = sorted(rng.randint(0, span) for _ in range(n))
    return [(s + timedelta(days=d)).isoformat() for d in days]
