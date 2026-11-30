"""Local development roster, not authentication or a research baseline."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path

REGISTRY = Path(__file__).with_name('participants.json')
TARGET_SESSIONS = 7


def roster() -> list[dict]:
    return json.loads(REGISTRY.read_text(encoding='utf-8'))['participants']


def from_card(uid: str) -> dict | None:
    """Match reader output exactly; never publish the private card registry."""
    if not isinstance(uid, str) or not uid:
        return None
    cards = json.loads(REGISTRY.with_name('rfid_cards.json').read_text(encoding='utf-8'))
    pid = cards.get(uid)
    return next((p for p in roster() if p['participant_id'] == pid), None)


def resolve(payload: dict) -> dict | None:
    """Explicit selections must exist; canonical manual IDs work without UI."""
    selected = payload.get('participant_id')
    explicit = selected is not None and selected != ''
    if explicit and not isinstance(selected, str):
        raise ValueError('ID profil uji tidak valid.')
    identity = selected if explicit else payload.get('nim')
    match = next((p for p in roster() if p['participant_id'] == identity), None)
    if explicit and match is None:
        raise ValueError('ID profil uji tidak dikenal; pilih ulang peserta.')
    return match


def progress(runs: Path) -> dict:
    import results_store
    participants = [dict(p, total_attempts=0, valid_sessions=0,
                         remaining_sessions=TARGET_SESSIONS, target_reached=False)
                    for p in roster()]
    by_id = {p['participant_id']: p for p in participants}
    errors = []
    seen = set()
    duplicate_records = 0
    for path in sorted(runs.glob('session_*.json')):
        try:
            raw = results_store._read_raw(runs, path.name)
            profile = resolve(raw)
            if profile is None:
                continue
            # Only exact copies carrying the SAME persisted record identity
            # are duplicates. Never collapse by session_id, date, or metrics.
            record_id = raw.get('record_id')
            if isinstance(record_id, str) and record_id:
                fingerprint = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
                key = (record_id, fingerprint)
                if key in seen:
                    duplicate_records += 1
                    continue
                seen.add(key)
            result = results_store.public_result(raw, path.name, config=None)
            entry = by_id[profile['participant_id']]
            entry['total_attempts'] += 1
            entry['valid_sessions'] += int(result['valid'])
        except (ValueError, OSError) as exc:
            errors.append(dict(record_id=path.name, error=str(exc)))
    for entry in participants:
        entry['remaining_sessions'] = max(0, TARGET_SESSIONS - entry['valid_sessions'])
        entry['target_reached'] = entry['valid_sessions'] >= TARGET_SESSIONS
    return dict(mode='trial_development', authentication=False,
                target_sessions=TARGET_SESSIONS, participants=participants, errors=errors,
                duplicate_records=duplicate_records)
