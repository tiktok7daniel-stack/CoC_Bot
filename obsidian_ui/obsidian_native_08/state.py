"""Independent, read-only archive browser. No game or application API integration."""
from pathlib import Path
import json, os, tempfile, copy
from datetime import datetime, timezone

PAGES = ('Overview', 'Collection', 'Research', 'Activity', 'Settings', 'Help')
WORKSPACES = ('royale', 'clans')
VARIANTS = ('All', 'Base', 'Evolution', 'Hero')
VARIANT_KEY = {'Base': 'base', 'Evolution': 'evo', 'Hero': 'hero'}
SORTS = ('Name A–Z', 'Elixir Low–High', 'Elixir High–Low', 'Rarity')
RARITY_ORDER = {'Champion': 0, 'Legendary': 1, 'Epic': 2, 'Rare': 3, 'Common': 4}
DEFAULTS = {'workspace':'', 'page':'Overview', 'reduced_motion':False, 'large_text':False, 'saved':[]}

def _atomic_exclusive_nt(path, data):
    """Atomic no-clobber write on Windows when hardlinks are denied by policy/sandbox."""
    if os.path.lexists(path):
        raise FileExistsError(f'Refusing existing or symlink target: {path}')
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    ok = False
    f = None
    try:
        f = os.fdopen(fd, 'w', encoding='utf-8')
        fd = None  # Ownership transferred to file object f.
        json.dump(data, f, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
        f.close()
        f = None
        ok = True
    finally:
        if f is not None:
            try:
                f.close()
            except OSError:
                pass
        elif fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if not ok and os.path.lexists(path):
            try:
                os.unlink(path)
            except OSError:
                pass


def atomic_json(path, data, *, replace=True):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as f:
            name=f.name; json.dump(data,f,indent=2); f.write('\n'); f.flush(); os.fsync(f.fileno())
        if replace:
            os.replace(name,path)
        else:
            try:
                os.link(name,path)  # Atomic no-clobber publication; fail closed if unsupported.
            except PermissionError:
                if os.name != 'nt':
                    raise
                _atomic_exclusive_nt(path, data)
    finally:
        if name and os.path.exists(name): os.unlink(name)

class State:
    def __init__(self, data, path, *, evidence_loader=None):
        self.path=Path(path); self.cards=data['cards']; self.research=copy.deepcopy(data['research']); self.sources=copy.deepcopy(data['sources']); self._evidence_loader=evidence_loader; self.version=data['version']; self.events=[]; self.notice=''
        self.by_id={c['id']:c for c in self.cards}
        if len(self.by_id)!=len(self.cards): raise ValueError('Duplicate card identity')
        self._related=self._build_related_map()
        self.settings=copy.deepcopy(DEFAULTS)
        self._read_failed=False
        try:
            d=json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(d,dict): raise ValueError('Invalid settings')
            if d.get('workspace') in WORKSPACES: self.settings['workspace']=d['workspace']
            if d.get('page') in PAGES: self.settings['page']=d['page']
            for k in ('reduced_motion','large_text'):
                if type(d.get(k)) is bool: self.settings[k]=d[k]
            if isinstance(d.get('saved'),list): self.settings['saved']=sorted({s for s in d['saved'] if isinstance(s,str) and s in self.by_id})
        except FileNotFoundError: pass
        except (OSError,ValueError,TypeError):
            self._read_failed=True
            self.notice='Preferences could not be read. Defaults are in use. Reset preferences to recover.'
        self.selected=''; self.query=''; self.rarity='All'; self.variant='All'; self.sort_by='Name A–Z'; self.saved_only=False
    def _build_related_map(self):
        groups={}
        for c in self.cards:
            root_id=c.get('baseId') or c['id']
            groups.setdefault(root_id,[]).append(c)
        rel={}
        order={'base':0,'evo':1,'hero':2}
        for root_id,items in groups.items():
            ordered=sorted(items,key=lambda x:(order.get(x.get('variant','base'),9),x['name'].casefold()))
            for c in items:
                rel[c['id']]=[{'id':o['id'],'name':o['name'],'variant':o.get('variant','base')} for o in ordered if o['id']!=c['id']]
        return rel
    def log(self, text):
        self.events.insert(0,{'time':datetime.now(timezone.utc).strftime('%H:%M:%S UTC'),'message':text}); self.events=self.events[:200]
    def persist(self):
        if self._read_failed:
            self.notice='Original preferences preserved. Changes apply to this session only. Reset preferences to recover.'
            return False
        try: atomic_json(self.path,self.settings); self.notice='Preferences saved.'; return True
        except OSError: self.notice='Preferences could not be saved. Changes apply to this session only.'; return False
    def refresh_evidence(self):
        if self._evidence_loader is None:
            return self.research.get('available', True)
        research, hashes = self._evidence_loader()
        self.research = research
        for key in ('research', 'restore'):
            self.sources.pop(key, None)
        self.sources.update(hashes)
        return research.get('available', False)
    def navigate(self,page):
        if page not in PAGES: return False
        if page in ('Research', 'Overview'): self.refresh_evidence()
        self.settings['page']=page; self.log('Opened '+page); self.persist(); return True
    def workspace(self,key):
        if key not in WORKSPACES: return False
        self.refresh_evidence()
        self.settings['workspace']=key; self.settings['page']='Overview'; self.selected=''; self.query=''; self.rarity='All'; self.variant='All'; self.sort_by='Name A–Z'; self.saved_only=False
        self.log('Opened '+('Clash Royale' if key=='royale' else 'Clash of Clans')+' workspace'); self.persist(); return True
    def _matches_query(self, c, q):
        if not q: return True
        q_space = q.replace('-', ' ')
        if (q in c['name'].casefold() or q in c.get('slug','').casefold()
                or q_space in c.get('slug','').casefold().replace('-', ' ')
                or q in c.get('arena','').casefold() or q in c.get('kind','').casefold() or q in c.get('variant','').casefold()):
            return True
        for field in ('categories', 'roles', 'properties'):
            for item in c.get(field, ()):
                cf = item.casefold()
                if q in cf or q_space in cf.replace('-', ' '):
                    return True
        return False
    def _sort_key(self, c):
        cost=c.get('cost')
        if self.sort_by=='Elixir Low–High':
            return (cost is None, cost if cost is not None else 99, c['name'].casefold(), c['id'])
        if self.sort_by=='Elixir High–Low':
            return (cost is None, -(cost if cost is not None else -1), c['name'].casefold(), c['id'])
        if self.sort_by=='Rarity':
            return (RARITY_ORDER.get(c.get('rarity',''),99), c['name'].casefold(), c['id'])
        return (c['name'].casefold(), c['id'])
    def filter_cards(self):
        if self.settings['workspace']!='royale': return []
        q=self.query.strip().casefold(); saved=set(self.settings['saved']); vkey=VARIANT_KEY.get(self.variant)
        matched=[
            dict(c,saved=c['id'] in saved)
            for c in self.cards
            if self._matches_query(c,q)
            and (vkey is None or c.get('variant','base')==vkey)
            and (self.rarity=='All' or c['rarity']==self.rarity)
            and (not self.saved_only or c['id'] in saved)
        ]
        matched.sort(key=self._sort_key)
        return matched
    def select(self,key):
        if self.settings['workspace']!='royale' or key not in {c['id'] for c in self.filter_cards()}: return False
        self.selected=key; return True
    def detail(self):
        if self.selected not in self.by_id or self.settings['workspace']!='royale': return {}
        c=self.by_id[self.selected]
        return dict(c,saved=self.selected in self.settings['saved'],related=list(self._related.get(self.selected,())))
    def toggle_saved(self):
        if not self.detail(): return False
        s=set(self.settings['saved']); s.symmetric_difference_update({self.selected}); self.settings['saved']=sorted(s)
        if self.saved_only and self.selected not in s: self.selected=''
        self.log('Updated saved cards'); self.persist(); return True
    def reset_filters(self): self.query=''; self.rarity='All'; self.variant='All'; self.sort_by='Name A–Z'; self.saved_only=False; self.selected=''
    def set_filter(self, query, rarity, saved, variant='All', sort_by='Name A–Z'):
        self.query=str(query)
        self.rarity=rarity if rarity in ['All']+sorted({c['rarity'] for c in self.cards}) else 'All'
        self.variant=variant if variant in VARIANTS else 'All'
        self.sort_by=sort_by if sort_by in SORTS else 'Name A–Z'
        self.saved_only=bool(saved)
        if self.selected not in {c['id'] for c in self.filter_cards()}: self.selected=''
    def set_preference(self,key,value):
        if key not in ('reduced_motion','large_text') or type(value) is not bool: return False
        self.settings[key]=value; self.persist(); return True
    def reset(self):
        if self._read_failed:
            # Keep exact original bytes before replacing an unreadable or malformed file.
            try:
                original=self.path.read_bytes()
                with tempfile.NamedTemporaryFile(mode='wb',dir=self.path.parent,prefix=self.path.name+'.recovery-',suffix='.bak',delete=False) as backup:
                    backup.write(original); backup.flush(); os.fsync(backup.fileno())
            except OSError:
                self.notice='Recovery backup failed. Original preferences were not changed.'
                return False
            self._read_failed=False
        workspace=self.settings['workspace']; self.settings=copy.deepcopy(DEFAULTS); self.settings['workspace']=workspace; self.settings['page']='Settings'; self.reset_filters(); ok=self.persist(); self.log('Reset preferences'); return ok
    def export(self,path):
        if not self.refresh_evidence():
            self.notice='Export unavailable. Archived research evidence could not be verified.'; return False
        try:
            path=Path(path)
            if path.resolve() == self.path.resolve() or (path.exists() and self.path.exists() and os.path.samefile(path,self.path)):
                self.notice='Choose a different file. Preferences cannot be overwritten by an export.'; return False
            atomic_json(path,{'scope':'Archived offline research only; no live telemetry','research':self.research,'sources':self.sources},replace=False); self.notice='Research summary exported.'; self.log('Exported research summary'); return True
        except FileExistsError: self.notice='Export failed. A file already exists at that location. Choose a new filename.'; return False
        except (OSError,ValueError,RuntimeError): self.notice='Export failed. Choose a writable location.'; return False
