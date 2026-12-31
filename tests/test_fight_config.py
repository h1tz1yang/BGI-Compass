"""所有策略和目录均在临时目录内构造，不依赖 BetterGI 安装或游戏进程。"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src import fight_config as fight
from src import script_repo


class FightConfigTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / 'User/AutoFight'

    def strategy(self, filename, text):
        path = self.folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8-sig')
        return path

    def test_no_generation_or_install_api(self):
        for name in ('generate_strategy', 'install_strategy'):
            self.assertFalse(hasattr(fight, name))

    def test_missing_strategy_guides_to_repository_without_creating_files(self):
        from src.desktop_app import Desk
        desk = Desk(smoke=True, state_dir=self.root / 'state')
        desk.workspace.update(accountChars={'钟离': dict(level=80, talents=[1, 8, 8])})
        status = desk.fight_status(self.root)
        self.assertFalse(status['selected'])
        self.assertIn('BetterGI 脚本仓库订阅', status['hint'])
        self.assertIn('User/AutoFight', status['hint'])
        self.assertFalse(self.folder.exists())
        path = self.strategy('原有策略.txt', '钟离 e(hold)')
        before = path.read_bytes()
        status = desk.fight_status(self.root)
        self.assertEqual(status['selected'], '原有策略')
        self.assertEqual(status['hint'], '')
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_aliases_and_invalid_team(self):
        self.strategy('已有队伍.txt', '安娜丝塔夏 q()')
        match, = fight.match_strategies(self.root, [{'name': '冰神'}])
        self.assertEqual(match['kind'], 'exact')
        with self.assertRaises(ValueError):
            fight.match_strategies(self.root, [{'name': ''}])

    def test_ranking_body_first_then_filename_and_domain(self):
        self.strategy('队伍/钟离-胡桃-冰本.TXT', '# 测试\n帝君 e(hold),wait(0.3);胡桃 e(),attack(3)')
        self.strategy('钟离-胡桃.txt', '// 芙宁娜\n钟离 e\n胡桃 q,普攻(3)')
        self.strategy('普通.txt', '钟离 e()\n胡桃 e()')
        self.strategy('钟离-胡桃-假.txt', '钟离 e()')
        self.strategy('缺人.txt', '钟离 e()\n胡桃 e()\n行秋 q()')
        self.strategy('通用.txt', '钟离 e()\n胡桃 e()\n琴 q()')
        self.strategy('钟离-胡桃-不相干.txt', '芙宁娜 e()')
        self.strategy('别选.json', '钟离 e()\n胡桃 e()')
        (self.root / '其他.txt').write_text('钟离 e()', encoding='utf-8')
        matches = fight.match_strategies(self.root, {'chars': ['胡桃', '钟离']}, '冰本')
        self.assertEqual([m['name'] for m in matches],
                         ['钟离-胡桃-冰本', '钟离-胡桃', '普通', '缺人', '钟离-胡桃-假', '通用'])
        self.assertEqual([m['label'] for m in matches], ['完全匹配'] * 3 + ['部分匹配'] * 2 + ['通用兜底'])
        self.assertEqual(matches[3]['missing'], ['行秋'])
        self.assertEqual(matches[4]['uncovered'], ['胡桃'])
        self.assertEqual(matches[0]['relative'], 'User/AutoFight/队伍/钟离-胡桃-冰本.TXT')
        for item in matches:
            self.assertEqual(item['score'], sum(item['breakdown'].values()))

    def test_roster_and_round_commands(self):
        roster = dict.fromkeys(['行秋', '胡桃', '琴', '钟离', '丽莎'], {})
        self.strategy('两人.txt', '行秋 round(1,3-5),e(fast),q|round(2),walk(s, 0.2)\n胡桃 attack(2)')
        self.strategy('多人.txt', '\n'.join(name + ' e()' for name in roster))
        exact, generic = fight.match_strategies(self.root, {'accountChars': roster})
        self.assertEqual((exact['kind'], generic['kind']), ('exact', 'generic'))
        self.assertEqual(fight.match_strategies(self.root, []), [])

    def test_malformed_rounds_and_legacy_encoding(self):
        for index, cmd in enumerate(('round(3-1),e', 'round(0),q', 'round(1)', 'walk(s)', 'dash()')):
            self.strategy(f'错误{index}.txt', '琴 ' + cmd)
        (self.folder / '旧版.txt').write_text('琴 e，wait(0.3)，q', encoding='utf-16')
        match, = fight.match_strategies(self.root, ['琴'])
        self.assertEqual(match['name'], '旧版')

    def test_invalid_scripts_and_input(self):
        for index, content in enumerate(('', '// 钟离 e()', '当前角色 e()', 'e()', '钟离 attack()',
                                         '钟离 wait()', '钟离 wait(-1)', '钟离 loop()', '钟离 e(,q()')):
            self.strategy(f'钟离{index}.txt', content)
        (self.folder / '编码错误.txt').write_bytes(b'\xff\x80')
        self.assertEqual(fight.match_strategies(self.root, ['钟离']), [])

    def link_folder(self, outside):
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(outside), str(self.folder))
        else:
            self.folder.symlink_to(outside, target_is_directory=True)

    def test_directory_swapped_after_validation_is_rejected(self):
        name = next(iter(fight._GENERIC))
        outside = self.root / 'outside'
        outside.mkdir()
        self.folder.mkdir(parents=True)
        original = script_repo.checked
        def swap(*args):
            path = original(*args)
            self.folder.rename(self.root / 'old')
            self.link_folder(outside)
            return path
        with patch.object(script_repo,'checked',side_effect=swap), self.assertRaises((ValueError,OSError)):
            fight._publish(self.root,name,b'sample')
        self.assertEqual(list(outside.iterdir()),[])

    def test_directories_pinned_during_publish(self):
        name = next(iter(fight._GENERIC))
        self.folder.mkdir(parents=True)
        outside = self.root / 'outside'
        outside.mkdir()
        old = self.root / 'old'
        def try_swap(_):
            if os.name == 'nt':
                for folder in (self.folder, self.folder.parent, self.root):
                    with self.assertRaises(PermissionError):
                        folder.rename(folder.with_name(folder.name+'-renamed'))
            else:
                self.folder.rename(old)
                self.link_folder(outside)
            return 'stage'
        with patch.object(script_repo.secrets,'token_hex',side_effect=try_swap) as swap:
            self.assertTrue(fight._publish(self.root,name,b'sample'))
            swap.assert_called_once()
        self.assertEqual(list(outside.iterdir()),[])
        actual = self.folder if os.name=='nt' else old
        self.assertEqual((actual/name).read_bytes(),b'sample')
        self.assertEqual(list(actual.iterdir()),[actual/name])

    def test_concurrent_publisher_wins_without_overwrite(self):
        name = next(iter(fight._GENERIC))
        target = self.folder / name
        def publish_first(_):
            target.write_bytes(b'first')
            return 'stage'
        with patch.object(script_repo.secrets,'token_hex',side_effect=publish_first):
            self.assertFalse(fight._publish(self.root,name,b'second'))
        self.assertEqual(target.read_bytes(),b'first')
        self.assertEqual(list(self.folder.iterdir()),[target])

    def test_linked_directory_is_ignored(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / '外部.txt').write_text('琴 e()', encoding='utf-8')
        self.folder.parent.mkdir()
        self.link_folder(outside)
        self.assertEqual(fight.match_strategies(self.root, ['琴']), [])

    def test_linked_file_is_never_followed(self):
        self.folder.mkdir(parents=True)
        outside = self.root / 'outside.txt'
        outside.write_text('琴 e()', encoding='utf-8')
        link = self.folder / '策略.txt'
        try:
            link.symlink_to(outside)
        except OSError:
            # Windows 非开发者模式可能没有创建文件符号链接的权限。
            os.link(outside, link)
        self.assertEqual(fight.match_strategies(self.root, ['琴']), [])
        self.assertEqual(outside.read_text(encoding='utf-8'), '琴 e()')


if __name__ == '__main__':
    unittest.main()
