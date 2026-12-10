import ast
import json
import re
import os
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
version = (root / 'VERSION').read_text().strip()
assert re.fullmatch(r'\d+\.\d+\.\d+', version), 'Invalid VERSION'

def python_version(path):
    tree = ast.parse((root / path).read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f'No VERSION in {path}')

assert python_version('agent/ospulse_agent.py') == version, 'Agent version mismatch'
assert python_version('backend/config/version.py') == version, 'Backend version mismatch'
assert json.loads((root / 'frontend/package.json').read_text())['version'] == version, 'Frontend version mismatch'
assert (root / 'README.md').read_text().splitlines()[0] == '# OSPulse · CalVer'

def releases(content):
    return re.findall(r'^## ((?:\d{2}\.\d{2}\.\d{2}\.\d+)|(?:\d+\.\d+\.\d+))(?:[ \t]+[^\n]*)?

history = releases((root / 'CHANGELOG.md').read_text())
assert len(history) == len(set(history)), 'Duplicate changelog version'
assert history and version in history, 'Fallback release must remain documented'
calver_history = [value for value in history if re.fullmatch(r'\d{2}\.\d{2}\.\d{2}\.\d+', value)]
semver_history = [value for value in history if re.fullmatch(r'\d+\.\d+\.\d+', value)]
assert calver_history == sorted(calver_history, key=lambda v: tuple(map(int, v.split('.'))), reverse=True), 'CalVer release order'
assert semver_history == sorted(semver_history, key=lambda v: tuple(map(int, v.split('.'))), reverse=True), 'SemVer release order'
previous = os.environ.get('OSPULSE_PREVIOUS_REF', '')
if previous and previous != '0' * 40:
    assert re.fullmatch(r'[a-f0-9]{40}', previous), 'Invalid previous commit'
    prior = subprocess.check_output(['git', 'show', previous + ':CHANGELOG.md'], cwd=root, text=True)
    assert set(releases(prior)) <= set(history), 'Previous changelog releases were removed'
print('OSPulse version:', version)
, content, re.M)

history = releases((root / 'CHANGELOG.md').read_text())
assert len(history) == len(set(history)), 'Duplicate changelog version'
assert history and history[0] == version, 'Current release must be first in CHANGELOG'
assert history == sorted(history, key=lambda v: tuple(map(int, v.split('.'))), reverse=True), 'Release order'
previous = os.environ.get('OSPULSE_PREVIOUS_REF', '')
if previous and previous != '0' * 40:
    assert re.fullmatch(r'[a-f0-9]{40}', previous), 'Invalid previous commit'
    prior = subprocess.check_output(['git', 'show', previous + ':CHANGELOG.md'], cwd=root, text=True)
    assert set(releases(prior)) <= set(history), 'Previous changelog releases were removed'
print('OSPulse version:', version)
