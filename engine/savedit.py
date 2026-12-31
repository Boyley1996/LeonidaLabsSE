# Save Garage - Copyright (C) 2026 NotHGM - GNU GPL v3 with the additional terms in NOTICE; see LICENSE.
"""Editing for decrypted GTA VI story saves beyond money: ammo and stats.

Works the same way as money.py: values are replaced in place inside a section's JSON text, so everything else
stays byte-for-byte as the game wrote it, and every edit is checked against the value it replaces.
All edits for a slot are applied together to the ORIGINAL decrypted file (the ammo, then money through money.patch,
then the stats: see _apply_core), so applying the same set twice gives the same file.

Stats section layout (worked out from real saves, see research notes):
  $0x7a47cb05.$0x0635cbd9.<group> holds four parallel arrays per typed group:
    $0x92f37a48 base-name index, $0x4d20ff5b qualifier index, $0x46be9d78 owner index, $0x450ce2f0 value.
  $0x50983a95 / $0x592f1d24 / $0xe93457ea are the base / qualifier / owner name tables (joaat hashes).
  Owner 0 is the game-wide total, 1 is Lucia, 2 is Jason. For most counters total = Lucia + Jason.
  Floats are written with six decimals ("32.670002"), bools as true/false.
"""
import json, math, re
from collections import namedtuple

import gamelabels
import hashnames
import itemnames
import meanings
import money
import statnames
import weapontypes

M32 = 0xffffffff
joaat = money.joaat
# The Autosave (sdimg_sce_sdmemory) goes back into a chives.dat of a fixed 2 MiB slot, which a re-pack without
# compression (as GarlicSaves has done for some manual saves, about 0.4% over memory.dat) fills at about 2,088,000 bytes of
# memory.dat. app.py refuses an Autosave edit whose memory.dat would pass AUTOSAVE_MAX (autosave_too_big); manual saves
# have no fixed slot. research_scratch/megasave/notes/inventory.md 9.4.
AUTOSAVE_FILE, AUTOSAVE_MAX = 'sdimg_sce_sdmemory', 2080000


# 1.60.0 (outfitsize-160; Discord 1581316013629382729, slowlyhurting: the Stuck story missions fix on an Autosave, then
# removing outfits to make room, refused each time as "more bytes than the limit"): an edit keeps a save at least as long
# as the file it started from (money._rebuild's min_len), with zero bytes where the JSON got shorter. So an Autosave
# already over AUTOSAVE_MAX stayed over it whatever was taken out, and the limit counted those zero bytes. Only the JSON
# and the zero bytes the game writes after it count now (money.repad), and the Autosave is written without the rest.
def autosave_trim(b):
    """b ending where its JSON does, with the zero bytes the game writes after it (money.repad); b itself when it can't
    be read that way."""
    try:
        return money.repad(b)
    except Exception:
        return b


def autosave_size(b):
    """The bytes of a save the Autosave's limit counts (autosave_trim)."""
    return len(autosave_trim(b))


class SaveError(money.SaveError):
    pass


# ---------------------------------------------------------------- stats
STAT_PATH = ('$0x7a47cb05', '$0x0635cbd9')
K_BASE, K_QUAL, K_OWNER, K_VAL = '$0x92f37a48', '$0x4d20ff5b', '$0x46be9d78', '$0x450ce2f0'
T_BASE, T_QUAL, T_OWNER = '$0x50983a95', '$0x592f1d24', '$0xe93457ea'
GROUP_TYPES = {
    '$0x085ee24c': 'int32', '$0x0d49085d': 'float', '$0x77096582': 'bool', '$0x21b27639': 'bool',
    '$0x456ae73c': 'u8', '$0xa17a2c2b': 'int16', '$0x40ee3695': 'u32', '$0x97232209': 'int64', '$0x35e4daa8': 'int64',
}
# Values are kept non-negative: no stat in a real save is negative, and counters below zero make no sense. Each range is
# the field's own width, so a value can never overflow the slot the game reads it from: u8 is an unsigned byte (0-255),
# not the signed 0-127 it used to be capped at, which stopped byte-sized completion counters reaching the value a player
# needed (Discord: doublepumpsformlkalan, hedge.hogs; "can't edit past 99 / past 255").
TYPE_RANGE = {'int32': (0, 2**31 - 1), 'u32': (0, 2**32 - 1), 'int64': (0, 2**63 - 1), 'int16': (0, 2**15 - 1),
              'u8': (0, 2**8 - 1), 'float': (0.0, 1e12)}
# Rows that money.py keeps in sync with the bank, savings, stash and cash balances: never edited here. A save's base-name
# table says which they are (money.money_bases / money.stash_base, by name); MONEY_BASES are their indexes where a save doesn't say.
MONEY_GROUP = '$0x97232209'
# Teleport (teleport.py, where the player loads in, experimental): held back from 1.49.0 while the owner redesigned it,
# on again in 1.50.0 with its own tab and a 3D map of the ground. While this is False the World API leaves the key out
# (app.WORLD_KEYS) and an edit that carries one is refused (bad_request).
TELEPORT = True
MONEY_BASES = (money.STAT_CHECKING, money.STAT_CASH_PLUS_CHECKING, money.STAT_SAVINGS, money.STAT_CASH, money.STAT_STASH)
VAL_RE = re.compile(rb'"\$0x450ce2f0":(?:\{"\$content":"[a-z0-9_]+","\$data":)?\[')

_BASE_NAMES = {joaat(n): n for n in statnames.BASE_NAMES}
_QUAL_NAMES = {joaat(n): n for n in statnames.QUALIFIER_NAMES}
_OWNER_NAMES = {joaat(n): n for n in statnames.OWNER_NAMES}


def _arr(x):
    if isinstance(x, dict):
        return x.get('$data') or []
    return x or []


def stat_rows(sec_txt):
    """-> (groups, tables). groups: {key: {type, base, qual, owner, value}}; tables: {base, qual, owner} hash lists."""
    root = json.loads(sec_txt)[STAT_PATH[0]][STAT_PATH[1]]
    groups = {}
    for g, t in GROUP_TYPES.items():
        v = root.get(g)
        if not isinstance(v, dict):
            continue
        cols = [_arr(v.get(k)) for k in (K_BASE, K_QUAL, K_OWNER, K_VAL)]
        if any(len(c) != len(cols[0]) for c in cols):
            raise SaveError('layout_changed')
        groups[g] = {'type': t, 'base': cols[0], 'qual': cols[1], 'owner': cols[2], 'value': cols[3]}
    tables = {k: [h & M32 for h in _arr(root.get(key))] for k, key in (('base', T_BASE), ('qual', T_QUAL), ('owner', T_OWNER))}
    return groups, tables


def table_names(tables):
    """Readable names for the three name tables (None where unknown) and which of them are inferred."""
    base = [_BASE_NAMES.get(h) or statnames.INFERRED_BASE.get(h) for h in tables['base']]
    qual = [_QUAL_NAMES.get(h) or statnames.INFERRED_QUALIFIER.get(h) for h in tables['qual']]
    owner = [statnames.OWNER_LABELS.get(i) or _OWNER_NAMES.get(h) for i, h in enumerate(tables['owner'])]
    inferred = {'base': [i for i, h in enumerate(tables['base']) if h not in _BASE_NAMES and h in statnames.INFERRED_BASE],
                'qual': [i for i, h in enumerate(tables['qual']) if h not in _QUAL_NAMES and h in statnames.INFERRED_QUALIFIER]}
    return {'base': base, 'qual': qual, 'owner': owner, 'inferred': inferred}


def money_bases(names=None):
    """The base indexes of the stats money.py keeps in step, in a save whose base-name table is names (tables['base']):
    found by name, as money.py finds them; MONEY_BASES without the table."""
    if names is None:
        return MONEY_BASES
    sb = money.stash_base(names)
    return tuple(i for i in (*money.money_bases(names).values(), sb) if i is not None)


def is_protected(group, base_index, bases=MONEY_BASES):
    """Whether a stats row is one of money.py's mirrors, which are never edited here. bases: money_bases() of the save."""
    return group == MONEY_GROUP and base_index in bases


def _fmt(t, v):
    if t == 'bool':
        return b'true' if v else b'false'
    if t == 'float':
        return b'%.6f' % v
    return b'%d' % v


def _parse_tok(t, tok):
    tok = tok.strip()
    if t == 'bool':
        if tok in (b'true', b'false'):
            return tok == b'true'
        raise SaveError('verify_failed')
    return float(tok) if t == 'float' else int(tok)


def _same(t, a, b):
    if t == 'bool':
        return bool(a) == bool(b)
    if t == 'float':
        return abs(float(a) - float(b)) <= max(1e-6, abs(float(b)) * 1e-6)
    return int(a) == int(b)


def coerce(t, v):
    """Check a new value against the stat's type and return it in the right Python type."""
    if t == 'bool':
        if isinstance(v, bool):
            return v
        if v in (0, 1):
            return bool(v)
        raise SaveError('bad_value')
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise SaveError('bad_value')
    lo, hi = TYPE_RANGE[t]
    if t == 'float':
        f = float(v)
        if not math.isfinite(f) or not lo <= f <= hi:
            raise SaveError('out_of_range')
        return f
    if isinstance(v, float) and not v.is_integer():
        raise SaveError('bad_value')
    i = int(v)
    if not lo <= i <= hi:
        raise SaveError('out_of_range')
    return i


def _val_span(txt, group, count):
    """(start, end) of the value array of one stats group inside the section text."""
    key = b'"%s":' % group.encode()
    g = txt.find(key)
    if g < 0 or txt.find(key, g + 1) >= 0:
        raise SaveError('layout_changed')
    k = txt.find(b'"$0x450ce2f0":', g)
    m = VAL_RE.match(txt, k) if k >= 0 else None
    if not m:
        raise SaveError('layout_changed')
    s = m.end()
    e = txt.index(b']', s)
    if (txt[s:e].count(b',') + 1 if e > s else 0) != count:
        raise SaveError('layout_changed')
    return s, e


# Money earned: TOTAL EARNED and each character's MONEY EARNED are lifetimemoneyearned without a qualifier. They rise
# with every source of money (tasks, robberies, safes, tills, pickups, fencing), so an edit to a source moves them too.
# BuckMe is how money was paid, not where it came from, so it isn't added again.
LIFETIME_EARNED = 0xd5188146
EARN_SOURCES = {joaat(q) for q in ('tasks', 'robberies', 'safe', 'till', 'pickups')}


def _apply_stats(txt, changes):
    groups, tables = stat_rows(txt)
    prot = money_bases(tables['base'])
    final, explicit_total, log = {}, set(), []
    for ch in changes:
        g = ch.get('group')
        G = groups.get(g)
        r = int(ch['row'])
        if not G or not 0 <= r < len(G['value']):
            raise SaveError('stale_item')
        if (G['base'][r], G['qual'][r], G['owner'][r]) != (int(ch['base']), int(ch['qual']), int(ch['owner'])):
            raise SaveError('stale_item')
        if not _same(G['type'], G['value'][r], ch['value']):
            raise SaveError('stale_item')
        if is_protected(g, G['base'][r], prot):
            raise SaveError('protected_stat')
        nv = coerce(G['type'], ch['newValue'])
        if _same(G['type'], nv, G['value'][r]):
            continue
        final[(g, r)] = nv
        if G['owner'][r] == 0:
            explicit_total.add((g, r))
        log.append({'what': 'stat', 'group': g, 'row': r, 'label': ch.get('label') or '', 'from': G['value'][r], 'to': nv})

    # Keep the game-wide total (owner 0) equal to Lucia + Jason, but only where it was equal before the edit.
    where = {}
    for g, G in groups.items():
        for r in range(len(G['value'])):
            where[(g, G['base'][r], G['qual'][r], G['owner'][r])] = r
    for (g, r) in list(final):
        G = groups[g]
        if G['type'] == 'bool' or G['owner'][r] not in (1, 2):
            continue
        k = (g, G['base'][r], G['qual'][r])
        r0, r1, r2 = (where.get(k + (o,)) for o in (0, 1, 2))
        if None in (r0, r1, r2) or (g, r0) in explicit_total:
            continue
        v0, v1, v2 = (G['value'][x] for x in (r0, r1, r2))
        if not _same(G['type'], v0, v1 + v2):
            continue
        total = coerce(G['type'], final.get((g, r1), v1) + final.get((g, r2), v2))
        if not _same(G['type'], total, v0):
            final[(g, r0)] = total
            log.append({'what': 'stat_total', 'group': g, 'row': r0, 'from': v0, 'to': total})

    # keep the money-earned totals in step with the sources edited (unless a total was edited itself)
    A, Q = tables['base'], tables['qual']
    delta = {1: 0, 2: 0}
    for (g, r), nv in list(final.items()):
        G = groups[g]
        if A[G['base'][r]] == LIFETIME_EARNED and G['qual'][r] and Q[G['qual'][r]] in EARN_SOURCES and G['owner'][r] in (1, 2):
            delta[G['owner'][r]] += nv - G['value'][r]
    if delta[1] or delta[2]:
        for g, G in groups.items():
            for r in range(len(G['value'])):
                if A[G['base'][r]] != LIFETIME_EARNED or G['qual'][r] != 0 or (g, r) in final:
                    continue
                o = G['owner'][r]
                add = delta[1] + delta[2] if o == 0 else delta.get(o, 0)
                if add:
                    nv = coerce(G['type'], max(0, G['value'][r] + add))
                    final[(g, r)] = nv
                    log.append({'what': 'stat_total', 'group': g, 'row': r, 'from': G['value'][r], 'to': nv})

    for g in sorted({g for g, _ in final}):
        G = groups[g]
        s, e = _val_span(txt, g, len(G['value']))
        toks = txt[s:e].split(b',')
        for (gg, r), nv in final.items():
            if gg != g:
                continue
            if not _same(G['type'], _parse_tok(G['type'], toks[r]), G['value'][r]):
                raise SaveError('verify_failed')
            toks[r] = _fmt(G['type'], nv)
        txt = txt[:s] + b','.join(toks) + txt[e:]
    return txt, log


# ---------------------------------------------------------------- ammo
AMMO_TYPES = ('pistol', 'revolver', 'smg', 'rifle', 'shotgun', 'sniper', 'marksman', 'mg', 'minigun', 'sporting',
              'thrown_grenade', 'thrown_bomb', 'launched_rpg',
              # 1.55.0: the grenade launcher, flare gun and Coil Shocker, and the Molotov and Flash Grenade (their ids are
              # ammo_<type>, the item database's names; game-written saves hold each at slotid_ammo under the character)
              'launched_grenade', 'special_flare', 'special_stun', 'molotov', 'thrown_flashbang',
              # 1.57.0: the non-lethal ammo chapter 5 missions hand out (AMMO_NONLETHAL below)
              'pistol_rubber', 'rifle_rubber', 'sniper_non_lethal')
AMMO_ITEMS = {joaat('ammo_' + t): t for t in AMMO_TYPES}
AMMO_ITEMS[0x785b097b] = 'speargun'          # ammo_launched_spear (the item database's name); 'speargun' since 1.4x
AMMO_HASH = {t: h for h, t in AMMO_ITEMS.items()}
# the game's text for the ammo types itemnames.py has no label for (the item database's name labels)
_AMMO_TEXT = {'launched_grenade': 'Grenade launcher ammo', 'special_flare': 'Flare gun ammo', 'special_stun': 'Coil Shocker charge',
              'molotov': 'Molotov', 'thrown_flashbang': 'Flash grenade',
              'pistol_rubber': 'Rubber pistol ammo', 'rifle_rubber': 'Rubber assault rifle ammo',
              'sniper_non_lethal': 'Sniper rifle non-lethal ammo'}


def _sentence(text):
    """'Assault Rifle Ammo' -> 'Assault rifle ammo'. Words in capitals, such as SMG, stay as they are."""
    words = text.split(' ')
    return ' '.join(words[:1] + [w.lower() if w[:1].isupper() and w[1:].islower() else w for w in words[1:]])


# What the game calls each ammo type, from its text.
AMMO_LABELS = {t: _AMMO_TEXT.get(t) or _sentence(itemnames.ITEM_LABELS.get(h, t.capitalize() + ' ammo')) for h, t in AMMO_ITEMS.items()}
SLOT_AMMO = joaat('slotid_ammo')
# A full load of each ammo type: the game won't sell or refill past these, and nothing in it raises them. Pistol,
# shotgun, tactical rifle, assault rifle and sniper are published figures; the rest are what a full refill of every
# standard type leaves in a real save. The full amount of grenades, sticky bombs, RPG and speargun ammo isn't known.
AMMO_FULL = {'pistol': 100, 'shotgun': 100, 'marksman': 120, 'rifle': 300, 'sniper': 80,
             'revolver': 100, 'smg': 300, 'mg': 200, 'minigun': 300, 'sporting': 200}
