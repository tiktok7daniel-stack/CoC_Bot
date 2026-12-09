"""Supervised ONE opening placement, using actual local game screenshots.

Deliberately narrow: fixed measured Training Camp layout/skin/deck, recognised hand,
empty arena, 2:55 through 2:36 only. No general troop tracker or full-match autonomy.
Unseen queue entries and unsupported internal fields remain unknown. Tower maximum
HP is a level16 table prior, not an invisible HP reading. Never reads a sim fixture.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import time

from PIL import Image
from .device import Device, PACKAGE
from .image_match import correlation, roi  # shared with the navigation screen checks
import numpy as np

REFERENCE = Path("runtime/practice-observe")
HAND_X = (245, 450, 650, 855)
KNOWN_HAND = ("Mortar", "BlowdartGoblin", "Giant", "ElectroSpirit")
DECK = ("Giant", "BattleRam", "GoblinBarrel", "HogRider", "ElectroDragon", "Mortar", "BlowdartGoblin", "ElectroSpirit")
LEVELS = (16,15,15,15,15,14,15,14)
COSTS = dict(zip(DECK, (5,4,3,4,4,4,3,1)))
CLOCK_LABELS = {5:175, 6:173, 7:172, 8:171, 9:170, **{i:180-(i+1) for i in range(10,24)}}
CALIBRATION = {"width":1080, "height":1920, "arena_left":80, "arena_bottom":1488,
               "tile_px_x":920/18, "tile_px_y":41.4,
               "method":"manual tower/river/ground alignment; approximate, not frame-perfect"}


class OpeningObserver:
    def __init__(self, metadata):
        self.meta = metadata
        self.ids = {n:i for i,n in enumerate(metadata["vocabulary"]["names"])}
        self.h = {}
        for i,n in enumerate(metadata["schema"]["header_fields"]):
            self.h.setdefault(n, []).append(i)
        self.e = {n:i for i,n in enumerate(metadata["schema"]["entity_fields"])}
        self.reference = Image.open(REFERENCE/"frame-008.png").convert("RGB")
        self.hand_templates = {
            name:roi(self.reference,(x+18,1620,x+155,1745),(40,40))
            for name,x in zip(KNOWN_HAND,HAND_X)}
        self.next_template = roi(self.reference,(65,1800,135,1870),(24,24))
        # Additional manually identified real hand art from the next practice.
        extra = Image.open(Path("runtime/trial-current.png")).convert("RGB")
        for name,slot in (("BattleRam",1),("GoblinBarrel",2)):
            x=HAND_X[slot]
            self.hand_templates[name]=roi(extra,(x+18,1620,x+155,1745),(40,40))
        self.next_templates={"ElectroDragon":self.next_template,
                             "HogRider":roi(extra,(65,1800,135,1870),(24,24))}
        extra2=Image.open(Path("runtime/trial-two.png")).convert("RGB")
        x=HAND_X[3]
        self.hand_templates["ElectroDragon"]=roi(extra2,(x+18,1620,x+155,1745),(40,40))
        self.next_templates["Giant"]=roi(extra2,(65,1800,135,1870),(24,24))
        extra3=Image.open(Path("runtime/trial-four.png")).convert("RGB")
        x=HAND_X[2]
        self.hand_templates["HogRider"]=roi(extra3,(x+18,1620,x+155,1745),(40,40))
        self.next_templates["BlowdartGoblin"]=roi(extra3,(65,1800,135,1870),(24,24))
        self.clock_templates = {
            sec:roi(Image.open(REFERENCE/f"frame-{i:03}.png"),(925,50,1065,105))>200
            for i,sec in CLOCK_LABELS.items()}
        frames = np.stack([roi(Image.open(REFERENCE/f"frame-{i:03}.png"),(100,140,980,1480),(220,335))
                           for i in (5,6,7,8,9)])
        self.low, self.high = frames.min(0)-28, frames.max(0)+28
        self.trainer = roi(self.reference,(100,10,420,56),(80,12))

    def read(self, image):
        if image.size != (1080,1920):
            raise ValueError("Display changed")
        trainer_score = correlation(roi(image,(100,10,420,56),(80,12)), self.trainer)
        if trainer_score < .97:
            raise ValueError("Not the calibrated Training Camp opponent")
        clock = roi(image,(925,50,1065,105))>200
        clock_scores = sorted((float(np.mean(clock != template)), sec) for sec,template in self.clock_templates.items())
        mismatch, remaining = clock_scores[0]
        if mismatch > .035:
            raise ValueError("Outside verified opening clock window")
        scores, hand = [], []
        for x in HAND_X:
            # Slot borders differ by a few pixels; match bounded horizontal offsets.
            crops=[roi(image,(x+18+dx,1620,x+155+dx,1745),(40,40)) for dx in (-6,-3,0,3,6)]
            candidates = sorted(((max(correlation(crop,t) for crop in crops),n) for n,t in self.hand_templates.items()), reverse=True)
            if candidates[0][0] < .96 or candidates[0][0]-candidates[1][0] < .12:
                raise ValueError("Unrecognised/changed opening hand")
            score, name = candidates[0]
            scores.append(score)
            hand.append(name)
        if len(set(hand)) != 4:
            raise ValueError("Duplicate card recognition")
        next_crop=roi(image,(65,1800,135,1870),(24,24))
        next_scores=sorted(((correlation(next_crop,t),n) for n,t in self.next_templates.items()),reverse=True)
        next_card=next_scores[0][1] if next_scores[0][0]>.96 else None
        board = roi(image,(100,140,980,1480),(220,335))
        changed = np.any((board < self.low) | (board > self.high),axis=2)
        # Small tiles catch local units rather than diluting them across the whole arena.
        peak = max(float(changed[y:y+12,x:x+12].mean()) for y in range(0,324,6) for x in range(0,208,6))
        if peak > .24:
            raise ValueError(f"Arena differs from empty calibration ({peak:.3f})")
        bar = roi(image,(320,1860,1040,1880))
        pink = ((bar[:,:,0]>150)&(bar[:,:,2]>140)&(bar[:,:,1]<190)).mean(0)>.55
        where = np.flatnonzero(pink)
        if len(where)<100:
            raise ValueError("Elixir bar unavailable")
        elixir = min(10.0,(where[-1]+1)/720*10)
        lower = max(0.0,elixir-.35)
        return {"remaining_s":remaining, "hand":hand, "hand_scores":scores,
                "next":next_card, "elixir_estimate":elixir,"elixir_lower_bound":lower,
                "empty_arena_max_changed_patch":peak,"trainer_score":trainer_score,
                "clock_mismatch":mismatch,"non_tower_entities_observed":0,
                "provenance":{
                    "hand":"screen-template-classification; base forms only",
                    "elixir":"screen bar estimate; conservative .35 reserve",
                    "clock":"visible timer template",
                    "entities":"empty-arena difference gate; six static towers",
                    "deck_levels":"manually read regular deck1 screenshot",
                    "tower_hp":"full princess4858 verified in calibration; king7728 level16 table prior",
                    "enemy_elixir":"estimated equal to own before any detected deployment",
                    "queue":"next template if recognised, otherwise unknown; remaining three unknown (-1)",
                    "legality":"conservative troop-only own-half subset; no building/spell/ability",
                    "coordinates":CALIBRATION["method"]}}

    def encode(self, facts):
        s = self.meta["schema"]
        raw = np.zeros(s["header_ints"]+80*s["entity_ints"], dtype=np.int32)
        def put(name, value):
            raw[self.h[name]] = value
        for name in ("enemy_seen","pending_card","ability_champion","ability_unit","enemy_play_card",
                     "enemy_play_cast","enemy_play_x","enemy_play_y","enemy_play_point_ticks",
                     "queue","enemy_seen_evolution"):
            put(name,-1)
        elapsed = 180-facts["remaining_s"]
        for name,value in {"tick":elapsed*20,"episode_step":elapsed*4,"time_ms":elapsed*1000,
                           "section_left_ms":facts["remaining_s"]*1000,"full_bar_ms":28000,
                           "decision_ticks":5,"play_delay_ticks":20,"entity_count":6}.items():
            put(name,value)
        put("elixir",int(facts["elixir_estimate"]*10000))
        put("enemy_elixir",int(facts["elixir_estimate"]*10000))
        put("hand_card",[self.ids[n] for n in facts["hand"]])
        put("hand_cost",[COSTS[n] for n in facts["hand"]])
        put("deck",[self.ids[n] for n in DECK])
        put("deck_level",LEVELS)
        # UI had no active evolution on these slots; no evolved-form inference claimed.
        put("deck_slot",[0,0,0,0,0,0,0,0])
        next_id=self.ids[facts["next"]] if facts["next"] else -1
        put("next_card",next_id)
        put("queue",[next_id,-1,-1,-1])
        for side in ("own","enemy"):
            for tower,hp in (("king",7728),("left",4858),("right",4858)):
                put(f"{side}_{tower}_hp",hp)
                put(f"{side}_{tower}_max_hp",hp)
        # Build from static calibrated towers and explicit priors, never a copied replay row.
        for i,(side,x,y,king) in enumerate(((0,9000,3000,True),(0,3500,6500,False),(0,14500,6500,False),
                                           (1,9000,29000,True),(1,3500,25500,False),(1,14500,25500,False))):
            entity = np.zeros(s["entity_ints"],dtype=np.int32)
            values = {"id":i,"kind":2,"side":side,"row":self.ids["KingTower" if king else "PrincessTower"],
                      "x":x,"y":y,"hp":7728 if king else 4858,"max_hp":7728 if king else 4858,
                      "flags":353 if king else 289,"level":16,"target":-1,"speed_percent":100,
                      "hit_speed_percent":100,"buff_0":-1,"buff_1":-1,"buff_2":-1,
                      "aim_x":-1,"aim_y":-1,"ability_ticks":-1,"attack_ms":-1,"load_ms":-1}
            for name,value in values.items():
                entity[self.e[name]]=value
            start=s["header_ints"]+i*s["entity_ints"]
            raw[start:start+s["entity_ints"]]=entity
        mask=np.zeros(s["actions"],dtype=np.bool_)
        mask[0]=True
        for slot,name in enumerate(facts["hand"]):
            if name not in ("Giant","BlowdartGoblin","ElectroSpirit","HogRider","ElectroDragon","BattleRam") or COSTS[name]>facts["elixir_lower_bound"]:
                continue
            for row in range(2,14):
                for col in range(2,16):
                    # Conservative radius around all three own towers.
                    if any(abs(col+.5-x)<2.5 and abs(row+.5-y)<2.5 for x,y in ((9,3),(3.5,6.5),(14.5,6.5))):
                        continue
                    mask[1+slot*576+row*18+col]=True
        return raw,mask


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arm-one-practice",action="store_true")
    p.add_argument("--request-placement",action="store_true",help="Supervised PLAY trigger; network chooses card/tile only")
    p.add_argument("--seconds",type=int,default=60)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    if args.out.exists():
        raise ValueError("Use a fresh evidence directory; never reuse an armed trial")
    args.out.mkdir(parents=True)
    from .policy import FrozenPolicy
    policy=FrozenPolicy(Path("runtime/frozen/p16-all-w1-best.pt"),Path("runtime/frozen/metadata.json"))
    observer=OpeningObserver(policy.metadata)
    dev=Device()
    if dev.foreground_package()!=PACKAGE:
        raise ValueError("Official game not foreground")
    (args.out/"manifest.json").write_text(json.dumps({"model":policy.manifest,"calibration":CALIBRATION,
        "arm_one_practice":args.arm_one_practice,"request_placement":args.request_placement,
        "scope":"empty opening only; screen estimates/static priors",
        "time":datetime.now(timezone.utc).isoformat()},indent=2))
    print("Observer ready; no inputs unless an actual recognised opening yields PLAY.",flush=True)
    deadline=time.monotonic()+min(args.seconds,120)
    last_reason=None
    trial=0
    while time.monotonic()<deadline:
        if (args.out/"STOP").exists():
            print("Stopped locally",flush=True); return
        before=time.monotonic_ns()
        png=dev.call("exec-out","screencap","-p",binary=True)
        after=time.monotonic_ns()
        image=Image.open(io.BytesIO(png)).convert("RGB")
        try:
            facts=observer.read(image)
        except ValueError as error:
            reason=str(error)
            if reason!=last_reason:
                print(reason,flush=True); last_reason=reason
            # Retain a few game-only diagnostic samples, never Google/login screens.
            if trial<6 and dev.foreground_package()==PACKAGE:
                (args.out/f"rejected-{trial}.png").write_bytes(png)
                trial+=1
            time.sleep(.1)
            continue
        index=len(list(args.out.glob("observation-*.json")))
        stem=args.out/f"observation-{index:03}"
        sha=hashlib.sha256(png).hexdigest()
        raw,mask=observer.encode(facts)
        decision=policy.requested_placement(raw,mask) if args.request_placement else policy.decide(raw,mask)
        stem.with_suffix(".png").write_bytes(png)
        np.savez(stem.with_suffix(".npz"),observation=raw,mask=mask)
        stem.with_suffix(".json").write_text(json.dumps({"facts":facts,"decision":decision,
            "capture_started_ns":before,"capture_ended_ns":after,"sha256":sha},indent=2))
        print(json.dumps({"remaining":facts["remaining_s"],"hand":facts["hand"],"elixir":facts["elixir_estimate"],"decision":decision}),flush=True)
        if decision["kind"]!="PLAY":
            continue
        if not args.arm_one_practice:
            print("Observe-only PLAY; no input",flush=True); return
        # Exactly one atomic drag; stale/wrong app/stop fails before input, no retry.
        foreground=dev.foreground_package()
        age_ms=(time.monotonic_ns()-before)/1e6
        if age_ms>1500 or foreground!=PACKAGE or (args.out/"STOP").exists():
            (args.out/"blocked-input.json").write_text(json.dumps({"age_ms":age_ms,"foreground":foreground,"stop":(args.out/"STOP").exists()}))
            print("Decision stale, stopped or game changed; no input",flush=True); return
        slot=decision["slot"]
        select=(HAND_X[slot]+90,1700)
        deploy=(round(80+(decision["col"]+.5)*920/18),round(1488-(decision["row"]+.5)*41.4))
        record={"status":"consumed-before-input","confirmed":False,"decision":decision,"observation_sha256":sha,
                "select":select,"deploy":deploy,"input_age_ms":(time.monotonic_ns()-before)/1e6,
                "deadline_ms":1500,"note":"one supervised opening probe; conservative actions and approximate calibration"}
        # Exclusive create + fsync; a failed command still consumes this trial.
        with (args.out/"input.json").open("x",encoding="utf-8") as f:
            json.dump(record,f,indent=2); f.flush()
            import os
            os.fsync(f.fileno())
        try:
            if (time.monotonic_ns()-before)/1e6>1500 or (args.out/"STOP").exists():
                record["status"]="cancelled-before-input"
                (args.out/"input-outcome.json").write_text(json.dumps(record,indent=2))
                return
            dev.call("shell","input","swipe",*map(str,select),*map(str,deploy),"180")
            record["status"]="input-sent-unconfirmed"
        except Exception as error:
            record.update(status="input-uncertain-no-retry",error=str(error))
            (args.out/"input-outcome.json").write_text(json.dumps(record,indent=2))
            raise
        (args.out/"input-outcome.json").write_text(json.dumps(record,indent=2))
        for i in range(5):
            dev.capture(args.out/f"after-{i}.png")
        print(json.dumps(record),flush=True)
        return
    print("Window expired; no input",flush=True)


if __name__=="__main__":
    main()
