#!/usr/bin/env python3
"""Real native-autostart backend in temporary XDG roots; never starts a session."""
import importlib.machinery
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
from unittest.mock import patch

source = Path(sys.argv[1]).resolve()
manage = types.ModuleType('startup_manage')
manage.__file__ = str(source / 'scripts/manage')
importlib.machinery.SourceFileLoader(manage.__name__, manage.__file__).exec_module(manage)

with tempfile.TemporaryDirectory(prefix='icewine-startup-', dir='/tmp') as directory:
    root = Path(directory)
    config, data, system, state = (root / name for name in ('config', 'data', 'system', 'state'))
    for path in (config, data / 'applications', system / 'autostart'):
        path.mkdir(parents=True)
    env = dict(HOME=str(root), XDG_CONFIG_HOME=str(config), XDG_CONFIG_DIRS=str(system),
               XDG_DATA_HOME=str(data), XDG_DATA_DIRS=str(root / 'empty'), XDG_STATE_HOME=str(state),
               XDG_CURRENT_DESKTOP='Icewine:Hyprland', ICEWINE_STARTUP_ENTRY=str(source / 'session/manager.desktop'))
    tui = system / 'autostart/icewine-manager.desktop'
    tui.write_bytes((source / 'session/manager.desktop').read_bytes())
    host = system / 'autostart/policy.desktop'
    host.write_text('[Desktop Entry]\nType=Application\nName=Host policy\nExec=never-execute\n')
    app = data / 'applications/example.desktop'
    app.write_text('[Desktop Entry]\nType=Application\nName=Example Ω\nExec=never-execute --literal %U\nOnlyShowIn=Icewine;\nTerminal=true\n# preserve comment\n')
    private = config / 'autostart/personal.desktop'
    private.parent.mkdir()
    private.write_text('[Desktop Entry]\nType=Application\nName=Personal\nExec=never-execute\nHidden=true\nX-Custom=keep\n')
    invalid = config / 'autostart/invalid.desktop'
    invalid.write_text('invalid desktop entry\n')
    dangling = config / 'autostart/dangling.desktop'
    dangling.symlink_to(root / 'missing.desktop')
    directory_entry = config / 'autostart/directory.desktop'
    directory_entry.mkdir()
    fifo = config / 'autostart/pipe.desktop'
    os.mkfifo(fifo)
    for bad in (dangling, directory_entry, fifo):
        (host.parent / bad.name).write_bytes(host.read_bytes())
    def entries(): return {entry['id']: entry for entry in manage.startup_state(config, data)[1]}
    def toggle(identifier, revision=None):
        manage.main(['startup-toggle', revision or manage.startup_state(config, data)[0], identifier])
    def fails(operation, expected):
        try: operation()
        except (ValueError, OSError) as error: assert expected in str(error), str(error)
        else: raise AssertionError('Expected failure: ' + expected)
    with patch.dict(os.environ, env, clear=True):
        for bad in (invalid, dangling, directory_entry, fifo):
            entry = entries()[bad.name]
            assert entry['readonly'] and not entry['enabled'] and 'invalid entry' in entry['name']
            fails(lambda: toggle(bad.name), 'Read Only')
        assert entries()[tui.name]['enabled']
        toggle(tui.name)
        override = config / 'autostart' / tui.name
        assert override.read_bytes() == manage.STARTUP_TUI_MASK
        # A new invocation/session reads the same persistent override. Apply does
        # not own autostart: neither default-file tree contains this user mask.
        result = subprocess.run([sys.executable, str(source / 'scripts/manage'), 'startup-state'], env=dict(os.environ), capture_output=True, text=True, check=True)
        row = next(line.split('\t') for line in result.stdout.splitlines() if line.split('\t')[1] == tui.name.encode().hex())
        assert row[3] == 'false'
        toggle(tui.name)
        assert not override.exists()
        assert entries()[tui.name]['enabled']
        # A host change while masked is protected by revision and takes effect
        # when Icewine's own override is removed.
        toggle(tui.name)
        revision = manage.startup_state(config, data)[0]
        shipped_tui = tui.read_bytes()
        changed_tui = shipped_tui + b'Hidden=true\nX-Host=preserve\n'
        tui.write_bytes(changed_tui)
        fails(lambda: toggle(tui.name, revision), 'changed')
        assert override.read_bytes() == manage.STARTUP_TUI_MASK
        # A failed directory sync after guarded deletion restores the opt-out.
        sync = os.fsync
        calls = iter((False, True))
        def fail_first_sync(fd):
            if not next(calls, True):
                raise OSError('injected directory sync failure')
            return sync(fd)
        with patch.object(manage.os, 'fsync', side_effect=fail_first_sync):
            fails(lambda: toggle(tui.name), 'Previous settings retained')
        assert override.read_bytes() == manage.STARTUP_TUI_MASK
        toggle(tui.name)
        assert not override.exists()
        assert entries()[tui.name]['readonly'] and not entries()[tui.name]['enabled']
        assert tui.read_bytes() == changed_tui
        tui.write_bytes(shipped_tui)
        # A personal entry is toggled in place, even when it has the TUI's ID.
        override.write_bytes(shipped_tui + b'Hidden=true\nX-Custom=keep\n')
        toggle(tui.name)
        assert b'Hidden=false\nX-Custom=keep\n' in override.read_bytes()
        override.unlink()
        toggle(app.name)
        added = config / 'autostart' / app.name
        assert added.read_text() == app.read_text() + 'Hidden=false\n'
        toggle(app.name)
        assert 'Hidden=true' in added.read_text()
        assert not entries()[private.name]['enabled']
        toggle(private.name)
        assert 'X-Custom=keep' in private.read_text() and 'Hidden=false' in private.read_text()
        assert entries()[host.name]['readonly']
        fails(lambda: toggle(host.name), 'Read Only')
        revision = manage.startup_state(config, data)[0]
        added.write_text(added.read_text() + '# external edit\n')
        fails(lambda: toggle(app.name, revision), 'changed')
        saved = private.read_bytes()
        private.unlink()
        linked = root / 'host-owned.desktop'
        linked.write_bytes(saved)
        private.symlink_to(linked)
        assert entries()[private.name]['readonly'] and entries()[private.name]['name'] == 'Personal'
        fails(lambda: toggle(private.name), 'Read Only')
        assert linked.read_bytes() == saved
        # A concurrently changed entry must survive the final pre-commit check.
        commit = manage.default_commit
        def race(edits, **kwargs):
            added.write_text(added.read_text() + '# raced\n')
            return commit(edits, **kwargs)
        with patch.object(manage, 'default_commit', side_effect=race):
            fails(lambda: toggle(app.name), 'Previous settings retained')
        assert added.read_text().endswith('# raced\n')
        with patch.object(manage.subprocess, 'run') as launch:
            with patch.dict(os.environ, XDG_CURRENT_DESKTOP='IcewineOnboarding:Icewine:Hyprland'):
                manage.main(['startup-launch'])
            launch.assert_not_called()
            manage.main(['startup-launch'])
            launch.assert_called_once_with(['kitty', '--class', 'icewine-manager', '-e', 'icewine-manage'], check=True)
        with patch.dict(os.environ, ICEWINE_STARTUP_USER='another-user'), patch.object(manage.subprocess, 'run') as launch:
            manage.main(['startup-launch'])
            launch.assert_not_called()
        assert tui.read_bytes() == (source / 'session/manager.desktop').read_bytes()
        assert host.read_text().endswith('Exec=never-execute\n')
        tui.write_text(tui.read_text() + 'Hidden=true\n')
        assert entries()[tui.name]['readonly'] and not entries()[tui.name]['enabled']
        fails(lambda: toggle(tui.name), 'Read Only')

# The private session keeps the Icewine identity for shell services but gives
# the ordinary manager entry an unambiguous suppression marker before startup.
assert '-eD IcewineOnboarding:Icewine:Hyprland' in (source / 'packaging/arch/onboard').read_text()
assert 'session/manager.desktop "$pkgdir/etc/xdg/autostart/icewine-manager.desktop"' in (source / 'packaging/arch/PKGBUILD').read_text()
assert 'xdg/autostart/icewine-manager.desktop' in (source / 'modules/home.nix').read_text()
print('PASS: native startup persistence, add/remove, opt-outs, user/host ownership, concurrent edits, private bootstrap suppression and Nix user boundary')