# 1.57.0: non-lethal ammo (ammo_pistol_rubber, ammo_rifle_rubber, ammo_sniper_non_lethal; the game's text names them
# Rubber Pistol Ammo, Rubber Assault Rifle Ammo and Sniper Rifle Non-Lethal Ammo). Chapter 5 missions hand it out. Its
# full load is the most the item catalogue lets slotid_ammo hold of it (catalog_sp 0622eda3, 9ea8b8f4), which for the
# pistol, assault rifle and sniper ammo is AMMO_FULL's figure too (100, 300, 80); the one save on this machine that
# holds these rows (another console's, read only) holds exactly these amounts. Left out: ammo_shotgun_bag (3df292d0),
# which that save also holds (100) but the game's text never names. Kept apart from AMMO_FULL, so ammo.py's standard
# types stay as they are.
AMMO_NONLETHAL = {'pistol_rubber': 100, 'rifle_rubber': 300, 'sniper_non_lethal': 80}
# The most Save Garage writes where the full load isn't known. Where it is, the full load is the limit: tested on a PS5,
# the game cut 9,999 rounds back to a full load when it loaded the save.
AMMO_MAX = 9999


def ammo(sec_txt):
    """Ammo rows the two protagonists currently carry. inv 0 = Lucia, inv 1 = Jason."""
    root = json.loads(sec_txt)['$0x7a47cb05']['$0xd3f59a5e']['$0x789bdd41']
    out = []
    for n in range(min(2, len(root))):
        v = money._inventory(sec_txt, n)
        for r, item in enumerate(v['item']):
            if item & M32 in AMMO_ITEMS and v['slot'][r] & M32 == SLOT_AMMO:
                t = AMMO_ITEMS[item & M32]
                full = AMMO_FULL.get(t) or AMMO_NONLETHAL.get(t)
                out.append({'inv': n, 'idx': r, 'type': t, 'label': AMMO_LABELS[t], 'value': v['qty'][r],
                            'full': full, 'max': full or AMMO_MAX})
    return out


def _apply_ammo(txt, changes):
    current = {(a['inv'], a['idx']): a for a in ammo(txt)}
    log = []
    for ch in changes:
        a = current.get((int(ch['inv']), int(ch['idx'])))
        if not a or a['value'] != ch['value']:
            raise SaveError('stale_item')
        nv = ch['newValue']
        if isinstance(nv, bool) or not isinstance(nv, (int, float)) or (isinstance(nv, float) and not nv.is_integer()):
            raise SaveError('bad_value')
        nv = int(nv)
        if not 1 <= nv <= a['max']:
            raise SaveError('out_of_range')
        if nv == a['value']:
            continue
        txt = money._set(txt, money._qty_span(txt, a['inv']), a['idx'], a['value'], nv)
        log.append({'what': 'ammo', 'inv': a['inv'], 'type': a['type'], 'label': a['label'], 'from': a['value'], 'to': nv})
    return txt, log


# ---------------------------------------------------------------- whole-file
# ---------------------------------------------------------------- what a bad_request was about
# 1.50.0 (S1N1S73R's report): "The edit didn't match this save" with "FAIL save_bad_request" and nothing else, on an edit
# of 38 changes, so nobody could tell which part of it was refused. Every bad_request apply raises now carries .part (the
# part of the edit, as the page sends it: 'garage', 'world.lucia', 'completion.missedEvents', ...) and .detail, which
# names the part, the field where one is known (a FeatureError's own detail, or the exception's message) and where in the
# engine it was refused, for example "garage: add[0].variant: not a police car (garage.py line 1533)".
BAD = 'bad_request'


def _where(e):
    """'<module>.py line N' of the engine line that raised e (or the error it was raised from), '' when unknown."""
    import traceback
    while e.__cause__ is not None and e.__traceback__ is None:
        e = e.__cause__
    tb = traceback.extract_tb(e.__traceback__) if e.__traceback__ is not None else []
    return '%s line %d' % (tb[-1].filename.replace('\\', '/').rsplit('/', 1)[-1], tb[-1].lineno) if tb else ''


def _what(e):
    """A short text for what an error was about: a FeatureError's detail, or an exception's own message."""
    d = getattr(e, 'detail', None)
    if d:
        return str(d)
    if isinstance(e, (KeyError, ValueError, TypeError, IndexError)):
        m = str(e).strip()
        return '%s%s' % (type(e).__name__, (': ' + m[:120]) if m else '')
    return ''


def named(e, part, cause=None):
    """e (a SaveError) with its .part and .detail set, when it is a bad_request that has no part yet; cause: the error it
    replaces (a KeyError or ValueError of the part's own checks). Returns e."""
    if str(e) != BAD or getattr(e, 'part', None):
        return e
    src = cause if cause is not None else e
    what, at = _what(src), _where(src)
    e.part = part
    e.field = (what or at)[:120]                     # what the page's message names: the field, else the engine line
    e.detail = '%s: %s%s' % (part, what or 'refused', ' (%s)' % at if at else '')
    return e


def _bad(part, cause):
    return named(SaveError(BAD), part, cause)


def _step(part, fn, *args, **kw):
    """fn(*args, **kw) for one part of the edit: a bad_request it raises names the part (named); a KeyError, ValueError,
    TypeError or IndexError of its checks is a bad_request for that part."""
    try:
        return fn(*args, **kw)
    except money.SaveError as e:
        raise named(e, part)
    except (KeyError, ValueError, TypeError, IndexError) as e:
        raise _bad(part, e) from e


# 1.68.0 (GitHub #681, extended to the other experimental look edits): a look edit the save's own records cannot take
# (verify_failed, looks_layout, no_cache_room and the eye-kit/state/outfit siblings, all common after an NPC swap) must
# NOT sink the OTHER edits bundled in the same save. Before this, a charLooks swap or an npcWear piece that failed the
# round-trip verify aborted the whole patch (save_verify_failed), so a body-slider, outfit or money edit in the same
# pass was lost too, and a user who had deleted the console save to send back was stranded (dari.anis, 1.67.0). Each
# experimental look step is now deferred: kept out, the rest saved, the skip noted; if it was the only edit, its reason
# is surfaced. A request-shape or wrong-pick error (experimental_off, bad_request, not_allowed, not_compatible,
# slot_clash, hash_no_face, no_look, ...) still raises, so the user is told their pick was invalid.
_LOOK_DEFERRABLE = frozenset({'verify_failed', 'looks_layout', 'no_cache_room', 'no_eye_kit', 'bad_state', 'no_active_outfit'})
_BARBER_DEFERRABLE = frozenset({'barber_look_face', 'barber_look_hair', 'barber_no_hair'})   # 0.5.64-1
_LOOK_NOTE = {'barber': ('barber', 'The Barber pick (hairstyle, hair colour or lashes)'), 'charLooks': ('charlooks', 'The character look'), 'npcDress': ('npcdress', 'The clothes worn over the NPC look'),
              'npcWear': ('npcwear', 'The NPC garment'), 'eyeColour': ('eyecolour', 'Eye colour')}


def _look_defer(part, fn, b, edit, deferred):
    """Run an experimental look step; a _LOOK_DEFERRABLE SaveError is recorded in `deferred` and the save left exactly as
    it was (each look module refuses by raising before it writes, so nothing is half-applied), so the other edits in the
    same patch still save. Any other error still raises."""
    try:
        return _step(part, fn, b, edit)
    except money.SaveError as e:
        if str(e) in _LOOK_DEFERRABLE:
            deferred.append((part, e))
            return b, []
        raise


# ---------------------------------------------------------------- whole-file
_APPLY_LOCK = __import__('threading').RLock()


def apply(b, edits):
    """edits: {'money': [...], 'ammo': [...], 'stats': [...], 'guns': {...}, 'items': {...}, 'consumables': {...},
    'missingAmmo': {...}, 'outfits': {...}, 'completion': {...}, 'world': {...}} applied to the original file -> (bytes, log).
    'guns' is guns.py's choice ({'lucia': [...], 'jason': [...]}); 'items' is items.py's ({'add': [{'owner', 'item', 'gun'}]},
    the Wardrobe and gear section); 'fixVariants': true makes the weapon variants the characters own equippable
    (weaponunlocks.py, for saves an older version added variants to); 'consumables' is consumables.py's ({'lucia': [...] | 'all' | {id: count | 'max'}, 'jason': ...}, the Consumables tab);
    'missingAmmo' is ammo.py's ({'lucia': [...] | 'all', 'jason': ...}, missing ordinary ammo on the Ammo tab); 'outfits' is
    outfits.py's ({'lucia': [outfit ids] | 'all', 'jason': ...}, the Wardrobe's Saved outfits); 'storyHair' is
    storyhair.py's ({'lucia': {'style': hex, 'colour': 'story' | 'keep'}}, the Wardrobe's Story hairstyles); 'tattoos' is
    tattoos.py's ({'add': [{'owner': 'lucia' | 'jason', 'item': hex}], 'remove': [...]}, the Wardrobe's Tattoos); 'barber' is barber.py's
    ({'lucia': {'style': hex, 'colour': hex, ...}, 'jason': {...}}, the Wardrobe's Barber); 'nails' is nails.py's
    ({'lucia': {'manicure': hex | 'none', 'pedicure': hex | 'none'}, 'jason': {...}}, the Wardrobe's nail salon: keep one
    nail polish the character owns, or take them off); 'charLooks' is charlooks.py's ({'experimental': True, 'lucia':
    {'preset': id, 'parts': [...]} | {'restore': {'records': {...}}}, 'jason': {...}}, the Barber & salon's Character
    looks, experimental); 'npcDress' is npcdress.py's ({'experimental': True, 'lucia': {'kits': [[garment, state]]}},
    the Wardrobe's clothes worn now over an NPC look, 1.60.0); 'npcWear' is npcwear.py's ({'experimental': True, 'lucia':
    {'kits': [[garment, state]]}}, a curated NPC garment worn now on the outfit the character has on, with its render-
    cache entry so the game can draw it, 1.66.0, experimental); 'fursuit' is fursuit.py's ({'experimental': True, 'jason':
    {'parts': {part: {'rows': [tints]}}, 'slot': hex}}, Jason's fursuit in any colours, experimental); 'restoreSafehouse' is safehouse.py's ({'experimental':
    True}, GitHub #499 and #673: restore Jason's Key Lento house once the story is finished - own property 0x85e736e9
    through the give machinery, switch the estate entry 0x4fdf20e8 on and have the game draw the house standing,
    experimental, idempotent); 'lookPiercings' is lookrepair.apply_piercings's
    ({'experimental': True, 'lucia': True}, NPC swap's and Character looks' "Take the piercings out of every look record",
    1.62.0); 'mmChar' is mmchar.py's ({'experimental': True, 'lucia': {'add':
    [hex], 'drop': [hex]}, 'jason': {...}, 'model': hex}, the Wardrobe's Character glitches, expcodes' fork); 'fixInventory'
    is invrepair.py's ({'characters': ['lucia', 'jason']}, run before everything else); 'gunGear' is gungear.py's
    ({'remove': [{'owner', 'gun', 'item', 'kit'}], 'reset': [{'owner', 'gun'}]}, the Wardrobe's Weapon parts: items
    taken out from under a gun, run after the repair and before the rest); 'completion' holds
    one choice per Completion part, 'cheats' (challenges.apply_cheats: {'cheats': 'all' | [ids], 'story_flag': bool}, or
    the older {'trackers': ...}) among them; 'world' holds world.py's time, health
    and armour, player.py's 'lucia', 'jason' and 'relationship', levels.py's 'levels', growth.py's 'growth', fog.py's
    'fog', radio.py's 'radio', phonecontacts.py's 'contacts', newsapp.py's 'news' and, while TELEPORT is on, teleport.py's 'teleport' (refused
    as bad_request otherwise). A bad_request names
    the part and the field it was about (named).
    An edit may leave a character's inventory with as many Items entries as it had when the edit began, when that is
    more than money.item_cap's cap (money.edit_start), and the parts that take rows out (removeItems, removeClothing,
    slotsCleanup) run before the parts that add them, so what they free counts for the adds (1.57.1, sviviid)."""
    # LeonidaLabsSE 0.5.23: one edit at a time. Wearing now's preview runs this same writer while a Save may be running;
    # some parts keep module state for the length of a write (npcdress.KEEP, the look writer's regroup switch), so two at
    # once could see each other's (stress test run 5: a Save failed verify only when the page was open beside it)
    with _APPLY_LOCK:
        items0 = money.item_counts(b)                # each inventory's Items entries before: item_note, the cap's floor
        with money.edit_start({w: items0[n] for n, w in enumerate(('lucia', 'jason')) if n in items0}):
            out, log = _apply(b, edits, items0)
            cl = edits.get('charLooks') if isinstance(edits, dict) else None
            if out != b and isinstance(cl, dict) and not edits.get('llPreview') and not any(isinstance(cl.get(w), dict) and 'restore' in cl[w] for w in ('lucia', 'jason')):
                import charlooks                     # LeonidaLabsSE 0.5.43: the same edit saved again leaves the file as it is
                if charlooks.ll_same(b, out):
                    return b, log
            return out, log


