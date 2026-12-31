# LeonidaLabsSE 0.73-11 (Boyley1996, 31 Dec 2026; owner: "i switched skin colour and it didnt remove the skin i had").
# After a skin tone / NPC swap / body change, the render cache (drawing data) can still hold the OLD head, eyes, hands and
# feet entries, mostly in its first zone (entries 0-11), which Save Garage's writer never touches. The look records no
# longer wear them, but they keep their drawing slots, Wearing now lists them, and the game reads skin from the first
# zone (0.5.36: a red face over a tan body). This pass puts the drawing data of the body part she wears NOW (same role,
# from her look records) in place of each such stale entry, in place: no entry is added or taken out, and no entry but a
# stale body part's is touched. Nothing changes when nothing is stale.
import json
import charlooks as L
import featurelib as fl

ROLES = ('head', 'eyes', 'hands', 'feet')


def _kid(e):
    try:
        return L._kitid(e)
    except Exception:
        return None


def _entry(kit):
    e = L.CUSTOM_CACHE.get(kit) or L.ALL_CACHE.get(kit)
    if e is None:
        return None
    return e if isinstance(e, (bytes, bytearray)) else str(e).encode()


def plan(t, who):
    """(cache span, old entries, new entries, [(slot, old kit, new kit)]) or None when nothing is stale."""
    st = L.worn_state(t, who)
    if not st.get('cache'):
        return None
    span, entries = st['cache']
    recs = L.records(t, who)
    held = [k for _, _, kits in recs for k, _ in (kits or [])]
    worn = [k for k, _ in ((st.get('kits') or (None, None))[1] or [])]
    heldset = set(held) | set(worn)
    now = {}
    for k in worn + held:                               # the worn record first, then the look records
        r = L.ROLES.get(k)
        if r in ROLES and r not in now and _entry(k) is not None:
            now[r] = k
    out, swaps = list(entries), []
    # 0.73-15 (owner: "the web on breast was gone and the garters around the thighs"): an empty entry left in the middle
    # of the second zone (12-21) stops the game drawing what comes after it there (the tattoos past it went in game).
    # The game never leaves one (Save Garage: all 330 game-written caches have it closed), so the entries move up, in
    # their order, and the empty ones go to the end of the zone. Entries 0-11 and 22 on are left where they are.
    if len(out) >= L.CACHE_N:
        z = out[L.CACHE_A:L.CACHE_A + L.CACHE_B]
        full = [e for e in z if _kid(e) != '00000000']
        if len(full) < len(z) and [_kid(e) for e in z[:len(full)]].count('00000000'):
            nz = full + [L.EMPTY_ENTRY] * (len(z) - len(full))
            out[L.CACHE_A:L.CACHE_A + L.CACHE_B] = nz
            swaps.append((-1, 'hole', 'closed'))
    for i, e in enumerate(list(out)):
        k = _kid(e)
        r = L.ROLES.get(k or '')
        if r in ROLES and k not in heldset and r in now and now[r] != k:
            out[i] = _entry(now[r])
            swaps.append((i, k, now[r]))
    return (span, entries, out, swaps) if swaps else None


def apply(b, edit=None):
    """-> (bytes, log). Replaces stale body-part drawing data (module docstring) for both characters."""
    s = fl.Save(b)
    try:
        t = s.text(L.LOOKS)
    except Exception:
        return b, []
    plans = {}
    for who in ('lucia', 'jason'):
        try:
            p = plan(t, who)
        except fl.FeatureError:
            p = None
        if p:
            plans[who] = p
    if not plans:
        return b, []
    before = {who: L.records(t, who) for who in plans}
    for who, (span, old, new, _) in sorted(plans.items(), key=lambda kv: -kv[1][0][0]):
        t = t[:span[0]] + b'[' + b','.join(new) + b']' + t[span[1]:]
    try:
        json.loads(t)
    except ValueError as e:
        raise fl.FeatureError('verify_failed') from e
    for who, (_, old, new, swaps) in plans.items():     # read back: the records as they were, the cache as planned
        if L.records(t, who) != before[who]:
            raise fl.FeatureError('verify_failed')
        st = L.worn_state(t, who)
        if not st['cache'] or list(st['cache'][1]) != list(new) or len(new) != len(old):
            raise fl.FeatureError('verify_failed')
    s.set_text(L.LOOKS, t)
    out = s.build()
    log = [{'what': 'bodyCache', 'character': who, 'label': 'Drawing data tidied (old body parts replaced, gaps in the list closed)',
            'from': ', '.join('%s' % o.upper() for i, o, _ in sw if i >= 0), 'to': ', '.join('%s' % n.upper() for i, _, n in sw if i >= 0),
            **({'holeClosed': True} if any(i < 0 for i, _, _ in sw) else {})}
           for who, (_, _, _, sw) in plans.items()]
    return out, log
