# LeonidaLabsSE (Glitch Lab, 0.71) - Copyright (C) 2026 Boyley1996. GPL v3, built on Save Garage by NotHGM.
"""Where Lucia and Jason live: their story schedules (EXPERIMENTAL, Glitch Lab).

WHAT IT IS
  Section f74954e3 (ScriptPlayerCharacterSchedule) holds one row per character in CharacterActiveScheduleSaveData
  (0xbffc3ef4): {CharacterId 0x66434d1d: {$data}, ActiveSchedule 0x65b74cd1: {$data}}. The schedule decides where the
  character you aren't playing goes, sleeps and hangs out. Each chapter of the story sets its own.

THE VALUES (checked on the owner's 17 game-written Xbox saves, 30 Dec 2026: every save's pair matches its chapter tag)
  Chapter 2 (Starlet Motel)    Lucia cbaf94d6  Jason e24c25ba   (tag 63f7f2eb)
  Chapter 3 (Bayside)          Lucia 1541e22b  Jason 2fbcc670   (tag 35c1167e)
  Chapter 4 (Y Hotel)          Lucia 95ae6302  Jason 414de992   (tag 47b03a5c)
  Chapter 5 (penthouse)        Lucia 87a5c6f1  Jason 8086679a   (tag 98175b29)
  Chapters 3 to 5 agree with the community table (Dedsec_009, Discord). Chapter 1 (Lucia 744d93d6) is not offered: it is
  said to break the game. One player (Renault Twingo, Xbox) set Chapter 3 on a finished save and it worked.

WHAT IT CHANGES
  Only the ActiveSchedule value of the rows asked for, matched by CharacterId, as the same 10-character "0x" string the
  game writes (so the section's length doesn't change). Nothing else, and never $0x3be0822a beside the list. A missing
  row is refused, never added. Only once the story is finished (the three End of the Road records, safehouse.STORY_END).
  The result is read back and must hold exactly the values asked for.

EDIT SHAPE (savedit 'llSchedule'): {'experimental': True, 'lucia': 'ch2'..'ch5', 'jason': 'ch2'..'ch5'} (either or both).
"""
import json
import re

import featurelib as fl

SEC = 0xf74954e3
CHAR = {'lucia': '0xd058819f', 'jason': '0x072b3ff4'}
SCHEDULES = {
    'ch2': {'lucia': '0xcbaf94d6', 'jason': '0xe24c25ba', 'name': 'Chapter 2: Starlet Motel'},
    'ch3': {'lucia': '0x1541e22b', 'jason': '0x2fbcc670', 'name': 'Chapter 3: Bayside Apartment'},
    'ch4': {'lucia': '0x95ae6302', 'jason': '0x414de992', 'name': 'Chapter 4: Y Hotel'},
    'ch5': {'lucia': '0x87a5c6f1', 'jason': '0x8086679a', 'name': 'Chapter 5: the penthouse'},
}
CH1 = {'lucia': '0x744d93d6'}
ROW = re.compile(rb'\{"\$0x66434d1d":\{"\$data":"(0x[0-9a-f]{8})"\},"\$0x65b74cd1":\{"\$data":"(0x[0-9a-f]{8})"\}\}')


def _rows(txt):
    """{character id: (value, start, end of the value)} of the schedule list."""
    out = {}
    for m in ROW.finditer(txt):
        out[m.group(1).decode()] = (m.group(2).decode(), m.start(2), m.end(2))
    return out


def _finished(b):
    try:
        import safehouse
        import socialposts as sp
        recs = sp._records(fl.Save(b))
        return recs is not None and safehouse.STORY_END <= recs
    except Exception:
        return False


def _which(who, val):
    for k, v in SCHEDULES.items():
        if v[who] == val:
            return k
    return 'ch1' if CH1.get(who) == val else ''


def read(b):
    """{'finished': bool, 'lucia': {'value', 'chapter'}, 'jason': {...}, 'choices': {...}} or {'error': ...}."""
    try:
        txt = fl.Save(b).text(SEC)
    except Exception:
        return {'error': 'no_section'}
    rows = _rows(txt)
    out = {'finished': _finished(b), 'choices': {k: v['name'] for k, v in SCHEDULES.items()}}
    for who, cid in CHAR.items():
        v = rows.get(cid)
        out[who] = {'value': v[0], 'chapter': _which(who, v[0])} if v else None
    return out


def apply(b, choice):
    """-> (bytes, log). Set the schedules asked for (module docstring)."""
    if not isinstance(choice, dict) or set(choice) - {'experimental', 'lucia', 'jason'}:
        raise fl.FeatureError('bad_request')
    if choice.get('experimental') is not True:
        raise fl.FeatureError('experimental_only')
    want = {w: choice[w] for w in ('lucia', 'jason') if choice.get(w)}
    if not want or any(v not in SCHEDULES for v in want.values()):
        raise fl.FeatureError('bad_request')
    if not _finished(b):
        raise fl.FeatureError('schedule_story_not_finished')
    s = fl.Save(b)
    txt = bytearray(s.text(SEC))
    rows = _rows(bytes(txt))
    log = []
    for who, ch in want.items():
        r = rows.get(CHAR[who])
        if not r:
            raise fl.FeatureError('schedule_layout')
        new = SCHEDULES[ch][who].encode()
        if r[0].encode() == new:
            continue
        txt[r[1]:r[2]] = new                        # same length: 10 characters
        log.append({'what': 'llSchedule', 'feature': 'llSchedule', 'experimental': True, 'character': who,
                    'label': '%s now follows the %s schedule' % (who.title(), SCHEDULES[ch]['name']),
                    'from': r[0], 'to': new.decode()})
    if not log:
        return b, []
    json.loads(bytes(txt))                          # still the game's JSON
    s.set_text(SEC, bytes(txt))
    out = s.build()
    back = _rows(fl.Save(out).text(SEC))
    for who, ch in want.items():
        if back.get(CHAR[who], ('',))[0] != SCHEDULES[ch][who]:
            raise fl.FeatureError('verify_failed')
    return out, log
