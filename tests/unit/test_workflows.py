"""The workflows as they call the scripts: every script exists and gets its environment, only a run on main can publish, and the steps of
Themes (themes.yml) are run against the fake GitHub."""
import glob, os, re, subprocess, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import GEOKUK, LAYERS, ROOT, FakeGitHub, ScriptTest, dispatch_inputs, job, read_json, steps, workflow, write_bytes, write_json

WORKFLOWS = sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, '.github', 'workflows', '*.yml')))


def job_names(text):
    return re.findall(r'^  ([\w-]+):\s*$', text.split('\njobs:\n', 1)[1], re.M)


def head(block):
    """A job without its steps (if, env, permissions...)."""
    return block.split('    steps:\n', 1)[0]


def calls(run, script):
    return re.search(r'(?<![\w/-])(\./)?scripts/%s(?![\w.-])' % re.escape(script), re.sub(r'^\s*#.*$', '', run, flags=re.M))


class WorkflowTest(unittest.TestCase):
    def each_step(self):
        for name in WORKFLOWS:
            text = workflow(name)
            for j in job_names(text):
                block = job(text, j)
                for step in steps(block):
                    yield name, text, j, block, step

    def test_scripts_exist_and_get_their_environment(self):
        found = 0
        for name, text, j, block, step in self.each_step():
            for script in set(re.findall(r'(?<![\w/-])(?:\./)?scripts/([\w-]+\.(?:sh|py|pl))', step['run'])):
                with self.subTest(workflow=name, job=j, step=step['name'], script=script):
                    path = os.path.join(ROOT, 'scripts', script)
                    self.assertTrue(os.path.isfile(path))
                    if not script.endswith('.sh'):
                        continue
                    found += 1
                    with open(path, encoding='utf-8') as f:
                        required = set(re.findall(r'\$\{([A-Z_]+):\?\}', '\n'.join(line for line in f if line.startswith(': '))))
                    if re.search(r'(^|[\s"(])(\./)?scripts/' + re.escape(script), step['run'], re.M) and 'bash scripts/' + script not in step['run']:
                        self.assertTrue(os.access(path, os.X_OK), 'not executable')
                    level = set(re.findall(r'^\s+([A-Z_]+):', head(block) + text.split('\njobs:\n')[0], re.M))
                    inline = set(re.findall(r'\b([A-Z_]+)=', step['run'])) | set(re.findall(r'\$\{\{ *env\.([A-Z_]+)', step['run']))
                    exported = set(re.findall(r'echo "([A-Z_]+)=[^\n]*GITHUB_ENV', block))
                    self.assertEqual(set(), required - set(step['env']) - level - inline - exported - {'GITHUB_REPOSITORY'}, 'variables not set')
        self.assertGreater(found, 10)

    def test_inputs_are_declared(self):
        for name in WORKFLOWS:
            text = workflow(name)
            self.assertEqual(set(), set(re.findall(r'\binputs\.(\w+)', text)) - set(dispatch_inputs(text)), name)

    def test_actions_are_pinned_to_a_commit(self):
        for name in WORKFLOWS:
            for used in re.findall(r'^\s+(?:- )?uses: (.+)$', workflow(name), re.M):
                self.assertRegex(used, r'^(\./\S+|[\w./-]+@[0-9a-f]{40} # v\S+)$', name)

    def test_a_pull_request_only_reads(self):
        for name in WORKFLOWS:
            text = workflow(name)
            self.assertNotIn('pull_request_target', text)
            if not re.search(r'^  pull_request:', text, re.M):
                continue
            self.assertRegex(text, r'(?m)^permissions:\n  contents: read\n(?! )')
            for j in job_names(text):
                block = head(job(text, j))
                if re.search(r'^\s+[\w-]+: write$', block, re.M):
                    self.assertIn("github.event_name == 'workflow_dispatch'", block + ''.join(
                        head(job(text, n)) for n in re.findall(r'^    needs: (\w[\w-]*)$', block, re.M)), '%s: %s' % (name, j))

    def test_only_a_run_on_main_publishes(self):
        self.assertRegex(workflow('layers.yml'), r'(?m)^        options: \[none, draft, release, finalize, check\]\n        default: none$')
        publishing = set()
        for name, _, j, block, step in self.each_step():
            if calls(step['run'], 'finalize.sh') and step['env'].get('DRY_RUN') != '1':
                publishing.add((name, j))
                self.assertIn("github.ref == 'refs/heads/main'", head(block), '%s: %s' % (name, j))
        self.assertEqual({('layers.yml', 'publish'), ('layers.yml', 'finalize')}, publishing)


