"""The scripts that read and write GitHub, against the fake gh and curl of tests/unit/fake: the runs whose artifacts are accepted, the download
of the artifacts, the upload to a draft, the download of the themes and the publication."""
import hashlib, io, json, os, sys, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import GEOKUK, LAYERS, FakeGitHub, ScriptTest, read_bytes, read_json, write_bytes, write_json


class GitHubTest(ScriptTest):
    def setUp(self):
        super().setUp()
        self.github = FakeGitHub(self.path('github'))


class CheckRunTest(GitHubTest):
    def check(self, mode='draft', number='7', **change):
        run = dict({'id': 7, 'path': '.github/workflows/layers.yml', 'event': 'workflow_dispatch', 'head_branch': 'main', 'head_sha': 'abcdef012345',
                    'head_repository': {'full_name': LAYERS}}, **change)
        self.github.state['repos'][LAYERS]['runs']['7'] = run
        self.github.save()
        return self.run_script('check-run.sh', env=self.github.env(MODE=mode, FROM_RUN=number))

    def test_only_a_layers_run_of_this_repository_is_accepted(self):
        self.assertEqual(0, self.check()[0])
        self.assertEqual(0, self.check(head_branch='topic')[0])
        for change, text in (({'event': 'pull_request'}, 'triggered by pull_request'), ({'path': '.github/workflows/poly.yml'}, 'not a Layers workflow'),
                             ({'head_repository': {'full_name': 'someone/geokuk-maps'}}, 'another repository'), ({'head_repository': None}, 'another repository')):
            with self.subTest(text):
                code, _, err = self.check(**change)
                self.assertNotEqual(0, code)
                self.assertIn(text, err)

    def test_a_release_needs_main(self):
        self.assertEqual(0, self.check('release')[0])
        self.assertIn('only be published from a run on main', self.check('release', head_branch='topic')[2])

    def test_run_id(self):
        self.assertEqual(0, self.check(number='')[0])
        self.assertIn('must be a run id', self.check(number='7/../8')[2])


class DownloadArtifactsTest(GitHubTest):
    def artifact(self, name, files, expired=False, digest=None):
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as z:
            for n, content in files.items():
                z.writestr(n, content)
        ident = self.github.blob(data.getvalue())
        run = self.github.state['repos'][LAYERS]['runs'].setdefault('7', {'artifacts': []})
        run['artifacts'].append({'id': ident, 'name': name, 'expired': expired,
                                 'digest': digest or 'sha256:' + hashlib.sha256(data.getvalue()).hexdigest()})
        self.github.save()
        return str(ident)

    def env(self):
        return self.github.env(RUN='7', DIR=self.path('out'), DOWNLOAD_RETRY_DELAY='0')

    def test_every_region_gets_its_folder(self):
        self.artifact('region-europe_monaco', {'layers.json': 'm'})
        self.artifact('region-europe_malta', {'layers.json': 'n'})
        self.artifact('region-europe_andorra', {'layers.json': 'x'}, expired=True)
        self.artifact('themes', {'a': 'b'})
        self.assertIn('2 artifacts region-*', self.ok('download-artifacts.sh', env=self.env()))
        self.assertEqual(['region-europe_malta', 'region-europe_monaco'], sorted(os.listdir(self.path('out'))))
        self.assertEqual(b'm', read_bytes(self.path('out', 'region-europe_monaco', 'layers.json')))

    def test_a_refused_download_is_tried_again(self):
        ident = self.artifact('region-europe_monaco', {'layers.json': 'm'})
        self.github.state['repos'][LAYERS]['broken_downloads'] = {ident: 4}
        self.github.save()
        self.assertIn('(attempt 4 of 5)', self.ok('download-artifacts.sh', env=self.env()))
        self.github.state['repos'][LAYERS]['broken_downloads'] = {ident: 5}
        self.github.save()
        self.fails('Download of region-europe_monaco failed', 'download-artifacts.sh', env=self.env())

    def test_errors(self):
        self.artifact('themes', {'a': 'b'})
        self.fails('No artifact region-*', 'download-artifacts.sh', env=self.env())
        self.artifact('region-europe_monaco', {'layers.json': 'm'}, digest='sha256:' + '0' * 64)
        self.fails('expected sha256:000', 'download-artifacts.sh', env=self.env())
        self.assertFalse(os.path.exists(self.path('out', 'region-europe_monaco')))


