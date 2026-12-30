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
import updater


def run(interactive=False):
    root = desktop.ROOT
    assert not any((root / path).exists() for path in ('Pro', 'ui/icons', 'game_data/public.json'))
    assert not desktop.PUBLIC_ICONS
    health = dict(checks=[dict(item='BetterGI-MCP', state='block', value='未连接', tip='可继续离线规划')],
                  blocks=['未连接'], setup=dict(installed=False, running=False))

    def simulate_download(job):
        job._progress(512, 1024)
        job.stop.wait(15)
        raise updater.Cancelled

    with tempfile.TemporaryDirectory() as tmp, \
            patch.object(Path, 'home', return_value=Path(tmp).resolve()), \
            patch.object(offline, 'local_dir', side_effect=lambda name: Path(tmp).resolve()/name), \
            patch.object(desktop.installer, 'default_path', return_value=''), \
            patch.object(updater.Updater, '_install', simulate_download), \
            patch.object(updater, 'latest', side_effect=[
                dict(latest='v9.9.9', available=True, notes='<img src=x onerror=alert(1)>'),
                dict(latest=updater.CURRENT, available=False,
                     notes='新增应用内更新。可在下载和校验期间取消，更新完成后重启生效。')]), \
            patch.object(service, 'health', return_value=health), \
            patch.object(service, 'windows', return_value=dict(installs=[],sid='S-1-0-0')), \
            patch.object(service, 'single', side_effect=AssertionError('禁止实机执行')) as dispatch, \
            desktop.Server() as server:
        server.desk.updater = updater.Updater(Path(tmp), server.operation)
        server.desk.updater.start()
        thread = threading.Thread(target=server.run)
        thread.start()
        try:
            url = server.origin+'/?token='+server.start_token
            if interactive:
                print(url, flush=True)
                thread.join(120)
            else:
                subprocess.run(['node','test_clean_clone.js'], cwd=root, input=json.dumps(dict(url=url,version=updater.CURRENT)),
                               text=True, check=True, timeout=60)
                assert len(server.desk.workspace.data['goals']) == 2
            dispatch.assert_not_called()
        finally:
            server.stop = True
            thread.join(5)


if __name__ == '__main__':
    run('--interactive' in sys.argv)