class ThemesWorkflowTest(ScriptTest):
    """Runs the steps of the job themes of themes.yml."""

    def setUp(self):
        super().setUp()
        self.github = FakeGitHub(self.path('github'))
        self.region(self.path('published'), 'europe/monaco', 'layers-2026-11', ('tourist', 'contours', 'dem'))
        self.github.release_of(self.path('published'), 'layers-2026-11')
        self.region(self.path('draft'), 'europe/monaco', 'layers-2026-12', ('tourist', 'contours', 'dem'), content=b'new')
        self.github.release_of(self.path('draft'), 'layers-2026-12', draft=True)
        self.github.release(GEOKUK, 'v6.5.0', self.theme_files())
        write_json(self.path('manifest.json'), {'regions': {'europe/monaco': {'dem': 'layers-2026-11', 'contours': 'layers-2026-11'}}})

    def run_job(self, **inputs):
        """(exit code, output) of the steps with a script; stops at the first one that fails."""
        output = ''
        for step in steps(job(workflow('themes.yml'), 'themes')):
            env = {}
            for k, v in step['env'].items():
                v = v.replace('${{ github.workspace }}', self.work).replace('${{ secrets.GITHUB_TOKEN }}', 'x')
                env[k] = re.sub(r'\$\{\{ inputs\.(\w+) \}\}', lambda m: inputs.get(m.group(1), ''), v)
                self.assertNotIn('${{', env[k], step['name'])
            self.assertNotIn('${{', step['run'], 'an input must not be pasted into a script')
            r = subprocess.run(['bash', '-e', '-o', 'pipefail', '-c', step['run']], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
                               env=dict(os.environ, **self.github.env(DEM_MANIFEST=self.path('manifest.json'), **env)))
            output += r.stdout
            if r.returncode:
                return r.returncode, output
        return 0, output

    def catalog(self):
        write_bytes(self.path('layers.json'), self.github.asset('layers-2026-12', 'layers.json'))
        return read_json(self.path('layers.json'))

    def test_the_themes_are_added_and_nothing_is_published(self):
        before = self.catalog()
        code, output = self.run_job(tag='layers-2026-12')
        self.assertEqual(0, code, output)
        self.assertIn('Dry run: all checks passed, the release was not published', output)
        self.assertTrue(self.github.get('layers-2026-12')['draft'])
        self.assertFalse('PATCH' in self.github.calls())
        after = self.catalog()
        self.assertEqual(before['layers'], after['layers'])
        self.assertEqual(['layers-2026-12/GeoKuk-tema.zip'], [t['files'][0]['url'] for t in after['themes']])
        self.assertLessEqual(set(self.theme_files()), self.github.names('layers-2026-12'))

    def test_wrong_release(self):
        for tag, text in (('layers-2026-11', 'already published; refusing to change it'), ('layers-2027-01', 'Release layers-2027-01 does not exist')):
            with self.subTest(tag):
                before = self.github.reload().state['repos'][LAYERS]['releases']
                code, output = self.run_job(tag=tag)
                self.assertNotEqual(0, code)
                self.assertIn(text, output)
                self.assertEqual(before, self.github.reload().state['repos'][LAYERS]['releases'])


if __name__ == '__main__':
    unittest.main()
