"""Verified single-battle results. No session scheduling or navigation."""
def new_stats():
    return dict(games=0,wins=0,losses=0,draws=0,win_streak=0,loss_streak=0,
                placements=0,best_win_streak=0,crowns_own=0,crowns_opponent=0)

def _crowns(value):
    """A verified crown count (0..3), or 0 for anything missing or malformed."""
    return value if type(value) is int and 0<=value<=3 else 0

def _crowns_total(value):
    return value if type(value) is int and value>=0 else 0

def record_result(stats,result):
    if result.get('reason')!='Match finished' or result.get('outcome') not in ('win','loss','draw'):
        raise ValueError('Match result is unverified; autoplay stopped.')
    outcome=result['outcome'];stats['games']+=1
    stats[{'win':'wins','loss':'losses','draw':'draws'}[outcome]]+=1
    stats['win_streak']=stats['win_streak']+1 if outcome=='win' else 0
    stats['loss_streak']=stats['loss_streak']+1 if outcome=='loss' else 0
    stats['best_win_streak']=max(stats.get('best_win_streak',0),stats['win_streak'])
    stats['placements']+=result.get('confirmed',0)
    # Session crowns (own – opponent) across finished matches; older stats dicts start from 0.
    stats['crowns_own']=_crowns_total(stats.get('crowns_own'))+_crowns(result.get('own_crowns'))
    stats['crowns_opponent']=_crowns_total(stats.get('crowns_opponent'))+_crowns(result.get('enemy_crowns'))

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