def _apply(b, edits, items0):
    """apply's parts, in order, under its money.edit_start."""
    b_in = b                                         # LeonidaLabsSE 0.5.19: the save as it came (_ll_replace_drop)
    fix_log = []
    if edits.get('fixInventory'):                    # first: a character's inventory repaired (invrepair.py, experimental), so the
        import invrepair                             # parts below that refuse a damaged inventory can work on the repaired one
        b, fix_log = _step('fixInventory', invrepair.apply, b, edits['fixInventory'])
    import guns                                      # every weapon, kit and part the characters hold (after a repair), so the
    held = guns.held_weapons(b)                      # edit can be refused if any of them would be gone afterwards
    import npcdress                                  # 1.60.0 (npcdress): an NPC look the save has on, its pieces in the worn
    looks_held = npcdress.hold(b)                    # outfit, their drawing entries and the pointers (THE GUARD, below)
    b, log = _apply_core(b, edits)
    log = fix_log + log
    if edits.get('raw'):
        import savebrowse
        try:
            b, rlog = savebrowse.apply(b, edits['raw'])
        except (KeyError, ValueError, TypeError) as e:
            raise _bad('raw', e) from e
        except savebrowse.BrowseError as e:
            raise SaveError(str(e)) from e
        except Exception as e:                       # a path that no longer exists, for example
            raise SaveError('stale_item') from e
        log += rlog
    if edits.get('gunGear'):                         # items taken out from under a gun, or a gun reset to its standard kit
        import gungear                               # (gungear.py, GitHub #199). 1.69.0 (GitHub #666): after the ammo and
        if not edits.get('raw'):                     # money edits, whose rows moved when these went first (save_stale_item);
            guns.check_kept(held, guns.held_weapons(b), strict=False)    # so the weapons are checked up to here,
        b, glog = _step('gunGear', gungear.apply, b, edits['gunGear'])   # and the rest of the edit must keep what is left
        held = guns.held_weapons(b)
        log += glog
    # 1.57.1: the parts that only take rows out go before every part that adds some (the Garage, guns, Wardrobe items,
    # consumables, ammo, outfits), so the room they make counts there (sviviid: removals and a car in one edit were
    # refused, the Garage checking the count from before the removals). They come after the ammo, money and Save data
    # edits, which name rows by their index as the save was read.
    if edits.get('removeItems'):                      # take out the shop cosmetics (hair, make-up, tattoos) that break the shops
        import items
        b, rlog = _step('removeItems', items.remove, b, edits['removeItems'])
        log += rlog
    if edits.get('removeClothing'):                   # take owned garments back out of the wardrobe (removeclothes.py, #129, experimental)
        import removeclothes                          # (before the Wardrobe's adds: "all" no longer takes out a garment added now)
        b, rlog = _step('removeClothing', removeclothes.apply, b, edits['removeClothing'])
        log += rlog
    if edits.get('slotsCleanup'):                     # rows the game never uses (invslots.py, 1.57.1, experimental)
        import invslots
        b, rlog = _step('slotsCleanup', invslots.apply, b, edits['slotsCleanup'])
        log += rlog
    if edits.get('garage'):                          # vehicles and properties, garage.py's choice ({'add': [...], 'properties':
        import garage                                # {'give': [...]}, 'remove': [...], 'replace': [...], 'experimental': bool}); before Completion
        b, glog = _step('garage', garage.apply, b, edits['garage'])
        log += glog
    if edits.get('restoreSafehouse'):                # restore Jason's Key Lento house once the story is finished
        import safehouse                             # (safehouse.py, GitHub #499, experimental): own property 0x85e736e9 through
        b, hlog = _step('restoreSafehouse', safehouse.apply, b, edits['restoreSafehouse'])   # the give machinery and switch
        log += hlog                                  # the estate entry 0x4fdf20e8 on, and the house standing again (story finished only)
    if edits.get('llSchedule'):                      # LeonidaLabsSE Glitch Lab: where Lucia and Jason live (llschedule.py)
        import llschedule
        b, slog = _step('llSchedule', llschedule.apply, b, edits['llSchedule'])
        log += slog
    if edits.get('guns'):                            # before the Completion parts: its compendium entries count there too
        import guns
        b, glog = _step('guns', guns.apply, b, edits['guns'])
        log += glog
    if edits.get('items'):                           # after the guns (a gun both add is the guns' one) and before Completion, for the compendium
        import items
        b, ilog = _step('items', items.apply, b, edits['items'], worn_guard=True)   # 1.58.0: never a worn piece (items.py WORN NOW)
        log += ilog
    if edits.get('nails'):                            # the nail salon (nails.py, experimental): keep one manicure/pedicure
        import nails                                  # row (taking the others out) or take them all out, through items.remove
        b, nlog = _step('nails', nails.apply, b, edits['nails'])
        log += nlog
    if edits.get('fixVariants'):                     # weapon variants owned but locked (added by 1.44.0 or earlier):
        import weaponunlocks                         # their unlock state to the owned one, 15 (PS5-confirmed by Necrul)
        b, vlog = _step('fixVariants', weaponunlocks.apply, b, edits['fixVariants'])
        log += vlog
    if edits.get('giveTools'):
        import givetools
        b, tlog = _step('giveTools', givetools.apply, b, edits['giveTools'])
        log += tlog
    if edits.get('consumables'):                     # Lucia's and Jason's consumables, to the most a character carries (issue #44)
        import consumables
        b, clog = _step('consumables', consumables.apply, b, edits['consumables'])
        log += clog
    if edits.get('missingAmmo'):                     # missing ordinary ammo types, at a full load (ammo.py, experimental)
        import ammo as ammo_add
        b, mlog = _step('missingAmmo', ammo_add.apply, b, edits['missingAmmo'])
        log += mlog
    looks0 = b                                       # the save before the outfit parts: equip's StateName evidence
    saved_outfits = edits.get('outfits')
    if edits.get('outfitEditor'):                    # the Custom Outfit Editor's saved-outfit slots (outfiteditor.py, experimental);
        import outfiteditor                          # before the Saved outfits copies, which then go into the slots still empty. A
        if saved_outfits:                            # slot the editor sets or empties can't be cleared or replaced there as well
            import outfits
            _adds, clears, places = _step('outfits', outfits._choice, saved_outfits)
            norm = _step('outfitEditor', outfiteditor._norm, edits['outfitEditor'])
            for who, (slots, *_flags) in norm.items():
                if set(slots) & (set(clears.get(who, ())) | set(places.get(who, {}).values())):
                    raise SaveError('outfit_slot_twice')
        b, xlog = _step('outfitEditor', outfiteditor.apply, b, edits['outfitEditor'])
        log += xlog
    if saved_outfits:                                # saved outfits from two finished saves into empty outfit slots (experimental);
        import outfits                               # after the Wardrobe items, so it adds only the garments still missing
        b, olog = _step('outfits', outfits.apply, b, saved_outfits)
        log += olog
    if edits.get('equip'):                           # equip/unequip an item by hash (equip.py, experimental); after the items and
        import equip                                 # outfits, so an item added above is there to be worn
        b, elog = _step('equip', equip.apply, b, edits['equip'], evidence=looks0)
        log += elog
    # 1.60.0 (npcdress, THE GUARD): every part above that can write the outfit the character has on (the removals, the
    # Wardrobe's items, nails, saved outfits, the Outfit editor, Equip item by hash) keeps an NPC look's pieces there; what
    # went missing is put back (none of them takes any out today). The look parts below change a look on purpose.
    b, klog = _step('npcDress', npcdress.rekeep, b, looks_held)
    log += klog
    if edits.get('storyHair'):                       # Lucia's story hairstyle and colour (storyhair.py): a KitName swap in
        import storyhair                             # her game records, after the outfit parts (it never touches a saved outfit)
        b, hlog = _step('storyHair', storyhair.apply, b, edits['storyHair'])
        log += hlog
    bb_late = {}
    bb_deferred = []                                 # 0.5.64-1 (break-it test): a Barber pick this save's hair can't take
    if edits.get('barber'):                          # the Barber (barber.py, experimental): the hair rows and the look kits;
        import barber                                # after the story hairstyle, so a Barber pick is what she wears
        bb_now, bb_late = _ll_barber_split(edits)
        if bb_now:
            # 0.5.64-1: on a character wearing another character's face and hair from NPC swap the Barber finds no hair it
            # knows (barber_look_face / barber_look_hair / barber_no_hair) and the whole Save was refused, the other edits
            # (NPC pieces, tattoos, body sliders) with it. The Barber pick is skipped and said so; the rest saves
            try:
                b, blog = _step('barber', barber.apply, b, bb_now)
                log += blog
            except money.SaveError as e:
                if str(e) not in _BARBER_DEFERRABLE:
                    raise
                bb_deferred.append(('barber', e))
    if edits.get('tattoos'):                         # the parlours' tattoos (tattoos.py, 1.55.0): the wardrobe row and
        import tattoos                               # the kit in the look records together, after the hair
        b, tlog = _step('tattoos', tattoos.apply, b, edits['tattoos'])
        log += tlog
    edits = _ll_npc_tattoos(edits)                   # LeonidaLabsSE 0.5.36: NPC swap's Tattoos box
    edits = _ll_take_drop(edits)                     # LeonidaLabsSE 0.5.7: Wearing now's Remove, done last
    ll_rep = [w for w in (edits.get('llReplace') or []) if w in ('lucia', 'jason')]   # 0.5.33: whose whole outfit is replaced
    _own_drop = {w: list(v) for w, v in (edits.get('llDrop') or {}).items()}   # 0.5.65: Wearing now's own Removes, before the look adds its swap-outs
    edits = _ll_tat_swap(b_in, edits)                # LeonidaLabsSE 0.5.46-test5: the Tattoos box alone decides her NPC tattoos
    edits = _ll_replace_drop(b_in, edits)            # LeonidaLabsSE 0.5.19: NPC swap's Add swaps her whole outfit (what she
                                                     # wore before this save's edits: a shop piece picked now stays on)
    edits = _ll_npc_to_custom(edits)                 # LeonidaLabsSE 0.5.2: Wear it now's NPC pieces go on with drawing data
    edits = _ll_look_tattoos(edits)                  # LeonidaLabsSE 0.5.36: the look's tattoos go on as the NPC tattoos menu does
    edits.pop('llTatOn', None)
    deferred = list(bb_deferred)                     # 1.68.0 (#681 extended): experimental look edits this save cannot take
    if edits.get('charLooks'):                       # Character looks (charlooks.py, 1.57.0, experimental): another character's
        import charlooks                             # face, hair and body in the look records, or the character's own put
        b, clog = _look_defer('charLooks', charlooks.apply, b, edits['charLooks'], deferred)   # back; last of the look
        log += clog                                  # parts, so it is what the records hold; a save that cannot take it is skipped, not fatal
    if bb_late:                                      # LeonidaLabsSE 0.5.23: a hairstyle or colour picked over hair NPC swap
        b, blog = _ll_barber_late(b, bb_late)        # brought: on the NPC's hair, after the look, so the pick is what she wears
        log += blog
    if edits.get('lookPiercings'):                   # 1.62.0 (piercebuy, GitHub #400, experimental): every piercing out of the
        import lookrepair                            # look records and the shop's face piercings out of every record, after
        b, plog = _step('lookPiercings', lookrepair.apply_piercings, b, edits['lookPiercings'])   # the look, so none is
        log += plog                                  # left whatever look was written in the same edit
    if edits.get('npcDress'):                        # 1.60.0 (npcdress.py, experimental): clothes worn now over an NPC look,
        # LeonidaLabsSE 0.5.1: the Custom hash pieces of this edit (NPC clothes, a body piercing) stay in the outfit
        # Wear it now writes; before, it kept only look pieces and dropped them (Mandy's necklace, stockings, belly bar)
        keep = {}
        for who in ('lucia', 'jason'):
            c = (edits.get('charLooks') or {}).get(who) if isinstance(edits.get('charLooks'), dict) else None
            keep[who] = {str(e.get('hash', '')).lower().replace('0x', '').zfill(8) for e in (c or {}).get('custom') or []
                         if isinstance(e, dict) and e.get('part') == 'piece'}
        npcdress.KEEP = keep
        try:
            b, dlog = _look_defer('npcDress', npcdress.apply, b, edits['npcDress'], deferred)   # after the look (one picked
        finally:
            npcdress.KEEP = {}
        log += dlog                                  # in this edit too), its pieces kept in the outfit the character has on
    if any(part == 'charLooks' for part, _ in deferred):   # 0.5.65 (owner: a refused NPC look left her naked): the
        # look didn't go in, so the clothes, make-up, hair and tattoos it would have replaced stay on; only what she
        # removed herself in Wearing now comes off
        edits = dict(edits)
        if _own_drop:
            edits['llDrop'] = _own_drop
        else:
            edits.pop('llDrop', None)
        ll_rep = []
        _ll_look_skipped = True
    else:
        _ll_look_skipped = False
    prev = bool(edits.get('llPreview'))              # 0.5.40 (lag): the drawing-slot preview skips the wardrobe flags (no drawing data)
    if isinstance(edits.get('charLooks'), dict) and not prev and not _ll_look_skipped:   # LeonidaLabsSE 0.5.1: clothes the NPC pieces took off stay off
        b, ulog = _ll_unequip_gone(b, edits['charLooks'])
        log += ulog
    edits = _ll_makeup_newest(b_in, b, edits)        # LeonidaLabsSE 0.5.58: one make-up of each kind, the newest pick
    if edits.get('llDrop'):                          # LeonidaLabsSE 0.5.7: Wearing now's Remove: those entries out, their slots free
        import charlooks
        b, dlog = _step('charLooks', charlooks.ll_drop, b, edits['llDrop'])
        log += dlog
        if not prev:
            b, ulog = _ll_unequip_dropped(b, edits['llDrop'])   # a shop item removed: its wardrobe row not marked worn
            log += ulog
    if ll_rep:                                       # LeonidaLabsSE 0.5.33: the old outfit's leftover drawing slots cleared
        import charlooks
        try:
            b, llog = charlooks.ll_clear_leftovers(b, ll_rep)
            log += llog
        except Exception as ex:
            log.append({'what': 'charlooks', 'label': 'Old drawing slots left as they were', 'note': repr(ex)[:200]})
    ll_mk = {}                                       # LeonidaLabsSE 0.5.60: make-up picked from the menus gets its drawing entry
    for _w in ('lucia', 'jason'):
        _c = (edits.get('charLooks') or {}).get(_w) if isinstance(edits.get('charLooks'), dict) else None
        if not isinstance(_c, dict) or 'restore' in _c:
            continue
        try:
            import charlooks
            _mk = [h for h in (str(x.get('hash', '')).lower().replace('0x', '').zfill(8) for x in _c.get('custom') or []
                               if isinstance(x, dict) and x.get('part') in ('overlay', 'tattoo'))
                   if str((charlooks.AH().where_of(h) or {}).get('label') or '').lower().startswith('makeup')]
        except Exception:
            _mk = []
        if _mk:
            ll_mk[_w] = _mk
    if ll_mk:
        import charlooks
        try:
            b, mlog = charlooks.ll_place_makeup(b, ll_mk)
            log += mlog
        except Exception as ex:
            log.append({'what': 'charlooks', 'label': 'Make-up drawing data left as written', 'note': repr(ex)[:200]})
    ll_cols = {}                                     # LeonidaLabsSE 0.5.37: a custom hair colour, placed again last
    for _w in ('lucia', 'jason'):
        _c = (edits.get('charLooks') or {}).get(_w) if isinstance(edits.get('charLooks'), dict) else None
        _hc = [str(x.get('hash', '')).lower().replace('0x', '').zfill(8) for x in (_c or {}).get('custom') or [] if isinstance(x, dict) and x.get('part') == 'haircolour']
        if _hc:                                      # (0.5.42: Barber colours get the fix too, as before 0.5.41)
            ll_cols[_w] = _hc[-1]
    if ll_cols:
        import charlooks
        try:
            b, plog = charlooks.ll_place_colour(b, ll_cols)
            log += plog
        except Exception as ex:
            log.append({'what': 'charlooks', 'label': 'Hair colour left as written', 'note': repr(ex)[:200]})
    _cl = edits.get('charLooks') if isinstance(edits.get('charLooks'), dict) else {}
    if not any(isinstance(_cl.get(w), dict) and 'restore' in _cl[w] for w in ('lucia', 'jason')):
        # 0.5.43 (owner): one drawing slot a piece; copies an earlier Save left come out too (never on a put back)
        import charlooks
        if _cl.get('lucia') or edits.get('llDrop'):  # 0.5.43: Lucia's second skin 343c3d48 never under an NPC's skin
            try:
                b, clog = charlooks.ll_own_left(b)
                log += clog
            except Exception as ex:
                log.append({'what': 'charlooks', 'label': 'Own skin left as it was', 'note': repr(ex)[:200]})
        try:
            b, clog = charlooks.ll_dedupe(b)
            log += clog
        except Exception as ex:
            log.append({'what': 'charlooks', 'label': 'Drawing slot copies left as they were', 'note': repr(ex)[:200]})
    if not any(isinstance(_cl.get(w), dict) and 'restore' in _cl[w] for w in ('lucia', 'jason')):   # never on a put back
        import charlooks
        # 0.5.46-test5 (owner, fix 1): NPC swap's Body box: the body shape as body sliders only, no drawing slots
        # (never a look the engine writes whole, as the game wrote it: Niko's recipe)
        # 0.5.58 (owner, Manual save 4): and on any Save that edits her look, so a save an earlier build left with body
        # shape or NPC nipple pieces in drawing slots gets them back (never a game-written look: Niko's recipe)
        _bw = [w for w in ('lucia', 'jason') if isinstance(_cl.get(w), dict) and (
               (_cl[w].get('preset') and 'body' in (_cl[w].get('parts') or ('face', 'hair', 'body', 'outfit')))
               or (not _cl[w].get('preset') and _cl[w].get('custom')))
               and not (_cl[w].get('preset') and charlooks.recipe_of(charlooks.PRESETS.get((w, _cl[w]['preset'])) or {}))]
        _bw += [w for w in ('lucia', 'jason') if w not in _bw and not (isinstance(_cl.get(w), dict) and _cl[w].get('preset'))
                and ((isinstance(edits.get('llDrop'), dict) and edits['llDrop'].get(w)) or w in (edits.get('llReplace') or []))]
        if _bw:
            try:
                b, clog = charlooks.ll_shape_free(b, _bw)
                log += clog
                if 'lucia' in _bw:                 # 0.5.58 (owner): her own nipples, never the NPC's
                    b, nlog = charlooks.ll_own_nipples(b)
                    log += nlog
            except Exception as ex:
                log.append({'what': 'charlooks', 'label': 'Body shape pieces left as written', 'note': repr(ex)[:200]})
    if (any(isinstance(_cl.get(w), dict) and 'restore' not in _cl[w] and (_cl[w].get('llReplace') or _cl[w].get('custom') or _cl[w].get('llDrop')
            or _cl[w].get('preset'))   # 0.5.58: an NPC swap alone too (Vicki's make-up and decals went to 33-43, 11 slots free in front)
            for w in ('lucia', 'jason')) or edits.get('llDrop')) \
            and not any(isinstance(_cl.get(w), dict) and 'restore' in _cl[w] for w in ('lucia', 'jason')):
        # 0.5.40 (owner): what went past the cap into freed slots (never on a put back: that one is byte for byte)
        import charlooks
        try:
            b, clog = charlooks.ll_compact(b)
            log += clog
        except Exception as ex:
            log.append({'what': 'charlooks', 'label': 'Drawing slots left as written', 'note': repr(ex)[:200]})
    if edits.get('npcWear'):                         # 1.66.0 (npcwear.py, npcrender, experimental): a curated NPC garment
        import npcwear                               # worn now on the outfit the character has on, WITH its render-cache
        b, wlog = _look_defer('npcWear', npcwear.apply, b, edits['npcWear'], deferred)   # entry so the game has its
        log += wlog                                  # drawing data; after npcDress, so it is the last word on the worn record
    if edits.get('fursuit'):                         # fursuit.py (experimental): Jason's Mascot suit worn now in the player's
        import fursuit                               # colours, written into its render-cache entries; after every other part
        b, flog = _step('fursuit', fursuit.apply, b, edits['fursuit'])   # that writes the outfit he has on
        log += flog
    if edits.get('eyeColour'):                       # 1.66.0 (eyecolour.py, experimental): swap the worn eye kit in the
        import eyecolour                             # head-set look records to a chosen colour, with its render-cache
        b, elog = _look_defer('eyeColour', eyecolour.apply, b, edits['eyeColour'], deferred)   # entry; holes-only,
        log += elog                                  # cannot corrupt a save
    if edits.get('mmChar'):                          # Character glitches (mmchar.py, expcodes' fork, experimental):
        import mmchar                                # any look kit in the look records, the player model; after the
    if edits.get('mmChar'):                          # Character glitches (mmchar.py, expcodes' fork, experimental):
        import mmchar                                # any look kit in the look records, the player model; after the
        b, clog = _step('mmChar', mmchar.apply, b, edits['mmChar'])   # tattoos, so its picks are the last word
        log += clog
    if log or any(edits.get(k) for k in ('charLooks', 'npcDress', 'npcWear', 'eyeColour', 'mmChar', 'llDrop')):   # 0.73-15: on every save with changes
        # LeonidaLabsSE 0.73-11 (Boyley1996): after a skin tone / NPC swap / body change, the old head, eyes, hands and
        # feet drawing data (first zone mostly) is replaced with the parts she wears now (llbodycache.py), in place
        import llbodycache
        import featurelib as _fl_bc
        try:
            b, blog = llbodycache.apply(b)
            log += blog
        except _fl_bc.FeatureError:
            pass
    comp = edits.get('completion') or {}
    if comp:
        import compendium, discovery, challenges, gyms, activities, checklist, robberies, fencing, activities2, hoops, vehicles_compendium, socialposts, storyfixes, tasks, gangs, sidemissions, hideoutwatches, heistprep, shopintros, rangerewards, storyblock, encounters
        import collectibles2 as collectibles
        steps = [('compendium', compendium.apply), ('discovery', discovery.apply), ('challenges', challenges.apply),
                 ('cheats', challenges.apply_cheats), ('awards', challenges.apply_awards), ('gyms', gyms.apply),
                 ('activities', activities.apply), ('robberies', robberies.apply), ('fencing', fencing.apply),
                 # rangeRewards right after activities2: courses it wins gold on in the same edit count
                 ('activities2', activities2.apply), ('rangeRewards', rangerewards.apply), ('hoops', hoops.apply), ('vehicles', vehicles_compendium.apply),
                 # gangs before collectibles: a hideout the gang clear takes the watch of (issue #116) then reads
                 # taken there, so the hideout watch key repair leaves its key found, as the game pairs them
                 ('gangs', gangs.apply), ('collectibles', collectibles.apply), ('tasks', tasks.apply),
                 ('sidemissions', sidemissions.apply),
                 ('missedEvents', socialposts.apply), ('storyFixes', storyfixes.apply),
                 ('hideoutWatches', hideoutwatches.apply), ('heistPrep', heistprep.apply), ('shopIntros', shopintros.apply),
                 ('storyBlock', storyblock.apply), ('encounters', encounters.apply)]
        steps = [(k, fn, comp.get(k)) for k, fn in steps]
        if comp.get('stuntDiscovery'):         # the stunt categories in the map's Discovery section follow the stunts
            try:
                cats = [STUNT_DISCOVERY[i] for g in comp['stuntDiscovery'] for i in STUNT_DISCOVERY_IDS.get(g, ())]
            except (KeyError, TypeError) as e:
                raise _bad('completion.stuntDiscovery', e) from e
            steps.append(('stuntDiscovery', discovery.apply, {'categories': cats, 'allow_stunt': True}))
        for key, fn, choice in steps:
            if choice:
                b, clog = _step('completion.' + key, fn, b, choice)
                log += [dict(x, what='completion', step=x.get('what')) for x in clog]
        if any(comp.get(k) for k in COMPLETION_PARTS + ('stuntDiscovery',)):
            b, clog = checklist.apply(b, {'overall': 'recompute'})     # the 100% figure, as the game works it out
            log += [dict(x, what='completion', step=x.get('what'), label='100% completion') for x in clog]
    if edits.get('world'):
        import world, player, levels, growth, fog, teleport, radio, phonecontacts, newsapp
        w = edits['world']
        if w.get('teleport') is not None and not TELEPORT:     # see TELEPORT
            raise named(SaveError(BAD), 'world.teleport')
        try:
            b, wlog = world.apply(b, w)
        except world.WorldError as e:
            raise SaveError(str(e)) from e
        except (KeyError, ValueError, TypeError) as e:
            raise _bad('world.' + ('/'.join(k for k in ('time', 'health', 'armour') if w.get(k) is not None) or 'world'), e) from e
        log += wlog
        # the characters (attributes, criminal profile, relationship, vest), their levels and capacity bars, the map and
        # where the player loads in
        pk = [k for k in player.KEYS if w.get(k) is not None]
        for part, mod, choice in (('world.' + '/'.join(pk), player, {k: w[k] for k in pk}), ('world.levels', levels, w.get('levels')),
                                  ('world.growth', growth, w.get('growth')), ('world.fog', fog, w.get('fog')),
                                  ('world.radio', radio, w.get('radio')), ('world.contacts', phonecontacts, w.get('contacts')),
                                  ('world.news', newsapp, w.get('news')),
                                  ('world.teleport', teleport, TELEPORT and w.get('teleport'))):
            if choice:
                b, plog = _step(part, mod.apply, b, choice)
                log += plog
    if saved_outfits and log:                        # saved outfits an earlier version offered, picked then: left out, said so
        import outfits                               # (only next to real changes: on their own they change nothing)
        for who, names in outfits.retired_picks(saved_outfits).items():
            log.append({'what': 'outfits', 'label': 'Saved outfits no longer offered, skipped (%s): %s' % (
                        outfits.NAME[who], ', '.join(names)), 'from': '', 'to': 'skipped', 'character': who,
                        'skippedPicks': names})
    if not edits.get('raw'):                         # Save data edits change values by hand: the owner's own choice
        guns.check_kept(held, guns.held_weapons(b), strict=False)
    if log:
        log += item_note(items0, money.item_counts(b))
    if deferred:                                     # 1.68.0 (GitHub #681 extended): look edits this save could not take
        if log:                                      # other edits changed the save: keep them, skip these, say so
            for part, exc in deferred:
                feat, noun = _LOOK_NOTE[part]
                log.append({'what': part, 'feature': feat, 'step': feat, 'skipped': True, 'skippedPicks': [noun.lower()],
                            'label': '%s was not applied to this save (%s), so your other edits were saved without it. '
                                     'It is experimental and does not fit every save (often after an NPC swap).'
                                     % (noun, str(exc))})
        else:                                        # one of these look edits was the only edit: surface why it could not apply
            raise deferred[0][1]
    return b, log


