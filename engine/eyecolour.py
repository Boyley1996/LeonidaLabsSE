# Save Garage - Copyright (C) 2026 NotHGM - GNU GPL v3 with the additional terms in NOTICE; see LICENSE.
# LeonidaLabsSE changes - Copyright (C) 2026 Boyley1996 (0.73: NPC eye colours, LL_EYES).
"""Change eye colour (Save Garage 1.66.0, eyecolour, EXPERIMENTAL, NOT TESTED ON A CONSOLE IN SAVE GARAGE YET).

THE APPROACH (PS5-confirmed by the community)
  Eye colour in GTA VI is baked into the eye KIT (its Drawable and Albedo asset, not a tint), so changing colour means
  swapping the eye kit a character wears to one that renders the colour you want, and giving that kit its 0xcabbe057
  render-cache entry so the game has its drawing data. Players confirmed this on a retail PS5: Lucia's worn eye kit
  854153b3 swapped to 56fa904d gave blue, and green worked too (eye slot 0xea24b45e, state 0x44e21c90). The method is
  proven; only Save Garage's own write path still needs a console A/B (it is Experimental and flagged in the UI).

WHAT THIS DOES
  For a short, curated list of eye-colour kits whose render-cache entry Save Garage can build offline from the game's own
  wardrobe records (charlooks.EYE_COLOUR_KITS -> tools/gen_charlookscache.py -> charlookscache.py -> charlooks.ALL_CACHE),
  this swaps the eye kit (kit role 'eyes', state 0x44e21c90) in the character's head-set look records (the base look
  0x3db5f65a and the copies the game keeps with the face, 0x2750d0b2 / 0x13cbed55) to the chosen colour, and places that
  kit's render-cache entry into the look's render cache. Only kits in EYE_COLOURS are ever written, and only on the
  character whose body the kit is made for (eye kits are body-specific: the chain root is c850c527 for Lucia,
  e2a58b99 for Jason).

THE HARD SAFETY LINE (it can never corrupt a save or write a bad state)
  * The render-cache entry is only ever placed into an EMPTY second-zone slot (indices CACHE_A..CACHE_A+CACHE_B of the
    23-entry cache). A save's own entries are NEVER moved or overwritten (asserted); the game-owned first zone
    (0..CACHE_A-1) and the separator entry are never touched. If there is no empty slot, the write refuses cleanly
    ('no_cache_room'). This is the same holes-only placement proven safe for npcwear.py.
  * In the look records only the eye kit's kit id changes: its state and every other kit of the record are left byte for
    byte. The write goes through a read-back and a round-trip guard: after writing, every head record holds the chosen
    eye kit (and only it as eyes) where the old one was, every other kit is unchanged, the render cache is exactly the
    planned one with every pre-existing entry still present, only the Character looks section may differ, and the same
    edit applied again changes nothing. Any mismatch raises FeatureError('verify_failed') and nothing is saved.

WHAT IS STILL EXPERIMENTAL (why it is flagged and off by default)
  The approach is PS5-confirmed, but whether the game draws the swapped eye kit from a cache entry SAVE GARAGE placed on
  a normal (not NPC-swap) save is not proven here. The remaining gate is one console A/B (write it, load on a PS5/Xbox,
  see if the eye colour changed). Keep a backup. Only the blue kit (56fa904d, Lucia) is a colour the community has
  confirmed; the other entries are each character's own game eye kits, offered so a colour can always be put back.

EDIT SHAPE (savedit 'eyeColour'): {'experimental': True, 'lucia': {'kit': hash}, 'jason': {'kit': hash}}.
  Refused (FeatureError, nothing written): experimental_off, bad_request, looks_layout, no_eye_kit (no eye kit found in
  the head records), not_allowed (a hash not in the curated list), not_compatible (the kit is for the other character's
  body), bad_state (the worn eye kit is not in the base state), no_cache_room, verify_failed.
"""
import json
import re

import charlooks as L
import featurelib as fl
import player as P

FEATURE = 'eyecolour'
WHO = L.WHO
BASE = L.BASE                                              # '44e21c90', the state a worn eye kit has
HEX8 = re.compile(r'[0-9a-f]{8}')

# The curated eye-colour kits this feature can swap to, per character. kit is the eye kit id (role 'eyes'); label is the
# English name the page shows. Every kit here is in charlooks.EYE_COLOUR_KITS (so its render-cache entry is built in
# charlookscache.py) and is body-specific to its character. 56fa904d (Lucia) is the blue the community confirmed on a
# PS5; the "own eyes" entries are each character's own game eye kits, so a colour can always be put back.
EYE_COLOURS = {
    'lucia': [
        {'kit': '9b098d4e', 'label': "Lucia's own eyes (A)"},
        {'kit': 'cd0b9b15', 'label': "Lucia's own eyes (B)"},
        {'kit': '56fa904d', 'label': 'Blue (community-confirmed on PS5)'},
    ],
    'jason': [
        {'kit': '7e8e71e1', 'label': "Jason's own eyes (A)"},
        {'kit': '90355d25', 'label': "Jason's own eyes (B)"},
    ],
}

