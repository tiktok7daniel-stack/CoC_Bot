"""Which LarryZero the app plays.

Play mode (the training repository on this PC) keeps its list of networks in
``runs/playmode/pool.json``; the member with the role ``best`` is LarryZero as the owner plays it,
and its ONNX file carries the whole play rule. The browser game follows that member; so does this
app: at each load it reads the pool, copies the ``best`` file into ``runtime/models``, checks its
SHA-256 against the pool's ``onnx_sha256`` and checks that it is a rule export with the observation
layout this app writes. A file that fails a check is never used. Without a usable ``best`` the app
plays the last good copy, and without one the bundled p52 file, and says which.

Read-only towards the training repository: nothing there is written.
"""
from dataclasses import dataclass, asdict
import hashlib
import json
import os
from pathlib import Path
import shutil

from .install_config import ROOT

BUNDLED = ROOT / 'runtime/frozen/approved.onnx'
BUNDLED_SHA256 = 'fbe71bcb363001791e4e004491bbe3a5978b386d5e2a87084f4d187978b642c5'
BUNDLED_CHECKPOINT_SHA256 = '1d1930efb0dedb8dcf1659803d6ea5d1a60f3d594aea12ee2df06f77edc4260b'
STORE = ROOT / 'runtime/models'
LAST_GOOD = STORE / 'last-good.json'
CONFIG = ROOT / 'runtime/model-source.json'

# What the encoder writes: a file for another layout is refused, never adapted.
SCHEMA_VERSION, SEAT_INTS, ACTIONS = 4, 7024, 2307
DATA_VERSION = '16.635.8'
INPUTS, OUTPUTS = ['observations', 'masks'], ['first_logp', 'tile_logp', 'value']
# A plain export may instead have first_logp as its only output (the thinking pass and P(ability) read nothing
# else). Such a file must say so in this property, with this value; any other plain file has all three outputs.
PLAIN_OUTPUTS_KEY, PLAIN_FIRST_ONLY = 'royalmind.plain_outputs', ['first_logp']


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def pool_path():
    """The pool file: ROYALEMIND_PLAYMODE_POOL, runtime/model-source.json's ``pool``, else the
    training repository's default place in the user's Projects folder."""
    env = os.environ.get('ROYALEMIND_PLAYMODE_POOL')
    if env:
        return Path(env)
    if CONFIG.exists():
        try:
            value = json.loads(CONFIG.read_text(encoding='utf-8')).get('pool')
            if isinstance(value, str) and value:
                return Path(value)
        except ValueError:
            pass
    return Path.home() / 'Projects/clash-royale-rl/runs/playmode/pool.json'


@dataclass
class Choice:
    path: str
    sha256: str
    checkpoint_sha256: str
    label: str
    source: str            # 'play-mode', 'last-good' or 'bundled'
    note: str              # why, in words for the dashboard
    pool_best_sha256: str | None = None
    plain_path: str | None = None   # the same network without the rule (for showing its thinking)

    def as_dict(self):
        return asdict(self)


def bundled_metadata():
    return json.loads((ROOT / 'runtime/frozen/metadata.json').read_text(encoding='utf-8'))


def check_model(path, *, rule_required=True, reference=None):
    """The embedded properties of an ONNX file this app can play, or ValueError saying why not.

    A play-rule file has all three outputs. A plain file (``rule_required=False``) has all three, or only
    ``first_logp`` when it is marked ``royalmind.plain_outputs`` = ``first_logp`` (and ``crforge.outputs`` agrees)."""
    import onnxruntime as ort
    session = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
    props = session.get_modelmeta().custom_metadata_map
    outputs = [o.name for o in session.get_outputs()]
    marker = props.get(PLAIN_OUTPUTS_KEY)
    if [i.name for i in session.get_inputs()] != INPUTS:
        raise ValueError('not a LarryZero export (inputs or outputs differ)')
    if outputs == OUTPUTS:
        if marker is not None:
            raise ValueError('the file says it has only some outputs but has all three')
    elif rule_required or outputs != PLAIN_FIRST_ONLY:
        raise ValueError('not a LarryZero export (inputs or outputs differ)')
    elif marker != ','.join(PLAIN_FIRST_ONLY) or props.get('crforge.outputs') != marker:
        raise ValueError('a plain export with only first_logp, not marked as one')
    try:
        metadata = json.loads(props['crforge.metadata'])
    except (KeyError, ValueError):
        raise ValueError('no game metadata in the file') from None
    schema = metadata.get('schema', {})
    if (schema.get('version'), schema.get('seat_ints'), schema.get('actions')) != (SCHEMA_VERSION, SEAT_INTS, ACTIONS):
        raise ValueError('another observation layout than this app writes')
    if metadata.get('vocabulary', {}).get('data_version') != DATA_VERSION:
        raise ValueError(f'game data {metadata.get("vocabulary", {}).get("data_version")}, this app reads {DATA_VERSION}')
    vocab = metadata.get('vocabulary', {})
    if reference is None:
        from .schema_tables import EXPECTED_VOCAB_BUFF_HASHES, reference_metadata
        vocab_hash = vocab.get('hash')
        if vocab_hash not in EXPECTED_VOCAB_BUFF_HASHES:
            raise ValueError('another card and unit vocabulary')
        expected_buff_hash = EXPECTED_VOCAB_BUFF_HASHES[vocab_hash]
        if vocab.get('buff_hash') and vocab.get('buff_hash') != expected_buff_hash:
            raise ValueError('another buff vocabulary')
        reference = reference_metadata(vocab_hash)
    for key in ('header_fields', 'entity_fields', 'flag_names'):
        if schema.get(key) != reference['schema'].get(key):
            raise ValueError(f'the observation fields differ ({key})')
    if vocab.get('hash') != reference['vocabulary']['hash']:
        raise ValueError('another card and unit vocabulary')
    ref_buff_hash = reference['vocabulary'].get('buff_hash')
    if ref_buff_hash and vocab.get('buff_hash') and vocab.get('buff_hash') != ref_buff_hash:
        raise ValueError('another buff vocabulary')
    if metadata.get('mask_version') != reference.get('mask_version') or metadata.get('config', {}).get('decision_ticks') != reference['config']['decision_ticks']:
        raise ValueError('another legal-move rule or decision step')
    if not props.get('royalmind.checkpoint_sha256'):
        raise ValueError('no checkpoint fingerprint in the file')
    rule = props.get('royalmind.play_rule')
    if rule_required and not rule:
        raise ValueError('not a play-rule export: the app plays only files with the rule inside')
    if not rule_required and rule:
        raise ValueError('a play-rule export where the plain network was expected')
    return props


