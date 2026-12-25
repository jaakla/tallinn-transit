"""Compare a rebuilt package's transfers with a committed one; fail on lost or grown walks.

Stops are matched by stop ID and only stops in both builds count, so timetable
changes are not reported as walking changes. The exit code is 1 when any transfer
was lost or grew, unless --accept names exactly the listed changes. The code covers
the changes themselves: any other change, from a later extract or timetable, needs
a new review.
"""
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
GROWN_METRES, GROWN_PERCENT = 100, 50  # A transfer has grown only when both are exceeded.
FILES = {'network': 'data/derived/network.json', 'walk': 'data/derived/walk-network.json',
         'validation': 'validation/latest-report.json'}


def load(ref=None):
    """Read the compared files from a Git commit, or from the working tree."""
    def text(path):
        if ref is None:
            return (ROOT / path).read_text()
        return subprocess.run(['git', 'show', f'{ref}:{path}'], cwd=ROOT, check=True, capture_output=True).stdout
    return {key: json.loads(text(path)) for key, path in FILES.items()}


def transfer_lengths(network):
    ids = [stop['id'] for stop in network['stops']]
    if len(set(ids)) != len(ids) or len(network['transfers']) != len(ids):
        raise ValueError('Network has duplicate stop IDs or an incomplete transfer table')
    return {(ids[i], ids[edge[0]]): edge[2] for i, edges in enumerate(network['transfers']) for edge in edges}


def compare(old, new):
    names = [{stop['id']: stop['name'] for stop in network['stops']} for network in (old, new)]
    common = names[0].keys() & names[1].keys()
    before, after = ({pair: metres for pair, metres in transfer_lengths(network).items() if common.issuperset(pair)}
                     for network in (old, new))

    def entry(pair, **metres):
        return {'from': pair[0], 'fromName': names[1][pair[0]], 'to': pair[1], 'toName': names[1][pair[1]], **metres}
    lost = [entry(pair, oldMetres=before[pair]) for pair in sorted(before.keys() - after.keys())]
    grown = [entry(pair, oldMetres=before[pair], newMetres=after[pair]) for pair in sorted(before.keys() & after.keys())
             if after[pair] - before[pair] > GROWN_METRES
             and (after[pair] - before[pair]) * 100 > before[pair] * GROWN_PERCENT]
    changes = [[e['from'], e['to'], e['oldMetres'], e.get('newMetres')] for e in lost + grown]
    code = hashlib.sha256(json.dumps(changes, separators=(',', ':')).encode()).hexdigest() if changes else None
    return {'stopsCompared': len(common), 'stopsOnlyInOld': len(names[0].keys() - common),
            'stopsOnlyInNew': len(names[1].keys() - common),
            'transfersOld': len(before), 'transfersNew': len(after), 'transfersAdded': len(after.keys() - before.keys()),
            'lost': lost, 'grown': grown, 'changesSha256': code}


def decide(report, accept=''):
    accept = accept.strip()
    if accept and not re.fullmatch('[0-9a-f]{64}', accept):
        raise ValueError('The accepted changes must be the full 64-character code from a report')
    if not report['changesSha256']:
        return 'passed'
    return 'accepted' if accept == report['changesSha256'] else 'failed'


def graph_counts(build):
    snapped = next((c.get('platforms_snapped') for c in build['validation']['checks'] if c['id'] == 'walking_network'), None)
    return {'vertices': len(build['walk']['vertices']), 'edges': len(build['walk']['edges']),
            'stops': len(build['network']['stops']), 'platformsSnapped': snapped,
            'transfers': sum(map(len, build['network']['transfers']))}