class PublishTest(GitHubTest):
    def setUp(self):
        super().setUp()
        self.region(self.path('published'), 'europe/monaco', 'layers-2026-11', ('tourist', 'contours', 'dem'), content=b'november')
        self.github.release_of(self.path('published'), 'layers-2026-11')
        self.built = self.path('built')
        self.region(os.path.join(self.built, 'region-europe_monaco'), 'europe/monaco', 'layers-2026-12')

    def publish(self, mode='draft', tag='layers-2026-12'):
        return self.run_script('publish.sh', env=self.github.env(MODE=mode, TAG=tag, DIR=self.built))

    def urls(self, tag):
        write_bytes(self.path('uploaded.json'), self.github.asset(tag, 'layers.json'))
        return {x['id']: [f['url'] for f in x['files']] for x in read_json(self.path('uploaded.json'))['layers']}

    def test_a_new_draft_takes_over_the_layers_of_the_latest_release(self):
        code, out, err = self.publish()
        self.assertEqual(0, code, out + err)
        self.assertTrue(self.github.get('layers-2026-12')['draft'], 'publish.sh must not publish')
        self.assertEqual({'europe_monaco.tourist.map', 'europe_monaco.poly', 'layers.json', 'LICENSES.txt'}, self.github.names('layers-2026-12'))
        self.assertEqual({'tourist/europe/monaco': ['layers-2026-12/europe_monaco.tourist.map'],
                          'contours/europe/monaco': ['layers-2026-11/europe_monaco.contours.map'],
                          'dem/europe/monaco': ['layers-2026-11/europe_monaco.dem.zip']}, self.urls('layers-2026-12'))

    def test_a_second_run_adds_to_the_same_draft(self):
        self.publish()
        self.built = self.path('second')
        self.region(os.path.join(self.built, 'region-europe_malta'), 'europe/malta', 'layers-2026-12')
        self.region(os.path.join(self.built, 'region-europe_monaco'), 'europe/monaco', 'layers-2026-12', content=b'again')
        code, out, err = self.publish()
        self.assertEqual(0, code, out + err)
        self.assertEqual(1, sum(r['tag_name'] == 'layers-2026-12' for r in self.github.reload().state['repos'][LAYERS]['releases']))
        self.assertLessEqual({'tourist/europe/monaco', 'tourist/europe/malta', 'dem/europe/monaco'}, set(self.urls('layers-2026-12')))
        assets = [a['name'] for a in self.github.get('layers-2026-12')['assets']]
        self.assertEqual(sorted(set(assets)), sorted(assets), 'an asset built again replaces the old one')
        self.assertTrue(self.github.asset('layers-2026-12', 'europe_monaco.tourist.map').endswith(b'again'))

    def norway(self, folder, cuts, tag, parts=(1, 2, 3)):
        """Artifacts of the given parts of the dem of Norway, cut at two latitudes."""
        edges = [57] + list(cuts) + [72]
        for part in parts:
            out = os.path.join(folder, 'region-europe_norway_%d' % part)
            self.region(out, 'europe/norway', tag, ('dem',), part, 3)
            self.ok('build-catalog.py', out, 'europe/norway', 'Norway', '%d,4,%d,31' % (edges[part - 1], edges[part]), tag + '/', env={'PART_TOTAL': '3'})
        self.built = folder

    def test_one_part_or_all_parts_of_a_region(self):
        def published(tag, mode='draft'):
            code, out, err = self.publish(mode, tag)
            self.assertEqual(0, code, out + err)
            return self.urls(tag).get('dem/europe/norway')

        old = ['layers-2026-11/europe_norway.dem.%d.zip' % i for i in (1, 2, 3)]
        new = ['layers-2026-12/europe_norway.dem.%d.zip' % i for i in (1, 2, 3)]
        self.norway(self.path('norway'), (62, 67), 'layers-2026-11')
        self.assertEqual(old, published('layers-2026-11', 'release'))
        self.norway(self.path('one'), (62, 67), 'layers-2026-12', parts=[2])
        self.assertEqual([old[0], new[1], old[2]], published('layers-2026-12'))
        # All parts, the first one cut as before and the others not: the layer is complete and nothing old stays in it.
        self.norway(self.path('all'), (62, 68), 'layers-2026-12')
        self.assertEqual(new, published('layers-2026-12'))

    def test_a_single_artifact_without_its_own_folder(self):
        self.built = self.path('flat')
        self.region(self.built, 'europe/malta', 'layers-2026-12')
        code, out, err = self.publish()
        self.assertEqual(0, code, out + err)
        self.assertIn('europe_malta.tourist.map', self.github.names('layers-2026-12'))

    def test_a_published_release_is_not_changed(self):
        before = self.github.get('layers-2026-11')
        code, _, err = self.publish(tag='layers-2026-11')
        self.assertNotEqual(0, code)
        self.assertIn('already published; refusing to change it', err)
        self.assertEqual(before, self.github.get('layers-2026-11'))

    def test_a_broken_upload_fails(self):
        self.github.state['broken_uploads'] = ['europe_monaco.tourist.map']
        self.github.save()
        code, _, err = self.publish()
        self.assertNotEqual(0, code)
        self.assertIn('Upload of europe_monaco.tourist.map failed', err)
        self.assertNotIn('layers.json', self.github.names('layers-2026-12'), 'the catalogue goes up last')

    def test_nothing_to_publish(self):
        self.built = self.path('empty')
        os.makedirs(self.built)
        self.assertIn('No built region to publish', self.publish()[2])
        self.assertIn('Invalid TAG', self.run_script('publish.sh', env=self.github.env(MODE='draft', TAG='v1', DIR=self.path('built')))[2])
        self.assertNotIn('POST', self.github.calls())


