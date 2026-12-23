"""layers.json from the built files to the checks before publishing: write-meta.py, build-catalog.py, merge-catalog.py, omit-large.py,
finalize-check.py and dem-source.py. The themes and the rules of GeoKuk for the catalogue are tested in tests/themes/run.sh."""
import copy, hashlib, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import ROOT, THEMES, ScriptTest, map_file, read_bytes, read_json, write_bytes, write_json


class BuildCatalogTest(ScriptTest):
    def test_layers_describe_the_files(self):
        catalog = self.region(self.path('monaco'), 'europe/monaco', 'layers-2026-12', ('tourist', 'contours', 'dem'))
        self.assertEqual(1, catalog['version'])
        self.assertEqual(['contours/europe/monaco', 'dem/europe/monaco', 'tourist/europe/monaco'], [x['id'] for x in catalog['layers']])
        for layer in catalog['layers']:
            f, = layer['files']
            data = read_bytes(self.path('monaco', f['name']))
            self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (f['size'], f['sha256']))
            self.assertEqual('layers-2026-12/' + f['name'], f['url'])
            self.assertEqual('europe/monaco.%s.%s' % (layer['type'], f['name'].rsplit('.', 1)[1]), f['path'])
            self.assertEqual('layers-2026-12/europe_monaco.poly', layer['coverage']['poly'])
            self.assertTrue(layer['attribution'] and layer['license'] and layer['licenseText'])
            self.assertNotIn('_parts', layer)
        sums = read_bytes(self.path('monaco', 'SHA256SUMS')).decode().split('\n')[:-1]
        self.assertEqual({'%s  %s' % (x['files'][0]['sha256'], x['files'][0]['name']) for x in catalog['layers']}, set(sums))

    def test_the_built_catalogue_keeps_the_rules_of_geokuk(self):
        catalog = self.region(self.path('monaco'), 'europe/monaco', 'layers-2026-12', ('tourist', 'contours', 'dem'))
        # The theme is added on publishing; only its absence may be reported.
        write_json(self.path('layers.json'), catalog)
        message = self.fails('theme/geokuk: theme with the file GeoKuk-tema.zip missing', 'finalize-check.py', 'compat', 'layers.json')
        self.assertIn('2 problem(s)', message)

    def test_a_layer_of_the_existing_catalogue_is_replaced(self):
        old = read_json(os.path.join(THEMES, 'layers.json'))
        old['themes'] = [{'id': 'theme/geokuk'}]
        write_json(self.path('old.json'), old)
        self.region(self.path('m'), 'europe/monaco', 'layers-2026-12')
        self.ok('build-catalog.py', self.path('m'), 'europe/monaco', 'Monaco', '43,7,44,8', 'layers-2026-12/', env={'EXISTING_CATALOG': self.path('old.json')})
        new = {x['id']: x for x in read_json(self.path('m', 'layers.json'))['layers']}
        self.assertEqual({x['id'] for x in old['layers']}, set(new))
        self.assertEqual([x for x in old['layers'] if x['id'] != 'tourist/europe/monaco'], [new[x['id']] for x in old['layers'] if x['id'] != 'tourist/europe/monaco'])
        self.assertTrue(new['tourist/europe/monaco']['files'][0]['url'].startswith('layers-2026-12/'))
        self.assertEqual(old['themes'], read_json(self.path('m', 'layers.json'))['themes'])


