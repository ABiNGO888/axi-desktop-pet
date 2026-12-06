import json, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
import task_notify as tn
from file_delete_monitor import TrashMonitor

BASE=Path(__file__).resolve().parent

class FileDeleteOnlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='AXI file delete only 中文 ')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        for name in ('agent_mcp.py','task_notify.py'):
            shutil.copy(BASE/name,self.root/name)

    def call(self,args):
        req={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'axi_deleted','arguments':args}}
        proc=subprocess.run([sys.executable,str(self.root/'agent_mcp.py')],input=json.dumps(req)+'\n',text=True,capture_output=True,check=True)
        return json.loads(proc.stdout)['result']

    def test_only_successful_file_deletion_is_accepted(self):
        for args in ({},{'target_type':'text','success':True},{'target_type':'file','success':False},{'target_type':'file','success':True,'filename':'private.txt'}):
            result=self.call(args)
            self.assertTrue(result['isError'])
        self.assertEqual(list((self.root/'task_notifications').glob('*.delete')),[])
        result=self.call({'target_type':'file','success':True})
        self.assertFalse(result['isError'])
        events=list((self.root/'task_notifications').glob('*.delete'))
        self.assertEqual(len(events),1)
        payload=json.loads(events[0].read_text(encoding='utf-8'))
        self.assertEqual(payload['event'],'file_deleted')
        self.assertEqual(payload['target_type'],'file')
        self.assertTrue(payload['success'])
        self.assertNotIn('filename',payload);self.assertNotIn('path',payload)
        self.assertTrue(tn.consume_deletions(self.root/'task_notifications'))
        self.assertFalse(tn.consume_deletions(self.root/'task_notifications'))

    def test_direct_publish_rejects_non_file_or_unsuccessful_events(self):
        with self.assertRaises(ValueError):tn.publish_deletion(self.root/'bad1',target_type='text',success=True)
        with self.assertRaises(ValueError):tn.publish_deletion(self.root/'bad2',target_type='file',success=False)
        self.assertFalse((self.root/'bad1').exists());self.assertFalse((self.root/'bad2').exists())

    def test_keyboard_backspace_delete_only_make_key_bubbles(self):
        source=(BASE/'main.py').read_text(encoding='utf-8')
        start=source.index('# 消费新脉冲')
        end=source.index('mono=time.monotonic()',start)
        key_block=source[start:end]
        self.assertIn('self._spawn_tile(',key_block)
        self.assertNotIn('_delete_action.request',key_block)
        self.assertNotIn('delete_animation',key_block)
        self.assertIn('if task_notify.consume_deletions():self._delete_action.request(mono)',source)
        # OS Recycle Bin polling is intentionally disabled: the throw animation
        # is reserved for a real authorized deletion reported via axi_deleted.
        self.assertNotIn('self._trash_monitor.poll()',source)
        self.assertNotIn('預覽文件刪除動畫',source)

    def test_os_trash_monitor_detects_only_new_entries(self):
        state={'old-file'}
        monitor=TrashMonitor(lambda:set(state))
        self.assertFalse(monitor.poll())  # existing Trash contents at startup are ignored
        state.add('new-file')
        self.assertTrue(monitor.poll())
        self.assertFalse(monitor.poll())
        state.remove('old-file')  # restoring/emptying Trash is not a deletion event
        self.assertFalse(monitor.poll())

    def test_agent_rules_explicitly_exclude_text_editing(self):
        guide=(BASE/'agent_guide.py').read_text(encoding='utf-8')
        self.assertIn('target_type=\\\"file\\\"',guide)
        self.assertIn('取消打字',guide)
        self.assertIn('刪除聊天內容',guide)
        readme=(BASE/'README.md').read_text(encoding='utf-8')
        self.assertIn('按 Backspace、Delete 刪除文字',readme)
        self.assertIn('手動在 Explorer/Finder 刪除文件',readme)

if __name__=='__main__':unittest.main(verbosity=2)
