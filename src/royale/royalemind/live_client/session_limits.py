"""Pure autoplay policy. No device, model, or training access."""
from dataclasses import dataclass, asdict
import math
import shutil

MIN_FREE_DISK_BYTES=300*1024*1024  # 300 MB safety floor for the active match buffer, bounded retry queue, and logs
LOW_DISK_MESSAGE='Less than 300 MB free on disk.'

def check_free_disk_space(root):
    if shutil.disk_usage(root).free<MIN_FREE_DISK_BYTES:
        raise ValueError(LOW_DISK_MESSAGE)

MODES={'Current Mode':'current','Seasonal Trophy Road':'seasonal','Ranked':'ranked',
       'Classic Challenge':'classic_challenge','Grand Challenge':'grand_challenge','Classic 1v1':'classic'}
FIELDS={'hours':'Hours','games':'Games','wins':'Total wins','losses':'Total losses',
        'win_streak':'Wins in a row','loss_streak':'Losses in a row',
        'target_trophies':'Reach trophies','floor_trophies':'Fall to trophies',
        'gain_trophies':'Gain trophies','lose_trophies':'Lose trophies'}
TROPHY_FIELDS=('target_trophies','floor_trophies','gain_trophies','lose_trophies')
CHALLENGE_MODES=('classic_challenge','grand_challenge')
MEDAL_FIELDS=('target_medals','floor_medals','gain_medals','lose_medals')
ALL_FIELDS={**FIELDS,'challenges_won':'Challenges won','target_medals':'Reach medals','floor_medals':'Fall to medals','gain_medals':'Gain medals','lose_medals':'Lose medals'}

def is_terminal_battle_error(reason_text):
    """True for errors that must always stop autoplay immediately (never auto-continued)."""
    low=str(reason_text or '').lower()
    if not low:
        return True
    return any(tok in low for tok in (
        'stop requested','stop now','finished current match',
        'access','license','expired','revoked','newer model','play rule','activate',
        'free time','free place','free queue','free play',
        'deck in clash royale','evo and hero','cannot play the deck','unsupported eight-card','choose and confirm',
        'foreground','endpoint changed','device identity changed','process identity changed','helper identity changed','combat observer identity changed','process generation','mumu input window',
        'minimized or hidden','covered by another window','no longer running','no longer valid',
        'training screen','match changed','bounded session limit','safety limit for one match','too many card plays','did not register larryzero','clock moved backward',
        'less than 5 gb','less than 300 mb','another larryzero',
        'cannot reach the ai','service is busy','model changed','inference graph changed',
    ))


