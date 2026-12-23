"""Expansion of the input regions, parts of large regions, planet blocks and the data in mapping/ that belong together."""
import json, os, re, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import ROOT, ScriptTest, job, load, read_bytes, read_json, region_keys, workflow


class RegionListTest(ScriptTest):
    parts = read_json(os.path.join(ROOT, 'mapping', 'region-parts.json'))['parts']

    def test_all_gives_every_region_and_every_part(self):
        listed = self.ok('region-list.py', 'all').split()
        self.assertEqual(region_keys(), [x for x in listed if ':' not in x])
        for key, spec in self.parts.items():
            self.assertEqual(int(spec.split('/')[0]), len([x for x in listed if x.startswith(key + ':')]), key)
        self.assertLessEqual(len(listed), 256, 'a job matrix holds at most 256 jobs')

    def test_tourist_layer_has_no_parts(self):
        self.assertEqual(region_keys(), self.ok('region-list.py', '--types', 'tourist', 'all').split())

    def test_given_entries_are_kept_once(self):
        self.assertEqual(['europe/monaco', 'europe/norway:1/4'],
                         self.ok('region-list.py', 'europe/norway:1/4', 'europe/monaco', 'europe/monaco').split())

    def test_part_spec_of_a_region(self):
        self.assertEqual(self.parts['europe/norway'], self.ok('region-list.py', '--parts', 'europe/norway').strip())
        self.assertEqual('', self.ok('region-list.py', '--parts', 'europe/monaco').strip())
        self.fails('Invalid types', 'region-list.py', '--types', 'routes', 'all')


class RegionPartsTest(ScriptTest):
    def box(self, *args):
        return [float(x) for x in self.ok('region-parts.py', *args).split(',')]

    def test_parts_cover_the_region_without_overlap(self):
        for key, spec in RegionListTest.parts.items():
            with self.subTest(key):
                whole = self.ok('region-info.py', os.path.join(ROOT, 'mapping', 'poly', key + '.poly')).strip()
                total, _, axis = spec.partition('/')
                boxes = [self.box(whole, i, total, *([axis] if axis else [])) for i in range(1, int(total) + 1)]
                south, west, north, east = (float(x) for x in whole.split(','))
                along = 1 if all(b[0] == south and b[2] == north for b in boxes) else 0
                self.assertEqual([south, west][along], boxes[0][along])
                self.assertEqual([north, east][along], boxes[-1][along + 2])
                for a, b in zip(boxes, boxes[1:]):
                    self.assertEqual(a[along + 2], b[along], 'gap or overlap')
                    self.assertEqual(int(b[along]), b[along], 'a cut must be at a whole degree')
                for b in boxes:
                    self.assertEqual([south, west, north, east][1 - along], b[1 - along])
                    self.assertLess(b[along], b[along + 2])

    def test_axis_and_errors(self):
        with open(self.path('tiles.txt'), 'w') as f:
            f.write(''.join('Copernicus_DSM_COG_10_N%02d_00_E%03d_00_DEM\n' % (lat, lon) for lat in (50, 51) for lon in (10, 11, 12, 13)))
        env = {'COPERNICUS_TILE_LIST': self.path('tiles.txt')}
        self.assertEqual('50.0000,12.0000,52.0000,14.0000', self.ok('region-parts.py', '50,10,52,14', 2, 2, env=env).strip())
        self.assertEqual('51.0000,10.0000,52.0000,14.0000', self.ok('region-parts.py', '50,10,52,14', 2, 2, 'lat', env=env).strip())
        self.fails('Part 3 of 2 is not valid', 'region-parts.py', '50,10,52,14', 3, 2, env=env)
        self.fails('cannot be cut into 3 parts', 'region-parts.py', '50,10,52,14', 1, 3, 'lat', env=env)


