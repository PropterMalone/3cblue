"""Rebuild static Rounds 1–3 from the public R1 CSV and a read-only results DB.

Only the historical public fields are exported: handles, decks and verdicts.
Usage: python3 scripts/build-early-round-archive.py R1.csv /path/to/results.db
"""

import argparse
import csv
from html import escape
import json
from pathlib import Path
import re
import sqlite3

DOCS = Path(__file__).resolve().parents[1] / 'docs' / 'rounds'
BLUESKY = 'https://bsky.app/profile/3cblue.bsky.social/post/'
GIST = 'https://gist.github.com/PropterMalone/8c4c73a81919940a16b6a49f5742f6f4'
RESULTS = {
    1: [('Final results on Bluesky', '3mgap2mhwjy2i')],
    2: [('Final standings on Bluesky', '3mglmlwynq72g'), ('Deck reveal', '3mgdsbnard32y')],
    3: [('Final announcement on Bluesky', '3mgrqix76a62y'), ('Deck reveal', '3mgnvmcbkrb26')],
}
COUNTS = {1: 39, 2: 29, 3: 20}
WINNERS = {1: (203, {'nickchk'}), 2: (141, {'rivertam', 'ryanstephens'}),
           3: (86, {'ryanstephens', 'proptermalone'})}
VERDICTS = {'player0_wins': 'W', 'player1_wins': 'L', 'draw': 'D'}
INVERT = str.maketrans('WLD', 'LWD')


def rounds_from_database(db, r):
    decks = {}
    for key, handle, *cards in db.execute('''
        SELECT s.player_did, p.handle, s.card1_name, s.card2_name, s.card3_name
        FROM submissions s JOIN players p ON p.did = s.player_did
        WHERE s.round_id = ?
    ''', (r,)):
        decks[key] = (handle, ' / '.join(cards))
    matrix = {(key, key): '-' for key in decks}
    for a, b, narrative in db.execute('''
        SELECT player0_did, player1_did, narrative FROM matchups WHERE round_id = ?
    ''', (r,)):
        if a == b or (a, b) in matrix or a not in decks or b not in decks:
            raise ValueError(f'Round {r}: duplicate or invalid pair')
        directions = json.loads(narrative)
        ab = ''.join(VERDICTS[directions[k]] for k in ('onPlayVerdict', 'onDrawVerdict'))
        matrix[a, b] = ab
        matrix[b, a] = ab[::-1].translate(INVERT)
    rows = []
    for a, (handle, deck) in decks.items():
        outcomes = ''.join(matrix[a, b] for b in decks)
        w, d, loss = [outcomes.count(v) for v in 'WDL']
        rows.append((a, handle, deck, 3*w+d, w, d, loss))
    rows.sort(key=lambda row: (-row[3], row[1].casefold()))
    return rows, matrix


def first_round(path):
    with path.open(newline='', encoding='utf-8-sig') as f:
        header, *data = [row for row in csv.reader(f) if row]
    assert header[:6] == ['Handle', 'Deck', 'Pts', 'W', 'D', 'L']
    assert header[6:] == [row[0] for row in data]
    rows = [(a, a, deck, int(pts), int(w), int(d), int(loss))
            for a, deck, pts, w, d, loss, *_ in data]
    matrix = {(row[0], b): cell for row in data
              for b, cell in zip(header[6:], row[6:], strict=True)}
    return rows, matrix


def render(r, rows, matrix):
    n = COUNTS[r]
    assert len(rows) == n and len(matrix) == n*n
    assert len({row[1].casefold() for row in rows}) == n
    assert all(re.fullmatch(r'[a-zA-Z0-9.-]{1,253}', row[1]) for row in rows)
    assert all(v == '-' if a == b else re.fullmatch('[WDL]{2}', v)
               for (a, b), v in matrix.items())
    points, winners = WINNERS[r]
    assert max(row[3] for row in rows) == points
    assert {row[1].removesuffix('.bsky.social') for row in rows if row[3] == points} == winners
    if r != 1:
        assert all(a == b or matrix[b, a] == v[::-1].translate(INVERT)
                   for (a, b), v in matrix.items())
    else:
        assert all(pts == 3*w+d and w+d+loss == 2*(n-1)
                   for _, _, _, pts, w, d, loss in rows)
    sources = [f'<a href="{BLUESKY}{post}">{label}</a>' for label, post in RESULTS[r]]
    if r == 1:
        sources.append(f'<a href="{GIST}">Original matchup CSV</a>')
    note = {1: 'Standings and matrix reproduced from the originally published CSV.',
            2: 'Reconstructed from retained results; the winning scores match the published final standings.',
            3: 'Reconstructed from retained results; the winning scores match the final announcement. Some scores differ from the earlier public update.'}[r]
    table = []
    place = 1
    for i, (_, handle, deck, points, w, d, loss) in enumerate(rows, 1):
        if i == 1 or points != rows[i-2][3]:
            place = i
        table.append(f'<tr><td>{place}</td><th scope="row">@{escape(handle)}</th><td>{points}</td><td>{w}</td><td>{d}</td><td>{loss}</td><td>{escape(deck)}</td></tr>')
    columns = ''.join(f'<th scope="col" title="@{escape(h)}">@{escape(h.removesuffix(".bsky.social"))}</th>' for _, h, *_ in rows)
    body = []
    for a, h, *_ in rows:
        cells = ''.join(f'<td class="{matrix[a,b]}">{matrix[a,b]}</td>' for b,*_ in rows)
        body.append(f'<tr><th scope="row">@{escape(h.removesuffix(".bsky.social"))}</th>{cells}</tr>')
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>3CBlue Dashboard — Round {r}</title><link rel="stylesheet" href="archive.css"></head><body>
<nav aria-label="3CBlue"><a href="../index.html">Latest dashboard</a> · <a href="index.html">Round archive</a> · <a href="../faq.html">FAQ &amp; Rules</a></nav>
<h1>Round {r}</h1><p>{n} players · {n*(n-1)//2} matchups</p><p>{note}</p>
<p>{' · '.join(sources)}</p><p><a href="#matrix">Jump to matchup matrix</a></p>
<h2>Standings and decks</h2><div class="table-scroll" tabindex="0" role="region" aria-label="Standings"><table><thead><tr><th>Rank</th><th>Player</th><th>Pts</th><th>W</th><th>D</th><th>L</th><th>Deck</th></tr></thead><tbody>
{chr(10).join(table)}
</tbody></table></div>
<h2 id="matrix">Matchup matrix</h2><p>Results are from the row player's perspective: first letter on the play, second on the draw. Scroll horizontally to see all opponents.</p>
<div class="table-scroll" tabindex="0" role="region" aria-label="Matchup matrix"><table class="matrix"><thead><tr><th>Player</th>{columns}</tr></thead><tbody>
{chr(10).join(body)}
</tbody></table></div></body></html>
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('round_one_csv', type=Path)
    parser.add_argument('database', type=Path)
    args = parser.parse_args()
    pages = {1: render(1, *first_round(args.round_one_csv))}
    with sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only = ON')
        db.execute('BEGIN')
        for r in (2, 3):
            pages[r] = render(r, *rounds_from_database(db, r))
    for r, text in pages.items():
        path = DOCS / f'round-{r}.html'
        path.write_text(text, encoding='utf-8')
        print(f'{path.name}: {COUNTS[r]} players, {COUNTS[r]*(COUNTS[r]-1)//2} matchups')


if __name__ == '__main__':
    main()
