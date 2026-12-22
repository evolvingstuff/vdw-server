import importlib.util
from pathlib import Path
from types import ModuleType
from unittest import TestCase


def load_deployment_manager() -> ModuleType:
    module_path = Path(__file__).resolve().parents[2] / "deployment-manager.py"
    spec = importlib.util.spec_from_file_location("deployment_manager_upload", module_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DEPLOYMENT_MANAGER = load_deployment_manager()
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class RootCodeUploadPatternTests(TestCase):
    def test_patterns_select_every_required_root_deployment_file(self):
        selected_files = {
            file_path.name
            for pattern in DEPLOYMENT_MANAGER.ROOT_CODE_UPLOAD_PATTERNS
            for file_path in PROJECT_ROOT.glob(pattern)
            if file_path.name not in {".env", "db.sqlite3"}
        }
        required_files = {
            ".dockerignore",
            "Dockerfile",
            "docker-compose.yml",
            "docker-entrypoint.sh",
            "requirements.txt",
        }

        self.assertEqual(set(), required_files - selected_files)


class StagedReleaseTests(TestCase):
    def test_private_and_untracked_files_excluded(self):
        import tempfile
        from unittest.mock import patch
        files = ['.dockerignore', 'Dockerfile', 'docker-compose.yml', 'docker-entrypoint.sh',
                 'requirements.txt', 'manage.py', 'pages/image_sizes.json', 'pages/verified_references.json']
        excluded = ['tmp/research.json', 'docs/audience/analytics.html', 'config/provisioning.json',
                    'pages/.env.local', 'pages/snapshot.sqlite3', 'tutorial_videos/raw.html']
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            for key in files + excluded + ['pages/notes.py']:
                (root / key).parent.mkdir(exist_ok=True, parents=True)
                (root / key).write_text(key)
            listing = '\0'.join(files + excluded).encode()
            with patch.object(DEPLOYMENT_MANAGER.subprocess, 'check_output', return_value=listing):
                DEPLOYMENT_MANAGER.stage_release(root, root / 'package')
            staged = {str(p.relative_to(root/'package')) for p in (root/'package').rglob('*') if p.is_file()}
            self.assertEqual(staged, set(files))


class PublicReleaseCheckTests(TestCase):
    def test_checks_an_actual_recent_article_and_catches_stale_js(self):
        from unittest.mock import Mock
        from scripts.site_check import SEARCH_JS, check

        base = 'https://wiki.test'
        header = ('<title>Wiki</title><input id="global-search-input" name="q">'
                  '<a href="/pages/recent/">Recent</a><a href="/pages/help/">Help</a>')
        responses = {
            '/': header + f'<script src="{SEARCH_JS}?v=1"></script>',
            SEARCH_JS + '?v=1': 'global-search-input',
            '/search/api/?q=vitamin&limit=3': '',
            '/pages/recent/': header + '<a class="recent-link" href="/pages/new/">New</a>',
            '/pages/new/': header + '<article>New</article>',
        }
        visited = []

        def get(url, **kwargs):
            path = url.removeprefix(base)
            visited.append(path)
            response = Mock(status_code=200, text=responses[path], content=responses[path].encode())
            response.json.return_value = {'hits': [{'slug': 'new'}]}
            return response

        errors, _ = check(base, get=get, compare_asset=True)
        self.assertEqual(visited, list(responses))
        self.assertEqual(errors, ['Live search script differs from this release'])
