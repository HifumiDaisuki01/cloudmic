from __future__ import annotations
from dataclasses import replace
from pathlib import Path
import os
import queue
import sys
import threading
import tkinter as tk
from tkinter import messagebox
import webbrowser
import customtkinter as ctk
from PIL import ImageTk
import qrcode
from . import __version__
from .branding import make_mark
from .config import DEFAULT_RELAY, Settings, VOICES, validate_relay
from .transport import Backend, relay_tls_context
from .audio import outputs, reinitialize
from . import bailian, credentials, driver
from . import offline

BG = '#F6F7FB'
CARD = '#FFFFFF'
INK = '#202638'
MUTED = '#7B8192'
BLUE = '#425DE8'
BORDER = '#E8EAF1'
FONT = 'Microsoft YaHei UI' if os.name == 'nt' else 'DejaVu Sans'


def font(size=13, weight='normal'):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


def label(parent, **kwargs):
    kwargs.setdefault('height', 20)
    return ctk.CTkLabel(parent, **kwargs)


def button(parent, text, command, primary=False, **kw):
    return ctk.CTkButton(parent, text=text, command=command, height=38, corner_radius=10,
                        fg_color=BLUE if primary else '#F0F2FF', hover_color='#334DD3' if primary else '#E4E8FF',
                        text_color='white' if primary else BLUE, font=font(12, 'bold'), **kw)


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode('light')
        ctk.set_default_color_theme('blue')
        super().__init__()
        self.title('CloudMic Next')
        self.window_icon=ImageTk.PhotoImage(make_mark(64),master=self)
        self.iconphoto(True,self.window_icon)
        self.geometry('900x670')
        self.minsize(860, 650)
        self.configure(fg_color=BG)
        self.cfg = Settings.load()
        self.backend = Backend(self.cfg)
        self.pair_url = ''
        self.pair_expires = 0
        self.relay_connected = False
        self.last_message = ''
        self.closing = False
        self.tray = None
        self.driver_installing = False
        self.driver_checked = False
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.build()
        self.refresh_devices()
        self.backend.start()
        self.after(80, self.poll)
        self.after(100, self.position_window)
        self.after(1000, self.countdown)
        if '--smoke-test' in sys.argv:
            self.after(3500, self.smoke_report)
        else:
            self.after(1500, self.setup_tray)
            self.after(1800, self.ensure_driver)

    def position_window(self):
        self.update_idletasks()
        left,top,right,bottom=0,0,self.winfo_screenwidth(),self.winfo_screenheight()-45
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes
            rect=wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30,0,ctypes.byref(rect),0):
                left,top,right,bottom=rect.left,rect.top,rect.right,rect.bottom
        x=left+max(0,(right-left-self.winfo_width())//2)
        y=top+max(0,(bottom-top-self.winfo_height()-40)//2)
        self.geometry(f'+{x}+{y}')

    def build(self):
        head = ctk.CTkFrame(self, fg_color='transparent')
        head.grid(row=0, column=0, sticky='ew', padx=30, pady=(26, 22))
        head.grid_columnconfigure(1, weight=1)
        self.brand_image=ctk.CTkImage(make_mark(128),size=(42,42))
        mark = label(head, text='',image=self.brand_image,width=42,height=42)
        mark.grid(row=0, column=0, rowspan=2, padx=(0, 12))
        label(head, text='CloudMic', font=font(23, 'bold'), text_color=INK, anchor='w').grid(row=0, column=1, sticky='w')
        label(head, text='NEXT GENERATION   /   让文字成为声音', font=font(10), text_color=MUTED, anchor='w').grid(row=1, column=1, sticky='w')
        self.connection = label(head, text='正在启动', font=font(11), text_color=MUTED, fg_color='#ECEEF4', corner_radius=15, width=180, height=30)
        self.connection.grid(row=0, column=2, rowspan=2, padx=(15, 12))
        button(head, '设置', self.settings_window, width=60).grid(row=0, column=3, rowspan=2)
        body = ctk.CTkFrame(self, fg_color='transparent')
        body.grid(row=1, column=0, sticky='nsew', padx=30)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        left = ctk.CTkFrame(body, fg_color=CARD, corner_radius=20, border_width=1, border_color=BORDER, width=260)
        left.grid(row=0, column=0, sticky='ns', padx=(0, 18))
        left.grid_propagate(False)
        left.grid_columnconfigure(0, weight=1)
        label(left, text='连接你的手机', text_color=INK, font=font(19,'bold')).grid(row=0, column=0, padx=22, pady=(24, 3))
        label(left, text='扫码即连，无需安装 App', text_color=MUTED, font=font(11)).grid(row=1, column=0)
        self.qr = label(left, text='正在生成安全配对…', text_color=MUTED, font=font(11), width=204, height=204)
        self.qr.grid(row=2, column=0, padx=24, pady=(20, 12))
        self.code = label(left, text='— — — —', text_color=BLUE, font=font(27, 'bold'))
        self.code.grid(row=3, column=0)
        self.expiry = label(left, text='配对码有效期 10 分钟', text_color=MUTED, font=font(10))
        self.expiry.grid(row=4, column=0, pady=(2, 14))
        row = ctk.CTkFrame(left, fg_color='transparent')
        row.grid(row=5, column=0)
        button(row,'复制链接',self.copy_link,width=95).pack(side='left',padx=(0,6))
        button(row,'刷新配对',self.backend.rotate,width=95).pack(side='left')
        self.phone_count = label(left, text='正在准备中转连接', text_color=MUTED, font=font(11),
                                 wraplength=220, justify='center')
        self.phone_count.grid(row=6,column=0,pady=(19,6))
        self.relay_error = label(left, text='', text_color='#9B414F', font=font(10),
                                 wraplength=220, justify='center')
        self.relay_error.grid(row=7, column=0, pady=(0, 12))
        self.relay_error.grid_remove()
        right = ctk.CTkFrame(body, fg_color=CARD, corner_radius=20, border_width=1, border_color=BORDER)
        right.grid(row=0,column=1,sticky='nsew')
        right.grid_columnconfigure(0,weight=1)
        label(right,text='你的声音，由你选择。',text_color=INK,font=font(21,'bold'),anchor='w').grid(row=0,column=0,sticky='ew',padx=24,pady=(24,0))
        label(right,text='选好音色和输出设备，就可以开始交流。',text_color=MUTED,font=font(11),anchor='w').grid(row=1,column=0,sticky='ew',padx=24,pady=(3,16))
        self.voice_label = label(right, text='音色', text_color=MUTED, font=font(11), anchor='w')
        self.voice_label.grid(row=2, column=0, sticky='ew', padx=24)
        self.voice_var = tk.StringVar()
        self.voice = ctk.CTkOptionMenu(right,variable=self.voice_var,values=list(VOICES),command=lambda _:self.apply(),height=36,font=font(12),dropdown_font=font(12),fg_color='#F0F2FF',button_color='#E4E8FF',button_hover_color='#D8DFFF',text_color=INK)
        self.voice.grid(row=3,column=0,sticky='ew',padx=24,pady=(6,12))
        self.refresh_voices()
        line=ctk.CTkFrame(right,fg_color='transparent');line.grid(row=4,column=0,sticky='ew',padx=24)
        label(line,text='语速',font=font(11),text_color=MUTED).pack(side='left')
        self.rate_label=label(line,text=f'{100+self.cfg.rate}%',font=font(11),text_color=MUTED);self.rate_label.pack(side='right')
        self.rate=ctk.CTkSlider(right,from_=-50,to=50,number_of_steps=20,command=self.change_rate,button_color=BLUE,progress_color=BLUE,height=16)
        self.rate.set(self.cfg.rate);self.rate.grid(row=5,column=0,sticky='ew',padx=24,pady=(1,13))
        device_line=ctk.CTkFrame(right,fg_color='transparent');device_line.grid(row=6,column=0,sticky='ew',padx=24)
        label(device_line,text='声音输出',font=font(11),text_color=MUTED).pack(side='left')
        ctk.CTkButton(device_line,text='刷新设备',command=self.refresh_devices,width=65,height=24,fg_color='transparent',text_color=BLUE,font=font(10)).pack(side='right')
        self.device_var=tk.StringVar(value='自动选择虚拟麦克风')
        self.device=ctk.CTkOptionMenu(right,variable=self.device_var,values=['自动选择虚拟麦克风'],command=lambda _:self.apply(),height=36,font=font(11),dropdown_font=font(11),fg_color='#F0F2FF',button_color='#E4E8FF',button_hover_color='#D8DFFF',text_color=INK)
        self.device.grid(row=7,column=0,sticky='ew',padx=24,pady=(5,7))
        self.device_hint=label(right,text='',text_color=MUTED,font=font(10),anchor='w',wraplength=480,justify='left')
        self.device_hint.grid(row=8,column=0,sticky='ew',padx=24)
        preview_line=ctk.CTkFrame(right,fg_color='transparent');preview_line.grid(row=9,column=0,sticky='ew',padx=24,pady=(8,12))
        self.preview_var=tk.BooleanVar(value=self.cfg.preview)
        ctk.CTkSwitch(preview_line,text='扬声器试听（不会发送到游戏）',variable=self.preview_var,command=self.apply,font=font(11),text_color=INK,progress_color=BLUE,width=36,height=20).pack(side='left')
        label(right,text='先试着说一句',font=font(11),text_color=MUTED,anchor='w').grid(row=10,column=0,sticky='ew',padx=24)
        self.test_text=ctk.CTkEntry(right,placeholder_text='你好，很高兴认识你。',height=37,font=font(12),fg_color=BG,border_color=BORDER,text_color=INK)
        self.test_text.insert(0,'你好，很高兴认识你。')
        self.test_text.grid(row=11,column=0,sticky='ew',padx=24,pady=(6,10))
        self.test_text.bind('<Return>',lambda _:self.test())
        actions=ctk.CTkFrame(right,fg_color='transparent');actions.grid(row=12,column=0,sticky='ew',padx=24)
        button(actions, '测试当前输出', self.test, True, width=116).pack(side='left')
        button(actions, '仅用扬声器试听', lambda: self.test(speakers_only=True), width=124).pack(side='left', padx=8)
        button(actions, '停止并清空', self.backend.stop_speech, width=98).pack(side='left')
        self.speech_status=label(right,text='准备好了，等待你想说的话。',font=font(10),text_color=MUTED,anchor='w',wraplength=460,justify='left')
        self.speech_status.grid(row=13,column=0,sticky='ew',padx=24,pady=(12,18))
        foot=ctk.CTkFrame(self,fg_color='transparent');foot.grid(row=2,column=0,sticky='ew',padx=32,pady=(16,20))
        label(foot,text=f'CloudMic {__version__}  ·  Keran Technology',font=font(10),text_color=MUTED).pack(side='left')
        ctk.CTkButton(foot,text='关于与许可',command=self.about_window,fg_color='transparent',text_color=MUTED,font=font(10),height=24,width=80).pack(side='left',padx=8)
        ctk.CTkButton(foot,text='安装虚拟麦 · VB-Audio ↗',command=self.driver_help,fg_color='transparent',text_color=BLUE,font=font(10),height=24,width=160).pack(side='right')

    def refresh_voices(self):
        if self.cfg.engine == 'kokoro':
            voices = offline.VOICES
            current = self.cfg.kokoro_voice
            if current not in voices.values():
                voices = {**voices, f'Kokoro 音色 {current}': current}
        elif self.cfg.engine == 'matcha':
            voices, current = {'Matcha · 中英语音': None}, None
        elif self.cfg.engine == 'bailian':
            voices = bailian.voice_options(self.cfg.bailian_region, self.cfg.bailian_model)
            current = self.cfg.bailian_voice
        elif self.cfg.engine == 'sapi':
            voices, current = {'Windows 系统默认': None}, None
        else:
            voices, current = VOICES, self.cfg.voice
        caption = {'kokoro': '音色 · Kokoro 离线', 'matcha': '音色 · Matcha 离线',
                   'sapi': '音色 · Windows 本地', 'edge': '音色 · Edge TTS',
                   'azure': '音色 · Azure Speech'}.get(self.cfg.engine, '音色')
        if self.cfg.engine == 'bailian':
            model_name = next(name for name, model in bailian.MODELS.items() if model == self.cfg.bailian_model)
            caption = f'音色 · {model_name}'
        self.voice_label.configure(text=caption)
        self.voice_choices = voices
        self.voice.configure(values=list(voices))
        self.voice_var.set(next((key for key, value in voices.items() if value == current), next(iter(voices))))

    def apply(self):
        name=self.device_var.get()
        voice = self.voice_choices[self.voice_var.get()]
        if self.cfg.engine == 'kokoro':
            self.cfg = replace(self.cfg, kokoro_voice=voice)
        elif self.cfg.engine == 'bailian':
            self.cfg = replace(self.cfg, bailian_voice=voice)
        elif self.cfg.engine in ('edge', 'azure'):
            self.cfg = replace(self.cfg, voice=voice)
        self.cfg=replace(self.cfg,rate=int(self.rate.get()),device='' if name=='自动选择虚拟麦克风' else name,preview=self.preview_var.get())
        self.backend.settings=self.cfg
        try:self.cfg.save()
        except OSError:self.speech_status.configure(text='设置保存失败，请检查本机用户目录权限。')

    def change_rate(self,value):
        self.rate_label.configure(text=f'{100+int(value)}%')
        self.apply()

    def test(self, *, speakers_only=False):
        text=self.test_text.get().strip()
        if not text:return
        if len(text)>500:self.speech_status.configure(text='每条最多 500 字');return
        self.apply()
        self.backend.test(text, speakers_only=speakers_only)

    def refresh_devices(self):
        if self.driver_installing:return
        try:
            devices=outputs()
            names=list(dict.fromkeys(d.name for d in devices))
            self.device.configure(values=['自动选择虚拟麦克风']+names)
            self.device_var.set(self.cfg.device if self.cfg.device in names else '自动选择虚拟麦克风')
            has_cable=any(d.cable for d in devices)
            self.device_hint.configure(text='游戏麦克风请选择 CABLE Output；云麦输出选择 CABLE Input。' if has_cable else '尚未检测到虚拟麦克风，即将自动安装 VB-CABLE（VB-Audio donationware）。',text_color=MUTED if has_cable else '#B27A30')
        except Exception:self.device_hint.configure(text='未能读取音频设备，请检查 Windows 音频服务。')

    def copy_link(self):
        if not self.pair_url:return
        self.clipboard_clear();self.clipboard_append(self.pair_url)
        self.expiry.configure(text='配对链接已复制')

    def countdown(self):
        if self.closing:return
        import time
        if self.pair_expires:
            left=max(0,int(self.pair_expires/1000-time.time()))
            self.expiry.configure(text=f'新设备配对剩余 {left//60:02d}:{left%60:02d}' if left else '新设备配对已过期 · 点击刷新')
        self.after(1000,self.countdown)

    def poll(self):
        if self.closing:return
        for _ in range(80):
            try:event=self.backend.events.get_nowait()
            except queue.Empty:break
            kind=event['type']
            if kind=='room':
                self.pair_url=event['url'];self.pair_expires=event['expires']
                self.code.configure(text=event['code'][:4]+' '+event['code'][4:])
                image=qrcode.make(self.pair_url).convert('RGB')
                self.qr_image=ctk.CTkImage(image,size=(204,204))
                self.qr.configure(image=self.qr_image,text='')
            elif kind=='room_clear':
                self.pair_url = ''
                self.pair_expires = 0
                self.code.configure(text='— — — —')
                self.expiry.configure(text='等待新配对码')
                self.qr.configure(image=None, text='等待中转连接')
            elif kind=='connection':
                state = event['state']
                self.relay_connected = state == 'on'
                caption = '安全连接已建立' if state == 'on' else '连接中…' if state == 'wait' else '正在重连…'
                self.connection.configure(text=caption, text_color='#138466' if self.relay_connected else MUTED)
                if self.relay_connected:
                    self.phone_count.configure(text=event['message'])
                    self.relay_error.grid_remove()
                elif state == 'off':
                    self.phone_count.configure(text='配对暂不可用')
                    self.relay_error.configure(text=event['message'])
                    self.relay_error.grid()
                else:
                    self.phone_count.configure(text=event['message'])
                if not self.pair_url:
                    self.qr.configure(text='等待中转认证' if state == 'wait' else '等待中转连接')
            elif kind=='peers' and self.relay_connected:
                n = event['phones']
                self.phone_count.configure(text=f'{n} 台手机已连接' if n else '等待手机连接')
            elif kind=='speech':
                labels={'queued':'消息已接收，正在排队','synthesizing':'正在合成语音…','playing':'正在朗读','done':'朗读完成','failed':'朗读失败','cancelled':'已停止朗读'}
                text=labels.get(event['state'],event['state'])
                if event['detail']:text+=' · '+event['detail']
                if event['state']=='playing':text+=f" · {event['ms']} ms（接收至开始播放）"
                self.speech_status.configure(text=text,text_color='#BB4C58' if event['state']=='failed' else MUTED)
            elif kind=='driver':
                self.driver_installing=False
                self.backend.audio_paused=False
                self.refresh_devices()
                if event['detected']:
                    driver.clear_pending()
                    self.device_var.set('自动选择虚拟麦克风')
                    self.preview_var.set(False)
                    self.apply()
                    self.device_hint.configure(text='VB-CABLE 已就绪。游戏麦克风选 CABLE Output。',text_color='#138466')
                else:
                    message='VB-CABLE 已安装，请重启电脑完成配置；下次启动自动使用。' if event['state']=='installed' else event['message']
                    self.device_hint.configure(text=message,text_color='#B27A30')
                self.speech_status.configure(text=driver.NOTICE,text_color=MUTED)
            elif kind=='error':self.speech_status.configure(text=event['message'],text_color='#BB4C58')
        self.after(80,self.poll)

    def ensure_driver(self):
        if self.closing or self.driver_checked or '--smoke-test' in sys.argv or os.name!='nt':return
        self.driver_checked=True
        try:
            if any(d.cable for d in outputs()):
                driver.clear_pending()
                return
        except Exception:pass
        if driver.pending_reboot():
            self.device_hint.configure(text='VB-CABLE 已安装，请重启电脑完成驱动配置。无需再次安装。',text_color='#B27A30')
            return
        self.start_driver_install()

    def start_driver_install(self):
        if self.closing or self.driver_installing or os.name!='nt':return
        self.driver_installing=True
        self.backend.audio_paused=True
        self.backend.stop_speech()
        self.device_hint.configure(text='正在静默安装 VB-CABLE · VB-Audio donationware。Windows 可能请求管理员确认。',text_color=BLUE)
        self.speech_status.configure(text=driver.NOTICE,text_color=MUTED)
        def work():
            result=driver.install()
            devices=[]
            if result.state=='installed':
                try:devices=reinitialize()
                except Exception:pass
            self.backend.emit('driver',state=result.state,message=result.message,detected=any(d.cable for d in devices))
        threading.Thread(target=work,daemon=True,name='CloudMic driver setup').start()

    def driver_help(self):
        win=ctk.CTkToplevel(self);win.title('虚拟麦克风 · VB-Audio');win.geometry('550x300');win.transient(self);win.configure(fg_color=BG)
        label(win,text='内置 VB-CABLE · 无需下载',font=font(21,'bold'),text_color=INK).pack(anchor='w',padx=24,pady=(24,12))
        label(win,text='由 VB-Audio / Vincent Burel 提供，属于 donationware。\n欢迎支持原作者；驱动不属于 CloudMic 的 MIT 许可。\n安装需管理员权限，完成后可能需要重启电脑。\n已有虚拟麦时，游戏输入选 CABLE Output。',font=font(12),text_color=MUTED,justify='left').pack(anchor='w',padx=24,pady=(0,15))
        button(win,'安装 / 重试安装',lambda:(win.destroy(),self.start_driver_install()),True).pack(anchor='w',padx=24,pady=(0,10))
        ctk.CTkButton(win,text='VB-Audio 官网与捐助 ↗',command=lambda:webbrowser.open(driver.SOURCE),fg_color='transparent',text_color=BLUE,font=font(12)).pack(anchor='w',padx=20)

    def about_window(self):
        win=ctk.CTkToplevel(self);win.title('关于与许可 · CloudMic');win.geometry('650x490');win.transient(self)
        win.configure(fg_color=BG)
        label(win,text=f'CloudMic Next {__version__}',font=font(22,'bold'),text_color=INK).pack(anchor='w',padx=24,pady=(24,12))
        box=ctk.CTkTextbox(win,font=font(12),wrap='word',fg_color=CARD,text_color=INK)
        box.pack(fill='both',expand=True,padx=24,pady=(0,24))
        root=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parents[2]))
        try:text=(root/'THIRD_PARTY_NOTICES.md').read_text('utf-8')
        except OSError:text='CloudMic Next · MIT\nhttps://github.com/HifumiDaisuki01/cloudmic\n第三方许可见发布包内的 THIRD_PARTY_NOTICES.md 和 licenses。'
        box.insert('1.0',text);box.configure(state='disabled')

    def settings_window(self):
        win = ctk.CTkToplevel(self)
        win.title('设置 · CloudMic')
        win.geometry('600x640')
        win.minsize(520, 420)
        win.configure(fg_color=BG)
        win.transient(self)
        win.grid_columnconfigure(0, weight=1)
        win.grid_rowconfigure(1, weight=1)

        label(win, text='设置', font=font(22, 'bold'), text_color=INK, anchor='w').grid(
            row=0, column=0, sticky='ew', padx=24, pady=(18, 10))
        form = ctk.CTkScrollableFrame(win, fg_color=CARD, corner_radius=14)
        form.grid(row=1, column=0, sticky='nsew', padx=20)
        form.grid_columnconfigure(0, weight=1)

        def field_label(parent, text, row, column=0):
            label(parent, text=text, font=font(11), text_color=INK, anchor='w').grid(
                row=row, column=column, sticky='ew', padx=10, pady=(6, 3))

        def entry(parent, row, value='', column=0, **kwargs):
            control = ctk.CTkEntry(parent, height=34, font=font(12), **kwargs)
            if value:
                control.insert(0, value)
            control.grid(row=row, column=column, sticky='ew', padx=10, pady=(0, 7))
            return control

        def menu(parent, row, variable, values, column=0, command=None):
            control = ctk.CTkOptionMenu(
                parent, variable=variable, values=list(values), command=command, height=34,
                font=font(12), dropdown_font=font(12), fg_color='#F0F2FF',
                button_color='#E4E8FF', button_hover_color='#D8DFFF', text_color=INK)
            control.grid(row=row, column=column, sticky='ew', padx=10, pady=(0, 7))
            return control

        engines = {
            'Kokoro v1.1 · 离线': 'kokoro', 'Matcha · 中英离线': 'matcha',
            '阿里云百炼 · 自备 API Key': 'bailian',
            'Azure Speech · 自备密钥': 'azure', '仅在线自然语音': 'edge', '仅本地语音 · 离线': 'sapi',
        }
        engine = tk.StringVar(value=next(key for key, value in engines.items() if value == self.cfg.engine))
        field_label(form, '语音服务', 0)
        engine_menu = menu(form, 1, engine, engines)

        azure_form = ctk.CTkFrame(form, fg_color=BG)
        azure_form.grid_columnconfigure(0, weight=1)
        field_label(azure_form, 'Azure 区域', 0)
        azure_region = entry(azure_form, 1, self.cfg.azure_region)
        field_label(azure_form, 'Azure Speech 密钥', 2)
        azure_key = entry(azure_form, 3, show='•', placeholder_text='留空保留已存密钥，输入 - 删除')

        bailian_form = ctk.CTkFrame(form, fg_color=BG, corner_radius=12)
        bailian_form.grid_columnconfigure((0, 1), weight=1, uniform='bailian_fields')
        bailian_region = tk.StringVar(value=next(
            key for key, value in bailian.REGIONS.items() if value == self.cfg.bailian_region))
        bailian_group = tk.StringVar(value=next(
            name for name, models in bailian.MODEL_GROUPS.items() if self.cfg.bailian_model in models))
        bailian_model = tk.StringVar()
        bailian_voice = tk.StringVar()
        field_label(bailian_form, '地域', 0)
        region_menu = menu(bailian_form, 1, bailian_region, bailian.REGIONS)
        field_label(bailian_form, '模型系列', 2)
        groups = ctk.CTkSegmentedButton(
            bailian_form, variable=bailian_group, values=list(bailian.MODEL_GROUPS), height=34,
            font=font(12), fg_color='#E8EBF4', selected_color='#CCD8FF', selected_hover_color='#BECDFC',
            unselected_color='#E8EBF4', unselected_hover_color='#DDE4FF', text_color=INK)
        groups.grid(row=3, column=0, columnspan=2, sticky='ew', padx=10, pady=(0, 7))
        field_label(bailian_form, '合成模型', 4)
        field_label(bailian_form, '音色', 4, column=1)
        model_menu = menu(bailian_form, 5, bailian_model, ())
        voice_menu = menu(bailian_form, 5, bailian_voice, (), column=1)
        model_help = label(bailian_form, text='', anchor='w', justify='left', wraplength=430,
                           font=font(11), text_color=MUTED)
        model_help.grid(row=6, column=0, columnspan=2, sticky='ew', padx=10, pady=(0, 6))
        field_label(bailian_form, 'API Key', 7)
        field_label(bailian_form, '业务空间 ID（可选）', 7, column=1)
        bailian_key = entry(bailian_form, 8, show='•', placeholder_text='留空保留，输入 - 删除')
        workspace = entry(bailian_form, 8, self.cfg.bailian_workspace, column=1,
                          placeholder_text='留空使用共享接入点')

        selected_models = {bailian_group.get(): self.cfg.bailian_model}
        selected_voices = {self.cfg.bailian_model: self.cfg.bailian_voice}
        voice_choices = {}

        def selected_region():
            return bailian.REGIONS[bailian_region.get()]

        def refresh_voices():
            nonlocal voice_choices
            model = bailian.MODELS[bailian_model.get()]
            voice_choices = bailian.voice_options(selected_region(), model)
            preferred = selected_voices.get(model)
            voice_menu.configure(values=list(voice_choices))
            bailian_voice.set(next((name for name, voice in voice_choices.items() if voice == preferred),
                                   next(iter(voice_choices))))
            model_help.configure(text=bailian.MODEL_DETAILS[model])

        def refresh_models(_=None):
            group = bailian_group.get()
            choices = bailian.model_options(selected_region(), group)
            preferred = selected_models.get(group)
            model_menu.configure(values=list(choices))
            bailian_model.set(next((name for name, model in choices.items() if model == preferred),
                                   next(iter(choices))))
            refresh_voices()

        def select_model(name):
            selected_models[bailian_group.get()] = bailian.MODELS[name]
            refresh_voices()

        def select_voice(name):
            selected_voices[bailian.MODELS[bailian_model.get()]] = voice_choices[name]

        refresh_models()
        region_menu.configure(command=refresh_models)
        groups.configure(command=refresh_models)
        model_menu.configure(command=select_model)
        voice_menu.configure(command=select_voice)

        def show_provider(_=None):
            azure_form.grid_forget()
            bailian_form.grid_forget()
            selected = engines[engine.get()]
            if selected == 'azure':
                azure_form.grid(row=2, column=0, sticky='ew', padx=8, pady=(3, 9))
            elif selected == 'bailian':
                bailian_form.grid(row=2, column=0, sticky='ew', padx=8, pady=(3, 9))

        engine_menu.configure(command=show_provider)
        show_provider()

        field_label(form, '音量（0–100%）', 3)
        volume = ctk.CTkSlider(form, from_=0, to=100, number_of_steps=100)
        volume.set(self.cfg.volume * 100)
        volume.grid(row=4, column=0, sticky='ew', padx=10, pady=(0, 8))
        field_label(form, 'HTTPS 中转地址（更改后需重新配对）', 5)
        relay = entry(form, 6, self.cfg.relay)

        def reset_relay():
            relay.delete(0, 'end')
            relay.insert(0, DEFAULT_RELAY)

        ctk.CTkButton(form, text='恢复官方中转', command=reset_relay, height=28, width=112,
                      fg_color='#F0F2FF', text_color=BLUE).grid(
            row=7, column=0, sticky='w', padx=10, pady=(0, 8))

        def save():
            try:
                address = validate_relay(relay.get())
                selected_engine = engines[engine.get()]
                settings = replace(self.cfg, relay=address, engine=selected_engine, volume=volume.get() / 100)
                if selected_engine == 'azure':
                    import re
                    region = azure_region.get().strip()
                    if not re.fullmatch(r'[a-z0-9-]{2,40}', region):
                        raise ValueError('Azure 区域格式无效')
                    settings = replace(settings, azure_region=region)
                    secret = azure_key.get().strip()
                    if secret:
                        credentials.save_key(credentials.AZURE, '' if secret == '-' else secret)
                elif selected_engine == 'bailian':
                    settings = replace(settings, bailian_region=selected_region(),
                                       bailian_model=bailian.MODELS[bailian_model.get()],
                                       bailian_voice=voice_choices[bailian_voice.get()],
                                       bailian_workspace=bailian.validate_workspace(workspace.get().strip()))
                    secret = bailian_key.get().strip()
                    if secret:
                        credentials.save_key(credentials.BAILIAN, '' if secret == '-' else secret)
                changed = address != self.cfg.relay
                settings.save()
                self.cfg = self.backend.settings = settings
                self.refresh_voices()
                if changed:
                    self.backend.rotate()
                win.destroy()
            except Exception as exc:
                messagebox.showerror('无法保存', str(exc), parent=win)

        footer = ctk.CTkFrame(win, fg_color='transparent')
        footer.grid(row=2, column=0, sticky='ew', padx=24, pady=12)
        button(footer, '保存设置', save, True).pack(side='right')
        button(footer, '取消', win.destroy, width=70).pack(side='right', padx=(0, 8))
        win.after(50, win.grab_set)

    def smoke_report(self):
        import json
        from PIL import ImageGrab
        report=Path(sys.argv[sys.argv.index('--smoke-test')+1])
        self.update_idletasks()
        if os.name=='nt':
            box=(self.winfo_rootx(),self.winfo_rooty(),self.winfo_rootx()+self.winfo_width(),self.winfo_rooty()+self.winfo_height())
            ImageGrab.grab(bbox=box).save(report.with_suffix('.png'))
        import tempfile
        with tempfile.TemporaryDirectory(prefix='cloudmic-driver-check-') as temp:
            setup=driver.prepare_installer(directory=Path(temp))
            bundled=setup.read_bytes()[:2]==b'MZ'
        import miniaudio
        def can_synthesize(engine, speaker):
            sample = offline.OfflineVoice(engine).synthesize('等我三秒，去 B 点。', speaker, 0, threading.Event())
            return miniaudio.decode(sample).num_frames > 0

        model_ok = can_synthesize('kokoro', 3)
        matcha_ok = can_synthesize('matcha', 0)
        tls_ok = relay_tls_context().cert_store_stats()['x509_ca'] > 0
        report.write_text(json.dumps({'ok':self.winfo_width()>=860 and bundled and model_ok and matcha_ok and tls_ok and driver.install_api_available() and self.speech_status.winfo_rooty()+self.speech_status.winfo_height()<self.winfo_rooty()+self.winfo_height(), 'version':__version__,
            'width':self.winfo_width(),'height':self.winfo_height(),'screen':[self.winfo_screenwidth(),self.winfo_screenheight()], 'audio_devices':len(outputs()),
            'bundled_driver_verified':bundled,'kokoro_sample_decoded':model_ok,'matcha_sample_decoded':matcha_ok,'relay_ca_loaded':tls_ok,'elevation_api_available':driver.install_api_available(),'driver_installation_executed':False,
            'ui':'packaged application startup and embedded driver extraction; no physical audio playback tested'},ensure_ascii=False),encoding='utf-8')
        self.quit_app()

    def setup_tray(self):
        if os.name!='nt' or self.closing:return
        try:
            import pystray
            image=make_mark(64)
            self.tray=pystray.Icon('CloudMic',image,'CloudMic Next',menu=pystray.Menu(
                pystray.MenuItem('打开云麦',lambda:self.after(0,self.show),default=True),
                pystray.MenuItem('停止朗读',lambda:self.backend.stop_speech()),
                pystray.MenuItem('退出',lambda:self.after(0,self.quit_app))))
            self.tray.run_detached()
        except Exception:self.tray=None

    def show(self):self.deiconify();self.lift();self.focus_force()

    def on_close(self):
        if self.tray:self.withdraw()
        else:self.quit_app()

    def quit_app(self):
        self.closing=True;self.backend.close()
        if self.tray:self.tray.stop()
        self.destroy()


def main():
    # A portable exe still stores preferences in the user's profile, never beside the exe.
    app=App()
    app.mainloop()