assert set(c['kit'] for cs in EYE_COLOURS.values() for c in cs) == set(L.EYE_COLOUR_KITS), \
    'eyecolour EYE_COLOURS kits must match charlooks.EYE_COLOUR_KITS'

# LeonidaLabsSE 0.73 (Boyley1996, local change): the 1,032 NPC eye kits of the owner's list (engine/lleyes.json: kit ->
# {'l': who wears it, 'b': f / m / ? the body of the NPCs that wear it, 'n': how many}). Every one has its render-cache
# entry in charlooks.CUSTOM_CACHE (ALL_CACHE or charlookscachex.py). They can go on either character (the pick replaces
# the eye kit worn now, the same swap as above); the page lists the ones worn by that body first.
try:
    import os as _os
    LL_EYES = json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'lleyes.json'), encoding='utf-8'))
except Exception:
    LL_EYES = {}
LL_EYES = {k: v for k, v in LL_EYES.items() if k in L.CUSTOM_CACHE}


try:
    LL_HEADS = json.load(open(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), 'lleyeheads.json'), encoding='utf-8'))
except Exception:
    LL_HEADS = {}


def _head(t, who):
    """The head kit (role 'head') the character's head records hold, or None."""
    for slot, span, kits in L.records(t, who):
        for k, s in kits or []:
            if L._role(who, k) == 'head':
                return k
    return None


