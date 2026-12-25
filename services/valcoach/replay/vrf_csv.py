"""Turn one `vrfkit export` directory into small anonymised CSV files.

Players become me / p1..p9. No NetGUIDs, account ids or nicknames are written.
Usage: vrf_csv.py --export DIR --tools VRFKIT/tools --me-file FILE --match-id ID --out DIR
Needs pyarrow and numpy. FILE holds the account UUID of "me"; it is never printed or written.
"""
import argparse, bisect, collections, csv, json, math, os, subprocess, sys, tempfile

MAPS = dict(Ascent='Ascent', Bonsai='Split', Canyon='Fracture', Duality='Bind', Foxtrot='Breeze', Infinity='Abyss', Jam='Lotus',
            Juliett='Sunset', Pitt='Pearl', Port='Icebox', Triad='Haven', Rook='Corrode')
SHOT_GROUP = '/Script/ShooterGame.ReplayEffectComponent_ClassNetCache'
SHOT_RPC = 'ReplayPlayContinuousEffectAtLocation.'
OTHERS_STEP_MS = 30


def num(v, n=1):
    return None if v is None else round(v, n) + 0.0


def vec(s):
    return [float(x) for x in s.replace('rot', '').strip('()').split(',')] if isinstance(s, str) and s else [None] * 3


