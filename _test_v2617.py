"""V2.6.17 regression tests.

This release replaces the five-step self-report wizard with a one-choice flow whose
lights are driven by the program itself, and adds 豆包工作 (Doubao Work) as a
supported Agent through its official STDIO custom connector.

  1. 豆包 is a first-class Agent: registered, probed, notified, verified;
  2. the wizard no longer asks the user to confirm what only the Agent knows;
  3. red lights are produced by real checks (probe / receipt), not by timers alone;
  4. the dialog still renders headless without raising.

Run: python -m unittest _test_v2617 -v
"""
import json, os, subprocess, sys, unittest
from pathlib import Path

import agent_connect as ac
import agent_guide as gd
import task_notify as tn

BASE = Path(__file__).resolve().parent


class DoubaoAgentTests(unittest.TestCase):
    def test_doubao_is_registered_everywhere(self):
        self.assertEqual(tn.AGENT_NAMES.get('doubao'), '豆包工作')
        self.assertIn('doubao', gd.AGENTS)
        self.assertIn('doubao', ac.NAMES)
        self.assertEqual(ac.NAMES['doubao'], '豆包工作')
        self.assertNotIn('doubao', ac.locations())  # UI-configured: no file we may write

    def test_doubao_form_matches_connector_dialog(self):
        form = ac.doubao_form('doubao')
        for field in ('伺服器名稱：axi', 'STDIO', '運行命令：',
                      '參數 1：', '參數 2：--agent doubao', '環境變數：留空'):
            self.assertIn(field, form)
        self.assertNotIn('agent_mcp.py --agent doubao', form)  # args must remain separate fields

    def test_doubao_fields_are_paste_ready_one_by_one(self):
        fields = ac.doubao_fields('doubao')
        copyable = [f['value'] for f in fields if f['copy']]
        self.assertEqual(len(copyable), 4)
        self.assertEqual(copyable[0], 'axi')
        self.assertTrue(copyable[1].lower().endswith('python.exe') or 'python' in copyable[1].lower())
        self.assertIn(Path(copyable[2]).name, ('axi_mcp_stable.py', 'agent_mcp.py'))
        self.assertEqual(copyable[3], '--agent doubao')
        self.assertEqual(ac.doubao_fields()[0]['copy'], True)
        self.assertFalse(ac.doubao_fields()[1]['copy'])

    def test_doubao_source_has_its_own_filter(self):
        self.assertFalse(tn.accepted({'source': '豆包工作', 'status': 'completed'},
                                     {'sources': {'doubao': False}}))
        self.assertTrue(tn.accepted({'source': '豆包工作', 'status': 'completed'},
                                    {'sources': {'other': False}}))
        self.assertIn('source 填 豆包工作', ac.long_rule_text('doubao'))

    def test_doubao_server_is_bound_to_its_own_agent(self):
        entry = ac.server(key='doubao')
        self.assertEqual(entry['args'][-2:], ['--agent', 'doubao'])
        self.assertTrue(entry['command'].lower().endswith('python.exe') or 'python' in entry['command'].lower())

    def test_doubao_probe_exposes_all_three_tools(self):
        self.assertTrue(gd.probe(agent='doubao'))

    def test_doubao_passes_verification_state_machine(self):
        key = 'doubao'
        tn.reset_verification(key)
        record = tn.start_verification(key)
        self.assertEqual(tn.verification_state(key), '等待 Agent 實際呼叫')
        ident = tn.verify_call(key, record['token'])
        self.assertTrue(ident)
        self.assertEqual(tn.verification_state(key), '已收到回執，等待舉牌')
        event = {'verify_agent': key, 'verify_token': record['token'], 'id': ident}
        self.assertTrue(tn.mark_verification_painted(tn.ROOT, event))
        self.assertEqual(tn.verification_state(key), '已驗證：阿蜥已舉牌')
        tn.reset_verification(key)

    def test_doubao_board_says_so(self):
        text = tn.board_text({'verify_agent': 'doubao', 'source': '豆包工作', 'title': '', 'text': ''},
                             {'board': {'max_lines': 3}})
        self.assertIn('豆包', text)
        self.assertIn('連動成功', text)

    def test_doubao_instructions_point_at_official_entry(self):
        text = gd.instructions('doubao')
        for needle in ('技能', '新建自定義連接器', 'STDIO', '包含的操作'):
            self.assertIn(needle, text)


class WizardRedesignTests(unittest.TestCase):
    def setUp(self):
        self.src = (BASE / 'agent_connect.py').read_text(encoding='utf-8')

    def test_no_self_report_steps_left(self):
        for gone in ('我已看到', '我已關閉舊對話', '我已貼上', '確認已信任'):
            self.assertNotIn(gone, self.src)

    def test_lights_are_program_checked(self):
        for needle in ("guide.probe(agent=key)", "notify.verification_state(key)",
                       "notify.start_verification(key", "notify.reset_verification(key)",
                       "QTimer.singleShot(400,start)"):
            self.assertIn(needle, self.src)

    def test_red_lights_carry_a_fix(self):
        self.assertIn('紅燈', self.src)
        self.assertIn('綠燈', self.src)
        self.assertIn("c3['btn'].setText('重新產生驗證碼')", self.src)
        self.assertIn('重試', self.src)

    def test_only_undocumented_agents_are_ui_configured(self):
        self.assertTrue(ac._manual('doubao'))
        self.assertTrue(ac._manual('workbuddy'))
        self.assertFalse(ac._manual('claude'))
        self.assertFalse(ac._manual('codex'))

    def test_dialog_renders_offscreen(self):
        code = (
            "import os,sys;os.environ['QT_QPA_PLATFORM']='offscreen';"
            "sys.path.insert(0,r'%s');"
            "from PySide6.QtWidgets import QApplication,QWidget;"
            "from PySide6.QtCore import QTimer;import agent_connect;app=QApplication([]);\n"
            "class P(QWidget):\n"
            " def __init__(self):\n"
            "  super().__init__();self.cfg={'agent_setup':{'agent':'doubao'}}\n"
            "  self.saved=0\n"
            " def _save_agent_setup(self):self.saved+=1\n"
            "QTimer.singleShot(4200,lambda:[w.accept() for w in app.topLevelWidgets() if w.isVisible()]);"
            "agent_connect.show(P(),first=True);print('ok')" % str(BASE).replace('\\', '\\\\'))
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=90)
        self.assertIn('ok', out.stdout, out.stderr[-800:])


class VersionTests(unittest.TestCase):
    def test_every_version_string_is_2617(self):
        for name in ('main.py', 'launch.py', 'agent_guide.py', 'agent_mcp.py', 'task_notify.py'):
            text = (BASE / name).read_text(encoding='utf-8')
            self.assertNotIn('2.6.16', text, name)
        self.assertIn('V2.6.17', (BASE / 'main.py').read_text(encoding='utf-8'))

    def test_launchers_are_2617(self):
        for name in ('START_AXI_2617_WINDOWS.bat', 'START_AXI_2617_LIGHT_WINDOWS.bat',
                     'START_AXI_2617_MAC.command', 'START_AXI_2617_LIGHT_MAC.command'):
            self.assertTrue((BASE / name).is_file(), name)
            self.assertFalse((BASE / name.replace('2617', '2616')).exists(), name)


if __name__ == '__main__':
    unittest.main(verbosity=2)
