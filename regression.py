"""Run original Node scripts in an isolated, disposable export."""
import json, subprocess, tempfile, sys
from build import ROOT, export, PUBLIC, verify
from pathlib import Path


def run(patched=False):
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp)/'offline'
        export(target)
        if patched:
            from build import patch
            patch(target)
        # Synthetic, offline-only fixture for the contract test. Never ship it.
        entry = {'action':'leyline-mora','resinBudget':20,'teamName':'offline'}
        (target/'data/run_data/weekly_farming_schedule.json').write_text(
            json.dumps({'entries':[entry]*7,'defaultEntry':entry}),encoding='utf8')
        failures = []
        files = sorted(target.glob('test/*/*.js'))
        for p in files:
            if p.name == 'formal_configuration_test.js':
                continue  # Requires private settings + archived events; never run.
            proc = subprocess.run(['node', str(p)], cwd=target, capture_output=True, timeout=45)
            if proc.returncode:
                failures.append(p.name)
                print(p.name, (proc.stderr or proc.stdout).decode('utf8','replace')[:350])
        print(f'{len(files)-1-len(failures)} passed, {len(failures)} failed, 1 excluded / {len(files)} scripts')
        return len(failures)


if __name__ == '__main__':
    sys.exit(run('--patched' in sys.argv))