class ThemesTest(GitHubTest):
    def setUp(self):
        super().setUp()
        self.files = self.theme_files()

    def fetch(self, **env):
        return self.run_script('theme-fetch.sh', env=self.github.env(DIR=self.path('themes'), **env))

    def test_both_themes_are_kept_with_their_checksum(self):
        self.github.release(GEOKUK, 'v6.5.0', self.files)
        code, out, err = self.fetch()
        self.assertEqual(0, code, out + err)
        self.assertEqual({'geokuk': 'v6.5.0', 'date': '2026-12-20', 'source': 'https://github.com/%s/releases/tag/v6.5.0' % GEOKUK},
                         read_json(self.path('themes', 'themes.meta.json')))
        for name, data in self.files.items():
            self.assertEqual(data, read_bytes(self.path('themes', name)))
        self.assertEqual(2, self.github.calls().count('gh attestation verify'))

    def test_a_theme_that_does_not_verify_is_refused(self):
        for text, files, without in (('GeoKuk-tema.zip has SHA-256', {'GeoKuk-tema.zip.sha256': b'0' * 64 + b'  GeoKuk-tema.zip\n'}, []),
                                     ('holds no SHA-256', {'GeoKuk-tema.zip.sha256': b'<html>\n'}, []),
                                     ('no valid build provenance attestation', {}, ['GeoKuk-tema.zip'])):
            with self.subTest(text):
                self.github.state['repos'][GEOKUK]['releases'] = []
                self.github.state['without_attestation'] = without
                self.github.release(GEOKUK, 'v6.5.0', dict(self.files, **files))
                code, _, err = self.fetch(GEOKUK='v6.5.0')
                self.assertNotEqual(0, code)
                self.assertIn(text, err)
                self.assertFalse(os.path.exists(self.path('themes', 'GeoKuk-tema.zip')))

    def test_tag(self):
        code, _, err = self.fetch(GEOKUK='../x')
        self.assertEqual((2, True), (code, 'Invalid GEOKUK tag' in err))
        self.assertEqual('', self.github.calls())


