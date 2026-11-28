import ast
import json
import re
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
assert (root / 'README.md').read_text().splitlines()[0] == '# OSPulse · ' + version
assert '## ' + version in (root / 'CHANGELOG.md').read_text()
print('OSPulse version:', version)
