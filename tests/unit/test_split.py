"""The scripts that cut the OSM data: osm-planet.sh and osm-split.sh with osmium on the sample of Monaco in tests/osm, the choice of the planet
(planet-latest.py) and the addresses of Geofabrik (geofabrik-url.py). Nothing is downloaded: aws and curl are replaced by scripts."""
import contextlib, hashlib, io, json, os, subprocess, sys, unittest, unittest.mock
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import ROOT, ScriptTest, load, read_bytes, write_bytes

SAMPLE = os.path.join(ROOT, 'tests', 'osm', 'europe_monaco.osm.pbf')


def objects(path):
    """Number of nodes, ways and relations of a file (osmium fileinfo -e cannot read a file without data)."""
    out = subprocess.run(['osmium', 'cat', '-f', 'opl', path], check=True, stdout=subprocess.PIPE).stdout
    return tuple(sum(line[:1] == kind for line in out.split(b'\n')) for kind in (b'n', b'w', b'r'))


class SplitTest(ScriptTest):
    def split(self, *keys, **env):
        return self.run_script('osm-split.sh', SAMPLE, self.path('osm'), *keys, env=dict({'OUT': self.path('out'), 'WORK': self.path('work')}, **env))

    def test_every_region_gets_its_file(self):
        # One region in each read, so that two reads are needed; Iceland has no data in the sample.
        code, out, err = self.split('europe/monaco', 'europe/iceland', OSM_SPLIT_PASS='1')
        self.assertEqual(0, code, out + err)
        self.assertEqual(['europe_iceland', 'europe_monaco'], sorted(os.listdir(self.path('osm'))))
        self.assertEqual((0, 0, 0), objects(self.path('osm', 'europe_iceland', 'region.osm.pbf')))
        # The sample was cut with the same outline, so cutting it again must keep it whole.
        self.assertEqual(objects(SAMPLE), objects(self.path('osm', 'europe_monaco', 'region.osm.pbf')))
        measured = read_bytes(self.path('out', 'measurements.tsv')).decode().split('\n')[:-1]
        self.assertEqual(['osm-split-1', 'osm-split-2'], [line.split('\t')[0] for line in measured])

    def test_wrong_arguments(self):
        self.assertIn('No regions', self.split()[2])
        self.assertIn('Invalid key', self.split('../monaco')[2])
        self.assertIn('Invalid OSM_SPLIT_PASS', self.split('europe/monaco', OSM_SPLIT_PASS='0')[2])
        self.assertFalse(os.path.exists(self.path('osm', 'europe_monaco')))


class PlanetTest(ScriptTest):
    """osm-planet.sh reads the sample in place of the planet."""

    def planet(self, *args, md5=None):
        md5 = md5 or hashlib.md5(read_bytes(SAMPLE)).hexdigest()
        for name, text in (('aws', 'echo "$*" >> "$CALLS"\ncat "$SAMPLE"\n'), ('curl', 'echo "$*" >> "$CALLS"\necho "$MD5  planet.osm.pbf"\n')):
            write_bytes(self.path('bin', name), ('#!/bin/sh\n' + text).encode())
            os.chmod(self.path('bin', name), 0o755)
        return self.run_script('osm-planet.sh', *args, env={'PATH': self.path('bin') + os.pathsep + os.environ['PATH'], 'OUT': self.path('out'),
                                                          'SAMPLE': SAMPLE, 'MD5': md5, 'CALLS': self.path('calls.txt')})

    def test_blocks_of_one_read(self):
        code, out, err = self.planet('planet-261214', self.path('blocks'), 'france', 'guyane')
        self.assertEqual(0, code, out + err)
        self.assertEqual(objects(SAMPLE)[0], objects(self.path('blocks', 'france.osm.pbf'))[0], 'Monaco lies in the block france')
        self.assertEqual((0, 0, 0), objects(self.path('blocks', 'guyane.osm.pbf')))
        self.assertRegex(read_bytes(self.path('blocks', 'planet.txt')).decode(), r'^planet-261214\t\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\n$')
        calls = read_bytes(self.path('calls.txt')).decode()
        self.assertIn('s3://osm-planet-eu-central-1/planet/pbf/2026/planet-261214.osm.pbf -', calls)
        self.assertIn('/planet/pbf/2026/planet-261214.osm.pbf.md5', calls)

    def test_a_broken_download_leaves_no_blocks(self):
        code, _, err = self.planet('planet-261214', self.path('blocks'), 'france', md5='0' * 32)
        self.assertNotEqual(0, code)
        self.assertIn('does not match', err)
        self.assertEqual([], [n for n in os.listdir(self.path('blocks')) if n.endswith('.pbf')])

    def test_a_read_that_does_not_start_ends_the_script(self):
        # The command with the pipe fails at once, so nothing opens the pipe that md5sum reads.
        write_bytes(self.path('bin', 'bash'), b'#!/bin/sh\n[ "$1" != -c ] || exit 7\nexec /bin/bash "$@"\n')
        os.chmod(self.path('bin', 'bash'), 0o755)
        code, out, err = self.planet('planet-261214', self.path('blocks'), 'france')
        self.assertEqual(7, code, out + err)
        self.assertEqual([], [n for n in os.listdir(self.path('blocks')) if n.endswith('.pbf')])

    def test_wrong_arguments(self):
        for args, md5, text in ((('planet-latest', 'blocks', 'france'), None, 'Invalid planet'), (('planet-261214', 'blocks', '../x'), None, 'Invalid block'),
                                (('planet-261214', 'blocks', 'atlantis'), None, 'Unknown block'), (('planet-261214', 'blocks', 'france'), 'html', 'No MD5')):
            with self.subTest(text):
                code, _, err = self.planet(*args, md5=md5)
                self.assertNotEqual(0, code)
                self.assertIn(text, err)
        self.assertNotIn('s3 cp', read_bytes(self.path('calls.txt')).decode(), 'the planet was read')


