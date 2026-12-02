"""Check existing Codex wukong hooks; migrate to version-stable shims only with --apply."""
import argparse
import copy
import json
import os
import re
import tempfile
from pathlib import Path

from global_instructions import ConfigurationError, write_preserving

PLUGIN = Path(__file__).resolve().parents[3]
SCRIPTS = ('skills/prompt-sharpen/scripts/improve_hook.py', 'hooks/journal.py',
           'hooks/session_check.py', 'hooks/git_guard.py')
SHIM_DIR_NAME = 'wukong-hooks'
SHIM_VERSION = 1
SEMVER_RE = re.compile(r'^(\d+)\.(\d+)\.(\d+)$')
SHIM_BY_SCRIPT = {
    'skills/prompt-sharpen/scripts/improve_hook.py': 'improve_hook.py',
    'hooks/journal.py': 'journal.py',
    'hooks/session_check.py': 'session_check.py',
    'hooks/git_guard.py': 'git_guard.py',
}
PYTHON = r'(?:python(?:3)?|py(?: -3)?)'
COMMAND = re.compile(r'^\s*' + PYTHON + r'\s+"([^"\r\n]+)"'
                     r'(?:\s*\|\|\s*' + PYTHON + r'\s+"([^"\r\n]+)")?\s*$')


def fallback_plugin_for(codex_dir, plugin_root=PLUGIN):
    """Omit fallback only when plugin_root is a SemVer entry the shim scans dynamically."""
    resolved = Path(plugin_root).resolve()
    expected_parent = (Path(codex_dir) / 'plugins' / 'cache' / 's-skills' / 'wukong').resolve()
    if resolved.parent == expected_parent and SEMVER_RE.fullmatch(resolved.name):
        return ''
    return resolved.as_posix()


def render_shim(relative_script, fallback_plugin=''):
    """Generate a tiny, self-contained launcher that resolves the latest cached wukong version."""
    return (
        '#!/usr/bin/env python3\n'
        '"""Stable wukong hook launcher for Codex (resolves latest plugin version at runtime)."""\n'
        f'# wukong-shim-version: {SHIM_VERSION}\n'
        'import re\n'
        'import runpy\n'
        'import sys\n'
        'from pathlib import Path\n'
        '\n'
        f'TARGET = {json.dumps(relative_script)}\n'
        f'FALLBACK_PLUGIN = {json.dumps(fallback_plugin)}\n'
        'SEMVER_RE = re.compile(r"^(\\d+)\\.(\\d+)\\.(\\d+)$")\n'
        '\n'
        '\n'
        'def _find_target():\n'
        '    codex_home = Path(__file__).resolve().parent.parent\n'
        '    cache_root = codex_home / "plugins" / "cache" / "s-skills" / "wukong"\n'
        '    best = None\n'
        '    if cache_root.is_dir():\n'
        '        for child in cache_root.iterdir():\n'
        '            match = SEMVER_RE.fullmatch(child.name)\n'
        '            if not match or not child.is_dir():\n'
        '                continue\n'
        '            candidate = child / TARGET\n'
        '            if candidate.is_file():\n'
        '                ver = (int(match.group(1)), int(match.group(2)), int(match.group(3)))\n'
        '                if best is None or ver > best[0]:\n'
        '                    best = (ver, candidate)\n'
        '    if best is not None:\n'
        '        return best[1]\n'
        '    if FALLBACK_PLUGIN:\n'
        '        candidate = Path(FALLBACK_PLUGIN) / TARGET\n'
        '        if candidate.is_file():\n'
        '            return candidate\n'
        '    return None\n'
        '\n'
        '\n'
        'def main():\n'
        '    try:\n'
        '        target = _find_target()\n'
        '        if target is None:\n'
        '            return\n'
        '        shim_dirs = {str(Path(__file__).parent), str(Path(__file__).resolve().parent)}\n'
        '        sys.path[:] = [p for p in sys.path if p not in shim_dirs]\n'
        '        sys.path.insert(0, str(target.parent))\n'
        '        sys.argv[0] = str(target)\n'
        '        runpy.run_path(str(target), run_name="__main__")\n'
        '    except SystemExit:\n'
        '        raise\n'
        '    except Exception:\n'
        '        return\n'
        '\n'
        '\n'
        'if __name__ == "__main__":\n'
        '    main()\n'
    )