def markdown(report, accept=''):
    def cell(value):
        return html.escape(str(value)).replace('|', '&#124;').replace('\n', ' ')
    labels = {'passed': 'Läbis', 'accepted': 'Läbis, muudatused on inimese kinnitatud', 'failed': 'Peatatud'}
    old, new = report['graph']['old'], report['graph']['new']
    lines = ['## Tallinn liigub – ümberistumiste võrdlus', '', f'Tulemus: **{labels[report["status"]]}**', '',
             '| Näitaja | Enne | Pärast |', '|---|---|---|']
    for key, label in [('vertices', 'Võrgu tipud'), ('edges', 'Võrgu servad'), ('stops', 'Platvormid'),
                       ('platformsSnapped', 'Teedevõrguga ühendatud platvormid'), ('transfers', 'Ümberistumised')]:
        lines.append(f'| {label} | {old[key]} | {new[key]} |')
    lines += ['', f'Võrreldi {report["stopsCompared"]} platvormi, mis on mõlemas versioonis; ainult vanas '
              f'{report["stopsOnlyInOld"]}, ainult uues {report["stopsOnlyInNew"]}. Nende vahel lisandus '
              f'{report["transfersAdded"]} ümberistumist.', '',
              f'### Kadunud ümberistumised: {len(report["lost"])}', '']
    if report['lost']:
        lines += ['| Kust | Kuhu | Enne |', '|---|---|---|']
        lines += [f'| {cell(e["fromName"])} ({cell(e["from"])}) | {cell(e["toName"])} ({cell(e["to"])}) | {e["oldMetres"]} m |'
                  for e in report['lost']]
    lines += ['', f'### Pikenenud ümberistumised (üle {GROWN_METRES} m ja üle {GROWN_PERCENT} %): {len(report["grown"])}', '']
    if report['grown']:
        lines += ['| Kust | Kuhu | Enne | Pärast |', '|---|---|---|---|']
        lines += [f'| {cell(e["fromName"])} ({cell(e["from"])}) | {cell(e["toName"])} ({cell(e["to"])}) | {e["oldMetres"]} m | {e["newMetres"]} m |'
                  for e in report['grown']]
    if report['changesSha256']:
        lines += ['', f'Nende muudatuste kinnituskood: `{report["changesSha256"]}`']
    if report['status'] == 'failed' and not report['changesSha256']:
        lines += ['', 'Andmeid ei salvestatud. Sisestatud kinnituskood on vigane, kuid kinnitamist vajavaid muudatusi ei ole. '
                  'Käivita töövoog uuesti ja jäta väli `accept_changes` tühjaks.']
    elif report['status'] == 'failed':
        if accept.strip():
            lines += ['', 'Sisestatud kinnituskood ei vasta sellele loendile. Vaata muudatused uuesti üle.']
        lines += ['', 'Andmeid ei salvestatud. Kui muudatus on OSM-i viga, paranda see ja oota järgmist väljavõtet. '
                  'Kui kõik loetletud muudatused on õiged, käivita töövoog uuesti ja sisesta kinnituskood.']
    return '\n'.join(lines) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-ref', default='HEAD', help='Commit with the current transfers (default: HEAD)')
    parser.add_argument('--new-ref', help='Commit with the new transfers (default: the working tree)')
    parser.add_argument('--accept', default='', help='Code of the reviewed changes, from an earlier report')
    parser.add_argument('--output', type=Path, default=ROOT / 'test-results/walk-refresh', help='Report directory')
    args = parser.parse_args(argv)
    old, new = load(args.base_ref), load(args.new_ref)
    report = compare(old['network'], new['network'])
    report['graph'] = {'old': graph_counts(old), 'new': graph_counts(new)}
    # A malformed code still leaves a report: treat it as no acceptance.
    try:
        report['status'], problem = decide(report, args.accept), None
    except ValueError as error:
        report['status'], problem = 'failed', str(error)
    summary = markdown(report, args.accept)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'transfers.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    (args.output / 'summary.md').write_text(summary)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
            stream.write(summary)
    print(summary)
    if problem:
        print(problem)
    return 1 if report['status'] == 'failed' else 0


if __name__ == '__main__':
    raise SystemExit(main())
