"""Chrome acceptance test for a fresh source tree. No game, account or real user directories."""
from pathlib import Path
from unittest.mock import patch
import json
import subprocess
import sys
import tempfile
import threading

import desktop
import offline
import service


def run(interactive=False):
    root = desktop.ROOT
    assert not any((root / path).exists() for path in ('Pro', 'ui/icons', 'game_data/public.json'))
    assert not desktop.PUBLIC_ICONS
    health = dict(checks=[dict(item='BetterGI-MCP', state='block', value='未连接', tip='可继续离线规划')],
                  blocks=['未连接'], setup=dict(installed=False, running=False))
    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(Path, 'home', return_value=Path(tmp).resolve()), \
            patch.object(offline, 'local_dir', side_effect=lambda name: Path(tmp).resolve()/name), \
            patch.object(service, 'health', return_value=health), \
            patch.object(service, 'windows', return_value=dict(installs=[],sid='S-1-0-0')), \
            patch.object(service, 'single', side_effect=AssertionError('禁止实机执行')) as dispatch, \
            desktop.Server() as server:
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            url = server.origin+'/?token='+server.start_token
            if interactive:
                print(url, flush=True)
                thread.join(120)
            else:
                subprocess.run(['node','test_clean_clone.js'], cwd=root, input=json.dumps(dict(url=url)),
                               text=True, check=True, timeout=60)
                assert len(server.desk.workspace.data['goals']) == 2
            dispatch.assert_not_called()
        finally:
            server.stop = True
            thread.join(5)


if __name__ == '__main__':
    run('--interactive' in sys.argv)