class MergeCatalogTest(ScriptTest):
    def merge(self, old, new):
        write_json(self.path('old.json'), old)
        write_json(self.path('new.json'), new)
        self.ok('merge-catalog.py', 'old.json', 'new.json', 'merged.json')
        return read_json(self.path('merged.json'))

    def part(self, i, total=2, tag='layers-2026-12', content=b''):
        return self.region(self.path('part%d' % i), 'europe/norway', tag, ('contours',), i, total, content)

    def test_parts_become_one_layer(self):
        first, second = self.part(1), self.part(2)
        first['layers'][0]['coverage']['bbox'] = [57, 4, 64, 31]
        second['layers'][0]['coverage']['bbox'] = [64, 5, 72, 32]
        for a, b in ((first, second), (second, first)):
            layer, = self.merge(a, b)['layers']
            self.assertEqual(['europe/norway.contours.1.map', 'europe/norway.contours.2.map'], [f['path'] for f in layer['files']])
            self.assertEqual(sum(f['size'] for f in layer['files']), layer['size'])
            self.assertEqual([57, 4, 72, 32], layer['coverage']['bbox'])
            self.assertNotIn('_parts', layer, 'the layer is complete')

    def test_a_part_built_again_replaces_itself(self):
        merged = self.merge(self.part(1, 3), self.part(1, 3, content=b'again'))
        layer, = merged['layers']
        self.assertEqual([1], layer['_parts']['have'])
        self.assertEqual(1, len(layer['files']))
        self.assertEqual(hashlib.sha256(read_bytes(self.path('part1', 'europe_norway.contours.1.map'))).hexdigest(), layer['files'][0]['sha256'])

    def test_parts_of_another_division_are_not_mixed(self):
        layer, = self.merge(self.part(1, 3), self.part(2, 2))['layers']
        self.assertEqual({'total': 2, 'have': [2]}, layer['_parts'])
        self.assertEqual(1, len(layer['files']))

    def complete(self, tag='layers-2026-11', boxes=((57, 4, 64, 31), (64, 4, 72, 31)), known=True):
        """The complete contours layer of Norway in two parts."""
        parts = [self.part(i, tag=tag, content=tag.encode()) for i in (1, 2)]
        for p, box in zip(parts, boxes):
            self.cut(p, box, known)
        return self.merge(*parts)

    def cut(self, catalog, box, known=True):
        layer, = catalog['layers']
        layer['coverage']['bbox'] = list(box)
        layer['files'][0]['bbox'] = list(box)
        if not known:
            del layer['files'][0]['bbox']
        return catalog

    def test_one_part_built_alone_keeps_the_others(self):
        for known in (True, False):
            with self.subTest(bbox_of_the_old_parts=known):
                old = self.complete(known=known)
                self.assertNotIn('_parts', old['layers'][0])
                layer, = self.merge(old, self.cut(self.part(2), (64, 4, 72, 31)))['layers']
                self.assertNotIn('_parts', layer)
                self.assertEqual(['layers-2026-11/europe_norway.contours.1.map', 'layers-2026-12/europe_norway.contours.2.map'], [f['url'] for f in layer['files']])
                self.assertEqual(old['layers'][0]['files'][0], layer['files'][0])
                self.assertEqual(sum(f['size'] for f in layer['files']), layer['size'])
                self.assertEqual([57, 4, 72, 31], layer['coverage']['bbox'])
                self.assertIn('contours/europe/norway has parts from several releases: layers-2026-11 europe_norway.contours.1.map; layers-2026-12',
                              self.ok('omit-large.py', 'merged.json'))

    def test_a_part_that_does_not_fit_is_not_mixed_in(self):
        for known, box in ((True, (65, 4, 72, 31)), (False, (64, 4, 73, 31)), (False, (64, 5, 72, 31))):
            with self.subTest(bbox_of_the_old_parts=known, box=box):
                layer, = self.merge(self.complete(known=known), self.cut(self.part(2), box))['layers']
                self.assertEqual({'total': 2, 'have': [2]}, layer['_parts'])
        for total in (3, 1):
            layer, = self.merge(self.complete(), self.cut(self.part(1, total), (57, 4, 64, 31)))['layers']
            self.assertEqual({'total': total, 'have': [1]}, layer['_parts'], 'another division')

    def test_an_incomplete_layer_is_omitted(self):
        monaco = self.region(self.path('monaco'), 'europe/monaco', 'layers-2026-12')
        merged = self.merge(monaco, self.part(1))
        out = self.ok('omit-large.py', 'merged.json')
        self.assertIn('::warning::omitted: contours/europe/norway (parts [1] of 2 only)', out)
        self.assertEqual(['tourist/europe/monaco'], [x['id'] for x in read_json(self.path('merged.json'))['layers']])
        self.assertEqual(['contours/europe/norway', 'tourist/europe/monaco'], [x['id'] for x in merged['layers']])

    def test_sources_are_kept_once(self):
        old, new = {'sources': ['https://a/', 'https://b/'], 'layers': []}, {'version': 1, 'sources': ['https://b/', 'https://c/'], 'layers': []}
        self.assertEqual(['https://a/', 'https://b/', 'https://c/'], self.merge(old, new)['sources'])


