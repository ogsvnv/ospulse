import ast
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

root = Path(__file__).resolve().parents[1]
version = (root / 'VERSION').read_text().strip()
calver = re.compile(
    r'\d{2}\.(?:0[1-9]|1[0-2])\.(?:0[1-9]|[12]\d|3[01])\.[1-9]\d*'
)
assert calver.fullmatch(version), 'Invalid CalVer VERSION'
datetime.strptime('20' + '.'.join(version.split('.')[:3]), '%Y.%m.%d')


def python_version(path):
    tree = ast.parse((root / path).read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == 'VERSION'
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f'No VERSION in {path}')


assert python_version('agent/ospulse_agent.py') == version, 'Agent version mismatch'
assert python_version('backend/config/version.py') == version, 'Backend version mismatch'
package = json.loads((root / 'frontend/package.json').read_text())
assert 'version' not in package, 'Application version must come from root VERSION'
assert (root / 'README.md').read_text().splitlines()[0] == '# OSPulse · CalVer'


def releases(content):
    return re.findall(
        r'^## (\d{2}\.\d{2}\.\d{2}\.\d+)(?:[ \t]+[^\n]*)?$',
        content,
        re.M,
    )


history = releases((root / 'CHANGELOG.md').read_text())
assert len(history) == len(set(history)), 'Duplicate CalVer changelog version'
assert (
    '## Исторические выпуски до CalVer' in (root / 'CHANGELOG.md').read_text()
), 'Historical release notes must remain documented'
for dockerfile in ('backend/Dockerfile', 'frontend/Dockerfile'):
    assert (
        f'ARG OSPULSE_VERSION={version}' in (root / dockerfile).read_text()
    ), dockerfile + ' fallback mismatch'
assert history == sorted(
    history,
    key=lambda value: tuple(map(int, value.split('.'))),
    reverse=True,
), 'CalVer release order'

# --check-tags: каждый опубликованный тег v* CalVer обязан иметь раздел
# в CHANGELOG.md. Проверка осознанно opt-in: в shallow-клонах без тегов
# локальный запуск не должен ломаться; CI использует fetch-depth: 0.
if '--check-tags' in sys.argv[1:]:
    published = [
        tag
        for tag in subprocess.check_output(
            ['git', 'tag', '--list', 'v*'], cwd=root, text=True
        ).split()
        if calver.fullmatch(tag[1:])
    ]
    sections = set(history)
    missing = sorted(tag for tag in published if tag[1:] not in sections)
    assert not missing, (
        'Published CalVer tags without CHANGELOG section: '
        + ', '.join(missing)
    )
    print(f'All {len(published)} published v* tags have CHANGELOG sections')

previous = os.environ.get('OSPULSE_PREVIOUS_REF', '')
if previous and previous != '0' * 40:
    assert re.fullmatch(r'[a-f0-9]{40}', previous), 'Invalid previous commit'

    def git_exists(*args):
        return (
            subprocess.run(
                ['git', *args], cwd=root, capture_output=True
            ).returncode
            == 0
        )

    # После force-push previous-ref может быть недостижим, а в старом коммите
    # может не быть CHANGELOG.md; тогда сохранить проверку удалённых релизов
    # невозможно — пропускаем её с предупреждением, не роняя CI.
    if not git_exists('cat-file', '-e', previous + '^{commit}') or not git_exists(
        'cat-file', '-e', previous + ':CHANGELOG.md'
    ):
        print(
            'WARNING: OSPULSE_PREVIOUS_REF '
            + previous
            + ' is unreachable; skipping previous-releases check'
        )
    else:
        prior = subprocess.check_output(
            ['git', 'show', previous + ':CHANGELOG.md'],
            cwd=root,
            text=True,
        )
        assert set(releases(prior)) <= set(history), 'Previous CalVer releases were removed'

print('OSPulse CalVer fallback version:', version)