def script_name(path):
    """Recognize shipped scripts under plugin dirs or the stable wukong-hooks shim dir."""
    normalized = path.replace('\\', '/')
    for relative in SCRIPTS:
        pattern = r'.+/(?:s-atlas|s-wukong|wukong)(?:/\d+\.\d+\.\d+)?/' + re.escape(relative)
        if re.fullmatch(pattern, normalized):
            return relative
        shim_pattern = r'.+/' + re.escape(SHIM_DIR_NAME) + '/' + re.escape(SHIM_BY_SCRIPT[relative])
        if re.fullmatch(shim_pattern, normalized):
            return relative
    return None


def _mentions_unquoted_script(command):
    normalized = command.replace('\\', '/')
    for relative in SCRIPTS:
        if re.search(r'/(?:s-atlas|s-wukong|wukong)(?:/\d+\.\d+\.\d+)?/' + re.escape(relative), normalized):
            return True
        if '/' + SHIM_DIR_NAME + '/' + SHIM_BY_SCRIPT[relative] in normalized:
            return True
    return False


def migrate_command(command, shim_dir=None):
    """Return (replacement, script, ambiguous); do not rewrite custom shell commands."""
    if not isinstance(command, str):
        return command, None, False
    mentioned = [script_name(path) for path in re.findall(r'"([^"\r\n]+)"', command)]
    mentioned = [name for name in mentioned if name]
    if not mentioned:
        return command, None, _mentions_unquoted_script(command)
    match = COMMAND.fullmatch(command)
    if not match:
        return command, None, True
    paths = [path for path in match.groups() if path is not None]
    names = [script_name(path) for path in paths]
    if not all(names) or len(set(names)) != 1:
        return command, None, True
    target_path = (
        (Path(shim_dir) / SHIM_BY_SCRIPT[names[0]]).as_posix()
        if shim_dir is not None
        else (PLUGIN / names[0]).as_posix()
    )
    replacement = command
    for path in paths:
        replacement = replacement.replace('"' + path + '"', '"' + target_path + '"')
    return replacement, names[0], False


def _atomic_write_shim(path, content):
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(content)
        if os.name != 'nt':
            try:
                os.chmod(tmp, 0o755)
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def inspect_hooks(value, shim_dir=None, fallback_plugin=''):
    """Build a migration preview, preserving unrelated events, commands and metadata."""
    if not isinstance(value, dict) or not isinstance(value.get('hooks', {}), dict):
        raise ConfigurationError('Expected a JSON object with a hooks object')
    updated = copy.deepcopy(value)
    changes, manual, shim_changes = [], [], []
    referenced_scripts = []
    prompt_recording = False
    for event, groups in updated.get('hooks', {}).items():
        if not isinstance(groups, list):
            raise ConfigurationError('Hook event entries must be arrays')
        for group_index, group in enumerate(groups):
            if not isinstance(group, dict) or not isinstance(group.get('hooks', []), list):
                raise ConfigurationError('Expected hook groups containing a hooks array')
            for index, hook in enumerate(group.get('hooks', [])):
                if not isinstance(hook, dict) or hook.get('type') != 'command':
                    continue
                for field in ('command', 'commandWindows'):
                    before = hook.get(field)
                    after, script, ambiguous = migrate_command(before, shim_dir=shim_dir)
                    location = '%s:%d:%d:%s' % (event, group_index, index, field)
                    if ambiguous:
                        manual.append(location)
                    if script and script not in referenced_scripts:
                        referenced_scripts.append(script)
                    if event == 'UserPromptSubmit' and script in (SCRIPTS[0], 'hooks/journal.py'):
                        prompt_recording = True
                    if before != after:
                        hook[field] = after
                        target = str(Path(shim_dir) / SHIM_BY_SCRIPT[script]) if shim_dir is not None else str(PLUGIN / script)
                        changes.append(dict(location=location, script=script, target=target))
    if shim_dir is not None and referenced_scripts:
        shim_root = Path(shim_dir)
        if shim_root.is_symlink():
            raise ConfigurationError('Shim directory is a symlink; inspect its destination before updating')
        if shim_root.exists() and not shim_root.is_dir():
            raise ConfigurationError('Shim path exists and is not a directory: ' + str(shim_root))
        for script in referenced_scripts:
            shim_path = shim_root / SHIM_BY_SCRIPT[script]
            if shim_path.is_symlink():
                raise ConfigurationError('Shim file is a symlink; inspect its destination before updating')
            if shim_path.exists() and not shim_path.is_file():
                raise ConfigurationError('Shim path exists and is not a file: ' + str(shim_path))
            expected = render_shim(script, fallback_plugin)
            current = None
            if shim_path.is_file():
                try:
                    current = shim_path.read_text(encoding='utf-8')
                except (OSError, UnicodeDecodeError):
                    current = None
            if current != expected:
                shim_changes.append(dict(script=script, target=str(shim_path)))
    status = ('manual_review' if manual else 'outdated' if (changes or shim_changes)
              else 'configured' if prompt_recording else 'missing')
    return updated, dict(status=status, changes=changes, shim_changes=shim_changes,
                         manual_review=manual, prompt_recording=prompt_recording)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError('Duplicate JSON key: ' + key)
        result[key] = value
    return result