class PlanetLatestTest(unittest.TestCase):
    def latest(self, names, *args, year=2027):
        """Output of planet-latest.py with the given names in the bucket ("261214" without the .md5: "261214-")."""
        script = load('planet-latest')
        found = []
        for n in names:
            key = 'planet/pbf/20%s/planet-%s.osm.pbf' % (n[:2], n.rstrip('-'))
            found += [key] if n.endswith('-') else [key, key + '.md5']
        out = io.StringIO()
        with unittest.mock.patch.object(script, 'keys', lambda prefix: [k for k in found if k.startswith(prefix)]), unittest.mock.patch.object(script, 'datetime') as clock, \
                unittest.mock.patch.object(sys, 'argv', ['planet-latest.py'] + list(args)), contextlib.redirect_stdout(out):
            clock.now.return_value.year = year
            script.main()
        return out.getvalue().strip()

    def test_the_newest_complete_planet(self):
        self.assertEqual('planet-270111', self.latest(['270104', '270111', '270118-']))
        self.assertEqual('planet-261228', self.latest(['261221', '261228', '270104-']), 'no complete planet of the new year yet')
        self.assertEqual('planet-270111', self.latest(['270104', '270111'], ''))

    def test_a_given_planet(self):
        self.assertEqual('planet-261214', self.latest(['261214', '270111'], 'planet-261214'))
        for name, text in (('planet-261207', 'is not in the bucket'), ('planet-261221', 'is not in the bucket'), ('261214', 'Invalid planet name')):
            with self.assertRaises(SystemExit) as e:
                self.latest(['261214', '261221-'], name)
            self.assertIn(text, str(e.exception))
        with self.assertRaises(SystemExit):
            self.latest([])


class GeofabrikUrlTest(ScriptTest):
    def setUp(self):
        super().setUp()
        base = 'https://download.geofabrik.de/'

        def extract(ident, parent, path, **urls):
            return {'properties': dict({'id': ident, 'urls': dict({'pbf': base + path + '-latest.osm.pbf'}, **urls)}, **({'parent': parent} if parent else {}))}
        index = {'features': [extract('europe', None, 'europe'), extract('germany', 'europe', 'europe/germany'),
                              extract('bayern', 'germany', 'europe/germany/bayern/bayern', poly=base + 'europe/germany/bayern.poly'),
                              extract('us/georgia', 'us', 'north-america/us/georgia'), extract('georgia', 'europe', 'europe/georgia'),
                              extract('plain', 'europe', 'europe/plain', pbf='http://download.geofabrik.de/europe/plain-latest.osm.pbf')]}
        write_bytes(self.path('index.json'), json.dumps(index).encode())

    def test_the_address_comes_from_the_index(self):
        for args, path in ((['europe/germany'], 'europe/germany-latest.osm.pbf'), (['europe/germany/bayern'], 'europe/germany/bayern/bayern-latest.osm.pbf'),
                           (['europe/germany/bayern', 'poly'], 'europe/germany/bayern.poly'), (['europe/georgia'], 'europe/georgia-latest.osm.pbf'),
                           (['north-america/us/georgia'], 'north-america/us/georgia-latest.osm.pbf')):
            self.assertEqual('https://download.geofabrik.de/' + path, self.ok('geofabrik-url.py', 'index.json', *args).strip())

    def test_errors(self):
        self.fails('0 matching extracts', 'geofabrik-url.py', 'index.json', 'europe/atlantis')
        self.fails('no poly URL', 'geofabrik-url.py', 'index.json', 'europe/germany', 'poly')
        self.fails('no pbf URL', 'geofabrik-url.py', 'index.json', 'europe/plain')
        self.fails('Invalid path', 'geofabrik-url.py', 'index.json', '../europe')


if __name__ == '__main__':
    unittest.main()
