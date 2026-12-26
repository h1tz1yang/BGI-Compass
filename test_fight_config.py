"""所有策略和目录均在临时目录内构造，不依赖 BetterGI 安装或游戏进程。"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fight_config as fight
import game_data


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

    def test_no_scripts_generate_install_and_match(self):
        team = ['冰神', '达妮卡', '芙宁娜']
        self.assertEqual(fight.match_strategies(self.root, team), [])
        self.assertFalse(self.folder.exists())
        result = fight.generate_strategy(team, game_data.catalog())
        self.assertIn('安娜丝塔夏 ', result['content'])
        self.assertNotIn('冰神', result['content'])
        self.assertIn('生成基础循环', result['message'])
        self.assertFalse(self.folder.exists())
        installed = fight.install_strategy(self.root, result['name'], result['content'])
        self.assertEqual(installed['status'], 'created')
        self.assertEqual(Path(installed['path']).read_bytes(), result['content'].encode())
        match, = fight.match_strategies(self.root, team)
        self.assertEqual(match['kind'], 'exact')
        self.assertEqual(match['path'], installed['path'])

    def test_native_commands_and_roles(self):
        result = fight.generate_strategy(['那维莱特', '芙宁娜', '白术', '钟离'], {})
        self.assertEqual(result['roles'], {'钟离': '护盾', '白术': '治疗', '芙宁娜': '后台辅助', '那维莱特': '主C'})
        lines = result['content'].splitlines()
        self.assertEqual([line.split(' ')[0] for line in lines], ['钟离', '白术', '芙宁娜', '那维莱特'])
        self.assertTrue(lines[0].startswith('钟离 e(hold)'))
        self.assertTrue(lines[-1].endswith('charge(3)'))
        for line in lines:
            self.assertRegex(line, r'^\S+ e\((hold)?\),wait\(0\.4\),q\(\)(,wait\(0\.4\),charge\(3\))?$')

    def test_different_parties(self):
        for names in (['琴'], ['行秋', '胡桃'], ['纳西妲', '久岐忍', '艾尔海森'],
                      ['雷电将军', '香菱', '班尼特', '行秋']):
            with self.subTest(team=names):
                plan = fight.generate_strategy(names, {})
                self.assertEqual(len(plan['content'].splitlines()), len(names))
                self.assertEqual(plan['content'].count('attack(4)'), 1)
                self.assertEqual(set(plan['roles']), set(names))
                self.assertEqual(list(plan['roles'].values()).count('主C'), 1)
        team = [{'name': '安柏', 'element': '火', 'weaponType': '弓'},
                {'name': '丽莎', 'element': '雷', 'weaponType': '法器'}]
        self.assertEqual(fight.generate_strategy(team, {})['roles']['丽莎'], '主C')

    def test_bad_team(self):
        for team in ([], ['钟离', '帝君'], ['不存在'], ['当前角色'], ['钟离 e();琴'],
                     ['琴', '安柏', '凯亚', '丽莎', '钟离']):
            with self.subTest(team=team), self.assertRaises(ValueError):
                fight.generate_strategy(team, {'chars': {'不存在': {}}})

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
            with self.subTest(content=content), self.assertRaises(ValueError):
                fight.install_strategy(self.root, '无效', content)
        (self.folder / '编码错误.txt').write_bytes(b'\xff\x80')
        self.assertEqual(fight.match_strategies(self.root, ['钟离']), [])
        for content in ('钟离 wait(9999)', '钟离 e(wait)', '钟离 keydown(w)', '钟离 e();胡桃 quit()'):
            with self.assertRaises(ValueError):
                fight.install_strategy(self.root, '不受支持', content)

    def test_existing_file_is_never_overwritten(self):
        path = self.strategy('我的队伍.txt', '手写内容')
        before = path.read_bytes()
        for overwrite in (False, True):
            result = fight.install_strategy(self.root, '我的队伍.txt', '琴 q()', overwrite=overwrite)
            self.assertEqual(result['status'], 'exists')
            self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.folder.iterdir()), [path])

    def test_unsafe_names_and_root(self):
        for name in ('', '.txt', '..', '../逃逸', r'..\逃逸', 'a/b', r'C:\逃逸', '/逃逸', 'a:b',
                     'NUL.txt', 'CON', 'com1.txt', 'a.', 'a ', 'a\x00', 'a\nb', '*.txt'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                fight.install_strategy(self.root, name, '钟离 e()')
        with self.assertRaises(ValueError):
            fight.install_strategy(self.root / '子目录/..', '策略', '钟离 e()')
        self.assertFalse(self.folder.exists())

    def test_protected_before_filesystem_access(self):
        with patch.object(fight, 'checked', side_effect=AssertionError('不得访问真实目录')):
            for root in (r'D:\BetterGI', r'd:\BETTERGI\User', 'D:/bettergi/nested'):
                with self.subTest(root=root), self.assertRaisesRegex(ValueError, '受保护'):
                    fight.install_strategy(root, '测试', '琴 e()')
        with patch('onboarding.PROTECTED', self.root):
            with self.assertRaises(ValueError):
                fight.install_strategy(self.root, '测试', '琴 e()')
        self.assertFalse(self.folder.exists())

    def test_linked_directory_is_ignored_and_cannot_be_written(self):
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / '外部.txt').write_text('琴 e()', encoding='utf-8')
        self.folder.parent.mkdir()
        if os.name == 'nt':
            import _winapi
            _winapi.CreateJunction(str(outside), str(self.folder))
        else:
            self.folder.symlink_to(outside, target_is_directory=True)
        self.assertEqual(fight.match_strategies(self.root, ['琴']), [])
        with self.assertRaises(ValueError):
            fight.install_strategy(self.root, '测试', '琴 e()')
        self.assertFalse((outside / '测试.txt').exists())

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
            result = fight.install_strategy(self.root, '策略', '胡桃 e()', overwrite=True)
            self.assertEqual(result['status'], 'exists')
        else:
            with self.assertRaises(ValueError):
                fight.install_strategy(self.root, '策略', '胡桃 e()', overwrite=True)
        self.assertEqual(fight.match_strategies(self.root, ['琴']), [])
        self.assertEqual(outside.read_text(encoding='utf-8'), '琴 e()')


if __name__ == '__main__':
    unittest.main()