def item_note(before, after):
    """A log line per character whose inventory the edit took past money.ITEM_MAX and past what it had before: more
    Items entries than any save known to load on a PS5, so experimental (money.ITEM_HEADROOM; the page warns first)."""
    out = []
    for nth, (who, name) in enumerate((('lucia', 'Lucia'), ('jason', 'Jason'))):
        n0, n1 = before.get(nth), after.get(nth)
        if n0 is not None and n1 is not None and n1 > max(n0, money.ITEM_MAX):
            out.append({'what': 'items', 'step': 'item_headroom', 'character': who, 'from': n0, 'to': n1, 'experimental': True,
                        'label': 'Inventory slots (%s), past the %s a PS5 save is known to have loaded (experimental)'
                                 % (name, format(max(n0, money.ITEM_MAX), ','))})
    return out


def _apply_core(b, edits):
    """Ammo, money and stats, in that order. An ammo edit names its inventory row by index, as the save was read, and
    money.patch can take rows out of an inventory (the bank's repair), which moves the rows after them: the ammo goes in
    first. The log lists the money first, as before."""
    alog, mlog, slog = [], [], []
    if edits.get('ammo'):                       # quantities of rows the save has, changed in place
        b, alog = _apply_section(b, money.SEC_INV, _apply_ammo, edits['ammo'], 'ammo')
    if edits.get('money'):
        try:
            b, mlog = money.patch(b, edits['money'])
        except money.SaveError as e:
            if str(e) == BAD:
                raise named(SaveError(BAD), 'money', e) from e
            raise SaveError(str(e))
        except (KeyError, ValueError, TypeError, IndexError) as e:
            raise _bad('money', e) from e
        mlog = [dict(x, what='money' if x.get('what') == 'inventory' else x.get('what')) for x in mlog]
    if edits.get('stats'):
        b, slog = _apply_section(b, money.SEC_STAT, _apply_stats, edits['stats'], 'stats')
    return b, mlog + alog + slog


def _apply_section(b, sec_hash, fn, changes, part='section'):
    """fn(section text, changes) -> (text, log) on one section of the file -> (bytes, log)."""
    ents, secs, gaps, head, tail = money._load(b)
    try:
        i = money._sec(ents, sec_hash)
        secs[i], log = fn(secs[i], changes)
        return money._rebuild(head, ents, secs, gaps, tail, len(b)), log
    except (KeyError, ValueError, IndexError, TypeError) as e:
        raise _bad(part, e) from e


def section(b, sec_hash):
    ents, secs, _, _, _ = money._load(b)
    return secs[money._sec(ents, sec_hash)]


