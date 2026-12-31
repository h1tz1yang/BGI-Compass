import ctypes, queue, re, threading, tkinter as tk
import json
from tkinter import ttk, messagebox, filedialog, simpledialog
from tkinter.scrolledtext import ScrolledText
from src import service
from src import offline


def inventory(text,example='天光·绿色=3，天云草实=20'):
    owned={}
    for pair in re.split(r'[,，；;]',text):
        if not pair.strip():
            continue
        name,sep,n=pair.partition('=')
        name=name.strip()
        if not sep or not n.strip().isdigit() or not name or name in owned:
            raise ValueError('填写格式示例：'+example)
        owned[name]=int(n)
    return owned


def task_name(t):
    return t['domain']+' · '+t['group'] if t['kind']=='domain' else '幽境困难 · 首领 1'


def summary(plan):
    lines=[]
    for g in plan['goals']:
        fmt=lambda v:'/'.join(map(str,v))
        lines.append(f"{g['characterName']}    {g['levelFrom']} → {g['levelTo']} 级    天赋 {fmt(g['talentFrom'])} → {fmt(g['talentTo'])}")
        if 'weapon' in g:
            w=g['weapon']
            lines.append(f"  {w['weaponName']}    {w['levelFrom']} → {w['levelTo']} 级")
    lines.extend(plan['notes'])
    if plan['gaps']:
        lines+=['','材料估算    需求 − 已有 = 缺口']
        lines.extend(f"{x['name']}    {x['need']:,} − {x['owned']:,} = {x['gap']:,}" for x in plan['gaps'])
        lines+=['','未填库存按 0 估算，等级默认 1，天赋默认 1/1/1。','同系列魔物材料按规划表折算。未扫描背包，实际缺口请在游戏中核对。']
    if not plan['tasks']:
        lines.append('本次仅提供规划，没有可执行的单次任务。')
    return '\n'.join(lines)


