"""Shared parts of the tests in tests/unit: running a script, regions built from small files, a fake GitHub and the steps of a workflow."""
import hashlib, importlib.util, json, os, re, shutil, struct, subprocess, sys, tempfile, unittest, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(ROOT, 'scripts')
THEMES = os.path.join(ROOT, 'tests', 'themes')
FAKE = os.path.join(ROOT, 'tests', 'unit', 'fake')
LAYERS = 'geokuk-community/geokuk-maps'
GEOKUK = 'geokuk-community/geokuk'


def read_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f)


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def write_bytes(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def load(name):
    """The script scripts/<name>.py as a module."""
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), os.path.join(SCRIPTS, name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def region_keys():
    poly = os.path.join(ROOT, 'mapping', 'poly')
    return sorted(os.path.relpath(os.path.join(d, f), poly)[:-5] for d, _, files in os.walk(poly) for f in files if f.endswith('.poly'))


def map_file(tags, filler=b''):
    """A mapsforge file that ends after its header; tags are lines "poi key=value" and "way key=value"."""
    def string(s):
        b = s.encode('utf-8')
        assert len(b) < 128
        return bytes([len(b)]) + b
    data = b'mapsforge binary OSM' + struct.pack('>iiqqiiiih', 0, 3, 0, 0, 0, 0, 0, 0, 256) + string('Mercator') + b'\x00'
    for kind in ('poi ', 'way '):
        values = [t[4:] for t in tags if t.startswith(kind)]
        data += struct.pack('>H', len(values)) + b''.join(string(v) for v in values)
    return data + filler


def layer_tags():
    with open(os.path.join(THEMES, 'tags.txt'), encoding='utf-8') as f:
        return f.read().split('\n')[:-1]


class ScriptTest(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.work)

    def path(self, *parts):
        return os.path.join(self.work, *parts)

    def run_script(self, script, *args, env=None):
        """(exit code, stdout, stderr) of scripts/<script>."""
        command = [sys.executable if script.endswith('.py') else 'bash', os.path.join(SCRIPTS, script)] + [str(a) for a in args]
        r = subprocess.run(command, cwd=self.work, env=dict(os.environ, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           encoding='utf-8', timeout=120)
        return r.returncode, r.stdout, r.stderr

    def ok(self, script, *args, env=None):
        code, out, err = self.run_script(script, *args, env=env)
        self.assertEqual(0, code, '%s failed:\n%s%s' % (script, out, err))
        return out

    def fails(self, text, script, *args, env=None):
        code, out, err = self.run_script(script, *args, env=env)
        self.assertNotEqual(0, code, '%s passed, expected: %s\n%s' % (script, text, out))
        self.assertIn(text, out + err)
        return out + err

    def region(self, folder, region, tag, types=('tourist',), part=None, total=None, content=b''):
        """Files of a region with their layers.json in folder, made by write-meta.py and build-catalog.py like in build-region.sh."""
        base = region.replace('/', '_')
        os.makedirs(folder, exist_ok=True)
        shutil.copy(os.path.join(ROOT, 'mapping', 'poly', region + '.poly'), os.path.join(folder, base + '.poly'))
        for kind in types:
            name = '%s.%s%s.%s' % (base, kind, '.%d' % part if part else '', 'zip' if kind == 'dem' else 'map')
            write_bytes(os.path.join(folder, name), map_file(layer_tags(), ('%s %s %s' % (kind, region, part)).encode() + content))
            extra = {'tourist': {'zoom': {'min': 0, 'max': 21}}, 'contours': {'zoom': {'min': 12, 'max': 21}, 'contourInterval': 10}}.get(kind, {})
            self.ok('write-meta.py', kind, os.path.join(folder, name), '2026-12-14', 'test data', os.path.join(ROOT, 'licenses', 'OSM.txt'),
                    json.dumps(extra))
        bbox = self.ok('region-info.py', os.path.join(folder, base + '.poly')).strip()
        self.ok('build-catalog.py', folder, region, region.split('/')[-1].title(), bbox, tag + '/', env={'PART_TOTAL': str(total or '')})
        return read_json(os.path.join(folder, 'layers.json'))

    def theme_files(self):
        """{name: content} of both themes with their .sha256, from the fixtures of tests/themes."""
        result = {}
        for name, folder in (('GeoKuk-tema.zip', 'geokuk'), ('GeoKuk-tema-PAWS.zip', 'paws')):
            path = self.path(name)
            with zipfile.ZipFile(path, 'w') as z:
                for d, _, files in os.walk(os.path.join(THEMES, folder)):
                    for f in sorted(files):
                        z.write(os.path.join(d, f), os.path.relpath(os.path.join(d, f), os.path.join(THEMES, folder)))
            data = read_bytes(path)
            result[name] = data
            result[name + '.sha256'] = ('%s  %s\n' % (hashlib.sha256(data).hexdigest(), name)).encode()
        return result


class FakeGitHub:
    """State of the fake gh and curl in tests/unit/fake: releases with their assets, workflow runs with their artifacts."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(os.path.join(folder, 'blobs'))
        self.state = {'next_id': 100, 'repos': {LAYERS: {'releases': [], 'runs': {}}, GEOKUK: {'releases': [], 'runs': {}}}}
        self.save()

    def save(self):
        write_json(os.path.join(self.folder, 'github.json'), self.state)

    def reload(self):
        self.state = read_json(os.path.join(self.folder, 'github.json'))
        return self

    def env(self, **more):
        return dict({'FAKE_GITHUB': self.folder, 'PATH': FAKE + os.pathsep + os.environ['PATH'], 'GH_TOKEN': 'x', 'GITHUB_REPOSITORY': LAYERS,
                     'GITHUB_OUTPUT': '', 'GITHUB_STEP_SUMMARY': ''}, **more)

    def blob(self, data):
        ident = self.state['next_id']
        self.state['next_id'] += 1
        write_bytes(os.path.join(self.folder, 'blobs', str(ident)), data)
        return ident

    def release(self, repo, tag, files, draft=False):
        assets = [{'id': self.blob(data), 'name': name, 'state': 'uploaded', 'size': len(data), 'digest': 'sha256:' + hashlib.sha256(data).hexdigest()}
                  for name, data in files.items()]
        releases = self.state['repos'][repo]['releases']
        releases.insert(0, {'id': 10 + len(releases), 'tag_name': tag, 'draft': draft, 'published_at': '2026-12-20T10:00:00Z',
                            'html_url': 'https://github.com/%s/releases/tag/%s' % (repo, tag), 'assets': assets})
        self.save()

    def release_of(self, folder, tag, draft=False, more=None):
        """A release with the files of a region folder (ScriptTest.region) and LICENSES.txt."""
        files = {n: read_bytes(os.path.join(folder, n)) for n in os.listdir(folder) if n.endswith(('.map', '.zip', '.poly')) or n == 'layers.json'}
        files['LICENSES.txt'] = b'licence\n'
        files.update(more or {})
        self.release(LAYERS, tag, files, draft)

    def get(self, tag, repo=LAYERS):
        return next(r for r in self.reload().state['repos'][repo]['releases'] if r['tag_name'] == tag)

    def asset(self, tag, name):
        ident = next(a['id'] for a in self.get(tag)['assets'] if a['name'] == name)
        return read_bytes(os.path.join(self.folder, 'blobs', str(ident)))

    def names(self, tag):
        return {a['name'] for a in self.get(tag)['assets']}

    def calls(self):
        path = os.path.join(self.folder, 'calls.txt')
        return read_bytes(path).decode() if os.path.exists(path) else ''


def workflow(name):
    with open(os.path.join(ROOT, '.github', 'workflows', name), encoding='utf-8') as f:
        return f.read()


def job(text, name):
    """The block of a job of a workflow."""
    m = re.search(r'^  %s:\n((?:    .*\n|  +#.*\n|\s*\n)+)' % re.escape(name), text.split('\njobs:\n', 1)[1] + '\n', re.M)
    assert m, 'no job ' + name
    return m.group(1)


def steps(block):
    """The steps of a job that run a script: [{"name", "env", "run"}]. Only the YAML that the workflows of this repository use."""
    result = []
    for text in re.split(r'^      - ', block.split('    steps:\n', 1)[1], flags=re.M)[1:]:
        lines = ('        ' + text).split('\n')
        step, i = {'name': '', 'env': {}, 'run': None}, 0
        while i < len(lines):
            m = re.match(r'^        (\w[\w-]*):\s*(.*)$', lines[i])
            i += 1
            if not m:
                continue
            nested = []
            while i < len(lines) and (not lines[i].strip() or lines[i].startswith('          ')):
                nested.append(lines[i][10:])
                i += 1
            if m.group(1) == 'name':
                step['name'] = m.group(2)
            elif m.group(1) == 'env':
                step['env'] = {k.strip(): v.strip().strip('"') for k, v in (n.split(':', 1) for n in nested if n.strip() and not n.startswith('#'))}
            elif m.group(1) == 'run':
                step['run'] = '\n'.join(nested) if m.group(2) == '|' else m.group(2)
        if step['run'] is not None:
            result.append(step)
    return result


def dispatch_inputs(text):
    m = re.search(r'^  workflow_dispatch:\n    inputs:\n((?:      .*\n|\s*\n)+)', text, re.M)
    return re.findall(r'^      (\w+):\s*$', m.group(1), re.M) if m else []