def _gap(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / 6 * 1000


def refit(t, who, kit, worn=None):
    """0.73-8 (owner: "we can't be having eyes all over the place"): the eye colour of `kit`, in the eye shape that fits
    the face on now best. The face's own eye shape is the one its head comes with (LL_HEADS, from the game's looks), else
    the eye kit worn now. Among the kits of the same colour (texture) and body, the nearest shape; `kit` itself when nothing
    is known or nothing of that colour is within 4 mm."""
    e = LL_EYES.get(kit)
    if not e or not e.get('t'):
        return kit
    h = _head(t, who)
    ref = LL_EYES.get(LL_HEADS.get(h, '')) or LL_EYES.get(worn or '')
    if not ref or not ref.get('x'):
        return kit
    best, gap = kit, _gap(ref['x'], e['x']) if e.get('x') and e.get('g') == ref.get('g') else float('inf')
    for k, o in LL_EYES.items():
        if o.get('t') == e['t'] and o.get('x') and o.get('g') == ref.get('g'):
            g = _gap(ref['x'], o['x'])
            if g < gap - 1e-9:
                best, gap = k, g
    return best if gap <= 4.0001 else kit


def _cache_of(kit):
    return L.ALL_CACHE.get(kit) or L.CUSTOM_CACHE.get(kit)


def _is_eye(who, k):
    return L._role(who, k) == 'eyes' or k in LL_EYES


def _label(who, kit):
    for c in EYE_COLOURS.get(who, []):
        if c['kit'] == kit:
            return c['label']
    e = LL_EYES.get(kit)
    return ('Eyes worn by %s' % e['l']) if e else None


def _kid(e):
    try:
        return L._kitid(e)
    except fl.FeatureError:
        return None


def _colour(who, kit):
    """The catalogue entry for `kit` on `who`, or a FeatureError: not_allowed (unknown kit) / not_compatible (the kit is
    the other character's body)."""
    for w, cs in EYE_COLOURS.items():
        for c in cs:
            if c['kit'] == kit:
                if w != who and kit not in LL_EYES:
                    raise fl.FeatureError('not_compatible', kit)
                return c
    if kit in LL_EYES:                                     # 0.73: an NPC eye colour, on either character
        return {'kit': kit, 'label': _label(who, kit)}
    raise fl.FeatureError('not_allowed', kit)


def _eye_recs(t, who):
    """[(kits_span, old_eye_kit)] for every head record of `who` that holds exactly one eye kit, or a FeatureError.
    Raises no_eye_kit when no head record holds an eye kit, looks_layout('eyes') when a record holds more than one or a
    kit written another way, looks_layout('eye_mismatch') when the records disagree on the eye kit, bad_state when the
    worn eye kit is not in the base state."""
    recs = L.records(t, who)
    out, olds = [], set()
    for slot, span, kits in recs:
        if kits is None:
            es = []                                        # a kit written another way: no eyes counted here
        else:
            es = [(k, s) for k, s in kits if _is_eye(who, k)]
        if not es:
            continue
        if len(es) != 1:
            raise fl.FeatureError('looks_layout', 'eyes')
        k, s = es[0]
        if s != BASE:
            raise fl.FeatureError('bad_state', k)
        out.append((span, k))
        olds.add(k)
    if not out:
        raise fl.FeatureError('no_eye_kit', who)
    if len(olds) != 1:
        raise fl.FeatureError('looks_layout', 'eye_mismatch')
    return out, next(iter(olds))


def _swap_record(t, span, old, new):
    """The kit array at `span` (start, end incl. brackets) with the one eye kit `old`'s kit id changed to `new`; every
    other kit, and the eye kit's state, left byte for byte."""
    parts = []
    for ka, kz in fl.elements(t, span[0]):
        el = bytes(t[ka:kz])
        m = L.KIT.fullmatch(el)
        if m and m.group(1).decode() == old:
            el = el.replace(b'"0x%s"' % old.encode(), b'"0x%s"' % new.encode(), 1)   # the kit id only (state differs)
        parts.append(el)
    return b'[' + b','.join(parts) + b']'


def _place_cache(cache, entry, old=None):
    """`cache` (the 23 entry byte strings) with `entry` (the chosen kit's render-cache entry) copied into the next EMPTY
    second-zone slot, unless its kit is already in the cache. Holes only: a non-empty slot is never written (asserted).
    Raises FeatureError('no_cache_room') when the second zone has no empty slot left."""
    out = list(cache)
    k = _kid(entry)
    if k is None:
        raise fl.FeatureError('looks_layout', 'cache')
    if k in {_kid(e) for e in out}:
        return out
    hole = next((i for i in range(L.CACHE_A, L.CACHE_A + L.CACHE_B) if out[i] == L.EMPTY_ENTRY), None)
    # 0.73-17 (owner's Wearing now: "2 copies"): the old eye kit's own places first, so the new colour takes them and
    # no third copy goes into an empty slot
    if old and any(_kid(e) == old for e in out):
        hole = None
    if hole is None and old:
        # LeonidaLabsSE 0.73 (owner: "it should replace whatever is picked"): no empty slot, so the new eye kit's
        # drawing data takes the place of the drawing data of the eye kit it replaces (that kit is taken out of every
        # head record, so nothing worn needs its entry any more). Any other entry is still never touched.
        at = [i for i, e in enumerate(out) if _kid(e) == old]     # the game keeps it in both halves: each copy
        if at:
            for i in at:
                out[i] = entry
            return out
    if hole is None:
        raise fl.FeatureError('no_cache_room')
    assert out[hole] == L.EMPTY_ENTRY                      # holes only: never overwrite a save's own cache entry
    out[hole] = entry
    return out


def read(b):
    """{who: {'on': bool (an eye kit was found, so a colour can be set), 'current': kit or None, 'currentLabel': the
    catalogue name of the current kit or None, 'offer': [{hash, label}]}}."""
    out = {}
    try:
        t = fl.Save(b).text(L.LOOKS)
    except Exception:
        t = None
    for who in WHO:
        on, current, label = False, None, None
        if t is not None:
            try:
                _, old = _eye_recs(t, who)
                on, current = True, old
                label = _label(who, old)
            except fl.FeatureError:
                pass
        h = _head(t, who) if t is not None else None
        out[who] = {'on': on, 'current': current, 'currentLabel': label, 'head': h, 'faceEye': LL_HEADS.get(h or ''),
                    'offer': [{'hash': c['kit'], 'label': c['label']} for c in EYE_COLOURS[who]]}
    return out


def plan(t, who, newkit):
    """(old_eye_kit, [(x, y, new_array_bytes) per head record], cache_span, old_cache, new_cache) for one character, or
    raises a FeatureError (module docstring). newkit: the chosen eye-colour kit."""
    _colour(who, newkit)                                   # not_allowed / not_compatible
    if not _cache_of(newkit):
        raise fl.FeatureError('looks_layout', 'cache')
    recs, old = _eye_recs(t, who)
    try:
        st = L.worn_state(t, who)
    except fl.FeatureError as e:
        raise fl.FeatureError('looks_layout', 'cache') from e
    if not st['cache'] or len(st['cache'][1]) < L.CACHE_N:
        raise fl.FeatureError('looks_layout', 'cache')
    cache_span, old_cache = st['cache']
    rec_cuts = [(span[0], span[1], _swap_record(t, span, old, newkit)) for span, _ in recs]
    # 0.73-15 (owner: "I picked green, and this was the colour?", Xbox): the game draws the eyes of the worn record, which
    # can hold another eye kit than the head records (after an NPC swap: the face's own eyes). Its eye kit goes too.
    wk = st.get('kits')
    if wk and wk[0] and wk[1]:
        weyes = [k for k, s in wk[1] if _is_eye(who, k)]
        if len(weyes) == 1 and weyes[0] != newkit:
            rec_cuts.append((wk[0][0], wk[0][1], _swap_record(t, wk[0], weyes[0], newkit)))
    new_cache = old_cache if newkit == old else _place_cache(old_cache, _cache_of(newkit), old)
    return old, rec_cuts, cache_span, old_cache, new_cache


def _norm(edit):
    if not isinstance(edit, dict):
        raise fl.FeatureError('bad_request')
    if edit.get('experimental') is not True:
        raise fl.FeatureError('experimental_off')
    if set(edit) - ({'experimental'} | set(WHO)):
        raise fl.FeatureError('bad_request')
    want = {}
    for who in WHO:
        c = edit.get(who)
        if c is None:
            continue
        if not isinstance(c, dict) or set(c) - {'kit', 'face'} or not isinstance(c.get('kit'), str):   # 0.73-9: 'face' is the UI's note of the face it was picked on (ignored here)
            raise fl.FeatureError('bad_request', who)
        h = c['kit'].lower()
        if not HEX8.fullmatch(h):
            raise fl.FeatureError('bad_request', who)
        want[who] = h
    if not want:
        raise fl.FeatureError('bad_request')
    return want


def apply(b, edit):
    """-> (bytes, log). Change eye colour (module docstring). Nothing is written and no error is raised when the chosen
    colour is already the one worn (the same edit twice does nothing)."""
    want = _norm(edit)
    s = fl.Save(b)
    try:
        t = s.text(L.LOOKS)
    except Exception as e:
        raise fl.FeatureError('looks_layout', 'section') from e
    for who in list(want):                                 # 0.73-8: the colour follows the face (refit)
        try:
            _, worn = _eye_recs(t, who)
        except fl.FeatureError:
            worn = None
        want[who] = refit(t, who, want[who], worn)
    before = {who: L.records(t, who) for who in want}
    plans = {who: plan(t, who, kit) for who, kit in want.items()}
    cuts, done = [], {}
    for who, (old, rec_cuts, cspan, oldc, newc) in plans.items():
        rc = [(x, y, nb) for x, y, nb in rec_cuts if bytes(t[x:y]) != nb]
        if rc or newc != oldc:
            cuts += rc
            if newc != oldc:
                cuts.append((cspan[0], cspan[1], b'[' + b','.join(newc) + b']'))
            done[who] = (old, want[who], oldc, newc)
    if not done:
        return b, []
    for x, y, nb in sorted(cuts, key=lambda c: -c[0]):
        t = t[:x] + nb + t[y:]
    # the read-back: every head record holds the chosen eye kit where the old one was, every other kit byte for byte,
    # the render cache is exactly the planned one and every pre-existing entry is still present
    try:
        json.loads(t)
    except ValueError as e:
        raise fl.FeatureError('verify_failed') from e
    for who, (old, new, oldc, newc) in done.items():
        after = {slot: kits for slot, _, kits in L.records(t, who)}
        bef = {slot: kits for slot, _, kits in before[who]}
        if set(after) != set(bef):
            raise fl.FeatureError('verify_failed')
        for slot, kits in bef.items():
            if kits is None or after[slot] is None:
                raise fl.FeatureError('verify_failed')
            want_kits = [(new if k == old and _is_eye(who, k) else k, st) for k, st in kits]
            if after[slot] != want_kits:
                raise fl.FeatureError('verify_failed')
        st = L.worn_state(t, who)
        if not st['cache'] or st['cache'][1] != newc:
            raise fl.FeatureError('verify_failed')
        for e in oldc:
            if e != L.EMPTY_ENTRY and e not in newc and _kid(e) != old:   # every other cache entry is still there
                raise fl.FeatureError('verify_failed')
    s.set_text(L.LOOKS, t)
    out = s.build()
    s0, s2 = fl.Save(b), fl.Save(out)
    ei = s0.index(L.LOOKS)
    if len(s0.secs) != len(s2.secs) or any(x != y for i, (x, y) in enumerate(zip(s0.secs, s2.secs)) if i != ei):
        raise fl.FeatureError('verify_failed')
    again = fl.Save(out).text(L.LOOKS)                      # the same edit again changes nothing
    for who, kit in want.items():
        p = plan(again, who, kit)
        if any(bytes(again[x:y]) != nb for x, y, nb in p[1]) or p[4] != p[3]:
            raise fl.FeatureError('verify_failed')
    log = []
    for who, (old, new, oldc, newc) in done.items():
        lab = _label(who, new) or new
        log.append({'what': FEATURE, 'feature': FEATURE, 'step': 'eyecolour', 'character': who, 'experimental': True,
                    'label': 'Eye colour changed (%s): %s. Experimental, not tested on a console in Save Garage yet - it '
                             'may not show in game; keep a backup.' % (P.NAME[who], lab),
                    'kit': new, 'from': old})
    return out, log