# ---------------------------------------------------------------- featured stats for the editor UI
Spec = namedtuple('Spec', 'id category label help risk unit base qual owners')
LUCIA_JASON = (0, 1, 2)
STARS = lambda n: '%d star%s' % (n, '' if n == 1 else 's')
TROPHY_NOTE = ''          # the shared warning for trophy counters is shown once, in the UI's section intro
OVERPOWERS, BUFFS = 0xdef0d42f, 0x53f5b035          # shown in the game as OVERPOWERS and BUFFS (names not cracked yet)
# Labels and rows below follow the game's own stats screens, matched value for value against a real save.
FEATURED = [
    Spec('overall_pct', 'progress', '100% completion', 'Overall completion, shown in the game as 100% COMPLETION. Changing it does not unlock anything.', 'caution', 'percent', 'totalprogressmade', 0, (0,)),
    Spec('story_pct', 'progress', 'Story completion', 'The story part of 100% completion. Changing it does not unlock or skip missions.', 'caution', 'percent', 'totalprogressmade', 'story', (0,)),
    Spec('styles_pct', 'progress', 'Styles completion', 'The styles part of 100% completion.', 'caution', 'percent', 'totalprogressmade', 'styles', (0,)),
    Spec('pool_pct', 'progress', 'Pool opponents defeated', 'The pool part of 100% completion, shown in the game as POOL OPPONENTS DEFEATED. Changing it does not unlock anything.', 'caution', 'percent', 'totalprogressmade', 'pool', (0,)),
    Spec('books_pct', 'progress', 'Magazines, books and comics', 'The magazines, books and comics part of 100% completion, shown in the game as MAGAZINES, BOOKS & COMICS FOUND. Changing it does not unlock anything.', 'caution', 'percent', 'totalprogressmade', 'booksandmagazines', (0,)),
    Spec('side_tasks', 'progress', 'Side tasks completed', 'Side tasks finished.', 'caution', 'count', 'sidetaskscompleted', 0, LUCIA_JASON),
    Spec('overpowers_health', 'skills', 'Health overpowers', 'Shown in the game as HEALTH OVERPOWERS. Tested on PS5: the game keeps an edited value.', 'tested', 'count', OVERPOWERS, 'health', LUCIA_JASON),
    Spec('overpowers_stamina', 'skills', 'Stamina overpowers', 'Shown in the game as STAMINA OVERPOWERS. Tested on PS5: the game keeps an edited value.', 'tested', 'count', OVERPOWERS, 'stamina', LUCIA_JASON),
    Spec('overpowers_focus', 'skills', 'Focus overpowers', 'Shown in the game as FOCUS OVERPOWERS.', 'caution', 'count', OVERPOWERS, 'focus', LUCIA_JASON),
    Spec('buffs_health', 'skills', 'Health buffs', 'Shown in the game as HEALTH BUFFS. Tested on PS5: the game keeps an edited value.', 'tested', 'count', BUFFS, 'health', LUCIA_JASON),
    Spec('buffs_stamina', 'skills', 'Stamina buffs', 'Shown in the game as STAMINA BUFFS. Tested on PS5: the game keeps an edited value.', 'tested', 'count', BUFFS, 'stamina', LUCIA_JASON),
    Spec('buffs_focus', 'skills', 'Focus buffs', 'Shown in the game as FOCUS BUFFS.', 'caution', 'count', BUFFS, 'focus', LUCIA_JASON),
    Spec('workouts', 'skills', 'Workouts completed', 'Gym workouts finished. Tested on PS5: the game keeps an edited value and counts on from it.', 'tested', 'count', 'numworkoutscompleted', 0, LUCIA_JASON),
    Spec('meditations', 'skills', 'Meditations', 'Meditation sessions. Tested on PS5: the game keeps an edited value.', 'tested', 'count', 'totalmeditations', 0, LUCIA_JASON),
    Spec('time_played', 'time', 'Time played', 'Shown in the game as TIME PLAYED. The total is Lucia plus Jason.', 'caution', 'ms', 'totalplayingtimems', 0, LUCIA_JASON),
    Spec('time_onfoot', 'time', 'Time on foot', 'Time spent out of vehicles.', 'caution', 'ms', 'time', 'travelledfoot', LUCIA_JASON),
    Spec('time_invehicle', 'time', 'Time in vehicles', 'Time spent in any vehicle.', 'caution', 'ms', 'time', 'invehicle', LUCIA_JASON),
    Spec('dist_total', 'time', 'Distance travelled', 'All distance, on foot and in vehicles. The game-wide figure includes vehicles; the per-character ones are on foot.', 'caution', 'distance', 'dist', 'travelled', LUCIA_JASON),
    Spec('dist_onfoot', 'time', 'Distance on foot', 'Distance covered out of vehicles.', 'caution', 'distance', 'dist', 'travelledfoot', LUCIA_JASON),
    Spec('dist_invehicle', 'time', 'Distance in vehicles', 'Distance covered in any vehicle.', 'caution', 'distance', 'dist', 'invehicle', LUCIA_JASON),
] + [Spec('time_' + q, 'time', 'Time spent ' + label, 'Recorded time for this activity.', 'caution', 'ms', 'time', q, LUCIA_JASON)
     for q, label in (('walking', 'walking'), ('jogging', 'jogging'), ('running', 'running'), ('sprinting', 'sprinting'),
                      ('swimming', 'swimming'), ('underwater', 'underwater'), ('aircraft', 'flying'), ('watercraft', 'on boats'),
                      ('stealth', 'in stealth'), ('cover', 'in cover'), ('parachute', 'parachuting'), ('dancing', 'dancing'))] + [
    Spec('earned_' + q, 'earnings', label, 'A record of money earned. It does not add money: use the Money tab for that.', 'tested', 'money', 0xd5188146, q, LUCIA_JASON)
    for q, label in (('buckme', 'Earned through BuckMe'), ('tasks', 'Earned from tasks'), ('robberies', 'Earned from robberies'),
                     ('safe', 'Taken from safes'), ('till', 'Taken from tills'), ('pickups', 'Picked up'))] + [
    Spec('times_wanted', 'wanted', 'Times wanted', 'Shown in the game as TIMES WANTED.', 'caution', 'count', 'reachedwantedlevel', 'level1', LUCIA_JASON),
    Spec('stars_gained', 'wanted', 'Wanted stars gained', 'Shown in the game as TOTAL WANTED STARS GAINED.', 'caution', 'count', 'reachedwantedlevel', 'any', LUCIA_JASON),
    Spec('stars_lost', 'wanted', 'Wanted stars lost', 'Shown in the game as WANTED STARS LOST.', 'caution', 'count', 'evadedwantedlevel', 'any', LUCIA_JASON),
] + [Spec('evaded_l%d' % n, 'wanted', '%d-star wanted levels evaded' % n, 'How often you got away at this wanted level.', 'caution', 'count', 'evadedwantedlevel', 'level%d' % n, LUCIA_JASON) for n in range(1, 7)] + [
    Spec('wanted_time_any', 'wanted', 'Time wanted', 'Total time with a wanted level.', 'caution', 'ms', 'timeinwantedlevel', 'any', LUCIA_JASON),
] + [Spec('wanted_time_l%d' % n, 'wanted', 'Time at ' + STARS(n), 'Total time spent at this wanted level.', 'caution', 'ms', 'timeinwantedlevel', 'level%d' % n, LUCIA_JASON) for n in range(1, 7)] + [
    Spec('weapon_kills', 'records', 'Weapon kills', 'Shown in the game as WEAPON KILLS.', 'caution', 'count', 'kills', 'armed', LUCIA_JASON),
    Spec('runover_kills', 'records', 'Hit and run kills', 'Shown in the game as HIT & RUN KILLS.', 'caution', 'count', 'kills', 'runover', LUCIA_JASON),
    Spec('driveby_kills', 'records', 'Drive-by kills', 'Shown in the game as DRIVE-BY KILLS.', 'caution', 'count', 'kills', 'driveby', LUCIA_JASON),
    Spec('vehicleweapon_kills', 'records', 'Weaponized vehicle kills', 'Shown in the game as WEAPONIZED VEHICLE KILLS.', 'caution', 'count', 'kills', 'vehicleweapon', LUCIA_JASON),
    Spec('kills', 'records', 'Kills, all kinds', 'Every kill together.', 'caution', 'count', 'kills', 0, LUCIA_JASON),
    Spec('headshots', 'records', 'Headshots', 'Combat record.', 'caution', 'count', 'headshots', 0, LUCIA_JASON),
    Spec('shots', 'records', 'Shots fired', 'Shown in the game as SHOTS FIRED.', 'caution', 'count', 'numused', 'ammo', LUCIA_JASON),
    Spec('deaths', 'records', 'Deaths', 'Shown in the game as TOTAL DEATHS.', 'caution', 'count', 'deaths', 0, LUCIA_JASON),
    Spec('busted', 'records', 'Times busted', 'How often you were arrested.', 'caution', 'count', 'busted', 0, LUCIA_JASON),
    Spec('stolen', 'records', 'Vehicles stolen', 'Shown in the game as VEHICLES STOLEN.', 'caution', 'count', 'stolen', 'vehicle', LUCIA_JASON),
    Spec('stolen_slimjim', 'records', 'Vehicles stolen with a slim jim', 'Shown in the game as VEHICLES STOLEN WITH SLIM JIM.', 'caution', 'count', 'stolenvehiclesbymethod', 'slimjim', LUCIA_JASON),
    Spec('stolen_window', 'records', 'Vehicles stolen by breaking in', 'Shown in the game as VEHICLES STOLEN BY BREAKING IN.', 'caution', 'count', 'stolenvehiclesbymethod', 'smashedwindow', LUCIA_JASON),
    Spec('carjackings', 'records', 'Carjackings', 'Vehicle record.', 'caution', 'count', 'carjackings', 0, LUCIA_JASON),
    Spec('holdups', 'records', 'Holdups', 'Store holdups.', 'caution', 'count', 'holdups', 0, LUCIA_JASON),
    Spec('fish', 'records', 'Fish caught', 'Shown in the game as FISH CAUGHT.', 'caution', 'count', 'totalcaught', 'fish', LUCIA_JASON),
    Spec('photo_animal', 'records', 'Animals photographed', 'Wildlife photos taken.', 'caution', 'count', 'photographed', 'animal', LUCIA_JASON),
    Spec('rentals', 'records', 'Vehicles rented', 'Shown in the game as VEHICLES RENTED.', 'caution', 'count', 'numpurchased', 'rentals', LUCIA_JASON),
    Spec('taxis', 'records', 'Taxi rides', 'Taxis paid for.', 'caution', 'count', 'numpurchased', 'taxis', LUCIA_JASON),
    Spec('masks', 'records', 'Masks equipped', 'Shown in the game as MASKS EQUIPPED.', 'caution', 'count', 'numtimesused', 'masks', LUCIA_JASON),
    Spec('armor', 'records', 'Armor equipped', 'Shown in the game as ARMOR EQUIPPED.', 'caution', 'count', 'numtimesused', 'armor', LUCIA_JASON),
    Spec('fenced_packages', 'records', 'Packages fenced', 'Items sold to fences.', 'caution', 'count', 'fenced', 'packages', LUCIA_JASON),
    Spec('fenced_doubloons', 'records', 'Doubloons fenced', 'Items sold to fences.', 'caution', 'count', 'fenced', 'doubloons', LUCIA_JASON),
    Spec('fenced_meteorites', 'records', 'Meteorites fenced', 'Items sold to fences.', 'caution', 'count', 'fenced', 'meteorites', LUCIA_JASON),
    Spec('stunts_total', 'trophies', 'Stunt completions, repeats included', 'Counts a stunt again each time you redo it. The game shows unique stunts, from the completion percentage.', 'danger', 'count', 'stuntscompleted', 'totalstunts', (0,)),
    Spec('stunt_jumps', 'trophies', 'Stunt jumps', 'Stunt jumps completed.', 'danger', 'count', 'stuntscompleted', 'stuntjumps', (0,)),
    Spec('base_jumps', 'trophies', 'Base jumps', 'Base jumps completed.', 'danger', 'count', 'stuntscompleted', 'basejumps', (0,)),
    Spec('knife_flights', 'trophies', 'Knife flights', 'Knife flights completed.', 'danger', 'count', 'stuntscompleted', 'knifeflights', (0,)),
    Spec('under_bridges', 'trophies', 'Under the bridge', 'Under-the-bridge flights completed.', 'danger', 'count', 'stuntscompleted', 'underthebridge', (0,)),
    Spec('challenges', 'trophies', 'Challenges completed', 'All challenges together.', 'danger', 'count', 'challengescompleted', 0, (0,)),
    Spec('discoverables', 'trophies', 'Discoverables found', 'Places and things discovered.', 'danger', 'count', 'discoverablesfound', 0, (0,)),
    Spec('collectibles', 'trophies', 'Collectibles collected', 'The collectibles counter.', 'danger', 'count', 'numcollected', 'collectibles', (0,)),
    Spec('collectible_cards', 'trophies', 'Collectible cards', 'Cards collected.', 'danger', 'count', 'numcollected', 'collectiblecards', (0,)),
    Spec('collectible_sets', 'trophies', 'Complete collectible sets', 'Finished collectible sets.', 'danger', 'count', 'numcollected', 'allsets', (0,)),
    Spec('vaults', 'trophies', 'Vaults robbed', 'Shown in the game as VAULTS ROBBED.', 'danger', 'count', 'robbedvaults', 0, (0,)),
] + [Spec('gadget_' + q, 'gadgets', label, 'Marks the gadget as obtained. It may not put the gadget in your inventory.', 'tested' if q in ('headphones', 'metaldetector', 'masks') else 'caution', 'flag', 'acquired', q, (0, 1, 2))
     for q, label in (('metaldetector', 'Metal detector'), ('binoculars', 'Binoculars'), ('flashlight', 'Flashlight'),
                      ('masks', 'Masks'), ('headphones', 'Headphones'))]


# ---------------------------------------------------------------- weapons each character carries (read only)
_ITEMS = {joaat(n): n for n in itemnames.ITEM_NAMES}
_WEAPON_GROUP = {'pistol': 'pistol', 'revolver': 'revolver', 'smg': 'SMG', 'autorifle': 'rifle', 'tacrifle': 'tactical rifle', 'shotgun': 'shotgun',
                 'sniper': 'sniper rifle', 'launched': 'launcher'}
_WEAPON_WORD = {'fiftycal': '.50', 'combatpdw': 'combat PDW', 'combatmg': 'combat MG', 'pumpaction': 'pump-action', 'sbs': 'short-barrel', 'gpmg': 'GPMG',
                'hunter': 'hunting', 'unarmed': 'fists', 'rpg': 'RPG', 'flashbang': 'flash grenade'}


def weapon_label(name):
    """weaponspec_autorifle_assault_default -> 'Assault rifle'."""
    parts = name.split('_')
    if len(parts) < 3 or parts[0] != 'weaponspec':
        return name
    group, word = parts[1], parts[2] if len(parts) > 3 or parts[1] != 'unarmed' else 'unarmed'
    variant = parts[3] if len(parts) > 3 else 'default'
    text = ' '.join(x for x in (_WEAPON_WORD.get(word, word), _WEAPON_GROUP.get(group, '')) if x)
    if variant not in ('default', group) and variant not in text:
        text += ' (%s)' % variant
    return text[:1].upper() + text[1:]


def weapons(sec_txt):
    """Weapons in each protagonist's weapon list: [{inv, id, name, label, kind}]. inv 0 = Lucia, inv 1 = Jason.
    label is what the game calls the weapon; kind is the type of weapon when the label doesn't say it; type the
    weapon's weapontypes key (1.57.0, for the page's type tag), or None."""
    root = json.loads(sec_txt)['$0x7a47cb05']['$0xd3f59a5e']['$0x789bdd41']
    out = []
    for n in range(min(2, len(root))):
        seen = set()
        for it in _arr((root[n].get('$0xc500ddf4') or {}).get('$0xbe8e255c')):
            h = it & M32
            if h in seen:
                continue
            seen.add(h)
            name = _ITEMS.get(h)
            if name == 'weaponspec_unarmed_default':
                continue
            kind = weapon_label(name) if name else ''
            label = itemnames.ITEM_LABELS.get(h)
            if not label:                     # '' when the weapon isn't known yet
                label, kind = kind, ''
            elif kind.split(' ')[0].lower() in label.lower().replace(' ', ''):
                kind = ''
            out.append({'inv': n, 'id': '%08x' % h, 'name': name, 'label': label, 'kind': kind,
                        'type': weapontypes.type_of(h)})      # 1.57.0: the type tag (display only)
    return out


def _h(x):
    return joaat(x) if isinstance(x, str) else x


# Stats a PS5 kept after loading an edited save, shown on its stats screens and written back on its next save (24-25 Nov
# 2026). Tested values ran from 10 to 2,222,222, including counters set above the game's own totals, and the game kept
# counting on from them.
TESTED_ON_PS5 = {
    'overall_pct', 'side_tasks', 'overpowers_health', 'overpowers_stamina', 'overpowers_focus', 'buffs_health', 'buffs_stamina',
    'buffs_focus', 'workouts', 'meditations', 'time_played', 'earned_buckme', 'earned_pickups', 'earned_robberies', 'earned_safe',
    'earned_till', 'times_wanted', 'stars_gained', 'stars_lost', 'evaded_l1', 'evaded_l2', 'evaded_l3', 'evaded_l4', 'evaded_l5',
    'evaded_l6', 'weapon_kills', 'runover_kills', 'driveby_kills', 'vehicleweapon_kills', 'kills', 'headshots', 'shots', 'deaths',
    'busted', 'stolen', 'stolen_slimjim', 'stolen_window', 'carjackings', 'holdups', 'fish', 'photo_animal', 'rentals', 'taxis',
    'masks', 'armor', 'fenced_packages', 'fenced_doubloons', 'fenced_meteorites', 'stunts_total', 'stunt_jumps', 'base_jumps',
    'knife_flights', 'under_bridges', 'challenges', 'discoverables', 'collectibles', 'collectible_cards', 'collectible_sets', 'vaults',
    'gadget_metaldetector', 'gadget_masks', 'gadget_headphones',
    # seen on the stats screens of a fresh save with every edit (25 Nov): the focus totals, task rewards, time at 6 stars
    'buffs_focus', 'overpowers_focus', 'earned_tasks', 'wanted_time_l6'}
EXTRA_HELP = {
    'overall_pct': 'The game shows the value you set; it is not counted again on load.',
    'challenges': 'It also changes CHALLENGES COMPLETED on the 100% checklist.',
    'stunts_total': 'The 100% checklist reads a separate count of unique stunts, so this does not change it.',
    'stunt_jumps': 'The 100% checklist reads a separate count of unique stunts, so this does not change it.',
}
FEATURED = [s if s.id not in TESTED_ON_PS5 else s._replace(
                risk='tested', help=' '.join(x for x in (s.help if 'Tested on PS5' in s.help else s.help + ' Tested on PS5: the game keeps an edited value.',
                                                         EXTRA_HELP.get(s.id, '')) if x))
            for s in FEATURED]


# The most each featured stat should be set to: the game's own total where it has one (from its stats screens and
# 100% checklist), otherwise a limit far above what a long playthrough reaches and far below where a counter could
# overflow as the game keeps adding to it. Raw units: milliseconds, metres, dollars or a count.
HOUR, KM = 3600000, 1000
# Time is the exception: the game counts it in 32-bit milliseconds, which wraps past 1,193 hours (9,999 hours came back
# from a PS5 as 454:37:42). Each character gets at most 596 hours, so the game-wide total, Lucia's plus Jason's, still fits.
DEFAULT_MAX = {'percent': 100, 'ms': 596 * HOUR, 'distance': 99999 * KM, 'money': 99999999, 'count': 99999}
SPEC_MAX = {
    'side_tasks': (100, 'the number of optional tasks in the game'),
    'overpowers_health': (999, ''), 'overpowers_stamina': (999, ''), 'overpowers_focus': (999, ''),
    'buffs_health': (9999, ''), 'buffs_stamina': (9999, ''), 'buffs_focus': (9999, ''),
    'workouts': (9999, ''), 'meditations': (999, ''),
    'shots': (9999999, ''), 'deaths': (9999, ''), 'busted': (9999, ''),
    'carjackings': (9999, ''), 'holdups': (9999, ''), 'fish': (9999, ''), 'photo_animal': (9999, ''), 'rentals': (9999, ''),
    'taxis': (9999, ''), 'masks': (9999, ''), 'armor': (9999, ''),
    'fenced_packages': (999, ''), 'fenced_doubloons': (999, ''), 'fenced_meteorites': (999, ''),
    'stunts_total': (397, 'the number of stunts in the game'),
    'stunt_jumps': (130, 'the number of stunt jumps in the game'),
    'base_jumps': (25, 'the number of base jumps in the game'),
    'knife_flights': (40, 'the number of knife flights in the game'),
    'under_bridges': (202, 'the number of under-the-bridge flights in the game'),
    'challenges': (80, 'the number of challenges in the game'),
    'discoverables': (999, ''), 'collectibles': (999, ''),
    'collectible_cards': (480, 'the number of cards in the game'),
    'collectible_sets': (18, 'the number of card sets in the game'),
    'vaults': (8, 'the number of bank vaults in the game'),
}


def featured(sec_txt):
    """Featured stats present in this save, with the exact rows to edit."""
    groups, tables = stat_rows(sec_txt)
    prot = money_bases(tables['base'])
    bidx = {h: i for i, h in enumerate(tables['base'])}
    qidx = {h: i for i, h in enumerate(tables['qual'])}
    where = {}
    for g, G in groups.items():
        for r in range(len(G['value'])):
            where[(G['base'][r], G['qual'][r], G['owner'][r])] = (g, r)
    out = []
    for spec in FEATURED:
        b, q = bidx.get(_h(spec.base)), qidx.get(_h(spec.qual))
        if b is None or q is None:
            continue
        entries = []
        for o in spec.owners:
            loc = where.get((b, q, o))
            if not loc:
                continue
            g, r = loc
            G = groups[g]
            if is_protected(g, b, prot):
                continue
            entries.append({'owner': o, 'group': g, 'row': r, 'base': b, 'qual': q, 'type': G['type'], 'value': G['value'][r]})
        if not entries:
            continue
        vals = {e['owner']: e['value'] for e in entries}
        auto = (entries[0]['type'] != 'bool' and {0, 1, 2} <= set(vals) and _same(entries[0]['type'], vals[0], vals[1] + vals[2]))
        cap, why = SPEC_MAX.get(spec.id, (DEFAULT_MAX.get(spec.unit), ''))
        out.append({'id': spec.id, 'category': spec.category, 'label': spec.label, 'help': spec.help, 'risk': spec.risk,
                    'unit': spec.unit, 'autoTotal': bool(auto), 'entries': entries, 'max': cap, 'maxWhy': why})
    return out