class FinalizeTest(GitHubTest):
    """finalize.sh on a draft written by publish.sh; the comparison with the previous release is tested in tests/themes/run.sh."""

    def setUp(self):
        super().setUp()
        self.region(self.path('published'), 'europe/monaco', 'layers-2026-11', ('tourist', 'contours', 'dem'))
        self.github.release_of(self.path('published'), 'layers-2026-11')
        self.github.release(GEOKUK, 'v6.5.0', self.theme_files())
        built = self.path('built')
        self.region(os.path.join(built, 'region-europe_monaco'), 'europe/monaco', 'layers-2026-12', content=b'december')
        self.ok('theme-fetch.sh', env=self.github.env(DIR=os.path.join(built, 'themes')))
        self.ok('publish.sh', env=self.github.env(MODE='release', TAG='layers-2026-12', DIR=built))
        write_json(self.path('manifest.json'), {'regions': {'europe/monaco': {'dem': 'layers-2026-11', 'contours': 'layers-2026-11'}}})

    def finalize(self, **env):
        return self.run_script('finalize.sh', env=self.github.env(DEM_MANIFEST=self.path('manifest.json'), **dict({'TAG': 'layers-2026-12'}, **env)))

    def test_only_a_run_without_dry_run_publishes(self):
        code, out, err = self.finalize(DRY_RUN='1')
        self.assertEqual(0, code, out + err)
        self.assertTrue(self.github.get('layers-2026-12')['draft'])
        self.assertNotIn('PATCH', self.github.calls())
        code, out, err = self.finalize()
        self.assertEqual(0, code, out + err)
        release = self.github.get('layers-2026-12')
        self.assertEqual((False, True), (release['draft'], release['make_latest']))

    def test_a_failed_part_stops_only_the_publication(self):
        # The draft has the first part of the dem, the second one is still in the previous release.
        catalog = json.loads(self.github.asset('layers-2026-12', 'layers.json'))
        release = self.github.get('layers-2026-12')
        dem = next(x for x in catalog['layers'] if x['id'] == 'dem/europe/monaco')
        data = b'part 1'
        dem['files'].append(dict(dem['files'][0], name='europe_monaco.dem.1.zip', path='europe/monaco.dem.1.zip', url='layers-2026-12/europe_monaco.dem.1.zip',
                                 size=len(data), sha256=hashlib.sha256(data).hexdigest()))
        release['assets'].append({'id': self.github.blob(data), 'name': 'europe_monaco.dem.1.zip', 'state': 'uploaded', 'size': len(data),
                                  'digest': 'sha256:' + hashlib.sha256(data).hexdigest()})
        text = json.dumps(catalog).encode()
        next(a for a in release['assets'] if a['name'] == 'layers.json')['id'] = self.github.blob(text)
        self.github.save()
        code, out, err = self.finalize(DRY_RUN='1')
        self.assertEqual(0, code, out + err)
        self.assertIn('::warning::dem/europe/monaco: parts not built for layers-2026-12', out)
        code, out, err = self.finalize(DRY_RUN='0')
        self.assertNotEqual(0, code)
        self.assertIn('1 layer(s) with parts from an older release', err)
        self.assertFalse('PATCH' in self.github.calls())

    def test_a_failed_check_publishes_nothing(self):
        def missing(tag, name):
            def damage():
                release = self.github.get(tag)
                release['assets'] = [a for a in release['assets'] if a['name'] != name]
            return damage

        def other_content(tag, name):
            def damage():
                asset = next(a for a in self.github.get(tag)['assets'] if a['name'] == name)
                asset['id'] = self.github.blob(b'x' * asset['size'])
            return damage

        def not_attested():
            self.github.state['without_attestation'] = ['GeoKuk-tema-PAWS.zip']

        original = read_bytes(self.path('github', 'github.json'))
        for text, damage in (('GeoKuk-tema-PAWS.zip has no valid build provenance attestation', not_attested),
                             ('GeoKuk-tema-PAWS.zip does not match', other_content('layers-2026-12', 'GeoKuk-tema-PAWS.zip')),
                             ('asset layers-2026-11/europe_monaco.dem.zip missing', missing('layers-2026-11', 'europe_monaco.dem.zip')),
                             ('asset europe_monaco.tourist.map missing', missing('layers-2026-12', 'europe_monaco.tourist.map'))):
            with self.subTest(text):
                write_bytes(self.path('github', 'github.json'), original)
                self.github.reload()
                damage()
                self.github.save()
                code, out, err = self.finalize()
                self.assertNotEqual(0, code, 'finalize.sh passed')
                self.assertIn(text, out + err)
                self.assertTrue(self.github.get('layers-2026-12')['draft'])
        self.assertFalse('PATCH' in self.github.calls(), 'finalize.sh changed a release')


if __name__ == '__main__':
    unittest.main()