class FinalizeCheckTest(ScriptTest):
    def releases(self, *items):
        write_json(self.path('releases.json'), [{'id': i, 'tag_name': tag, 'draft': draft} for i, (tag, draft) in enumerate(items, 1)])
        return self.path('releases.json')

    def test_release_takes_the_only_draft(self):
        path = self.releases(('layers-2026-12', True), ('layers-2026-11', False), ('v1', True))
        self.assertEqual('1 layers-2026-12', self.ok('finalize-check.py', 'release', path, '').strip())
        self.fails('found 0', 'finalize-check.py', 'release', path, 'layers-2026-11')

    def test_release_needs_the_tag_when_there_are_more_drafts(self):
        path = self.releases(('layers-2026-12', True), ('layers-2026-12b', True))
        self.fails('found 2 (set TAG)', 'finalize-check.py', 'release', path)
        code, out, err = self.run_script('finalize-check.py', 'release', path, 'layers-2026-12b')
        self.assertEqual((0, '2 layers-2026-12b\n'), (code, out))
        self.assertIn('::warning::Another draft release exists: layers-2026-12 ', err)

    def test_release_never_goes_back(self):
        path = self.releases(('layers-2026-12', True), ('layers-2026-12b', False))
        self.fails('Published release layers-2026-12b is not older', 'finalize-check.py', 'release', path)

    def catalog(self):
        """layers.json with Monaco in this release (tourist) and in an older one (dem, contours); the assets of both."""
        new = self.region(self.path('new'), 'europe/monaco', 'layers-2026-12')
        old = self.region(self.path('old'), 'europe/monaco', 'layers-2026-11', ('dem', 'contours'))
        new['layers'] += old['layers']
        assets = {}
        for layer in new['layers']:
            tag = layer['files'][0]['url'].split('/')[0]
            for name in (layer['files'][0]['name'], 'europe_monaco.poly'):
                data = read_bytes(self.path({'layers-2026-12': 'new', 'layers-2026-11': 'old'}[tag], name))
                assets.setdefault(tag, {})[name] = {'id': len(name), 'name': name, 'state': 'uploaded', 'size': len(data),
                                                    'digest': 'sha256:' + hashlib.sha256(data).hexdigest()}
        return new, assets

    def write_state(self, catalog, assets, published=True):
        write_json(self.path('layers.json'), catalog)
        for tag, items in assets.items():
            write_json(self.path(tag + '.assets.json'), list(items.values()))
        self.releases(('layers-2026-12', True), ('layers-2026-11', not published))

    def test_files_in_older_releases(self):
        catalog, assets = self.catalog()
        self.write_state(catalog, assets)
        self.assertEqual('layers-2026-11', self.ok('finalize-check.py', 'other-tags', 'layers.json', 'layers-2026-12').strip())
        args = ('verify-other', 'layers.json', 'layers-2026-12', self.work)
        self.assertIn('files in older releases: layers-2026-11 4', self.ok('finalize-check.py', *args))
        name = 'europe_monaco.dem.zip'
        for change, text in ((dict(size=1), 'has 1 bytes'), (dict(digest='sha256:' + '0' * 64), 'catalog says sha256:'),
                             (dict(digest=None), 'has no digest'), (dict(state='starter'), 'asset layers-2026-11/%s missing' % name)):
            with self.subTest(change):
                changed = copy.deepcopy(assets)
                changed['layers-2026-11'][name].update(change)
                self.write_state(catalog, changed)
                self.fails(text, 'finalize-check.py', *args)
        self.write_state(catalog, assets, published=False)
        self.fails('release layers-2026-11 is not published', 'finalize-check.py', *args)

    def test_files_in_this_release(self):
        catalog, assets = self.catalog()
        name = 'europe_monaco.tourist.map'
        args = ('verify', 'layers.json', 'layers-2026-12.assets.json', 'layers-2026-12')
        for change, text in ((dict(size=1), 'asset %s has 1 bytes' % name), (dict(digest='sha256:' + '0' * 64), 'asset %s has sha256:000' % name),
                             (dict(digest=None), 'asset %s has no digest' % name), (dict(state='starter'), 'asset %s missing' % name)):
            with self.subTest(change):
                changed = copy.deepcopy(assets)
                changed['layers-2026-12'][name].update(change)
                self.write_state(catalog, changed)
                self.fails('tourist/europe/monaco: ' + text, 'finalize-check.py', *args)
        self.write_state(catalog, assets)
        self.assertNotIn(name, self.fails('LICENSES.txt missing', 'finalize-check.py', *args))

    def test_layers_json_points_to_releases_of_layers_only(self):
        catalog, assets = self.catalog()
        catalog['layers'][1]['files'][0]['url'] = 'v1/europe_monaco.dem.zip'
        self.write_state(catalog, assets)
        self.fails('layers.json points to v1', 'finalize-check.py', 'other-tags', 'layers.json', 'layers-2026-12')

    def test_map_assets_lists_the_maps_with_tags(self):
        catalog, assets = self.catalog()
        self.write_state(catalog, assets)
        args = ('map-assets', 'layers.json', 'layers-2026-12', self.work)
        self.assertEqual({'layers-2026-12 %d europe_monaco.tourist.map' % len('europe_monaco.tourist.map'),
                          'layers-2026-11 %d europe_monaco.contours.map' % len('europe_monaco.contours.map')},
                         set(self.ok('finalize-check.py', *args).split('\n')[:-1]))
        catalog['layers'][0]['files'][0]['url'] = 'layers-2026-12/../x.map'
        self.write_state(catalog, assets)
        self.fails('unexpected file url', 'finalize-check.py', *args)


    def test_parts_from_an_older_release(self):
        def layer(*tags):
            return {'id': 'dem/europe/norway', 'files': [{'url': '%s/n.%d.zip' % (t, i)} for i, t in enumerate(tags, 1)]}
        args = ('finalize-check.py', 'parts', 'layers.json', 'layers-2026-12')
        write_json(self.path('layers.json'), {'layers': [layer('layers-2026-12', 'layers-2026-11')]})
        self.assertIn('dem/europe/norway: parts not built for layers-2026-12: layers-2026-11/n.2.zip', self.fails('was not published', *args))
        self.assertIn('::warning::dem/europe/norway', self.ok(*args, 'warn'))
        write_bytes(self.path('partial.txt'), b'# test\ndem/europe/norway\n')
        self.assertEqual('', self.ok(*args, env={'PARTIAL_LAYERS': self.path('partial.txt')}))
        for complete in (('layers-2026-12', 'layers-2026-12'), ('layers-2026-10', 'layers-2026-11')):  # built now; kept from the last release as it was
            write_json(self.path('layers.json'), {'layers': [layer(*complete)]})
            self.assertEqual('', self.ok(*args))


