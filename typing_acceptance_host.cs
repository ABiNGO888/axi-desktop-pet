// 阿蜥語音接管打字驗收用的獨立 WinForms 測試視窗（不碰任何真實應用/文件）。
// 編譯：csc /nologo /target:winexe /out:typing_acceptance_host.exe typing_acceptance_host.cs
using System;
using System.Drawing;
using System.Windows.Forms;

static class TypingAcceptanceHost
{
    [STAThread]
    static void Main(string[] args)
    {
        string title = "AXI語音打字驗收";
        bool two = false, chat = false, ctrlEnter = false, noEdit = false, address = false, newTab = false;
        string initial = "";
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            if (a == "--title" && i + 1 < args.Length) title = args[++i];
            else if (a == "--initial" && i + 1 < args.Length) initial = args[++i];
            else if (a == "--two") two = true;
            else if (a == "--chat") chat = true;
            else if (a == "--ctrl-enter") ctrlEnter = true;
            else if (a == "--no-edit") noEdit = true;
            else if (a == "--address") address = true;
            else if (a == "--newtab") newTab = true;
        }
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (two)
        {
            ApplicationContext ctx = new ApplicationContext();
            Form fa = MakeForm(title + " - 第一窗口", false, false, false, false, false, "OLD_FIRST");
            Form fb = MakeForm(title + " - 第二窗口", false, false, false, false, false, "OLD_SECOND");
            int[] closed = new int[] { 0 };
            FormClosedEventHandler onClose = delegate(object s, FormClosedEventArgs e)
            {
                if (++closed[0] >= 2) ctx.ExitThread();
            };
            fa.FormClosed += onClose;
            fb.FormClosed += onClose;
            fa.Show();
            fb.Show();
            Application.Run(ctx);
        }
        else
        {
            Application.Run(MakeForm(title, chat, ctrlEnter, noEdit, address, newTab, initial));
        }
    }

    static Form MakeForm(string title, bool chat, bool ctrlEnter, bool noEdit, bool address, bool newTab, string initial)
    {
        Form f = new Form();
        f.Text = title;
        f.Width = 560;
        f.Height = 320;
        f.StartPosition = FormStartPosition.Manual;
        f.Location = new Point(140, 140);
        f.TopMost = false;
        if (noEdit)
        {
            Label lbl = new Label();
            lbl.Text = "AXI-ACCEPTANCE-NO-EDIT";
            lbl.Dock = DockStyle.Fill;
            lbl.TextAlign = ContentAlignment.MiddleCenter;
            f.Controls.Add(lbl);
            Button btn = new Button();
            btn.Text = "OK";
            btn.Width = 90;
            f.Controls.Add(btn);
            return f;
        }
        TextBox tb = new TextBox();
        tb.Multiline = !chat;
        tb.AcceptsReturn = !chat;
        tb.ScrollBars = chat ? ScrollBars.None : ScrollBars.Vertical;
        tb.Dock = DockStyle.Fill;
        tb.Text = initial;
        if (address) tb.AccessibleName = "地址和搜索栏";
        if (chat || ctrlEnter)
        {
            tb.KeyDown += delegate(object sender, KeyEventArgs e)
            {
                if (e.KeyCode != Keys.Enter) return;
                if (ctrlEnter)
                {
                    if (e.Control)
                    {
                        e.SuppressKeyPress = true;
                        tb.Text = "";
                    }
                    return;
                }
                // chat 模式：Enter 送出（清空輸入框）；Shift+Enter 留換行。
                if (!e.Shift)
                {
                    e.SuppressKeyPress = true;
                    tb.Text = "";
                }
            };
        }
        if (newTab)
        {
            f.KeyPreview = true;
            f.KeyDown += delegate(object sender, KeyEventArgs e)
            {
                if (e.KeyCode == Keys.N && e.Control)
                {
                    e.SuppressKeyPress = true;
                    tb.Text = "";
                }
            };
        }
        f.Controls.Add(tb);
        f.Shown += delegate(object sender, EventArgs e) { tb.Focus(); tb.SelectionStart = tb.TextLength; };
        return f;
    }
}