class RegionInfoTest(ScriptTest):
    def test_bbox(self):
        with open(self.path('a.poly'), 'w') as f:
            f.write('a\n1\n   1.5E+01   4.9E+01\n   16.25   50.5\n   -2   48\nEND\nEND\n')
        self.assertEqual('48.0000,-2.0000,50.5000,16.2500', self.ok('region-info.py', 'a.poly').strip())
        with open(self.path('b.poly'), 'w') as f:
            f.write('b\nEND\n')
        self.fails('No coordinates', 'region-info.py', 'b.poly')

    def test_check_inputs(self):
        good = {'REGION': 'europe/germany/bayern', 'BBOX': '47.2,8.9,50.6,13.9', 'BASE': 'europe_germany_bayern', 'PARALLEL': '2'}
        self.ok('check-inputs.sh', env=good)
        for key, value, text in (('REGION', '../x', 'Invalid REGION'), ('REGION', 'a;b', 'Invalid REGION'), ('BBOX', '1,2,3', 'Invalid BBOX'),
                                 ('BBOX', '50,8,47,13', 'BBOX out of range'), ('BBOX', '47,8,95,13', 'BBOX out of range'),
                                 ('BASE', 'a/b', 'Invalid BASE'), ('PARALLEL', '0', 'Invalid PARALLEL')):
            with self.subTest(value):
                self.fails(text, 'check-inputs.sh', env=dict(good, **{key: value}))


class OsmBlocksTest(ScriptTest):
    def test_every_region_has_a_block(self):
        self.assertTrue(self.ok('osm-blocks.py', 'check').startswith('%d regions: ' % len(region_keys())))

    def test_slices_hold_every_region_once(self):
        include = json.loads(self.ok('osm-blocks.py', 'slices', *region_keys()))['include']
        self.assertEqual(region_keys(), sorted(k for s in include for k in s['regions'].split()))
        self.assertEqual(len(include), len({s['slice'] for s in include}))
        blocks = load('osm-blocks')
        self.assertLessEqual(max(len(s['regions'].split()) for s in include), blocks.SLICE_SIZE)
        needed = {s['block'] for s in include}
        streams = json.loads(self.ok('osm-blocks.py', 'streams', *region_keys()))['include']
        self.assertEqual(needed, {b for s in streams for b in s['blocks'].split()})

    def test_only_the_needed_stream_is_read(self):
        block = self.ok('osm-blocks.py', 'block', 'europe/monaco').strip()
        streams = json.loads(self.ok('osm-blocks.py', 'streams', 'europe/monaco'))['include']
        self.assertEqual([block], [s['blocks'] for s in streams])
        self.assertEqual([block + '.osm.pbf'], [e['output'] for e in json.loads(self.ok('osm-blocks.py', 'config', block))['extracts']])
        self.fails('Unknown block', 'osm-blocks.py', 'config', 'atlantis')
        self.fails('Invalid key', 'osm-blocks.py', 'block', '../monaco')

    def test_the_workflow_uploads_a_whole_slice_and_stream(self):
        blocks, text = load('osm-blocks'), workflow('layers.yml')
        self.assertEqual(blocks.SLICE_SIZE, len(re.findall(r'name: osm-\$\{\{ steps\.split\.outputs\.r\d+ \}\}', job(text, 'split'))))
        self.assertEqual(blocks.MAX_BLOCKS, len(re.findall(r'name: osm-block-\$\{\{ steps\.blocks\.outputs\.b\d+ \}\}', job(text, 'planet'))))


class MappingTest(ScriptTest):
    def test_tourist_mapping_is_generated_from_its_sources(self):
        self.ok('gen-tourist-mapping.py', self.path('tourist.xml'))
        self.assertEqual(read_bytes(os.path.join(ROOT, 'mapping', 'tourist.xml')).decode(), read_bytes(self.path('tourist.xml')).decode(),
                         'run scripts/gen-tourist-mapping.py')

    def test_filter_selects_the_rendered_features(self):
        with open(self.path('f.xml'), 'w') as f:
            f.write('<tag-mapping xmlns="http://mapsforge.org/tag-mapping"><pois><osm-tag key="natural" value="peak"/>'
                    '<osm-tag key="natural" value="rock" equivalent-values="stone,rock"/><osm-tag key="ele" value="%f" renderable="false"/></pois>'
                    '<ways><osm-tag key="natural" value="cliff"/></ways></tag-mapping>')
        self.assertEqual(['n/natural=peak,rock,stone', 'wa/natural=cliff'], self.ok('tourist-filter.py', 'f.xml').split())
        self.assertTrue(self.ok('tourist-filter.py').strip())

    def test_dem_manifest_names_known_regions(self):
        manifest = read_json(os.path.join(ROOT, 'mapping', 'dem-manifest.json'))['regions']
        self.assertEqual([], sorted(set(manifest) - set(region_keys())))


if __name__ == '__main__':
    unittest.main()