@dataclass
class Limits:
    mode: str='seasonal'
    early_deployments: bool=False
    hours: float|None=None
    games: int|None=1
    wins: int|None=None
    losses: int|None=None
    win_streak: int|None=None
    loss_streak: int|None=None
    target_trophies: int|None=None
    floor_trophies: int|None=None
    gain_trophies: int|None=None
    lose_trophies: int|None=None
    target_medals: int|None=None
    floor_medals: int|None=None
    gain_medals: int|None=None
    lose_medals: int|None=None
    challenges_won: int|None=None
    reenter_challenges: bool=False
    until_stopped: bool=False

    def validate(self):
        if not isinstance(self.early_deployments,bool):raise ValueError('Earlier deployment option must be on or off.')
        if self.mode not in MODES.values():raise ValueError('Choose a supported mode.')
        if not isinstance(self.reenter_challenges,bool):raise ValueError('Challenge re-entry permission must be on or off.')
        if self.challenges_won is not None and self.mode not in CHALLENGE_MODES:raise ValueError('Challenges won applies to challenge modes only.')
        if self.reenter_challenges and self.mode not in CHALLENGE_MODES:raise ValueError('Challenge re-entry applies to challenge modes only.')
        if type(self.until_stopped) is not bool:raise ValueError('Play until stopped must be on or off.')
        has_limits=any(getattr(self,k) is not None for k in ALL_FIELDS)
        if self.until_stopped and has_limits:raise ValueError('Play until stopped cannot be combined with stopping limits.')
        if not self.until_stopped and not has_limits:raise ValueError('Enable a stopping limit or choose Play until I stop it.')
        for k,label in ALL_FIELDS.items():
            v=getattr(self,k)
            if v is None:continue
            if isinstance(v,bool) or not isinstance(v,(float,int)) or not math.isfinite(v):raise ValueError(label+' must be a number.')
            low=0 if k in ('floor_trophies','floor_medals') else .01 if k=='hours' else 1
            high=72 if k=='hours' else 100 if k=='challenges_won' else 100000 if k in TROPHY_FIELDS+MEDAL_FIELDS else 10000
            if not low<=v<=high or (k!='hours' and int(v)!=v):raise ValueError(f'{label} must be between {low} and {high}'+(' (whole numbers).' if k!='hours' else '.'))
        if self.uses_trophies and self.mode!='seasonal':raise ValueError('Trophy limits apply to Seasonal Trophy Road only.')
        if self.uses_medals and self.mode!='ranked':raise ValueError('Medal limits apply to Ranked only.')
        if self.target_trophies is not None and self.floor_trophies is not None and self.floor_trophies>=self.target_trophies:
            raise ValueError('The trophy floor must be below the target.')
        if self.target_medals is not None and self.floor_medals is not None and self.floor_medals>=self.target_medals:
            raise ValueError('The medal floor must be below the target.')
        return self

    @property
    def uses_trophies(self):return any(getattr(self,k) is not None for k in TROPHY_FIELDS)

    @property
    def uses_medals(self):return any(getattr(self,k) is not None for k in MEDAL_FIELDS)

    def reason(self,stats,elapsed):
        for k in ('games','wins','losses','win_streak','loss_streak','challenges_won'):
            value=getattr(self,k)
            if value is not None and stats.get(k,0)>=value:return ALL_FIELDS[k]+' limit reached'
        if self.hours is not None and elapsed>=self.hours*3600:return 'Time limit reached'
        medals,start_medals=stats.get('medals'),stats.get('start_medals')
        if self.uses_medals and (medals is None or start_medals is None):return 'Ranked medals could not be verified'
        if medals is not None and start_medals is not None:
            if self.target_medals is not None and medals>=self.target_medals:return 'Medal target reached'
            if self.floor_medals is not None and medals<=self.floor_medals:return 'Medal floor reached'
            if self.gain_medals is not None and medals-start_medals>=self.gain_medals:return 'Medal gain limit reached'
            if self.lose_medals is not None and start_medals-medals>=self.lose_medals:return 'Medal loss limit reached'
        current,initial=stats.get('trophies'),stats.get('start_trophies')
        if self.uses_trophies and (current is None or initial is None):return 'Trophies could not be verified'
        if current is not None:
            if self.target_trophies is not None and current>=self.target_trophies:return 'Trophy target reached'
            if self.floor_trophies is not None and current<=self.floor_trophies:return 'Trophy floor reached'
            if self.gain_trophies is not None and current-initial>=self.gain_trophies:return 'Trophy gain limit reached'
            if self.lose_trophies is not None and initial-current>=self.lose_trophies:return 'Trophy loss limit reached'
        return None

def new_stats():
    return dict(games=0,wins=0,losses=0,draws=0,win_streak=0,loss_streak=0,
                trophies=None,start_trophies=None,medals=None,start_medals=None,last_trophies=None,last_medals=None,placements=0,challenges_won=0,best_win_streak=0)

def record_result(stats,result):
    if result.get('reason')!='Match finished' or result.get('outcome') not in ('win','loss','draw'):
        raise ValueError('Match result is unverified; autoplay stopped.')
    outcome=result['outcome'];stats['games']+=1
    stats[{'win':'wins','loss':'losses','draw':'draws'}[outcome]]+=1
    stats['win_streak']=stats['win_streak']+1 if outcome=='win' else 0
    stats['loss_streak']=stats['loss_streak']+1 if outcome=='loss' else 0
    stats['best_win_streak']=max(stats.get('best_win_streak',0),stats['win_streak'])
    stats['placements']+=result.get('confirmed',0)

def tower_outcome(state,baseline):
    """Only a finalized match with a known six-tower baseline can count."""
    if not state.get('finalized') or len(baseline)!=6:return dict(outcome='unknown')
    current={u['object_id']:u['hp'] for u in state['entities']}
    hp={(side,label):current.get(values[2],0) for (side,label),values in baseline.items()}
    if len(hp)!=6:return dict(outcome='unknown')
    own=3 if hp[(1,'king')]==0 else sum(hp[(1,k)]==0 for k in ('left','right'))
    enemy=3 if hp[(0,'king')]==0 else sum(hp[(0,k)]==0 for k in ('left','right'))
    # Equal crowns could be an unfinished tiebreaker snapshot, not a draw.
    outcome='win' if own>enemy else 'loss' if own<enemy else 'unknown'
    return dict(outcome=outcome,own_crowns=own,enemy_crowns=enemy)