def main():
    ap = argparse.ArgumentParser()
    for a in ('export', 'tools', 'me-file', 'match-id', 'out'):
        ap.add_argument('--' + a, required=True)
    a = ap.parse_args()
    sys.path.insert(0, a.tools)
    import pyarrow.parquet as pq
    from equippable_table import EQUIPPABLE_BY_PATH

    E, os_env = a.export, dict(os.environ)
    me = open(a.me_file).read().strip().lower()
    M = json.load(open(f'{E}/manifest.json'))
    players = M['players']
    ids = [p['subject'].lower() for p in players]
    if me not in ids:
        sys.exit('SKIP: the given player is not in this match')
    others = sorted((p for p in players if p['subject'].lower() != me), key=lambda p: p['actor_net_guid'])
    label = {p['subject']: f'p{i + 1}' for i, p in enumerate(others)}
    label.update({p['subject']: 'me' for p in players if p['subject'].lower() == me})
    state = {p['actor_net_guid']: label[p['subject']] for p in players}
    pawn = {g: label[p['subject']] for p in players for g in p['character_net_guids']}

    tmp = tempfile.mkdtemp()
    for tool, name in (('extract_damage_events', 'damage'), ('extract_rounds', 'rounds')):
        r = subprocess.run([sys.executable, f'{a.tools}/{tool}.py', '--export', E, '--out', f'{tmp}/{name}.parquet'], capture_output=True, text=True, env=os_env)
        if r.returncode:
            sys.exit(f'FAILED {tool}: {r.stderr.strip()[-300:]}')
    rounds = pq.read_table(f'{tmp}/rounds.parquet').to_pylist()
    damage = pq.read_table(f'{tmp}/damage.parquet').to_pylist()
    starts = [r['reset_ms'] for r in rounds]
    rnd = lambda t: bisect.bisect_right(starts, t)

    cls = {}
    for r in pq.read_table(f'{E}/actors.parquet', columns=['actor_net_guid', 'class_path']).to_pylist():
        cls.setdefault(r['actor_net_guid'], r['class_path'])

    def weapon(g):
        c = cls.get(g)
        if not c:
            return None
        e = EQUIPPABLE_BY_PATH.get(c)
        n = e.get('name') if isinstance(e, dict) else e[0] if isinstance(e, (tuple, list)) else getattr(e, 'name', e)
        return n if isinstance(n, str) else c.split('.')[-1]

    os.makedirs(a.out, exist_ok=True)
    count = {}

    def write(name, head, rows):
        n = 0
        with open(f'{a.out}/{name}', 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(head.split(','))
            for row in rows:
                w.writerow(row)
                n += 1
        count[name] = n

    # --- shots: one RPC call is a run of rows of one packet and object, a repeated parameter starts the next call
    tags = {f['handle']: f['name'] for g in M['net_field_export_groups'] if g['path'] == 'NetworkGameplayTagNodeIndex' for f in g['fields']}
    outer = {r['net_guid']: r['outer_net_guid'] for r in pq.read_table(f'{E}/net_guids.parquet', columns=['net_guid', 'outer_net_guid']).to_pylist()}
    arr = lambda s: {tags.get(x['tag']): x['value'] for x in json.loads(s or '[]')}
    lost = collections.Counter()

    def calls():
        cur = None
        for r in pq.read_table(f'{E}/fields.parquet', filters=[('group_path', '==', SHOT_GROUP)]).to_pylist():
            n = r['field_name'] or ''
            if not n.startswith(SHOT_RPC):
                if cur: yield cur
                cur = None
                continue
            k, q = (r['packet_id'], r['actor_net_guid'], r['object_net_guid'], r['channel_index']), n.split('.')[1]
            if cur is None or cur[0] != k or q in cur[1]:
                if cur: yield cur
                cur = (k, {}, r['time_ms'])
            cur[1][q] = next((r[x] for x in ('value_str', 'value_f64', 'value_i64', 'value_bool') if r[x] is not None), None)
        if cur: yield cur

    shots = []
    for _, p, t in calls():
        v = arr(p.get('VectorValues'))
        if 'FiringState.AttackVector.1' not in v:
            continue
        f, o = arr(p.get('FloatValues')), arr(p.get('ObjectValues'))
        g, hop = o.get('FiringState.FiringState'), 0
        while g and hop < 5 and not weapon(g):
            g, hop = outer.get(g), hop + 1
        who = state.get(o.get('FiringState.FiringPlayerState'))
        lost['shots without a player'] += who is None
        lost['shots without a weapon'] += weapon(g) is None
        for i in range(1, 16):
            d = v.get(f'FiringState.AttackVector.{i}')
            if d:
                shots.append([t, rnd(t), who, weapon(g), i, *[num(c) for c in vec(p.get('248'))], *[round(d[c], 6) for c in 'xyz'], *[num(c, 3) for c in vec(p.get('249'))],
                              f.get('FiringState.AmmoRemaining'), f.get('FiringState.BurstShotNumber'), f.get('FiringState.RandomSeed'), f.get('FiringState.YawSwitch')])
    write('shots.csv', 'time_ms,round,player,weapon,pellet,start_x,start_y,start_z,dir_x,dir_y,dir_z,rot_pitch,rot_yaw,rot_roll,ammo_left,burst_shot,random_seed,yaw_switch', shots)

    # --- damage to players
    hits = [d for d in damage if d['victim_subject'] in label]
    P1, P5 = ('origin_x', 'origin_y', 'origin_z', 'impact_x', 'impact_y', 'impact_z'), ('direction_x', 'direction_y', 'direction_z')
    write('damage.csv', 'time_ms,round,attacker,victim,weapon,bone,regional_damage,damage,killed,wallbang,zoomed,origin_x,origin_y,origin_z,impact_x,impact_y,impact_z,dir_x,dir_y,dir_z',
          ([d['time_ms'], rnd(d['time_ms']), label.get(d['damager_subject']), label[d['victim_subject']], d['weapon_name'] or (d['weapon_class_path'] or '').split('.')[-1], d['bone'],
            d['regional_damage'], num(d['damage_dealt'], 2), d['killed'], d['wallbang'], d['is_zoomed'], *[num(d[x]) for x in P1], *[num(d[x], 5) for x in P5]] for d in hits))

    crouch = pq.read_table(f'{E}/fields.parquet', columns=['time_ms', 'actor_net_guid', 'value_bool'], filters=[('field_name', '==', 'bCrouchHeld')]).to_pylist()
    write('crouch.csv', 'time_ms,round,player,crouch_held', ([r['time_ms'], rnd(r['time_ms']), pawn[r['actor_net_guid']], int(r['value_bool'])] for r in crouch if r['actor_net_guid'] in pawn and r['value_bool'] is not None))

    # --- movement, streamed
    cols = ['time_ms', 'character_net_guid', 'pos_x', 'pos_y', 'pos_z', 'yaw', 'pitch', 'vel_x', 'vel_y', 'vel_z']
    half, last = M['duration_ms'] / 2, {}
    fs = {n: open(f'{a.out}/{n}', 'w', newline='') for n in ('move_me.csv', 'move_others_1.csv', 'move_others_2.csv')}
    ws = {n: csv.writer(f) for n, f in fs.items()}
    for n, w in ws.items():
        w.writerow('time_ms,round,x,y,z,yaw,pitch,vx,vy,vz'.split(',') if n == 'move_me.csv' else 'time_ms,round,player,x,y,z,yaw,pitch'.split(','))
        count[n] = 0
    for b in pq.ParquetFile(f'{E}/movement.parquet').iter_batches(50000, columns=cols):
        for t, g, x, y, z, yw, pt, vx, vy, vz in zip(*(b.column(c).to_pylist() for c in cols)):
            q = pawn.get(g)
            if q == 'me':
                n, row = 'move_me.csv', [t, rnd(t), num(x), num(y), num(z), round(yw, 3), round(pt, 3), round(vx), round(vy), round(vz)]
            elif q and t - last.get(q, -OTHERS_STEP_MS) >= OTHERS_STEP_MS:
                last[q] = t
                n, row = 'move_others_1.csv' if t < half else 'move_others_2.csv', [t, rnd(t), q, round(x), round(y), round(z), round(yw, 1), round(pt, 1)]
            else:
                continue
            ws[n].writerow(row)
            count[n] += 1
    for f in fs.values():
        f.close()

    # --- teams from kills, rounds, info
    kills = [(label.get(d['damager_subject']), label[d['victim_subject']]) for d in hits if d['killed']]
    team = {'me': 'A'}
    for _ in range(9):
        for k, v in kills:
            for p, q in ((k, v), (v, k)):
                if k and k != v and p in team and q not in team:
                    team[q] = 'B' if team[p] == 'A' else 'A'
    json.dump([{k: v for k, v in r.items() if 'guid' not in k and k != 'ceremony'} for r in rounds], open(f'{a.out}/rounds.json', 'w'), default=str)
    level = M['level_names_and_times'][0]['name'].split('/')[-1]
    q = M['quality']
    json.dump(dict(match_id=a.match_id, build=M['replay_build'], map=MAPS.get(level, level), duration_ms=M['duration_ms'], rounds=len(rounds),
                   players={label[p['subject']]: (cls.get(p['character_net_guid']) or '').split('/')[-1].split('.')[0].replace('_PC', '') for p in players}, teams=team,
                   me_kills=sum(k == 'me' and v != 'me' for k, v in kills), me_deaths=sum(v == 'me' for _, v in kills),
                   shots=sum(s[4] == 1 for s in shots), shots_me=sum(s[4] == 1 and s[2] == 'me' for s in shots), rows=count,
                   content_blocks=M['counts']['content_blocks'], content_blocks_lost=q['content_blocks_lost'], malformed_packets=q['net']['malformed_packets'], lost=dict(lost),
                   same_team_kills=sum(bool(k) and k != v and team.get(k) == team.get(v) for k, v in kills), units='cm, degrees; pitch 0..360, up is small positive', others_step_ms=OTHERS_STEP_MS),
              open(f'{a.out}/info.json', 'w'), indent=1)
    # --- privacy check: no account id may reach the output
    bad = [f for f in os.listdir(a.out) for line in open(f'{a.out}/{f}') if any(i in line.lower() or i.replace('-', '') in line.lower() for i in ids)]
    if bad:
        sys.exit(f'FAILED: account ids in {sorted(set(bad))}')
    print('ok', json.dumps({k: v for k, v in json.load(open(f'{a.out}/info.json')).items() if k in ('map', 'me_kills', 'me_deaths', 'shots', 'shots_me', 'content_blocks_lost', 'same_team_kills', 'lost')}))


if __name__ == '__main__':
    main()