class App:
    def __init__(self,win):
        self.win=win
        win.title('BGI Compass  ·  本地版')
        scale=max(1,win.winfo_fpixels('1i')/96)
        width=min(round(1020*scale),win.winfo_screenwidth()-36)
        height=min(round(730*scale),win.winfo_screenheight()-90)
        win.geometry(f'{width}x{height}')
        win.minsize(min(width,round(870*scale)),min(height,round(620*scale)))
        win.configure(bg='#eef3f5')
        win.option_add('*Font',('Microsoft YaHei UI',10))
        style=ttk.Style()
        style.theme_use('clam')
        style.configure('.',font=('Microsoft YaHei UI',10),background='#eef3f5',foreground='#1e3344')
        style.configure('TButton',padding=(12,7),background='#dce7ec',borderwidth=0)
        style.configure('Go.TButton',background='#086b62',foreground='white')
        style.map('Go.TButton',background=[('disabled','#ccd6da'),('active','#07554f')])
        style.configure('TEntry',padding=7)
        frame=ttk.Frame(win,padding=(24,18))
        frame.pack(fill='both',expand=True)
        frame.columnconfigure(0,weight=1)
        frame.rowconfigure(6,weight=1)
        ttk.Label(frame,text='BGI Compass',font=('Microsoft YaHei UI',20,'bold')).grid(row=0,column=0,sticky='w')
        self.status=tk.StringVar(value='输入目标后，先体检并预览。')
        ttk.Label(frame,textvariable=self.status,foreground='#086b62').grid(row=0,column=0,sticky='e')
        self.text=tk.StringVar(value='雷神从70级升到90级，天赋166到199')
        self.stock=tk.StringVar()
        self.condensed=tk.BooleanVar()
        self.roster=''
        menu=tk.Menu(win)
        tools=tk.Menu(menu,tearoff=False)
        tools.add_command(label='导入本地排期 JSON…',command=self.import_schedule)
        tools.add_command(label='填写剧诗角色池…',command=self.edit_roster)
        tools.add_command(label='预览并导出专属配置组…',command=self.preview_group)
        menu.add_cascade(label='离线工具',menu=tools)
        win.configure(menu=menu)
        ttk.Entry(frame,textvariable=self.text).grid(row=1,column=0,sticky='ew',pady=(10,4))
        presets=ttk.Frame(frame)
        presets.grid(row=2,column=0,sticky='ew')
        for title,s in [('角色养成','雷神从70级升到90级，天赋166到199，武器渔获90级'),
                        ('剧诗备战','剧诗备战：香菱从60级到80级天赋188；行秋80级天赋188'),
                        ('幽境困难','幽境困难一轮')]:
            ttk.Button(presets,text=title,command=lambda v=s:self.example(v)).pack(side='left',padx=(0,6))
        ttk.Label(presets,text='多角色用分号分开。排期和角色池见“离线工具”。').pack(side='left',padx=10)
        stock=ttk.Frame(frame)
        stock.grid(row=3,column=0,sticky='ew',pady=8)
        ttk.Label(stock,text='已有材料（选填）').pack(side='left')
        ttk.Entry(stock,textvariable=self.stock).pack(side='left',expand=True,fill='x')
        ttk.Label(stock,text='   示例  天光·绿色=3，天云草实=20').pack(side='left')
        bar=ttk.Frame(frame)
        bar.grid(row=4,column=0,sticky='ew')
        self.preview_btn=ttk.Button(bar,text='体检并预览',style='Go.TButton',command=self.preview)
        self.preview_btn.pack(side='left')
        ttk.Checkbutton(bar,text='本次改用 1 浓缩（等值 60 原粹）',variable=self.condensed).pack(side='left',padx=12)
        self.cost=tk.StringVar()
        ttk.Label(bar,textvariable=self.cost,foreground='#895217').pack(side='right')
        ttk.Label(frame,text='始终禁用脆弱和须臾树脂、圣遗物强化与回收、稀缺材料消费。每次最多领取一次。',foreground='#536574').grid(row=5,column=0,sticky='w',pady=8)
        panes=ttk.Frame(frame)
        panes.grid(row=6,column=0,sticky='nsew')
        panes.rowconfigure(1,weight=1)
        self.boxes=[]
        for i,title in enumerate(['规划与缺口','环境体检']):
            panes.columnconfigure(i,weight=1,uniform='pane')
            ttk.Label(panes,text=title,font=('Microsoft YaHei UI',11,'bold')).grid(row=0,column=i,sticky='w',pady=(0,5))
            box=ScrolledText(panes,width=34,height=10,wrap='word',relief='flat',padx=12,pady=10,
                             font=('Microsoft YaHei UI',10),fg='#203c4a',spacing3=5,state='disabled')
            box.grid(row=1,column=i,sticky='nsew',padx=(0 if i==0 else 6,6 if i==0 else 0))
            self.boxes.append(box)
        actions=ttk.Frame(frame)
        actions.grid(row=7,column=0,sticky='ew',pady=(14,0))
        self.save_btn=ttk.Button(actions,text='确认仅规划',command=self.save)
        self.save_btn.pack(side='left')
        self.go_btn=ttk.Button(actions,text='确认执行一次',command=self.go,style='Go.TButton')
        self.go_btn.pack(side='right')
        self.choice=ttk.Combobox(actions,width=29,state='readonly')
        self.choice.pack(side='right',padx=10)
        self.busy=False
        for v in (self.text,self.stock,self.condensed):
            v.trace_add('write',self.invalidate)
        self.invalidate()
        win.protocol('WM_DELETE_WINDOW',self.close)

    def close(self):
        if self.busy:
            messagebox.showinfo('正在处理','请等待结果。若需中止游戏操作，请在 BetterGI 按 F12。')
        else:
            self.win.destroy()

    def example(self,s):
        self.text.set(s)
        self.stock.set('')
        self.condensed.set(False)

    def import_schedule(self):
        if self.busy:
            return
        path=filedialog.askopenfilename(title='选择剧诗、幽境赛季或爆发期排期（替换同类本地排期）',
                                        filetypes=[('排期 JSON','*.json')])
        if path:
            try:
                message=offline.import_schedule(path)
                self.invalidate()
                self.write(1,message)
                self.status.set(message)
            except Exception as e:
                messagebox.showerror('排期未导入',str(e))

    def edit_roster(self):
        if self.busy:
            return
        text=simpledialog.askstring('剧诗角色池','填写角色全名和当前等级，如 香菱=65，行秋=80。留空清除。\n关闭 BGI Compass 会清空输入，保存规划会保留核对结果。',
                                    initialvalue=self.roster,parent=self.win)
        if text is None:
            return
        try:
            roster=inventory(text,'香菱=65，行秋=80')
            chars=service.offline.catalog()['chars']
            for name,level in roster.items():
                if name not in chars or not 1<=level<=90:
                    raise ValueError('请核对角色全名和 1–90 级的当前等级：'+name)
            self.roster=text
            self.invalidate()
            self.status.set(f'剧诗角色池 {len(roster)} 人 · 输入“剧诗备战”可仅核对资格')
        except Exception as e:
            messagebox.showerror('角色池未更新',str(e))

    def preview_group(self):
        if self.busy:
            return
        group=offline.group_template()
        dialog=tk.Toplevel(self.win)
        dialog.title('专属配置组预览')
        dialog.transient(self.win)
        ttk.Label(dialog,text='仅导出禁用模板。脚本目录为占位符，不能直接运行，需真机核对。\n不会安装脚本、改动 BetterGI 或授权消费。').pack(padx=12,pady=8)
        box=ScrolledText(dialog,width=62,height=16)
        box.pack(fill='both',expand=True,padx=12)
        box.insert('end',json.dumps(group,ensure_ascii=False,indent=2))
        box.configure(state='disabled')
        def export():
            try:
                path=offline.export_group(group)
                dialog.destroy()
                messagebox.showinfo('已导出禁用模板',str(path))
            except Exception as e:
                messagebox.showerror('未导出',str(e),parent=dialog)
        ttk.Button(dialog,text='导出到 BGI Compass output 文件夹',command=export).pack(pady=8)
        dialog.grab_set()

    def write(self,index,text):
        box=self.boxes[index]
        box.configure(state='normal')
        box.delete('1.0','end')
        box.insert('end',text)
        box.configure(state='disabled')

    def invalidate(self,*_):
        self.data=None
        self.save_btn.configure(state='disabled')
        self.go_btn.configure(state='disabled')
        self.choice.set('')
        self.choice.configure(values=[])
        self.cost.set('1 浓缩（等值 60 原粹）' if self.condensed.get() else '秘境 40 原粹 · 幽境困难 20 原粹')
        self.write(0,'点击“体检并预览”查看本次计划。')
        if not self.busy:
            self.status.set('尚未确认  ·  不会操作游戏')

    def inputs(self):
        return self.text.get(),self.stock.get(),self.condensed.get()

    def preview(self,smoke=False):
        self.invalidate()
        text,stock,allowed=self.inputs()
        self.status.set('正在体检…')
        self.win.update_idletasks()
        try:
            state={'lines':['离线自检'],'blocks':['离线自检']} if smoke else service.health()
            self.write(1,'\n'.join(state['lines']))
            data=service.engine(text=text,owned=inventory(stock),condensed=allowed,roster=inventory(self.roster))
            plan=data['report']['plan']
            self.write(0,summary(plan))
            self.data=data
            if plan['mode']=='theater':
                self.cost.set('剧诗只推荐和排期，不消费树脂')
            elif not allowed:
                kind='stygian' if plan['mode']=='stygian' else 'domain'
                self.cost.set(f'1 次 · {service.ORIGINAL_COST[kind]} 原粹')
            self.save_btn.configure(state='normal')
            self.choice.configure(values=[task_name(t) for t in plan['tasks']])
            if plan['tasks']:
                self.choice.current(0)
                if not state['blocks']:
                    self.go_btn.configure(state='normal')
            if not plan['tasks']:
                self.status.set('仅规划  ·  本次无可执行任务')
            else:
                self.status.set('可离线规划  ·  执行条件未满足' if state['blocks'] else '预览完成，等待确认')
        except Exception as e:
            self.status.set('未生成计划')
            self.write(0,str(e))

    def save(self):
        if not self.data or not messagebox.askokcancel('仅规划','保存本地规划报告？不会启动游戏或消费树脂。'):
            return
        try:
            service.save_plan(self.data)
            self.status.set('已保存至 reports 文件夹  ·  未操作游戏')
        except Exception as e:
            messagebox.showerror('未保存',str(e))

    def go(self):
        data,index=self.data,self.choice.current()
        if not data or index<0 or self.busy:
            return
        if not messagebox.askokcancel('只执行一次',self.choice.get()+'\n'+self.cost.get()+
                '\n请核对当前队伍和背包。自动操作存在账号风险。F12 可急停。\n确认开始？',default='cancel'):
            return
        self.busy=True
        self.condensed.set(False)
        self.preview_btn.configure(state='disabled')
        self.status.set('正在核验与执行，F12 可急停…')
        q=queue.Queue()
        def worker():
            try:
                service.single(data,index)
                q.put('已核验一次树脂消耗，请到游戏核对掉落后更新库存。')
            except Exception as e:
                q.put('未确认完成，请先核对游戏状态，勿重复提交。\n'+str(e))
        def finish():
            if q.empty():
                self.win.after(250,finish)
                return
            self.busy=False
            self.preview_btn.configure(state='normal')
            self.status.set('请查看本次结果')
            outcome=q.get()
            self.write(0,outcome+'\n\n上次预览\n'+summary(data['report']['plan']))
        threading.Thread(target=worker).start()
        finish()


if __name__=='__main__':
    ctypes.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    ui=App(root)
    import sys
    if '--smoke' in sys.argv:
        root.withdraw()
        ui.preview(smoke=True)
        if not ui.data or ui.data['report']['status']!='planned':
            raise RuntimeError('预览自检失败')
        print('GUI preview OK')
        root.update_idletasks()
        root.destroy()
    else:
        root.mainloop()

