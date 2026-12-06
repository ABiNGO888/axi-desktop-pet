import json,shutil,subprocess,sys,tempfile,time,unittest
from pathlib import Path
import agent_connect as ac
import task_notify as tn
BASE=Path(__file__).resolve().parent

class Parent:
    def __init__(self):self.cfg={}
    def _save_agent_setup(self):self.saved=True

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='AXI wizard 中文 路徑 ');self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.mail=self.root/'task_notifications'
        for name in ('agent_mcp.py','task_notify.py'):shutil.copy(BASE/name,self.root/name)
    def test_five_step_gate(self):
        r={};self.assertFalse(ac.wizard_ready(r))
        r.update(configured=True);self.assertFalse(ac.wizard_ready(r))
        r.update(trusted=True);self.assertFalse(ac.wizard_ready(r))
        r.update(new_session=True);self.assertTrue(ac.wizard_ready(r))
    def test_persisted_step_state(self):
        p=Parent();rec=ac._wizard_set(p,'workbuddy',prepared=True,configured=True,trusted=True,new_session=True)
        self.assertTrue(ac.wizard_ready(rec));self.assertTrue(p.saved)
        self.assertEqual(p.cfg['agent_setup']['wizard']['workbuddy']['configured'],True)
    def test_dynamic_workbuddy_config(self):
        cfg=json.loads(ac._wizard_config_text('workbuddy'))
        entry=cfg['mcpServers']['axi']
        self.assertEqual(Path(entry['args'][0]).name,'agent_mcp.py')
        self.assertEqual(entry['args'][-1],'workbuddy')
        self.assertEqual(Path(entry['args'][0]).parent,BASE)
        self.assertTrue(Path(entry['command']).exists())
    def test_real_mcp_verify_receipt(self):
        record=tn.start_verification('workbuddy',self.mail)
        req={'jsonrpc':'2.0','id':7,'method':'tools/call','params':{'name':'axi_verify','arguments':{'token':record['token']}}}
        proc=subprocess.run([sys.executable,str(self.root/'agent_mcp.py'),'--agent','workbuddy'],input=json.dumps(req)+'\n',text=True,capture_output=True,check=True)
        response=json.loads(proc.stdout)
        self.assertFalse(response['result']['isError'])
        self.assertEqual(tn.verification_state('workbuddy',self.mail),'已收到回執，等待舉牌')
        event=tn.read(tn.pending(self.mail)[0]);self.assertEqual(tn.board_text(event,{}),'與\nWorkBuddy\n連動成功！')
        self.assertTrue(tn.mark_verification_painted(self.mail,event))
        self.assertEqual(tn.verification_state('workbuddy',self.mail),'已驗證：阿蜥已舉牌')
    def test_reset_verification_keeps_normal_tasks(self):
        record=tn.start_verification('claude',self.mail)
        tn.verify_call('claude',record['token'],self.mail)
        tn.publish(self.mail,source='Claude Code',title='正常任務')
        self.assertEqual(len(tn.pending(self.mail)),2)
        tn.reset_verification('claude',self.mail)
        self.assertEqual(tn.verification_state('claude',self.mail),'尚未驗證')
        pending=tn.pending(self.mail)
        self.assertEqual(len(pending),1)
        self.assertEqual(tn.read(pending[0])['title'],'正常任務')
    def test_ui_has_five_steps_and_manual_trust_restart(self):
        src=(BASE/'agent_connect.py').read_text(encoding='utf-8')
        for phrase in ('準備並加入 MCP 配置','在 Agent 裡信任並啟用 axi','重新開啟一個全新的 Agent 會話','讓 Agent 真正呼叫 axi_verify','阿蜥舉牌，確認連動成功'):
            self.assertIn(phrase,src)
        self.assertIn('trust_btn.setEnabled(configured and not trusted)',src)
        self.assertIn('session_btn.setEnabled(trusted and not new_session)',src)
        self.assertIn('notify.mark_verification_painted',(BASE/'main.py').read_text(encoding='utf-8'))
    def test_old_session_guidance(self):
        src=(BASE/'agent_connect.py').read_text(encoding='utf-8')
        self.assertIn('舊會話不會自動載入剛新增的 MCP 工具',src)
        self.assertIn('axi_verify',src)
        self.assertIn('QProgressBar',src)
        self.assertIn('目前完成 ',src)
        self.assertIn('我已關閉舊對話並建立新會話',src)
        self.assertIn('3/3 個工具已啟用',src)

if __name__=='__main__':unittest.main(verbosity=2)
