"""V2.6.17 regression tests.

This release replaces the five-step self-report wizard with a one-choice flow whose
lights are driven by the program itself, and adds 豆包工作 (Doubao Work) as a
supported Agent through AXI's loopback HTTP MCP endpoint (two paste fields:
server name + URL).

  1. 豆包 is a first-class Agent: registered, probed, notified, verified;
  2. the wizard no longer asks the user to confirm what only the Agent knows;
  3. red lights are produced by real checks (probe / receipt), not by timers alone;
  4. the dialog still renders headless without raising.

Run: python -m unittest _test_v2617 -v
"""
import json, os, subprocess, sys, tempfile, unittest, unittest.mock
from pathlib import Path

import agent_connect as ac
import agent_guide as gd
import mcp_http
import task_notify as tn

BASE = Path(__file__).resolve().parent


def tearDownModule():
    mcp_http.stop()


class DoubaoAgentTests(unittest.TestCase):
    def test_doubao_is_registered_everywhere(self):
        self.assertEqual(tn.AGENT_NAMES.get('doubao'), '豆包工作')
        self.assertIn('doubao', gd.AGENTS)
        self.assertIn('doubao', ac.NAMES)
        self.assertEqual(ac.NAMES['doubao'], '豆包工作')
        self.assertNotIn('doubao', ac.locations())  # UI-configured: no file we may write

    def test_doubao_form_matches_connector_dialog(self):
        form = ac.doubao_form('doubao')
        for field in ('服务器名称：axi', '传输类型：HTTP', '服务器 URL：http://127.0.0.1:',
                      '自定义 Headers：留空'):
            self.assertIn(field, form)
        for gone in ('STDIO', '運行命令', '參數 1', '參數 2', '環境變數'):
            self.assertNotIn(gone, form)

    def test_doubao_fields_are_paste_ready_one_by_one(self):
        fields = ac.doubao_fields('doubao')
        copyable = [f['value'] for f in fields if f['copy']]
        self.assertEqual(len(copyable), 2)
        self.assertEqual(copyable[0], 'axi')
        self.assertEqual(copyable[1], ac.doubao_url())
        self.assertTrue(copyable[1].startswith('http://127.0.0.1:'))
        self.assertTrue(copyable[1].endswith('/mcp'))
        self.assertEqual(fields[1]['value'], 'HTTP')
        self.assertFalse(fields[1]['copy'])
        self.assertFalse(fields[3]['copy'])

    def test_doubao_source_has_its_own_filter(self):
        self.assertFalse(tn.accepted({'source': '豆包工作', 'status': 'completed'},
                                     {'sources': {'doubao': False}}))
        self.assertTrue(tn.accepted({'source': '豆包工作', 'status': 'completed'},
                                    {'sources': {'other': False}}))
        self.assertIn('source 填 豆包工作', ac.long_rule_text('doubao'))

    def test_doubao_http_endpoint_is_loopback_and_complete(self):
        info = mcp_http.ensure_running()
        self.assertTrue(info['url'].startswith('http://127.0.0.1:'))
        self.assertTrue(info['url'].endswith('/mcp'))
        self.assertTrue(mcp_http.probe(info['url']))
        listed = mcp_http.rpc('tools/list', {}, url_value=info['url'], request_id=9)
        names = {t['name'] for t in listed['result']['tools']}
        self.assertEqual(names, {'axi_notify', 'axi_deleted', 'axi_verify'})
        listed_notification = mcp_http.rpc('notifications/initialized', None, url_value=info['url'], request_id=None)
        self.assertEqual(listed_notification, {})  # notifications return 202 with empty body

    def test_doubao_probe_exposes_all_three_tools(self):
        self.assertTrue(gd.probe(agent='doubao'))

    def test_doubao_passes_verification_state_machine(self):
        key = 'doubao'
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tn.reset_verification(key, root=root)
            record = tn.start_verification(key, root=root)
            self.assertEqual(tn.verification_state(key, root=root), '等待 Agent 實際呼叫')
            ident = tn.verify_call(key, record['token'], root=root)
            self.assertTrue(ident)
            self.assertEqual(tn.verification_state(key, root=root), '已收到回執，等待舉牌')
            event = {'verify_agent': key, 'verify_token': record['token'], 'id': ident}
            self.assertTrue(tn.mark_verification_painted(root, event))
            self.assertEqual(tn.verification_state(key, root=root), '已驗證：阿蜥已舉牌')
            tn.reset_verification(key, root=root)

    def test_doubao_board_says_so(self):
        text = tn.board_text({'verify_agent': 'doubao', 'source': '豆包工作', 'title': '', 'text': ''},
                             {'board': {'max_lines': 3}})
        self.assertIn('豆包', text)
        self.assertIn('連動成功', text)

    def test_doubao_instructions_point_at_official_entry(self):
        text = gd.instructions('doubao')
        for needle in ('插件 · 技能', '新建自定義連接器', 'HTTP', '服务器 URL', '包含的操作'):
            self.assertIn(needle, text)
        for gone in ('夥伴', '技能 · 連接器', '技能·連接器'):
            self.assertNotIn(gone, text)
        self.assertNotIn('STDIO', text)

    def test_doubao_takeover_prompt_installs_verifies_and_sets_rule(self):
        token = 'a' * 32
        url = 'http://127.0.0.1:47653/mcp'
        text = ac.doubao_takeover_prompt(url=url, token=token)
        for needle in ('接管我的桌面', '不要只给我操作步骤', '插件 · 技能', '新建自定义连接器',
                       '服务器名称 axi', '传输类型 HTTP', '服务器 URL ' + url, '自定义 Headers 留空',
                       'axi_notify', 'axi_deleted', 'axi_verify', '{"token": "' + token + '"}',
                       '本地电脑', '@axi', 'source 填 豆包工作'):
            self.assertIn(needle, text)
        self.assertIn('不要调用 axi_notify', text)
        self.assertIn('不要用终端脚本或文字模拟', text)

    def test_doubao_takeover_send_only_when_foreground_verified(self):
        with unittest.mock.patch.object(ac, 'doubao_app_path', return_value=''):
            self.assertEqual(ac.send_clipboard_to_doubao(), 'no-app')
        with unittest.mock.patch.object(ac, 'doubao_app_path', return_value='Doubao.exe'), \
             unittest.mock.patch.object(ac, 'focus_doubao_window', return_value=False):
            self.assertEqual(ac.send_clipboard_to_doubao(wait=0), 'unfocused')
        with unittest.mock.patch.object(ac, 'doubao_app_path', return_value='Doubao.exe'), \
             unittest.mock.patch.object(ac, 'focus_doubao_window', return_value=True), \
             unittest.mock.patch.object(ac, '_is_doubao_foreground', return_value=False):
            self.assertEqual(ac.send_clipboard_to_doubao(wait=0), 'unfocused')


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

    def test_doubao_one_click_launches_takeover(self):
        self.assertIn('一鍵接管桌面自動安裝', self.src)
        self.assertIn('doubao_takeover_prompt(token=record[\'token\'])', self.src)
        self.assertIn('send_clipboard_to_doubao(submit=True,wait=0.8)', self.src)
        auto = (BASE / 'agent_autolink.py').read_text(encoding='utf-8')
        self.assertGreaterEqual(auto.count('auto_takeover=True'), 2)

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