def stats_table(sec_txt):
    """Every stat row (compact columns) with readable names, for the full stats browser."""
    groups, tables = stat_rows(sec_txt)
    A, Q, O = tables['base'], tables['qual'], tables['owner']
    labels = {}
    for g, G in groups.items():
        for r in range(len(G['value'])):
            lab = gamelabels.GAME_LABELS.get((A[G['base'][r]], Q[G['qual'][r]], O[G['owner'][r]]))
            if lab:
                labels['%s:%d' % (g, r)] = lab
    names = table_names(tables)
    names['qual_labels'] = {i: gamelabels.QUALIFIER_LABELS[h] for i, h in enumerate(Q) if h in gamelabels.QUALIFIER_LABELS}
    names['owner_labels'] = {i: gamelabels.OWNER_LABELS[h] for i, h in enumerate(O) if i > 2 and h in gamelabels.OWNER_LABELS}
    # keys whose real name is unknown: what they hold, worked out from the saves (the UI marks these as descriptions)
    names['base_meanings'] = {i: meanings.BASE[h] for i, h in enumerate(A) if names['base'][i] is None and h in meanings.BASE}
    qm = {i: meanings.QUALIFIER[h] for i, h in enumerate(Q) if names['qual'][i] is None and i not in names['qual_labels'] and h in meanings.QUALIFIER}
    om = {i: meanings.OWNER[h] for i, h in enumerate(O) if names['owner'][i] is None and i not in names['owner_labels'] and h in meanings.OWNER}
    names['qual_labels'].update(qm)
    names['owner_labels'].update(om)
    names['meaning'] = {'base': sorted(names['base_meanings']), 'qual': sorted(qm), 'owner': sorted(om)}
    # values that are IDs of something with a known name (favourite vehicle or station, gang item, biggest fish, …)
    means = {'%s:%d' % (g, r): m for g, G in groups.items() if G['type'] in ('u32', 'int32', 'int64')
             for r, v in enumerate(G['value']) for m in [hashnames.lookup(v)] if m}
    return {'groups': [{'key': g, 'type': G['type'], 'base': G['base'], 'qual': G['qual'], 'owner': G['owner'], 'value': G['value']}
                       for g, G in groups.items() if G['value']],
            'names': names, 'labels': labels, 'means': means,
            'protected': {MONEY_GROUP: list(money_bases(A))}}


# ---------------------------------------------------------------- stunts (Completion tab)
import completiondata

# (id, label, stunt hashes, unique-counter qualifiers with the game's total for each, game total)
STUNT_GROUPS = (
    ('jumps', 'Stunt jumps', completiondata.STUNT_JUMPS, (('stuntjumps', 130),), 130),
    ('base', 'Base jumps', completiondata.BASE_JUMPS, (('basejumps', 25),), 25),
    ('bridges', 'Under the bridge and knife flights', completiondata.BRIDGES_AND_KNIFE_FLIGHTS, (('underthebridge', 202), ('knifeflights', 40)), 242),
)
STUNTS_FOR_100 = 300            # the 100% checklist asks for any 300 of the game's 397 stunts
COMPLETION_PARTS = ('compendium', 'discovery', 'challenges', 'gyms', 'activities', 'robberies', 'fencing', 'activities2', 'hoops', 'vehicles', 'collectibles',
                    'tasks', 'gangs', 'sidemissions')       # tasks and gangs: counter-only experiments (tasks.apply, gangs.apply);
# gangs also takes {'clear_found': [ids] | 'all', 'experimental': True}: operations already found cleared in all three
# places (gangs.py THE SAFE SUBSET, experimental, tested on a PS5 by NexusRisen); it runs before 'hideoutWatches', which
# then has nothing to do at a hideout whose watch the clear took (issue #116), and since 1.55.0 before 'collectibles',
# whose hideout watch key repair then leaves that hideout's key found (the game marks the key and the slot together)
# sidemissions: offered optional tasks recorded as done (sidemissions.apply, experimental, PS5 saves only)
# Every key a Completion edit may hold. No 100% line counts the cheats (their trackers, unlock states or the story
# marker), so 'cheats' alone doesn't make the 100% figure be worked out again (COMPLETION_PARTS and the stunts do).
# 'missedEvents' (socialposts.py) is the same: a social-media post flag changes no 100% line, so it is a Completion key
# but not a Completion part. 'awards' (challenges.apply_awards, the Trophies tab's profile awards) is the same: no line.
# 'storyFixes' (storyfixes.py, the experimental Story fixes) moves one story-flow step and changes no 100% line either.
# 'hideoutWatches' (hideoutwatches.py, the experimental gang hideout watch repair, issue #116) only takes luxury watch
# garments out of the wardrobe and changes no 100% line either.
# 'heistPrep' (heistprep.py, 1.55.0, experimental) adds cell towers rigged in Hidden Charges (issue #123) before The
# Cartel Heist's finale, and (1.56.0) the Story fix Monty's intel (issue #13); it changes no 100% line either.
# 'shopIntros' (shopintros.py, 1.57.0, experimental) records mod shop intros as seen; it changes no 100% line either.
# 'rangeRewards' (rangerewards.py, 1.57.0, experimental) gives the shooting range rewards to a save whose 42 courses read
# gold; it changes no 100% line either.
# 'storyBlock' (storyblock.py, 1.58.0, experimental) takes out of the inventory the clothes or guns a story mission the
# save hasn't finished still has to give or sell, for a mission stuck on them; it changes no 100% line either.
# 'encounters' (encounters.py, 1.58.0, experimental, GitHub #193) puts a street encounter family's never-ending cooldown
# records back to 0 so the game can start it again (the Dumpster Lawyer); it changes no 100% line either.
COMPLETION_KEYS = COMPLETION_PARTS + ('stuntDiscovery', 'cheats', 'missedEvents', 'awards', 'storyFixes', 'hideoutWatches', 'heistPrep',
                                      'shopIntros', 'rangeRewards', 'storyBlock', 'encounters')
# Discovery section categories for each stunt type (their found bits mirror numfound.<type> in every game save)
STUNT_DISCOVERY = {'jumps': 0x07b59c95, 'base': 0xec841e35, 'bridges': 0x0f25b442, 'knife': 0xc8c1866f}
STUNT_DISCOVERY_IDS = {'jumps': ('jumps',), 'base': ('base',), 'bridges': ('bridges', 'knife')}

# Progress > Stunts lists each county with its own counters: uniquestuntscompleted.<kind><county>countylocations and,
# for stunt jumps, stuntjumpchallengescompleted.<same> (pull request #101, Flailes). The totals are the ones the game's
# menu shows (130 jumps and 202 under-the-bridge flights; a German PS5's Progress > Stunts page). Base jumps and knife
# flights have no county rows. Which stunt lies in which county isn't known, so these are only set when every stunt of
# the kind is done (and, for the challenges, done with its challenge).
# Evidence, checked on merge against the owner's saves:
#   * every game-written save has the county rows, and they add up to the per-type counter: 7 unique jumps =
#     2+2+0+0+3, 6 challenges = 1+2+0+0+3, 3 under-the-bridge = 0+1+0+1+1 (A1..A6as);
#   * a save an earlier Save Garage marked (129 jumps, 202 bridges) kept its county rows at those game-written values, so the
#     menu's counties didn't add up to the totals: this is what the rows below put right;
#   * the third-party 100% save (VIC, weak evidence: its counters were set without the stunts behind them) has
#     exactly these totals in both kinds.
STUNT_COUNTIES = {
    'stuntjumps': ('stuntjump', {'vicedale': 55, 'mariana': 17, 'leonard': 13, 'lummox': 16, 'kelly': 29}),
    'underthebridge': ('underthebridge', {'vicedale': 67, 'mariana': 35, 'leonard': 32, 'lummox': 17, 'kelly': 51}),
}
# stunt_edits options, each off unless asked for (True). Since 1.57.0 the page sends them from the experiment "Stunt
# challenges on the map" (GitHub #231); /api/stunt-edits passes them.
#   challenges     the stunt jumps done with their challenge, completionstate 3 (every jump has one: the menu shows
#                  "challenges x / 130"). Sets stuntjumpchallengescompleted.stuntjumps to the jumps at 3, and the
#                  county ones once all 130 are.
#                  Game-written: in every game-written save here every jump the game records with its challenge is at
#                  3, and stuntjumpchallengescompleted (and its county rows) counts exactly those (A1..A6 6 at 3,
#                  counter 6; B7b 2 / 2; saves/SARC0001 26 / 26, SARC0002 5 / 5, SARC0005 4 / 4).
#                  The game records the jump's best run with it; those rows stay as they are (0 for a jump never
#                  played), as for the jumps the plain edit marks completed (1).
#                  Not tested on a PS5 through this code; the contributor's PS5 kept the same rows (pull request #101).
#   basePar        the base jumps done under their par time: completionstate 3 and partimecompleted true, and
#                  partimescompleted.basejumps = the base jumps with the tick. Game-written: saves/SARC0001 (a
#                  player's, 2 base jumps played under par: 3, true, counter 2; partimescompleted.totalstunts stayed
#                  0), as in the contributor's save (4 played: 3, true, counter 4). A base jump played over par is 1
#                  with partimecompleted false (test vicos). No time is written.
# THE MAP (GitHub #231, obossip-pixel, PS5, 1.56.0): after "Mark all done" the game's Progress > Stunts read every jump
# done, but hovering a jump on the map still read it as not completed. The map's card for a stunt jump is the jump's
# challenge with a tick box (on the reporter's photo "Land the jump going over 64kph using a yellow taxi", the game's
# text C6E32EF9), then Top Speed and the distance record; a base jump's card is "Par Time Beaten" with a tick box, the
# par time and the best time. Each jump's rows in the stats are its only per-jump record: across the 31 decrypted saves
# here no jump hash (130 jumps, hex or decimal) appears in any section but the stats; the StuntJumps section
# (00894282) holds a single bool, the same in every save; the Discovery category 07b59c95 is 'found' (its popcount is
# numfound.stuntjumps in every save, found and not completed included), and no ScriptContentPersistent int follows
# the jumps as the race medals' do (#117): B7a -> B7b, two jumps done, adds five ints, three timestamps and two flags
# (0 and 1), not a pair per jump. So the plain edit's 1 is what the game writes for a jump landed without its
# challenge, and the tick is the 2 bit of the same completionstate (3), which only the options write. The best-run rows
# stay at 0: the game never writes a run that wasn't played.
# What isn't proven is that the map's tick box reads that bit: so the options are an experiment on the page. The PS5
# test that settles it: in a save 1.56.0 marked (every jump at 1), tick the stunt jumps under Experiments, send it,
# load it and hover any jump never played on the map (and one base jump). A ticked box there (and Progress > Stunts
# reading 130 / 130 challenges) makes the options safe to put on Mark all done; an empty box means the map reads
# something else, and the options go back off the page.
#   Under-the-bridge and knife flights have challenges in the game's text too ("Stunt challenge complete" with their
#   blips), but no game-written save holds one at 3 and the stats have no challenge counter for them, so they stay at 1.
# Left out on merge: derivedValues (pull request #101), best-run rows (distance, speed, airtime, height) made up from the
# save's measured jumps for stunts never played. The game never writes a best run that wasn't played, so Save Garage
# doesn't either.
# Bridge and knife flights never have a 3 in any save seen, so they stay at 1.
STUNT_OPTIONS = ('challenges', 'basePar')
STUNT_EXTRA_OPTION = {'jumps': 'challenges', 'base': 'basePar'}     # the option that gives a stunt type its 3
# A stunt done in play always has its best run: in every game-written save each jump, base jump and flight at 1 or 3
# has these rows above 0 (276 of them), and each one an editor marked has them all at 0. So a done stunt with none of
# them was marked by Save Garage (or another editor), the save Apply again offers the challenges to (#231).
STUNT_RUN_BASES = ('farthestdist', 'fastestspeed', 'maxairtime', 'activity_distance_in')


def _stunt_index(sec_txt):
    groups, tables = stat_rows(sec_txt)
    A, Q, O = tables['base'], tables['qual'], tables['owner']
    where = {}
    for g, G in groups.items():
        for r in range(len(G['value'])):
            where[(A[G['base'][r]], Q[G['qual'][r]], O[G['owner'][r]])] = {
                'group': g, 'row': r, 'base': G['base'][r], 'qual': G['qual'][r], 'owner': G['owner'][r], 'type': G['type'], 'value': G['value'][r]}
    o0 = O[0]
    return lambda base, qual: where.get((_h(base), _h(qual), o0))


def _stunt_played(ref, h):
    """Whether stunt h has a best run in the stats (STUNT_RUN_BASES): played in the game, not marked by an editor."""
    return any((r := ref(b, h)) is not None and r['value'] for b in STUNT_RUN_BASES)


def stunts(sec_txt):
    """How many stunts of each type are done, out of the stunts in this save and the game's total. doneExtra: how many
    are done with their extra (completionstate 3: a stunt jump's challenge, a base jump's par time; the map's tick box,
    #231). extraOption: the stunt_edits option that writes it (None for the flights); markedUnticked: done stunts of
    the type with no best run and no tick."""
    ref = _stunt_index(sec_txt)
    out = []
    for gid, label, hashes, counters, game_total in STUNT_GROUPS:
        rows = [(h, ref('completionstate', h)) for h in hashes]
        states = [s for _, s in rows if s]
        extra = STUNT_EXTRA_OPTION.get(gid)
        out.append({'id': gid, 'label': label, 'count': len(states), 'gameTotal': game_total,
                    'done': sum(1 for s in states if s['value']),
                    'doneExtra': sum(1 for s in states if s['value'] & 2),
                    # the option that ticks this type's box on the map (#231), and its done stunts with no best run
                    # and no tick: marked by an editor without it (what Apply again offers the challenges for)
                    'extraOption': extra,
                    'markedUnticked': sum(1 for h, s in rows if extra and s and s['value'] and not s['value'] & 2
                                          and not _stunt_played(ref, h)),
                    'doneKeys': ['%08x' % h for h, s in rows if s and s['value']],   # each stunt done (the Teleport map)
                    # each stunt of the type in this save, in the game's order (the Completion tab's stunt picker, #308):
                    # its key, completionstate (0 not done, 1 done, 3 done with its challenge or par time) and, for the
                    # flights, which kind it is (STUNT_KINDS)
                    'items': [dict({'key': '%08x' % h, 'state': s['value']},
                                   **({'kind': STUNT_KIND_OF[h]} if gid == 'bridges' else {})) for h, s in rows if s],
                    # the counters of the type, each with its own stunts (the flights: under the bridge and knife flights)
                    'kinds': [{'id': q, 'gameTotal': t, 'count': sum(1 for h, s in rows if s and STUNT_KIND_OF[h] == q),
                               'done': sum(1 for h, s in rows if s and s['value'] and STUNT_KIND_OF[h] == q)}
                              for q, t in counters]})
    pct = ref('totalprogressmade', 'totalstunts')
    unique = ref('uniquestuntscompleted', 'totalstunts')
    return {'groups': out, 'uniqueTotal': unique['value'] if unique else None, 'pct': pct['value'] if pct else None,
            'for100': STUNTS_FOR_100}


# Each unique-stunt counter's own stunts (1.58.0, GitHub #308): the flights split by completiondata.KNIFE_FLIGHTS, so a
# counter is recounted from its own stunts instead of shared out in proportion.
STUNT_KINDS = {'stuntjumps': completiondata.STUNT_JUMPS, 'basejumps': completiondata.BASE_JUMPS,
               'underthebridge': completiondata.UNDER_BRIDGES, 'knifeflights': completiondata.KNIFE_FLIGHTS}
STUNT_GROUP_OF = {h: gid for gid, _, hashes, _, _ in STUNT_GROUPS for h in hashes}
STUNT_KIND_OF = {h: q for q, hashes in STUNT_KINDS.items() for h in hashes}


def stunt_keys(picks):
    """The stunt hashes of a list of picks (hex strings, the keys savedit.stunts lists, '0x' optional): a key that
    isn't one of the game's 397 stunts, or a list that isn't one, is bad_request."""
    if picks is None:
        return set()
    if not isinstance(picks, (list, tuple)) or len(picks) > len(STUNT_GROUP_OF):
        raise SaveError('bad_request')
    out = set()
    for k in picks:
        if not isinstance(k, str) or not re.fullmatch(r'(?:0x)?[0-9a-fA-F]{8}', k):
            raise SaveError('bad_request')
        h = int(k[-8:], 16)
        if h not in STUNT_GROUP_OF:
            raise SaveError('bad_request')
        out.add(h)
    return out


