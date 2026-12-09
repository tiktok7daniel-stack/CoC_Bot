"""Mode provenance for recordings. Labels never change the recorded mode."""
OPPONENT_NAME='LarryZero Opponent'
MODE_LABELS={'friendly':'Friendly Battle','current':'Current mode','classic':'Classic 1v1','seasonal':'Trophy Road',
    'ranked':'Ranked','classic_challenge':'Classic Challenge','grand_challenge':'Grand Challenge',
    'practice':'Training Battle','unknown':'Unknown mode'}

def _valid_evidence(value):
    return isinstance(value,dict) and isinstance(value.get('source'),str) and bool(value['source'].strip()) and type(value.get('independently_verified')) is bool

def identity(manifest=None,report=None):
    manifest=manifest or {};report=report or {}
    mode=report.get('actual_game_mode') or manifest.get('actual_game_mode') or manifest.get('requested_mode') or 'unknown'
    if not isinstance(mode,str) or not mode.strip():mode='unknown'
    evidence=report.get('mode_evidence') if _valid_evidence(report.get('mode_evidence')) else manifest.get('mode_evidence')
    if not _valid_evidence(evidence):
        evidence=dict(source='original_recording' if mode!='unknown' and report.get('mode_evidence') is None and manifest.get('mode_evidence') is None else 'unavailable',independently_verified=False)
    return dict(id=mode,label=MODE_LABELS.get(mode,mode),evidence=dict(evidence))

def recorded(record):
    mode=record.get('mode')
    if not isinstance(mode,str) or not mode.strip():mode='unknown'
    raw_ev=record.get('modeEvidence')
    if _valid_evidence(raw_ev):
        evidence=dict(raw_ev)
    elif raw_ev is None and mode!='unknown':
        evidence=dict(source='saved_history',independently_verified=False)
    else:
        evidence=dict(source='unavailable',independently_verified=False)
    return dict(record,mode=mode,battleLabel=MODE_LABELS.get(mode,mode),opponentName=OPPONENT_NAME,
        modeEvidence=evidence)