def sync_hooks(home, codex_home=None, apply=False):
    """Check without writes; explicit migration installs stable shims, keeps a backup, and rejects unsafe files."""
    raw_dir = Path(codex_home).expanduser() if codex_home else Path(home).expanduser() / '.codex'
    directory = Path(os.path.abspath(str(raw_dir)))
    path = directory / 'hooks.json'
    shim_dir = directory / SHIM_DIR_NAME
    if path.is_symlink():
        raise ConfigurationError('Hooks file is a symlink; inspect its destination before updating')
    result = dict(status='missing', target=str(path), shim_dir=str(shim_dir), changed=False)
    if not path.exists():
        return result
    original = path.read_bytes()
    value = json.loads(original.decode('utf-8-sig'), object_pairs_hook=unique_object)
    fallback = fallback_plugin_for(directory)
    updated, preview = inspect_hooks(value, shim_dir=shim_dir, fallback_plugin=fallback)
    result.update(preview)
    if not apply or preview['status'] != 'outdated':
        return result
    needed_scripts = sorted({item['script'] for item in preview['changes'] + preview['shim_changes']})
    for script in needed_scripts:
        source_script = PLUGIN / script
        if not source_script.is_file():
            raise ConfigurationError('Replacement script is missing: ' + str(source_script))
    if preview['shim_changes']:
        if shim_dir.is_symlink():
            raise ConfigurationError('Shim directory is a symlink; inspect its destination before updating')
        shim_dir.mkdir(parents=True, exist_ok=True)
        for item in preview['shim_changes']:
            shim_path = Path(item['target'])
            if shim_path.is_symlink():
                raise ConfigurationError('Shim file is a symlink; inspect its destination before updating')
            _atomic_write_shim(shim_path, render_shim(item['script'], fallback))
    if preview['changes']:
        text = json.dumps(updated, ensure_ascii=False, indent=2) + '\n'
        if b'\r\n' in original:
            text = text.replace('\n', '\r\n')
        encoded = text.encode('utf-8')
        if original.startswith(b'\xef\xbb\xbf'):
            encoded = b'\xef\xbb\xbf' + encoded
        write_preserving(path, original, encoded)
        result['backup'] = str(path.with_name(path.name + '.wukong.bak'))
        result['approval_required'] = True
    else:
        result['approval_required'] = False
    result.update(status='configured' if preview['prompt_recording'] else 'missing', changed=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--home', type=Path, default=Path.home())
    parser.add_argument('--codex-home', type=Path, default=os.environ.get('CODEX_HOME') or None)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        result = sync_hooks(args.home, args.codex_home, args.apply)
    except (ConfigurationError, OSError, UnicodeError, ValueError) as error:
        print(json.dumps(dict(status='error', changed=False, error=str(error))))
        return 1
    print(json.dumps(result))
    return 0 if result['status'] == 'configured' else 2


if __name__ == '__main__':
    raise SystemExit(main())