def stunt_edits(sec_txt, ids, options=None, picks=None):
    """Stat edits that mark every stunt of the given types found and completed, with the game's counters to match:
    the unique counts per type, per county (STUNT_COUNTIES) and in total (the 100% checklist reads these), the repeat
    counts, and the cached completion percentage for stunts. options: any of STUNT_OPTIONS set to True (the stunt
    jumps' challenges, the base jumps' par times); each is off unless set. Another key, or a value that isn't a
    boolean, is bad_request.
    picks (1.58.0, GitHub #308): single stunts to mark done as well, by key (stunt_keys), each written as the plain
    whole-type edit writes it (found, completionstate 1, completed once; the options are for whole types only). Their
    type's counters are recounted: each goes up by the stunts the picks newly mark (unique, found and repeats), and
    never below what the stunts' own rows now say. A pick already done changes nothing, so the edits are idempotent.
    Marking done only: nothing here ever takes a stunt back to not done (no game-written save does that)."""
    opts = {} if options is None else options
    if not isinstance(opts, dict) or set(opts) - set(STUNT_OPTIONS) or any(type(v) is not bool for v in opts.values()):
        raise SaveError('bad_request')
    pick = stunt_keys(picks)
    ref = _stunt_index(sec_txt)
    edits = {}

    def put(r, nv, label):
        if r and not _same(r['type'], r['value'], nv):
            edits[(r['group'], r['row'])] = dict({k: r[k] for k in ('group', 'row', 'base', 'qual', 'owner')}, value=r['value'], newValue=nv, label=label)

    def now(r):                                     # a row's value with the edits so far
        e = edits.get((r['group'], r['row'])) if r else None
        return e['newValue'] if e else r['value'] if r else None

    unique_now, repeats_added = {}, 0
    for gid, label, hashes, counters, _ in STUNT_GROUPS:
        rows = [(h, ref('found', h), ref('completionstate', h), ref('numtimescompleted', h)) for h in hashes]
        rows = [x for x in rows if x[2]]
        if gid in ids:
            extra = opts.get(STUNT_EXTRA_OPTION.get(gid)) is True
            for h, found, state, times in rows:
                put(found, True, label + ': found')
                if extra:
                    put(state, state['value'] | 3,
                        label + (': completed with its challenge' if gid == 'jumps' else ': completed under par time'))
                    if gid == 'base':
                        put(ref('partimecompleted', h), True, label + ': par time beaten')
                elif not state['value']:
                    put(state, 1, label + ': completed')
                if times and not times['value']:
                    put(times, 1, label + ': times completed')
            for q, _ in counters:                   # every stunt of the type in this save is now done
                unique_now[q] = sum(1 for h, *_ in rows if STUNT_KIND_OF[h] == q)
            if gid == 'jumps' and extra:
                done = sum(1 for _, _, state, _ in rows if now(state) & 2)
                put(ref('stuntjumpchallengescompleted', 'stuntjumps'), done, 'Stunt jump challenges completed')
                if done == counters[0][1]:
                    kind, totals = STUNT_COUNTIES['stuntjumps']
                    for c, n in totals.items():
                        put(ref('stuntjumpchallengescompleted', '%s%scountylocations' % (kind, c)), n,
                            'Stunt jump challenges completed: %s county' % c)
            if gid == 'base' and extra:
                par = sum(1 for h, *_ in rows if now(ref('partimecompleted', h)) is True)
                put(ref('partimescompleted', 'basejumps'), par, 'Base jumps under par time')
        elif any(h in pick for h, *_ in rows):
            before = {q: (sum(1 for h, _, s, _ in rows if STUNT_KIND_OF[h] == q and s['value']),
                          sum(1 for h, f, _, _ in rows if STUNT_KIND_OF[h] == q and f and f['value'])) for q, _ in counters}
            for h, found, state, times in rows:
                if h not in pick:
                    continue
                put(found, True, label + ': found')
                if not state['value']:
                    put(state, 1, label + ': completed')
                if times and not times['value']:
                    put(times, 1, label + ': times completed')
            for q, total in counters:
                done = sum(1 for h, _, s, _ in rows if STUNT_KIND_OF[h] == q and now(s))
                found = sum(1 for h, f, _, _ in rows if STUNT_KIND_OF[h] == q and f and now(f))
                cur = (ref('uniquestuntscompleted', q) or {}).get('value') or 0
                unique_now[q] = max(done, min(total, cur + done - before[q][0]))
                r = ref('numfound', q)
                if r:
                    put(r, max(found, min(total, r['value'] + found - before[q][1])), 'Stunts discovered: ' + q)
                r = ref('stuntscompleted', q)
                if r:
                    put(r, max(r['value'] + done - before[q][0], unique_now[q]), 'Stunts completed, repeats included: ' + q)
                repeats_added += done - before[q][0]
        else:
            for q, _ in counters:
                r = ref('uniquestuntscompleted', q)
                unique_now[q] = r['value'] if r else 0
    for gid, label, hashes, counters, _ in STUNT_GROUPS:
        picked = gid not in ids and any(STUNT_GROUP_OF[h] == gid for h in pick)
        if gid in ids or picked:
            for q, total in counters:
                put(ref('uniquestuntscompleted', q), unique_now[q], 'Unique stunts completed: ' + q)
                if not picked:                          # a picked type's found and repeat counts are recounted above
                    put(ref('numfound', q), unique_now[q], 'Stunts discovered: ' + q)
                    r = ref('stuntscompleted', q)
                    if r:
                        put(r, max(r['value'], unique_now[q]), 'Stunts completed, repeats included: ' + q)
                if q in STUNT_COUNTIES and unique_now[q] == total:     # all of the kind done: each county's total
                    kind, totals = STUNT_COUNTIES[q]
                    for c, n in totals.items():
                        put(ref('uniquestuntscompleted', '%s%scountylocations' % (kind, c)), n,
                            'Unique stunts completed: %s, %s county' % (q, c))
    total_unique = sum(unique_now.values())
    put(ref('uniquestuntscompleted', 'totalstunts'), total_unique, 'Unique stunts completed')
    r = ref('stuntscompleted', 'totalstunts')
    if r:
        put(r, max(r['value'] + repeats_added, total_unique), 'Stunts completed, repeats included')
    pct = ref('totalprogressmade', 'totalstunts')
    if pct:
        put(pct, round(min(100.0, total_unique * 100.0 / STUNTS_FOR_100), 6), 'Stunts, part of 100% completion')
    return list(edits.values())

_LL_UNEQ_BAD = set()                         # 0.5.40: items equip refused (unknown_item): not tried again this session


def _ll_unequip(b, who, gs):
    """0.5.40 (lag): every garment unmarked in one go; only when that is refused, one at a time (0.5.31: one item the game
    data doesn't know no longer leaves the rest marked worn), and an item refused is not tried again. -> (b, done, left)"""
    import equip
    gs = [g for g in gs if (who, g) not in _LL_UNEQ_BAD]
    if not gs:
        return b, [], []
    try:
        b2, _ = equip.apply(b, {who: {'unequip': list(gs), 'takeOffKept': True}})
        return b2, list(gs), []
    except Exception:
        pass
    done, left = [], []
    for g in gs:
        try:
            b, _ = equip.apply(b, {who: {'unequip': [g], 'takeOffKept': True}})
            done.append(g)
        except Exception as e:
            _LL_UNEQ_BAD.add((who, g))
            left.append([g, repr(e)[:80]])
    return b, done, left


def _ll_unequip_gone(b, cl):
    """LeonidaLabsSE 0.5.1: after Custom hash pieces with bare (NPC swap's Add, NPC clothes), a wardrobe row still marked
    equipped (EquippedFlags) whose garment is no longer in the outfit she wears is unmarked, or the game puts that garment
    back on when the save loads (Xbox test, Manual save 5: her grey tank 18cd978d came back over Mandy's bikini top).
    A refusal leaves the save as it was. -> (bytes, log)"""
    import charlooks, equip, money
    import featurelib as fl
    log = []
    for who in ('lucia', 'jason'):
        c = cl.get(who)
        if not isinstance(c, dict) or not c.get('bare') or not any(isinstance(e, dict) and e.get('part') == 'piece' for e in c.get('custom') or []):
            continue
        try:
            s = fl.Save(b)
            st = charlooks.worn_state(s.text(charlooks.LOOKS), who)
            worn = {int(k, 16) for k, _ in (st['kits'][1] or [])} if st['kits'] else None
            rows = equip._wardrobes(s.text(money.SEC_INV))[who][1]
        except Exception:
            continue
        if worn is None:
            continue
        gone = sorted({'%08x' % i for i, _sl, on in rows if on and i not in worn})[:8]
        if not gone:
            continue
        b, done, left = _ll_unequip(b, who, gone)   # 0.5.31 one at a time; 0.5.40 in one go first
        if done:
            log.append({'what': 'charlooks', 'label': 'Old clothes taken off (%s)' % who, 'unequipped': done})
        if left:
            log.append({'what': 'charlooks', 'label': 'Old clothes left marked worn (%s)' % who, 'note': left})
    return b, log


def _ll_npc_to_custom(edits):
    """LeonidaLabsSE 0.5.2: Wear it now (npcDress, forced) writes an NPC-only piece into the outfit with no drawing data,
    and the game swaps such a piece for a shop one when the save loads (Xbox, Manual save 5: the grey tank over Mandy's
    bikini top). The game's own Manual save 10, where every NPC piece shows, has drawing data for each. So each forced
    NPC-only piece that Save Garage has drawing data for goes on as a Custom hash piece instead (charlooks writes its
    entry), and one nobody has drawing data for is left out. Wardrobe items stay with Wear it now. -> edits"""
    nd = edits.get('npcDress')
    if not isinstance(nd, dict) or not nd.get('force'):
        return edits
    try:
        import charlooks
    except Exception:
        return edits
    edits = dict(edits)
    nd = dict(nd)
    cl = dict(edits.get('charLooks') or {'experimental': True})
    moved = False
    for who in ('lucia', 'jason'):
        c = nd.get(who)
        if not isinstance(c, dict) or not isinstance(c.get('kits'), list):
            continue
        keep, add = [], []
        for x in c['kits']:
            try:
                k = str(x[0]).lower()
            except (TypeError, IndexError):
                keep.append(x)
                continue
            if charlooks.slot_wearable(who, k) or k in charlooks.ALL_CACHE:
                keep.append(x)
            elif k in charlooks.CUSTOM_CACHE:
                add.append({'part': 'piece', 'hash': k, 'anyway': True})
            # else: no drawing data anywhere: left out
        if len(keep) == len(c['kits']):
            continue
        moved = True
        if keep:
            nd[who] = {'kits': keep}
        else:
            nd.pop(who, None)
        if add:
            w = dict(cl.get(who) or {})
            have = {str(e.get('hash', '')).lower() for e in w.get('custom') or []}
            w['custom'] = list(w.get('custom') or []) + [e for e in add if e['hash'] not in have]
            cl[who] = w
    if not moved:
        return edits
    if any(nd.get(w) for w in ('lucia', 'jason')):
        edits['npcDress'] = nd
    else:
        edits.pop('npcDress', None)
    if any(cl.get(w) for w in ('lucia', 'jason')):
        cl['experimental'] = True
        edits['charLooks'] = cl
    return edits



def _ll_makeup_newest(b_in, b, edits):
    """LeonidaLabsSE 0.5.58 (owner: two lipsticks and two eyeshadows after a face swap from Mandy to Valentina): one
    make-up of each kind (lipstick, eyeshadow, eyeliner...), the newest choice. A face swap's make-up takes the place of
    the make-up of that kind she had (in the save, or picked before the swap: charLooks[who]['llMkOld']); make-up picked
    after the swap takes the place of the NPC's of that kind. They go to Wearing now's Remove (edits['llDrop']). -> edits"""
    cl = edits.get('charLooks') if isinstance(edits.get('charLooks'), dict) else {}
    try:
        import charlooks
    except Exception:
        return edits
    drop = {}
    for w in ('lucia', 'jason'):
        c = cl.get(w)
        if not isinstance(c, dict) or 'restore' in c:
            continue
        try:
            now, was = charlooks.ll_makeup_kits(b, w), charlooks.ll_makeup_kits(b_in, w)
        except Exception:
            continue
        old = set((edits.get('llMkOld') or {}).get(w) or [])
        picks = [str(e.get('hash', '')).lower().replace('0x', '').zfill(8) for e in c.get('custom') or [] if isinstance(e, dict)]
        after = {k for k in picks if k in now and k not in old}            # picked after any swap of this edit
        swap = {k for k in now if k not in was and k not in picks} if c.get('preset') and 'face' in (c.get('parts') or ()) else set()
        out = set()
        for kind in {now[k] for k in after | swap}:
            mine = [k for k in after if now[k] == kind]
            if mine:                                                        # her newest pick wins over everything
                keep = {mine[-1]} if len(mine) == 1 else {max(mine, key=picks.index)}
            else:                                                           # else the swap's
                keep = {k for k in swap if now[k] == kind}
            out |= {k for k, v in now.items() if v == kind and k not in keep}
        if out:
            drop[w] = sorted(out)
    if not drop:
        return edits
    edits = dict(edits)
    d0 = dict(edits.get('llDrop') or {})
    for w, ks in drop.items():
        d0[w] = sorted(set(d0.get(w) or []) | set(ks))
    edits['llDrop'] = d0
    return edits


def _ll_take_drop(edits):
    """LeonidaLabsSE 0.5.7: the page sends Wearing now's Remove as charLooks[who]['llDrop'] (a list of kits); it comes
    out of charLooks (which takes no such key) into edits['llDrop'] {who: [kit]}. -> edits"""
    cl = edits.get('charLooks')
    if not isinstance(cl, dict) or not any(isinstance(cl.get(w), dict) and ('llDrop' in cl[w] or 'llReplace' in cl[w] or 'llCopies' in cl[w] or 'llMkOld' in cl[w]) for w in ('lucia', 'jason')):
        return edits
    edits, cl, drop = dict(edits), dict(cl), {}
    for w in ('lucia', 'jason'):
        c = cl.get(w)
        if isinstance(c, dict) and ('llDrop' in c or 'llReplace' in c or 'llCopies' in c or 'llMkOld' in c):
            c = dict(c)
            c.pop('llCopies', None)                    # 0.5.43: the drawing data check's Remove copies (ll_dedupe takes them out on every Save)
            mo = c.pop('llMkOld', None)                # 0.5.58: the picks made before this edit's NPC swap (make-up: newest wins)
            if isinstance(mo, list):
                edits.setdefault('llMkOld', {})[w] = [str(x).lower().replace('0x', '').zfill(8) for x in mo[:128]]
            v = c.pop('llDrop', None)
            if isinstance(v, list):
                # 0.5.31 (Xbox 2026-12-26: Rosebud green removed in Wearing now, then picked again from NPC hair colours,
                # and the Remove took it back out at Save): a kit picked again stays on, whatever Remove said before
                picked = {str(e.get('hash', '')).lower().replace('0x', '').zfill(8) for e in c.get('custom') or [] if isinstance(e, dict)}
                drop[w] = [str(x) for x in v[:64] if str(x).lower().replace('0x', '').zfill(8) not in picked]
            if c.pop('llReplace', None) is True:       # 0.5.19: NPC swap's Add swaps her whole outfit (_ll_replace_drop)
                edits.setdefault('llReplace', []).append(w)
            if c:
                cl[w] = c
            else:
                cl.pop(w)
    if any(cl.get(w) for w in ('lucia', 'jason')):
        edits['charLooks'] = cl
    else:
        edits.pop('charLooks', None)
    if drop:
        edits['llDrop'] = drop
    return edits


# LeonidaLabsSE 0.5.19: what NPC swap's Add takes off: every piece she wears now (clothes, shoes, accessories, jewellery,
# NPC pieces left from before, body piercings), never her body (charlooks.ROLES: head, eyes, hair, ...), a tattoo or make-up
_LL_KEEP_LABEL = re.compile(r'tattoo|makeup|make-up|decal|overlay|blush|lipstick|eyeliner|eyeshadow|freckle|scar(?!f)|hair|brow|lash', re.I)   # 0.5.21: body piercings come off too
_LL_KEEP_NAME = re.compile(r'\b(tattoos?|make-?up|decals?|overlays?|blush|lipstick|eyeliner|eyeshadow|freckles?|scars?|hair\w*|brows?|lash(es)?)\b', re.I)
_LL_FACE = re.compile(r'tattoo|makeup|make-up|decal|overlay|blush|lipstick|eyeliner|eyeshadow|freckle|scar(?!f)', re.I)
_LL_FACE_NAME = re.compile(r'\b(tattoos?|make-?up|decals?|overlays?|blush|lipstick|eyeliner|eyeshadow|freckles?|scars?)\b', re.I)
_LL_HAIRL = re.compile(r'hair|brow|lash', re.I)
_LL_HAIR_NAME = re.compile(r'\b(hair\w*|brows?|lash(es)?)\b', re.I)