class MapTagsTest(ScriptTest):
    def test_tags_of_the_header(self):
        tags = ['poi natural=peak', 'poi name=Říp', 'way contour_ext=elevation_medium']
        write_bytes(self.path('a.map'), map_file(tags, b'\xff' * 100))
        self.assertEqual(tags, self.ok('map-tags.py', 'a.map').split('\n')[:-1])
        write_bytes(self.path('b.map'), b'PK\x03\x04' + b'\x00' * 100)
        self.fails('Not a mapsforge map file', 'map-tags.py', 'b.map')


class DemSourceTest(ScriptTest):
    def setUp(self):
        super().setUp()
        self.manifest = self.path('manifest.json')
        self.env = {'DEM_MANIFEST': self.manifest, 'CUZK_ATOM': self.path('atom.xml')}
        self.atom('2025-01-01')
        write_json(self.manifest, {'regions': {}})
        write_json(self.path('layers.json'), read_json(os.path.join(THEMES, 'layers.json')))

    def atom(self, updated):
        with open(self.path('atom.xml'), 'w') as f:
            f.write('<feed><entry><id>CUZK_DMR4G-SJTSK_PRAH00.xml</id><updated>%s</updated>'
                    '<georss:polygon>50.0 14.4 50.0 14.5 50.1 14.5 50.1 14.4 50.0 14.4</georss:polygon></entry></feed>' % updated)

    def test_a_region_is_kept_until_its_sources_change(self):
        for key in ('europe/monaco', 'europe/czech-republic'):
            self.assertIn('not in mapping/dem-manifest.json', self.fails('are built', 'dem-source.py', 'reuse', key, env=self.env))
        self.ok('dem-source.py', 'update', 'layers.json', env=self.env)
        for key in ('europe/monaco', 'europe/czech-republic'):
            self.assertIn('keeping dem from layers-2026-10e and contours from layers-2026-10e', self.ok('dem-source.py', 'reuse', key, env=self.env))
        self.atom('2026-12-01')
        self.fails('cuzk changed since layers-2026-10e', 'dem-source.py', 'reuse', 'europe/czech-republic', env=self.env)
        self.ok('dem-source.py', 'reuse', 'europe/monaco', env=self.env)
        manifest = read_json(self.manifest)
        manifest['regions']['europe/monaco']['fingerprint']['poly'] = '0' * 64
        write_json(self.manifest, manifest)
        self.fails('poly changed since', 'dem-source.py', 'reuse', 'europe/monaco', env=self.env)

    def test_an_unavailable_source_means_building(self):
        self.ok('dem-source.py', 'update', 'layers.json', env=self.env)
        os.remove(self.path('atom.xml'))
        self.fails('fingerprint not available', 'dem-source.py', 'reuse', 'europe/czech-republic', env=self.env)
        self.assertIn('::warning::europe/czech-republic', self.ok('dem-source.py', 'update', 'layers.json', env=self.env))
        self.assertNotIn('cuzk', read_json(self.manifest)['regions']['europe/czech-republic']['fingerprint'])
        self.atom('2025-01-01')
        self.fails('no recorded fingerprint of cuzk', 'dem-source.py', 'reuse', 'europe/czech-republic', env=self.env)

    def test_check_compares_the_releases(self):
        self.ok('dem-source.py', 'update', 'layers.json', env=self.env)
        self.ok('dem-source.py', 'check', 'layers.json', env=self.env)
        catalog = read_json(self.path('layers.json'))
        dem = next(x for x in catalog['layers'] if x['id'] == 'dem/europe/monaco')
        dem['files'][0]['url'] = 'layers-2026-12/europe_monaco.dem.zip'
        write_json(self.path('layers.json'), catalog)
        self.ok('dem-source.py', 'check', 'layers.json', 'layers-2026-12', env=self.env)
        self.fails('europe/monaco: dem from layers-2026-10e is not in layers.json', 'dem-source.py', 'check', 'layers.json', env=self.env)


    def test_a_layer_with_parts_from_two_releases(self):
        self.ok('dem-source.py', 'update', 'layers.json', env=self.env)
        catalog = read_json(self.path('layers.json'))
        contours = next(x for x in catalog['layers'] if x['id'] == 'contours/europe/monaco')
        contours['files'].append(dict(contours['files'][0], url='layers-2026-12/europe_monaco.contours.2.map'))
        write_json(self.path('layers.json'), catalog)
        self.ok('dem-source.py', 'check', 'layers.json', 'layers-2026-12', env=self.env)
        manifest = read_json(self.manifest)
        manifest['regions']['europe/monaco']['fingerprint']['copernicus'] = '0' * 64  # the sources changed since the older part was built
        write_json(self.manifest, manifest)
        self.ok('dem-source.py', 'update', 'layers.json', env=self.env)
        entry = read_json(self.manifest)['regions']['europe/monaco']
        self.assertEqual(('layers-2026-12', 'layers-2026-10e'), (entry['contours'], entry['dem']))
        self.ok('dem-source.py', 'check', 'layers.json', env=self.env)
        self.fails('copernicus changed since', 'dem-source.py', 'reuse', 'europe/monaco', env=self.env)


if __name__ == '__main__':
    unittest.main()
