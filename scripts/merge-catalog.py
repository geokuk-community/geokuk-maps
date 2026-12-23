#!/usr/bin/env python3
"""Merges a new layers.json into an existing one (layers are replaced by id).
A layer built in parts carries "_parts": {"total", "have"}; parts of the same layer are combined into one layer with several files
until all parts are present. When only some parts are built, the others are taken over from the complete layer of the existing
catalogue, if it has the same parts with the same cuts. The themes ("themes", scripts/theme-catalog.py) are kept and replaced by id as well. Usage: merge-catalog.py existing.json new.json output.json"""
import json, re, sys


def union(a, b):
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


def combine(old, new):
    paths = {f['path'] for f in new['files']}
    merged = dict(new)
    merged['files'] = sorted([f for f in old['files'] if f['path'] not in paths] + new['files'], key=lambda f: f['path'])
    merged['size'] = sum(f['size'] for f in merged['files'])
    merged['coverage'] = dict(new['coverage'], bbox=union(old['coverage']['bbox'], new['coverage']['bbox']))
    have = sorted(set(old['_parts']['have']) | set(new['_parts']['have']))
    merged['_parts'] = {'total': new['_parts']['total'], 'have': have}
    if len(have) == merged['_parts']['total']:
        del merged['_parts']
    return merged


def part_number(f):
    m = re.search(r'\.([0-9]+)\.[^.]+$', f['path'])
    return int(m.group(1)) if m else None


def misfit(old, new):
    """Why the parts of new cannot replace those of the complete layer old, or None."""
    total = new['_parts']['total']
    by_number = {part_number(f): f for f in old['files']}
    if len(old['files']) != total or set(by_number) != set(range(1, total + 1)):
        return 'it does not consist of %d parts' % total
    south, west, north, east = whole = old['coverage']['bbox']
    for f in new['files']:
        box, previous = f.get('bbox'), by_number[part_number(f)].get('bbox')
        if box is None:
            return 'the bbox of the new part is not known'
        # Catalogues without the bbox of each part: the part must lie in the layer and reach across it.
        if box != previous if previous else union(whole, box) != whole or ([box[0], box[2]] != [south, north] and [box[1], box[3]] != [west, east]):
            return 'part %d was cut differently' % part_number(f)
    return None


def main():
    with open(sys.argv[1], encoding='utf-8') as f:
        old = json.load(f)
    with open(sys.argv[2], encoding='utf-8') as f:
        new = json.load(f)
    current = {x['id']: x for x in old.get('layers', [])}
    for layer in new['layers']:
        previous = current.get(layer['id'])
        if '_parts' in layer and previous and '_parts' in previous and previous['_parts']['total'] == layer['_parts']['total']:
            layer = combine(previous, layer)
        elif '_parts' in layer and previous and '_parts' not in previous:
            built, reason = layer['_parts'], misfit(previous, layer)
            if reason:
                print('%s: parts %s of %d do not fit the existing layer (%s); build all parts' % (layer['id'], built['have'], built['total'], reason))
            else:
                print('%s: parts %s of %d built, the others kept' % (layer['id'], built['have'], built['total']))
                everything = {'total': built['total'], 'have': list(range(1, built['total'] + 1))}
                layer = combine(dict(previous, _parts=everything), layer)
        current[layer['id']] = layer
    new['layers'] = sorted(current.values(), key=lambda x: x['id'])
    new['sources'] = list(dict.fromkeys(old.get('sources', []) + new.get('sources', [])))
    themes = {t['id']: t for t in old.get('themes', []) + new.get('themes', [])}
    if themes:
        new['themes'] = list(themes.values())
    with open(sys.argv[3], 'w', encoding='utf-8') as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
        f.write('\n')


if __name__ == '__main__':
    main()