_LL_BODYISH = None


def _ll_look_bodyish():
    """The kits of every look's face, hair and body (never its clothes): never clothing, whatever their label."""
    global _LL_BODYISH
    if _LL_BODYISH is None:
        import charlooks as CL
        # the story and hand-made looks decide (the scanned 'll_' NPC looks file some body kits as clothing)
        ps = [p for p in CL.PRESETS.values() if not str(p.get('id') or '').startswith('ll_')]
        out = {k for p in ps for k, _ in p.get('outfit') or []}
        _LL_BODYISH = {k for p in ps for g in ('face', 'hair', 'body') for k, _ in p.get(g) or []} - out
    return _LL_BODYISH


def _ll_tat_swap(b, edits):
    """LeonidaLabsSE 0.5.46-test5 (owner, fix 2): NPC swap's Tattoos box decides her NPC tattoos and decals alone. Ticked:
    the NPC tattoos she wears now come off (the look's own go on, _ll_look_tattoos). Unticked: the ones she wears stay,
    even when the Face or Body box swaps the look they came with (Pricilla's leg tattoo went with a Vicki face). The
    parlours' tattoos are never touched. Face & make-up also brings the look's make-up, and only that box does (Vicki's
    eyeshadow is in her body group). -> edits"""
    import charlooks as CL
    import featurelib as fl
    cl = edits.get('charLooks')
    if not isinstance(cl, dict):
        return edits
    try:
        t = fl.Save(b).text(CL.LOOKS)
    except Exception:
        return edits
    on_for = edits.get('llTatOn') or []
    drop = {w: list(v) for w, v in (edits.get('llDrop') or {}).items()}
    tat = lambda k: CL._role(w, k) in ('tattoo', 'decal', 'bodydecal') or str((CL.AH().where_of(k) or {}).get('label') or '').startswith('Tattoo')
    mk = lambda k: str((CL.AH().where_of(k) or {}).get('label') or '').lower().startswith('makeup')
    for w in ('lucia', 'jason'):
        c = cl.get(w)
        if not isinstance(c, dict) or not c.get('preset'):
            continue
        p = next((x for x in CL.PRESETS.values() if x.get('who') == w and x.get('id') == c.get('preset')), None)
        if not p or p.get('id') == 'own' or p.get('src') in ('own', 'story'):
            continue
        parts = set(c.get('parts') or CL.GROUPS)
        mine = {x[0] for g in (*CL.GROUPS, 'worn') for x in p.get(g) or []}
        try:
            worn = [k for k, _ in CL.worn_state(t, w)['kits'][1]]
        except Exception:
            worn = []
        c = dict(c)
        custom = list(c.get('custom') or [])
        have = {str(e.get('hash', '')).lower() for e in custom if isinstance(e, dict)}
        old = [k for k in worn if tat(k) and k not in mine]
        if w in on_for:
            drop.setdefault(w, []).extend(k for k in old if k not in drop.get(w, []))
        else:
            custom += [{'part': 'overlay', 'hash': k, 'anyway': True} for k in old if k not in have]
        look_mk = [k for g in ('body',) for k, _ in p.get(g) or [] if mk(k)]
        if 'face' in parts and 'body' not in parts:
            custom += [{'part': 'piece', 'hash': k, 'anyway': True} for k in look_mk if k not in have]
        elif 'body' in parts and 'face' not in parts:
            drop.setdefault(w, []).extend(k for k in look_mk if k not in drop.get(w, []) and k not in worn)
        if custom != list(c.get('custom') or []):
            c['custom'] = custom
            hs = [list(x) for x in c.get('hashes') or []]
            c['hashes'] = hs + [[e['hash'], e['part']] for e in custom if [e['hash'], e['part']] not in hs and e['hash'] not in have]
        cl = {**cl, w: c}
    edits = {**edits, 'charLooks': cl}
    drop = {w: v[:96] for w, v in drop.items() if v}
    if drop:
        edits['llDrop'] = drop
    return edits


def ll_look_tattoo_kits(who, pid):
    """LeonidaLabsSE 0.5.46-test5 (owner, fix 2): an NPC swap look's tattoos and decals (every group, and those it wears),
    the ones with drawing data, for the Tattoos box ticked alone. -> [kit]"""
    import charlooks as CL
    p = next((x for x in CL.PRESETS.values() if x.get('who') == who and x.get('id') == pid), None)
    if not p:
        return []
    out = []
    for g in (*CL.GROUPS, 'worn'):
        for x in p.get(g) or []:
            k = x[0]
            lab = str((CL.AH().where_of(k) or {}).get('label') or '')
            if (CL._role(who, k) in ('tattoo', 'decal', 'bodydecal') or lab.startswith('Tattoo')) and not lab.lower().startswith('makeup') \
                    and (k in CL.ALL_CACHE or k in CL.CUSTOM_CACHE) and k not in out:
                out.append(k)
    return out


def _ll_replace_drop(b, edits):
    """edits['llReplace'] [who]: the pieces of who's outfit in b (the save before the look is written) that the look's
    pieces don't keep join edits['llDrop'][who], so Save takes them off (charlooks.ll_drop, which never takes a body
    part). -> edits"""
    who_l = edits.pop('llReplace', None) or []
    # 0.5.23 (stress test run 25): Face & make-up ticked takes her own make-up, decals and tattoo pieces in the worn
    # record off too, and Hair her own hair pieces, so the NPC's are the only ones (her lipstick stayed under the NPC's face)
    parts_of = {}
    for w, c in ((edits.get('charLooks') or {}).items() if isinstance(edits.get('charLooks'), dict) else []):
        if isinstance(c, dict) and c.get('preset') and isinstance(c.get('parts'), list):
            parts_of[w] = set(c['parts'])
    who_p = [w for w, ps in parts_of.items() if ps & {'face', 'hair'}]
    if not who_l and not who_p:
        return edits
    import charlooks
    import featurelib as fl
    edits = dict(edits)
    try:
        t = fl.Save(b).text(charlooks.LOOKS)
    except Exception:
        return edits
    drop = {w: list(v) for w, v in (edits.get('llDrop') or {}).items()}
    for w in dict.fromkeys(list(who_l) + who_p):
        whole = w in who_l                    # Clothing ticked: every piece; else only the ticked face or hair pieces
        ps = parts_of.get(w, set())
        try:
            worn = [k for k, _ in charlooks.worn_state(t, w)['kits'][1]]
        except Exception:
            continue
        cl = (edits.get('charLooks') or {}).get(w) or {}
        keep = {str(e.get('hash', '')).lower() for e in cl.get('custom') or [] if isinstance(e, dict)}
        # 0.5.43: what the look brings itself is never old (Mandy again on a save with Mandy took her eyeliner and eyeshadow off)
        pre = charlooks.PRESETS.get((w, cl.get('preset'))) or {}
        keep |= {x[0] for g in (*charlooks.GROUPS, 'worn') for x in pre.get(g) or []}
        for k in worn:
            if k in keep or charlooks.ROLES.get(k) or k in charlooks._ll_nude():   # 0.5.23: her naked body stays
                continue
            lab = (charlooks.AH().where_of(k) or {}).get('label') or ''
            nm = charlooks.AH().name_of(w, k) or ''
            tat = bool(re.search(r'tattoo|decal', lab + ' ' + nm, re.I))
            if tat:                           # 0.5.46-test5 (owner, fix 2): tattoos only go with the Tattoos box (_ll_tat_swap)
                continue
            face = bool(_LL_FACE.search(lab) or _LL_FACE_NAME.search(nm))
            hair = bool(_LL_HAIRL.search(lab) or _LL_HAIR_NAME.search(nm))
            if face or hair:                  # her make-up / hair pieces: off only when that box is ticked
                if not ((face and 'face' in ps) or (hair and 'hair' in ps)):
                    continue
            elif not whole:                   # clothing: only with Clothing ticked
                continue
            elif re.search(r'piercing', lab, re.I) or k in _ll_look_bodyish():
                continue                      # 0.5.46-test5 (owner, fix 2): piercings and another look's face, hair or body stay
            if k not in drop.setdefault(w, []):
                drop[w].append(k)
    drop = {w: v[:96] for w, v in drop.items() if v}
    if drop:
        edits['llDrop'] = drop
    return edits


def _ll_unequip_dropped(b, drop):
    """LeonidaLabsSE 0.5.7: a shop item taken off with Wearing now's Remove loses its EquippedFlags too, or the game puts
    it back on when the save loads. A refusal leaves the save as it was. -> (bytes, log)"""
    import equip, money
    import featurelib as fl
    log = []
    for who in ('lucia', 'jason'):
        ks = {str(k).lower().zfill(8) for k in (drop or {}).get(who) or []}
        if not ks:
            continue
        try:
            rows = equip._wardrobes(fl.Save(b).text(money.SEC_INV))[who][1]
        except Exception:
            continue
        on = sorted({'%08x' % i for i, _sl, f in rows if f and '%08x' % i in ks})[:8]
        if not on:
            continue
        b, done, left = _ll_unequip(b, who, on)     # (see _ll_unequip_gone)
        if done:
            log.append({'what': 'charlooks', 'label': 'Removed clothes unmarked (%s)' % who, 'unequipped': done})
        if left:
            log.append({'what': 'charlooks', 'label': 'Removed clothes left marked worn (%s)' % who, 'note': left})
    return b, log


# LeonidaLabsSE 0.5.23 (stress test run 0): a Barber hairstyle (or parlour colour) picked in the editor after NPC swap
# brought the NPC's hair was written before the look (the Barber step comes first), and the look then put the NPC's hair
# back over it: the save held the barber row but she still wore Iris's hair. Those picks now go after the look, on the
# NPC's hair, and the NPC hair's drawing entry it replaced is freed.
def _ll_barber_split(edits):
    bb = edits.get('barber')
    cl = edits.get('charLooks') if isinstance(edits.get('charLooks'), dict) else {}
    if not isinstance(bb, dict):
        return bb, {}
    now, late = {}, {}
    for who, v in bb.items():
        c = cl.get(who) if isinstance(cl, dict) else None
        took_hair = isinstance(c, dict) and c.get('preset') and 'hair' in (c.get('parts') or [])
        if took_hair and isinstance(v, dict) and v.get('style'):
            late[who] = {k: v[k] for k in ('style', 'colour') if v.get(k)}
            rest = {k: x for k, x in v.items() if k not in late[who]}
            if rest:
                now[who] = rest
        elif took_hair and isinstance(v, dict) and v.get('colour'):
            # a colour alone over the NPC's hair: the Barber can't recolour it (save_barber_look_hair), so it goes on
            # as an added hair colour by hash, the way Hair colour offers it over a look's hair (run 1)
            col = str(v['colour']).lower().replace('0x', '').zfill(8)
            c2 = dict(c); c2['custom'] = [e for e in (c.get('custom') or []) if not (isinstance(e, dict) and e.get('part') == 'haircolour')] + [{'part': 'haircolour', 'hash': col}]
            edits['charLooks'] = {**cl, who: c2}
            cl = edits['charLooks']
            rest = {k: x for k, x in v.items() if k != 'colour'}
            if rest:
                now[who] = rest
        else:
            now[who] = v
    return now, late


def _ll_barber_late(b, late):
    import barber, charlooks as CL
    def hair_kits(bb):
        import featurelib as fl
        t = fl.Save(bb).text(CL.LOOKS)
        out = {}
        for who in late:
            st = CL.worn_state(t, who)
            out[who] = {k for k, _ in (st['kits'][1] or [])} if st['kits'] else set()
        return out
    before = hair_kits(b)
    out, log = barber.apply(b, late)
    after = hair_kits(out)
    # 0.5.42 (owner): a Barber hairstyle brings no colour and takes none away: her hair colour stays until she removes
    # it, so only the old hairstyle's slot is freed here (a Barber colour picked still replaces it, barber.apply)
    gone = {w: sorted(k for k in before[w] - after[w] if (CL.ROLES.get(k) or '') == 'hair') for w in late}
    gone = {w: v for w, v in gone.items() if v}
    if gone and out != b:
        out, dlog = CL.ll_drop(out, gone)
        for x in dlog:
            x['label'] = 'NPC hair taken out for the Barber pick (%s)' % x['character'].capitalize()
        log = log + dlog
    return out, log


def _ll_look_tattoos(edits):
    """LeonidaLabsSE 0.5.36 (owner; Xbox 26 Dec, Vicki: her arm and leg tattoos were missing in game): a look's tattoos,
    body decals and decals that it keeps only in the look records (no entry, so the game doesn't draw them) go on the
    way the NPC tattoos menu puts a tattoo on: a Custom hash piece of part overlay, with its drawing data, by the game's
    own hash. Only the boxes ticked (their groups) bring them; one taken out with Remove stays out. -> edits"""
    import charlooks as CL
    cl = edits.get('charLooks')
    if not isinstance(cl, dict):
        return edits
    drop = edits.get('llDrop') or {}
    on_for = edits.get('llTatOn') or []
    for who in ('lucia', 'jason'):
        c = cl.get(who)
        if not isinstance(c, dict) or not c.get('preset') or who not in on_for:   # 0.5.36: NPC swap's Tattoos box ticked
            continue
        p = CL.PRESETS.get((who, c['preset'])) if isinstance(getattr(CL, 'PRESETS', None), dict) else None
        if p is None:
            p = next((x for x in CL.PRESETS.values() if x.get('who') == who and x.get('id') == c['preset']), None)
        if not p or p.get('id') == 'own' or p.get('src') in ('own', 'story'):
            continue
        parts = c.get('parts') or list(CL.GROUPS)
        worn = {k for k, _ in p.get('worn') or []}
        gone = {str(x).lower() for x in (drop.get(who) or [])}
        have = {str(e.get('hash', '')).lower() for e in c.get('custom') or [] if isinstance(e, dict)}
        add = []
        for g in parts:
            for k, _ in p.get(g) or []:
                if CL.ROLES.get(k) in ('tattoo', 'bodydecal', 'decal') and k not in worn and k not in gone and k not in have \
                        and (k in CL.ALL_CACHE or k in CL.CUSTOM_CACHE) and k not in [e['hash'] for e in add]:
                    add.append({'part': 'overlay', 'hash': k, 'anyway': True})
        if add:
            c = dict(c)
            c['custom'] = list(c.get('custom') or []) + add
            hs = [list(x) for x in c.get('hashes') or []]
            c['hashes'] = hs + [[e['hash'], 'overlay'] for e in add if [e['hash'], 'overlay'] not in hs]
            cl = {**cl, who: c}
            edits = {**edits, 'charLooks': cl}
    return edits


def _ll_npc_tattoos(edits):
    """LeonidaLabsSE 0.5.36 (owner, Xbox 26 Dec: Vicki's tattoos missing in game): NPC swap's Tattoos box. Ticked, the
    look's tattoos and decals go on the way the NPC tattoos menu adds them (_ll_look_tattoos, for these characters
    only: edits['llTatOn']); unticked ('llTattoos': False) they stay off (Remove). A look put on any other way (no box)
    is written as before. -> edits"""
    cl = edits.get('charLooks')
    if not isinstance(cl, dict):
        return edits
    import charlooks as CL
    on_for = []
    for who in ('lucia', 'jason'):
        c = cl.get(who)
        if not isinstance(c, dict) or 'llTattoos' not in c:
            continue
        c = dict(c)
        on = c.pop('llTattoos') is not False
        cl = {**cl, who: c}
        if on:
            on_for.append(who)
            continue
        p = next((x for x in CL.PRESETS.values() if x.get('who') == who and x.get('id') == c.get('preset')), None)
        if p:
            kits = [k for g in CL.GROUPS for k, _ in p.get(g) or [] if CL._role(who, k) in ('tattoo', 'decal', 'bodydecal')]
            c['llDrop'] = list(dict.fromkeys(list(c.get('llDrop') or []) + kits))
    return {**edits, 'charLooks': cl, 'llTatOn': on_for}