def pool_best(path=None):
    path = Path(path) if path else pool_path()
    pool = json.loads(path.read_text(encoding='utf-8'))
    best = None
    for member in pool.get('members', []):
        if isinstance(member, dict) and member.get('role') == 'best':
            best = member          # the last one, as play mode takes it
    if best is None:
        raise ValueError('play mode has no "best" network')
    sha = best.get('onnx_sha256')
    if not (isinstance(sha, str) and len(sha) == 64):
        raise ValueError('play mode\'s "best" has no file fingerprint')
    return path.parent, best


def member_file(folder, name):
    """A pool member's file. Play mode writes paths from the repository root (runs/playmode/models/x),
    so the file is looked for from the pool's folder, the repository root and the pool's models folder."""
    if not isinstance(name, str) or not name:
        return None
    rel = Path(name.replace('\\', '/'))
    for candidate in (folder / rel, folder.parent.parent / rel, folder / 'models' / rel.name):
        if candidate.is_file():
            return candidate
    return None


def _copy_checked(source, sha):
    """Copies ``source`` into the store under its fingerprint; the copy's bytes are checked."""
    STORE.mkdir(parents=True, exist_ok=True)
    target = STORE / f'{sha}.onnx'
    if target.exists() and sha256_file(target) == sha:
        return target
    tmp = STORE / f'{sha}.tmp'
    shutil.copyfile(source, tmp)
    if sha256_file(tmp) != sha:
        tmp.unlink(missing_ok=True)
        raise ValueError('the file changed or differs from play mode\'s fingerprint')
    os.replace(tmp, target)
    return target


def _plain_copy(folder, checkpoint_sha):
    """Play mode's plain export of the same checkpoint (``models/<sha16>.onnx``), copied and checked."""
    source = folder / 'models' / f'{checkpoint_sha[:16]}.onnx'
    if not source.is_file():
        return None
    sha = sha256_file(source)
    target = _copy_checked(source, sha)
    props = check_model(target, rule_required=False)
    if props.get('royalmind.checkpoint_sha256') != checkpoint_sha:
        return None
    return target


BUNDLED_PLAIN = ROOT / 'runtime/frozen/plain.onnx'


def _bundled(note, pool_sha=None):
    plain = BUNDLED_PLAIN
    return Choice(str(BUNDLED), BUNDLED_SHA256, BUNDLED_CHECKPOINT_SHA256, 'v2rl-u2400 (bundled)', 'bundled', note,
                  pool_sha, str(plain) if plain.is_file() else None)


def choose():
    """The file to play now, never raising for a pool problem: a problem falls back and says so."""
    try:
        folder, best = pool_best()
        sha = best['onnx_sha256']
        label = str(best.get('label') or best.get('id') or 'best')[:120]
        source = member_file(folder, best.get('onnx'))
        if source is None:
            raise ValueError('play mode\'s "best" file is missing')
        target = _copy_checked(source, sha)
        props = check_model(target)
        checkpoint = props['royalmind.checkpoint_sha256']
        if best.get('checkpoint_sha256') and best['checkpoint_sha256'] != checkpoint:
            raise ValueError('the file names another checkpoint than play mode lists')
        plain = None
        try:
            plain = _plain_copy(folder, checkpoint)
        except Exception:   # thinking display only; the play file stands
            plain = None
        choice = Choice(str(target), sha, checkpoint, label, 'play-mode', 'Same LarryZero as play mode.', sha,
                        str(plain) if plain else None)
        LAST_GOOD.write_text(json.dumps(choice.as_dict(), indent=2), encoding='utf-8')
        return choice
    except Exception as error:
        reason = str(error) or type(error).__name__
    pool_sha = None
    try:
        pool_sha = pool_best()[1]['onnx_sha256']
    except Exception:
        pass
    if LAST_GOOD.exists():
        try:
            last = Choice(**json.loads(LAST_GOOD.read_text(encoding='utf-8')))
            if Path(last.path).is_file() and sha256_file(last.path) == last.sha256:
                check_model(last.path)
                last.source, last.pool_best_sha256 = 'last-good', pool_sha
                last.note = f'Play mode\'s current LarryZero could not be used ({reason}); playing the last one that loaded.'
                return last
        except Exception:
            pass
    return _bundled(f'Play mode\'s LarryZero could not be used ({reason}); playing the bundled p52.', pool_sha)
