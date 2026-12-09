"""CPU-only inference for friendly battles: play mode's current LarryZero (model_source)."""
import hashlib
import json
import time
import numpy as np
from .install_config import ROOT
from .model_source import choose, sha256_file

class LocalPolicy:
    def __init__(self,choice=None):
        import onnxruntime as ort
        self.choice=choice=choice or choose()
        path=choice.path
        if sha256_file(path)!=choice.sha256:
            raise ValueError('The LarryZero model file changed after it was checked. Refresh to load it again.')
        options=ort.SessionOptions()
        options.intra_op_num_threads=2;options.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])
        embedded=self.session.get_modelmeta().custom_metadata_map
        self.metadata_json=embedded['crforge.metadata']
        self.metadata=json.loads(self.metadata_json)
        rule=json.loads(embedded['royalmind.play_rule'])
        schema=self.metadata['schema']
        if (schema['version'],schema['seat_ints'],schema['actions'],embedded.get('royalmind.checkpoint_sha256'))!=(4,7024,2307,choice.checkpoint_sha256):
            raise ValueError('The LarryZero model has an incompatible observation layout.')
        self.header={name:[i for i,n in enumerate(schema['header_fields']) if n==name] for name in ('hand_card','hand_form')}
        self.names=self.metadata['vocabulary']['names']
        # The same network without the rule, only to show what it leans towards; never decides.
        self.plain=None
        if choice.plain_path:
            try:
                from .model_source import check_model
                props=check_model(choice.plain_path,reference=self.metadata,rule_required=False)
                if props.get('royalmind.checkpoint_sha256')==choice.checkpoint_sha256:
                    self.plain=ort.InferenceSession(str(choice.plain_path),sess_options=options,providers=['CPUExecutionProvider'])
            except Exception:
                self.plain=None
        tag=f"act{round(rule['act_threshold']*100):02d}"+(f"-{rule['no_leak']}" if rule.get('no_leak') else '')+(f"-ab{round(rule['ability_threshold']*1000):03d}" if rule.get('ability_threshold') else '')
        self.decoding=tag
        self.manifest=dict(name=choice.label,release_id=f"{choice.label}-{tag}",
            checkpoint_sha256=choice.checkpoint_sha256,onnx_sha256=choice.sha256,source=choice.source,source_note=choice.note,
            pool_best_sha256=choice.pool_best_sha256,
            metadata_sha256=hashlib.sha256(embedded['crforge.metadata'].encode()).hexdigest(),
            identity=dict(schema_version=4,data_version=self.metadata['vocabulary']['data_version'],level=int(embedded.get('crforge.level',0)),
                          vocab_size=int(embedded.get('crforge.vocabulary_size',0))),
            play_rule=rule,device='cpu',inference_location='local',threads=2)

    def decide(self,observation,mask):
        raw=np.asarray(observation);legal=np.asarray(mask)
        s=self.metadata['schema']
        if raw.ndim!=1 or raw.dtype.kind not in 'iu' or raw.size<s['header_ints'] or raw.size>s['seat_ints'] or (raw.size-s['header_ints'])%s['entity_ints']:
            raise ValueError('Wrong observation layout.')
        if legal.shape!=(2307,) or not np.isin(legal,[0,1]).all() or not legal[0]:raise ValueError('Wrong action mask.')
        padded=np.zeros((1,s['seat_ints']),dtype=np.int32);padded[0,:raw.size]=raw
        start=time.perf_counter()
        first,tiles,value=self.session.run(None,dict(observations=padded,masks=legal.astype(bool)[None]))
        choice=int(first[0].argmax())
        tile=int(tiles[0,choice-1].argmax()) if 1<=choice<=4 else 0
        action=0 if choice==0 else 1+(choice-1)*576+tile if choice<=4 else 2305+choice-5
        if not legal[action]:raise ValueError('The model returned an illegal action.')
        result=dict(flat_action=action,value=float(value[0]),log_probability=float(first[0,choice])+(float(tiles[0,choice-1,tile]) if 1<=choice<=4 else 0),
            inference_ms=(time.perf_counter()-start)*1000,model_sha256=self.manifest['checkpoint_sha256'],executed=False,decoding=self.decoding)
        if choice==0 and self.plain is not None:
            result['thinking']=self.thinking(padded,legal,raw)
        # G-284: the network's own P(ability) (plain export, real mask) whenever an ability button is open.
        if self.plain is not None and legal[2305:].any():
            if 'thinking' in result:result['p_ability']=result['thinking'].pop('p_ability')
            else:
                first_plain=self.plain.run(['first_logp'],dict(observations=padded,masks=legal.astype(bool)[None]))[0].astype(np.float64)
                result['p_ability']=float(np.exp(np.clip(first_plain[0,5:],-80,0)).sum())
        elif 'thinking' in result:result['thinking'].pop('p_ability',None)
        if choice==0:result['kind']='WAIT'
        elif choice<=4:
            slot=choice-1
            result.update(kind='PLAY',slot=slot,row=tile//18,col=tile%18,
                card_vocab_id=int(raw[self.header['hand_card'][slot]]),form=int(raw[self.header['hand_form'][slot]]))
        else:result.update(kind='ABILITY',ability=choice-5)
        # A visual preview only, using tile logits already computed in this same
        # forward pass. It never changes flat_action, the rule, card or play time.
        if choice==0 and result.get('thinking',{}).get('leaning') is not None:
            slot=result['thinking']['leaning'];preview_tile=int(tiles[0,slot].argmax())
            if legal[1+slot*576+preview_tile]:
                result['preview']=dict(slot=slot,row=preview_tile//18,col=preview_tile%18)
        return result

    def thinking(self,padded,legal,raw):
        """What the network leans towards: P(act) and each hand card's share of its plays, from the
        plain export (the rule export's own numbers are the rule's decision only)."""
        # Every card in hand counts here, affordable or not: the card it waits for elixir to play is
        # the one it leans towards. P(act) comes from the real mask.
        held=[k for k in range(4) if raw[self.header['hand_card'][k]]>=0]
        wide=legal.astype(bool).copy()
        for k in held:wide[1+k*576:1+(k+1)*576]=True
        both=np.stack([legal.astype(bool),wide])
        first=self.plain.run(['first_logp'],dict(observations=np.repeat(padded,2,0),masks=both))[0].astype(np.float64)
        p_act=float(1-np.exp(min(first[0,0],0.)))
        p=np.exp(np.clip(first[1],-80,0))
        play=sum(p[1+k] for k in held)
        cards=[dict(slot=k,name=self.names[int(raw[self.header['hand_card'][k]])] if k in held else None,
                    p=float(p[1+k]/play) if play>0 and k in held else 0.) for k in range(4)]
        leaning=max(held,key=lambda k:p[1+k]) if held else None
        p_ability=float(np.exp(np.clip(first[0,5:],-80,0)).sum())   # real mask: a closed button is ~0
        return dict(p_act=p_act,cards=cards,leaning=leaning,p_ability=p_ability)

    def release(self):pass

def load_policy(*,probe_edge=True,async_edge_probe=False,start_heartbeat=True):
    from .access_client import settings
    if settings():
        from .remote_policy import RemotePolicy
        return RemotePolicy(probe_edge=probe_edge,async_edge_probe=async_edge_probe,start_heartbeat=start_heartbeat)
    return LocalPolicy()
