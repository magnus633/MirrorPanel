"""MirrorPanel V3.2 Preview — Simple Explorer + Gaming Quick Actions."""
import sys,os,posixpath,shlex,subprocess,math,re,datetime,threading,base64,time
from pathlib import Path
from dataclasses import dataclass
from PySide6.QtCore import Qt,QTimer,QObject,Signal,QEvent,QByteArray
from PySide6.QtGui import QAction,QFont,QKeySequence,QShortcut,QCursor
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QToolButton,QTreeWidget,QTreeWidgetItem,QHeaderView,QAbstractItemView,QLineEdit,QComboBox,QSplitter,QStackedWidget,QDockWidget,QProgressBar,QMenu,QDialog,QDialogButtonBox,QFormLayout,QCheckBox,QTabWidget,QInputDialog,QMessageBox,QFileDialog,QStyle,QFrame,QPlainTextEdit,QListWidget,QScrollArea)
import mirror_core as core
from qt_engine import Engine,TransferAdapter
from floating_radial import Radial
from qr_pairing import new_ticket,run_qr_pairing,QRResult
from qr_dialog import PairQrDialog
from wireless_services import parse_devices,parse_mdns,attached_service,pairing_choices,network_serial
from v2_services import read_json,write_json,eta_text
from auto_connect import AutoConnect,connect_fresh,connect_address,read_services,unique_services,online_device
from v3_services import endpoint,safe_local_path,safe_remote_parent,apk_result

ROLE=Qt.ItemDataRole.UserRole
Q=Qt
SETTINGS=Path(core.APP_DIR)/'mirror_v3_settings.json'
TITLE='MirrorPanel V3.2 Preview'
CONNECTION_SETTINGS=Path(core.APP_DIR)/'mirror_v31_connections.json'
def button(text,fn,primary=False):
    w=QPushButton(text);w.clicked.connect(lambda _checked=False:fn())
    if primary:w.setProperty('primary',True)
    return w
def tree(headers,multiple=False):
    w=QTreeWidget();w.setHeaderLabels(headers);w.setRootIsDecorated(False)
    w.setAlternatingRowColors(True);w.setUniformRowHeights(True)
    w.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection if multiple else QAbstractItemView.SelectionMode.SingleSelection)
    w.header().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
    for i in range(1,len(headers)):w.header().setSectionResizeMode(i,QHeaderView.ResizeMode.ResizeToContents)
    return w
def size_text(n):
    if n is None:return '—'
    for u in ('B','KB','MB','GB','TB'):
        if n<1024 or u=='TB':return f'{n:.0f} {u}' if u=='B' else f'{n:.1f} {u}'
        n/=1024
def ask(parent,title,msg):
    return QMessageBox.question(parent,title,msg,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
def choice(parent,title,label,items,current=0):
    return QInputDialog.getItem(parent,title,label,items,current,False)

class Bridge(QObject):
    dispatch=Signal(object)
    def __init__(self):
        super().__init__();self.dispatch.connect(self.invoke,Qt.ConnectionType.QueuedConnection)
    def invoke(self,fn):fn()

@dataclass
class Job:
    src:object
    dst:object
    names:tuple
    move:bool
    status:str='Queued'
    percent:str='—'
    speed:str='—'
    eta:str='—'
    message:str=''

class FilePane(QWidget):
    def __init__(self,app,position):
        super().__init__();self.app=app;self.position=position;self.gen=0;self.loaded=None;self.entries={};self.remember={}
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0);l.setSpacing(6)
        row=QHBoxLayout();self.target=QComboBox();self.target.setMinimumWidth(125);row.addWidget(self.target,1)
        row.addWidget(button('Folder…',self.choose_folder));l.addLayout(row)
        row=QHBoxLayout();row.addWidget(button('↑',self.up));self.path=QLineEdit();self.path.setPlaceholderText('Lokasi folder');row.addWidget(self.path,1)
        row.addWidget(button('↻',self.refresh));l.addLayout(row)
        self.search=QLineEdit();self.search.setPlaceholderText('Cari di folder ini');l.addWidget(self.search)
        self.list=tree(['Nama','Ukuran','Diubah'],True);l.addWidget(self.list,1)
        self.count=QLabel('');self.count.setObjectName('muted');l.addWidget(self.count)
        self.target.currentIndexChanged.connect(self.change_target);self.path.returnPressed.connect(self.refresh)
        self.path.textEdited.connect(lambda _:self.invalidate())
        self.search.textChanged.connect(self.render)
        self.list.itemDoubleClicked.connect(self.enter);self.list.itemSelectionChanged.connect(lambda:self.app.set_active(self))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.list.customContextMenuRequested.connect(self.context_menu)
        self.list.installEventFilter(app)
        self.list.setProperty('filepane',position)
        self.set_targets()
    def invalidate(self):
        self.gen+=1;self.loaded=None;self.entries={};self.list.clear();self.count.setText('Tekan Enter untuk membuka lokasi.')
    def set_targets(self,select=None):
        old=self.target.currentData();wanted=old if select is None else select
        devices=list(self.app.online.values());self.target.blockSignals(True);self.target.clear();self.target.addItem('This PC','PC')
        for d in devices:self.target.addItem(d.model+' · '+d.connection,d.serial)
        if wanted and wanted!='PC' and wanted not in self.app.online:
            self.target.addItem('Offline · '+str(wanted),wanted)
        i=self.target.findData(wanted or 'PC');self.target.setCurrentIndex(max(0,i));self.target.blockSignals(False)
        if old!=self.target.currentData() or not self.path.text():self.change_target()
    def change_target(self):
        k=self.target.currentData() or 'PC';self.path.setText(self.remember.get(k,str(Path.home()) if k=='PC' else '/sdcard'));self.refresh()
    def make_context(self):
        k=self.target.currentData() or 'PC';raw=self.path.text().strip()
        if not raw:raise ValueError('Lokasi kosong.')
        if k=='PC':p=os.path.abspath(os.path.expanduser(raw));return core.PaneContext(self.position,'local',p,None,'This PC')
        if k not in self.app.online:raise ValueError('HP offline. Sambungkan kembali lalu Refresh.')
        if not raw.startswith('/') or '..' in raw.split('/') or any(ord(c)<32 for c in raw):raise ValueError('Lokasi Android tidak valid.')
        p=posixpath.normpath(raw);return core.PaneContext(self.position,'android',p,k,self.app.online[k].model)
    def context(self):
        ctx=self.make_context()
        if self.loaded!=ctx:raise ValueError('Buka/Refresh folder sebelum memilih file.')
        return ctx
    def refresh(self):
        self.gen+=1;gen=self.gen;self.loaded=None;self.entries={};self.list.clear()
        try:ctx=self.make_context()
        except ValueError as e:self.count.setText(str(e));return
        self.remember[self.target.currentData() or 'PC']=ctx.directory;self.path.setText(ctx.directory);self.count.setText('Memuat folder…')
        def load():
            if ctx.kind=='android':return self.app.adapter.list_remote(ctx.serial,ctx.directory)
            values=[]
            with os.scandir(ctx.directory) as it:
                for ent in it:
                    try:
                        st=ent.stat(follow_symlinks=False);isdir=ent.is_dir(follow_symlinks=False)
                        link=ent.is_symlink() or bool(getattr(st,'st_file_attributes',0)&getattr(__import__('stat'),'FILE_ATTRIBUTE_REPARSE_POINT',0))
                        values.append((ent.name,dict(is_dir=isdir and not link,size=st.st_size,modified=datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M'),type='Link' if link else 'Folder' if isdir else 'File')))
                    except OSError:continue
            return values
        def done(res,err):
            if gen!=self.gen:return
            if err:self.count.setText('Tidak dapat membuka folder: '+err);return
            self.loaded=ctx;self.entries=dict(res);self.render()
        self.app.run_task(load,done,tracked=False)
    def render(self,*_):
        self.list.clear();s=self.search.text().casefold()
        for name,info in sorted(self.entries.items(),key=lambda i:(not i[1]['is_dir'],i[0].casefold())):
            if s not in name.casefold():continue
            item=QTreeWidgetItem([name,'—' if info['is_dir'] else size_text(info['size']),info['modified']]);item.setData(0,ROLE,name)
            item.setIcon(0,self.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon if info['is_dir'] else QStyle.StandardPixmap.SP_FileIcon));self.list.addTopLevelItem(item)
        if self.loaded:self.count.setText(f'{self.list.topLevelItemCount()} item')
    def selected(self):
        return [i.data(0,ROLE) for i in self.list.selectedItems()]
    def choose_folder(self):
        if self.target.currentData()=='PC':
            v=QFileDialog.getExistingDirectory(self,'Pilih folder',self.path.text())
            if v:self.path.setText(v);self.refresh()
        else:
            v,ok=QInputDialog.getText(self,'Buka folder Android','Lokasi:',text=self.path.text())
            if ok:self.path.setText(v);self.refresh()
    def up(self):
        try:ctx=self.make_context()
        except ValueError as e:self.app.notify(str(e));return
        self.path.setText(os.path.dirname(ctx.directory) if ctx.kind=='local' else posixpath.dirname(ctx.directory.rstrip('/')) or '/');self.refresh()
    def enter(self,item,_col):
        name=item.data(0,ROLE)
        try:
            ctx=self.context();p=core.child_path(ctx,name)
            if self.entries[name]['is_dir']:self.path.setText(p);self.refresh()
            elif ctx.kind=='local':os.startfile(p)
        except Exception as e:self.app.notify(str(e))
    def context_menu(self,pos):
        self.app.set_active(self);item=self.list.itemAt(pos)
        if item and not item.isSelected():self.list.clearSelection();item.setSelected(True)
        m=QMenu(self)
        for label,fn in [('Copy',lambda:self.app.copy(False)),('Cut',lambda:self.app.copy(True)),('Paste',self.app.paste),('Copy ke panel lain',lambda:self.app.direct(False)),('Move ke panel lain',lambda:self.app.direct(True)),('Rename',lambda:self.app.mutate('rename')),('Delete permanen',lambda:self.app.mutate('delete')),('New folder',lambda:self.app.mutate('mkdir')),('Refresh',self.refresh)]:
            m.addAction(label,fn)
        m.exec(self.list.viewport().mapToGlobal(pos))

class Window(QMainWindow):
    def __init__(self):
        super().__init__();self.setWindowTitle(TITLE);self.resize(1080,700);self.setMinimumSize(700,470)
        self.bridge=Bridge();self.settings=read_json(SETTINGS);self.engine=Engine(self.bridge.dispatch.emit,self.notify)
        saved=read_json(CONNECTION_SETTINGS)
        known=saved.get('known',[]);paused=saved.get('paused',[])
        self.auto=AutoConnect(known if isinstance(known,list) else [],paused if isinstance(paused,list) else [])
        self.auto_enabled=saved.get('enabled',True) is not False
        self.connection_busy=None;self.qr_requested=False;self.qr_dialog=None;self.select_after_refresh=None
        self.radial=None;self.global_hotkey_registered=False
        options=self.settings.get('options',{})
        if isinstance(options,dict):
            for k,v in options.items():
                if k in self.engine.v and isinstance(v,type(core.DEFAULTS[k])):self.engine.v[k].set(v)
        self.online={};self.devices=[];self.services=[];self.rows={};self.mirrors={};self.mirror_options={};self.resume={};self.jobs=[];self.active_job=None;self.paused=False;self.clip=None;self.pending=0;self.refreshing=False;self.active_pane=None;self.mutation=False;self.closing=False
        self.adapter=TransferAdapter(self.engine,self.notify,self.transfer_progress,self.transfer_done)
        self.build();self.apply_theme(self.settings.get('theme','Light'));self.set_page(0)
        try:
            if self.settings.get('geometry'):self.restoreGeometry(QByteArray(base64.b64decode(self.settings['geometry'])))
            if self.settings.get('layout'):self.restoreState(QByteArray(base64.b64decode(self.settings['layout'])))
            if self.settings.get('split'):self.split.setSizes([int(x) for x in self.settings['split']])
        except (TypeError,ValueError):pass
        self.timer=QTimer(self);self.timer.timeout.connect(self.refresh_devices);self.timer.start(5000)
        self.monitor=QTimer(self);self.monitor.timeout.connect(self.check_mirrors);self.monitor.start(1500)
        QTimer.singleShot(50,self.refresh_devices)
        QTimer.singleShot(0,self.sync_global_hotkey)
    def notify(self,msg):
        if hasattr(self,'statusBar'):self.statusBar().showMessage(str(msg),12000)
        if hasattr(self,'log'):self.log.appendPlainText(str(msg))
    def error(self,msg):self.notify(msg);QMessageBox.warning(self,'MirrorPanel',str(msg))
    def run_task(self,work,done,tracked=True):
        if tracked:self.pending+=1
        def task():
            try:r=work();err=None
            except Exception as e:r=None;err=str(e)
            def finish():
                if tracked:self.pending-=1
                if not self.closing:done(r,err)
            self.bridge.dispatch.emit(finish)
        self.engine.bg(task)
    def build(self):
        w=QWidget();self.setCentralWidget(w);outer=QVBoxLayout(w);outer.setContentsMargins(12,9,12,9);outer.setSpacing(8)
        top=QHBoxLayout();brand=QLabel('MirrorPanel');brand.setObjectName('brand');top.addWidget(brand);tag=QLabel('V3.2 Preview');tag.setObjectName('muted');top.addWidget(tag);top.addStretch()
        top.addWidget(button('WiFi Discover',self.discover,True));top.addWidget(button('Connect WiFi',self.manual_connect));top.addWidget(button('Quick menu',self.quick_menu));outer.addLayout(top)
        self.split=QSplitter(Qt.Orientation.Horizontal);outer.addWidget(self.split,1)
        left=QWidget();ll=QVBoxLayout(left);ll.setContentsMargins(0,0,5,0);ll.setSpacing(6)
        self.nav=QListWidget();self.nav.addItems(['Devices','File Explorer','App Manager','Settings']);self.nav.setMaximumHeight(148);self.nav.currentRowChanged.connect(self.set_page);ll.addWidget(self.nav)
        lab=QLabel('CONNECTED DEVICES');lab.setObjectName('muted');ll.addWidget(lab)
        self.side=QTreeWidget();self.side.setHeaderHidden(True);self.side.setRootIsDecorated(False);self.side.itemDoubleClicked.connect(lambda item,_:self.open_device(item.data(0,ROLE)));self.side.itemSelectionChanged.connect(self.side_selected);ll.addWidget(self.side,1)
        self.summary=QLabel('0 online');self.summary.setObjectName('muted');ll.addWidget(self.summary)
        self.split.addWidget(left)
        self.pages=QStackedWidget();self.split.addWidget(self.pages);self.split.setSizes([195,855]);self.split.setStretchFactor(1,1)
        self.build_devices();self.build_files();self.build_apps();self.build_settings()
        self.queue_dock=QDockWidget('Transfer queue',self);self.queue_dock.setObjectName('queueDock');self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea,self.queue_dock);self.queue_dock.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        q=QWidget();qv=QVBoxLayout(q);qv.setContentsMargins(8,5,8,5);self.jobtree=tree(['File','Operasi','Status','Progres','Speed','ETA']);self.jobtree.setMinimumHeight(95);self.jobtree.setMaximumHeight(168);qv.addWidget(self.jobtree)
        qr=QHBoxLayout()
        for name,fn in [('Pause queue',self.pause),('Lanjut',self.continue_queue),('Cancel job',self.cancel),('Detail',self.job_detail),('Retry',self.retry)]:qr.addWidget(button(name,fn))
        qr.addStretch();self.progress=QProgressBar();self.progress.setRange(0,100);self.progress.setValue(0);self.progress.setMinimumWidth(100);qr.addWidget(self.progress);qv.addLayout(qr);self.queue_status=QLabel('Belum ada transfer');self.queue_status.setWordWrap(True);qv.addWidget(self.queue_status);self.queue_dock.setWidget(q);self.queue_dock.hide()
        self.queue_button=button('●  Transfer queue',lambda:self.queue_dock.setVisible(not self.queue_dock.isVisible()));self.queue_button.setObjectName('queueBubble');self.statusBar().addPermanentWidget(self.queue_button)
        for key,fn in [('F6',self.quick_menu),('Ctrl+1',lambda:self.set_page(0)),('Ctrl+2',lambda:self.set_page(1)),('Ctrl+3',lambda:self.set_page(2))]:
            shortcut=QShortcut(QKeySequence(key),self);shortcut.activated.connect(fn)
            if key=='F6':shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
    def page(self,title):
        p=QWidget();l=QVBoxLayout(p);l.setContentsMargins(6,0,0,0);l.setSpacing(8);h=QLabel(title);h.setObjectName('heading');l.addWidget(h);self.pages.addWidget(p);return l
    def build_devices(self):
        l=self.page('Devices');row=QHBoxLayout()
        for t,fn in [('Refresh',self.discover),('Pair QR',self.pair_qr),('Pair Code',self.pair),('Connect',self.manual_connect),('Mirror',self.start_selected),('Stop mirror',self.stop_selected),('Files',lambda:self.open_device(self.selected_serial()))]:row.addWidget(button(t,fn,t=='Pair QR'))
        row.addStretch();l.addLayout(row)
        self.devtable=tree(['Perangkat','Koneksi','Status','Alamat / ID']);self.devtable.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.devtable.customContextMenuRequested.connect(self.device_menu);self.devtable.itemDoubleClicked.connect(lambda item,_:self.open_device(item.data(0,ROLE) if item.data(0,ROLE) in self.online else None));l.addWidget(self.devtable,1)
        r=QHBoxLayout();self.auto_toggle=QCheckBox('Auto Connect / Reconnect');self.auto_toggle.setChecked(self.auto_enabled);self.auto_toggle.toggled.connect(self.toggle_auto);r.addWidget(self.auto_toggle);r.addStretch();self.connection_status=QLabel('Mencari perangkat…');self.connection_status.setObjectName('muted');r.addWidget(self.connection_status);l.addLayout(r)
        h=QLabel('HP baru: Pair QR, lalu scan dari menu Wireless Debugging di Android. Pair Code tetap tersedia. HP yang sudah dipercaya akan dicoba ulang.');h.setWordWrap(True);h.setObjectName('muted');l.addWidget(h)
    def build_files(self):
        l=self.page('File Explorer');r=QHBoxLayout()
        for t,fn in [('Copy',lambda:self.copy(False)),('Cut',lambda:self.copy(True)),('Paste',self.paste),('⇄ Copy ke panel lain',lambda:self.direct(False)),('Dual pane',self.toggle_dual)]:r.addWidget(button(t,fn))
        r.addStretch();l.addLayout(r);self.file_split=QSplitter(Qt.Orientation.Horizontal);self.left=FilePane(self,'left');self.right=FilePane(self,'right');self.file_split.addWidget(self.left);self.file_split.addWidget(self.right);self.file_split.setSizes([420,420]);l.addWidget(self.file_split,1);self.active_pane=self.left;self.right.hide()
        # Single-pane is available, while two panes make transfer directions explicit.
    def build_apps(self):
        l=self.page('App Manager');r=QHBoxLayout();self.app_target=QComboBox();r.addWidget(self.app_target,1)
        for t,fn in [('Refresh',self.refresh_apps),('Install APK',self.install_apk),('Launch',self.launch_package),('Export APK',self.export_apk)]:r.addWidget(button(t,fn))
        l.addLayout(r);self.packages=tree(['Package']);l.addWidget(self.packages,1);self.app_status=QLabel('Pilih HP');self.app_status.setObjectName('muted');l.addWidget(self.app_status);self.app_target.currentIndexChanged.connect(lambda _:self.refresh_apps())
    def build_settings(self):
        l=self.page('Settings');r=QHBoxLayout();r.addWidget(QLabel('Tampilan'));self.theme=QComboBox();self.theme.addItems(['Light','Dark']);self.theme.setCurrentText(self.settings.get('theme','Light'));self.theme.currentTextChanged.connect(self.apply_theme);r.addWidget(self.theme);r.addStretch();l.addLayout(r)
        r=QHBoxLayout();r.addWidget(QLabel('Mode transfer WiFi'));self.priority=QComboBox();self.priority.addItems(['Balanced','Transfer Priority','Manual']);self.priority.setCurrentText(self.settings.get('priority','Balanced'));r.addWidget(self.priority);r.addStretch();l.addLayout(r)
        self.global_hotkey=QCheckBox('Quick Menu global: Ctrl+Alt+Space (Windows)');self.global_hotkey.setChecked(self.settings.get('global_hotkey',True) is not False);self.global_hotkey.toggled.connect(self.sync_global_hotkey);l.addWidget(self.global_hotkey)
        l.addWidget(button('Mirroring settings / recording / audio / camera',self.mirror_settings));l.addWidget(button('Buka folder hasil screenshot & rekaman',self.open_output));l.addWidget(QLabel('Log sesi'));self.log=QPlainTextEdit();self.log.setReadOnly(True);self.log.document().setMaximumBlockCount(500);l.addWidget(self.log,1)
        hint=QLabel('Preview: fitur lanjutan V2.3 tetap tersedia lewat run_legacy.bat. Tutup V3 sebelum membuka RC1.');hint.setObjectName('muted');hint.setWordWrap(True);l.addWidget(hint)
    def set_page(self,n):
        if 0<=n<self.pages.count():
            self.pages.setCurrentIndex(n);self.nav.blockSignals(True);self.nav.setCurrentRow(n);self.nav.blockSignals(False)
    def apply_theme(self,theme):
        dark=theme=='Dark';bg='#202327' if dark else '#f4f5f7';panel='#292d32' if dark else '#ffffff';text='#eef0f2' if dark else '#252a31';border='#42484e' if dark else '#dce1e7';muted='#aeb8c1' if dark else '#647282';select='#304c65' if dark else '#dbeaf9';alt='#26292e' if dark else '#f8f9fb'
        self.setStyleSheet(f"""
        QWidget{{font-family:'Segoe UI';font-size:10pt;color:{text};background:{bg};}}
        QLabel#brand{{font-size:17pt;font-weight:600;}} QLabel#heading{{font-size:16pt;font-weight:600;}} QLabel#muted{{color:{muted};font-size:9pt;}}
        QPushButton,QToolButton{{background:{panel};border:1px solid {border};border-radius:6px;padding:6px 9px;min-height:17px;}} QPushButton:hover{{background:{select};}} QPushButton:disabled{{color:{muted};}}
        QPushButton[primary='true']{{background:#3375b9;color:white;border:1px solid #3375b9;}} QPushButton[primary='true']:hover{{background:#2863a2;}}
        QLineEdit,QComboBox{{background:{panel};border:1px solid {border};border-radius:5px;min-height:25px;padding:4px 7px;}}
        QTreeWidget,QListWidget,QPlainTextEdit{{background:{panel};alternate-background-color:{alt};border:1px solid {border};border-radius:5px;outline:none;}}
        QTreeWidget::item,QListWidget::item{{padding:5px 3px;min-height:23px;}} QTreeWidget::item:selected,QListWidget::item:selected{{background:{select};color:{text};}}
        QHeaderView::section{{background:{bg};border:0;border-bottom:1px solid {border};padding:6px;}}
        QSplitter::handle{{background:{border};width:4px;height:4px;}} QProgressBar{{background:{alt};border:1px solid {border};border-radius:5px;text-align:center;}} QProgressBar::chunk{{background:#3375b9;border-radius:4px;}}
        QMenu{{background:{panel};border:1px solid {border};padding:3px;}} QMenu::item{{padding:7px 20px;}} QMenu::item:selected{{background:{select};}}
        QDockWidget::title{{background:{panel};padding:5px;border-bottom:1px solid {border};}}
        QPushButton#queueBubble{{border-radius:15px;padding:5px 12px;background:{select};}}
        """)
    def save_connections(self):
        try:write_json(CONNECTION_SETTINGS,{'enabled':self.auto_enabled,'known':sorted(self.auto.known),'paused':sorted(self.auto.paused)})
        except OSError as e:self.notify('Pengaturan koneksi tidak dapat disimpan: '+str(e))
    def toggle_auto(self,enabled):
        self.auto_enabled=bool(enabled);self.save_connections()
        self.connection_status.setText('Auto-connect aktif' if enabled else 'Auto-connect MirrorPanel nonaktif')
        if enabled:self.refresh_devices(force=True)
    def discover(self):self.set_page(0);self.refresh_devices(force=True)
    def refresh_devices(self,force=False):
        if self.refreshing:return
        self.refreshing=True
        if force:self.notify('Mencari perangkat USB dan iklan Wireless ADB…')
        def work():
            rc,d=self.engine.adb_result(['devices','-l'],timeout=12)
            if rc:raise RuntimeError(d)
            mrc,m=self.engine.adb_result(['mdns','services'],timeout=10)
            return parse_devices(d),parse_mdns(m) if mrc==0 else [],mrc
        def done(res,err):
            self.refreshing=False
            if err:self.connection_status.setText('ADB tidak dapat dihubungi');self.notify('ADB: '+err);return
            self.devices,self.services,mrc=res
            previous_online=set(self.online)
            self.online={d.serial:d for d in self.devices if d.state=='device'}
            known=set(self.auto.known);self.auto.observe(self.devices,self.services)
            if known!=self.auto.known:self.save_connections()
            self.render_devices()
            for pane in (self.left,self.right):
                target=pane.target.currentData();pane.set_targets()
                if target and target!='PC' and target==pane.target.currentData():
                    if target in self.online and target not in previous_online:pane.refresh()
                    elif target not in self.online and target in previous_online:pane.invalidate();pane.count.setText('HP offline · menunggu koneksi kembali')
            if not self.connection_busy:
                status='mDNS tidak tersedia' if mrc else ('Auto-connect aktif' if self.auto_enabled else 'Auto-connect nonaktif')
                self.connection_status.setText(f'{len(self.online)} online · {status}')
                if self.auto_enabled and not self.active_job and not self.mutation and not mrc and not (self.qr_dialog and self.qr_dialog.isVisible()):
                    candidate=self.auto.candidate(self.devices,self.services,time.monotonic())
                    if candidate:self.start_connection(candidate.serial,automatic=True)
            old=self.app_target.currentData();self.app_target.blockSignals(True);self.app_target.clear()
            for d in self.online.values():self.app_target.addItem(d.model+' · '+d.connection,d.serial)
            i=self.app_target.findData(old);self.app_target.setCurrentIndex(max(0,i));self.app_target.blockSignals(False)
            if self.app_target.currentData()!=old:self.packages.clear();self.app_status.setText('Klik Refresh untuk daftar aplikasi.')
            if force:self.notify('Discovery selesai. '+('mDNS tidak tersedia; gunakan Connect manual.' if mrc else f'{len(self.online)} online, {len(self.services)} iklan ADB ditemukan.'))
        self.run_task(work,done,tracked=False)
    def render_devices(self):
        selected=self.selected_serial()
        if self.select_after_refresh in self.online:
            selected=self.select_after_refresh;self.select_after_refresh=None
        self.devtable.blockSignals(True);self.devtable.clear();self.rows={}
        for d in self.devices:
            active=d.serial in self.mirrors and self.mirrors[d.serial].poll() is None
            s=next((s for s in self.services if s.kind=='_adb-tls-connect._tcp' and d.serial in (s.serial,s.address)),None)
            state='Mirroring' if active else 'Online' if d.state=='device' else 'Offline · '+self.auto.status(s.serial) if s and d.state=='offline' and self.auto_enabled else d.state
            item=QTreeWidgetItem([d.model,d.connection,state,d.serial]);item.setData(0,ROLE,d.serial);self.devtable.addTopLevelItem(item);self.rows[d.serial]=item
        candidates=unique_services(self.services)
        for s in candidates.values():
            if attached_service(s,self.devices):continue
            key='discover:'+s.serial;state=self.auto.status(s.serial) if self.auto_enabled else 'Terdeteksi · Connect / Pair';item=QTreeWidgetItem([s.name,'WiFi',state,s.address]);item.setData(0,ROLE,key);self.devtable.addTopLevelItem(item);self.rows[key]=item
        displayed={s.serial for s in candidates.values()}|{d.serial for d in self.devices}
        for identity in sorted(self.auto.known-displayed):
            key='discover:'+identity
            item=QTreeWidgetItem([identity.removesuffix('._adb-tls-connect._tcp'),'WiFi','Offline · '+('Auto reconnect dijeda' if identity in self.auto.paused else 'Menunggu HP'),'—'])
            item.setData(0,ROLE,key);self.devtable.addTopLevelItem(item);self.rows[key]=item
        if selected and selected.startswith('discover:'):
            identity=selected[len('discover:'):]
            s=candidates.get(identity)
            match=online_device(s,self.devices) if s else self.online.get(identity)
            if match:selected=match.serial
        if selected in self.rows:self.devtable.setCurrentItem(self.rows[selected])
        self.devtable.blockSignals(False)
        self.side.blockSignals(True);self.side.clear()
        for serial,d in self.online.items():
            it=QTreeWidgetItem([d.model+' · '+d.connection]);it.setData(0,ROLE,serial);self.side.addTopLevelItem(it)
            if serial==selected:self.side.setCurrentItem(it)
        self.side.blockSignals(False);self.summary.setText(f'{len(self.online)} online · {sum(p.poll() is None for p in self.mirrors.values())} mirror')
    def selected_serial(self):
        if not hasattr(self,'devtable'):return None
        items=self.devtable.selectedItems();return items[0].data(0,ROLE) if items else None
    def need_serial(self):
        serial=self.selected_serial()
        if serial in self.online:return serial
        if not serial and len(self.online)==1:return next(iter(self.online))
        self.error('Pilih perangkat online terlebih dahulu.');return None
    def side_selected(self):
        it=self.side.currentItem()
        if it and it.data(0,ROLE) in self.rows:self.devtable.setCurrentItem(self.rows[it.data(0,ROLE)])
    def device_menu(self,pos):
        item=self.devtable.itemAt(pos)
        if item:self.devtable.setCurrentItem(item)
        m=QMenu(self)
        for t,fn in [('Quick menu (F6)',self.quick_menu),('Connect',self.manual_connect),('Input IP:port manual',self.manual_connect_address),('Pair QR',self.pair_qr),('Pair Code',self.pair),('Mirror',self.start_selected),('Stop mirror',self.stop_selected),('File Explorer',lambda:self.open_device(self.need_serial())),('Disconnect WiFi',self.disconnect)]:m.addAction(t,fn)
        m.exec(self.devtable.viewport().mapToGlobal(pos))
    def selected_service(self):
        serial=self.selected_serial() or ''
        return next((s for s in unique_services(self.services).values() if serial in ('discover:'+s.serial,s.serial,s.address)),None)
    def start_connection(self,identity=None,address=None,automatic=False):
        if self.connection_busy:
            if not automatic:self.notify('Koneksi sedang diproses. Tunggu sebentar.')
            return
        self.connection_busy='auto_connect' if automatic else 'connect'
        self.connection_status.setText('Menghubungkan WiFi…')
        def work():
            if identity:return connect_fresh(self.engine.adb_result,identity)
            return connect_address(self.engine.adb_result,address)
        def done(result,err):
            self.connection_busy=None
            if result and result.online:
                if result.service:self.auto.remember(result.service.serial);self.save_connections()
                self.connection_status.setText('WiFi tersambung')
                self.notify('WiFi online · '+result.address)
                self.refresh_devices()
            else:
                msg=err or result.message
                if identity:self.auto.errors[identity]=msg
                self.connection_status.setText('Menunggu HP / port terbaru')
                self.render_devices()
                if automatic:self.notify('Auto-connect belum berhasil; retry dijadwalkan. '+msg)
                else:self.error('Connect belum berhasil. '+msg+'\nPastikan Wireless Debugging aktif. Pair ulang hanya jika otorisasi belum ada.')
            if self.qr_requested:
                self.qr_requested=False;QTimer.singleShot(0,self.pair_qr)
        self.run_task(work,done,tracked=True)
    def manual_connect(self):
        if self.connection_busy:self.notify('Koneksi sedang diproses. Tunggu sebentar.');return
        s=self.selected_service()
        if s:
            self.start_connection(s.serial);return
        key=self.selected_serial() or ''
        if key.startswith('discover:'):
            self.start_connection(key[len('discover:'):]);return
        if key.endswith('._adb-tls-connect._tcp'):
            self.start_connection(key);return
        self.manual_connect_address()
    def manual_connect_address(self):
        if self.connection_busy:self.notify('Koneksi sedang diproses. Tunggu sebentar.');return
        addr,ok=QInputDialog.getText(self,'Connect Wireless ADB','IP:port terbaru pada halaman Wireless Debugging (bukan port pairing):')
        if not ok:return
        try:addr=endpoint(addr)
        except ValueError as e:self.error(str(e));return
        self.start_connection(address=addr)
    def pair_qr(self):
        if self.qr_dialog and self.qr_dialog.isVisible():
            self.qr_dialog.raise_();self.qr_dialog.activateWindow();return
        if self.connection_busy=='auto_connect':
            self.qr_requested=True;self.notify('QR akan dibuka setelah retry ADB selesai.');return
        if self.connection_busy:self.notify('Koneksi sedang diproses. Tunggu sebentar.');return
        if self.active_job or self.mutation:
            self.notify('Selesaikan transfer/operasi aktif sebelum pairing.');return
        ticket=new_ticket()
        cancel=threading.Event()
        dialog=PairQrDialog(self,ticket);self.qr_dialog=dialog
        self.connection_busy='qr';self.connection_status.setText('Menunggu scan QR…')
        dialog.finished.connect(lambda _=None:cancel.set())
        dialog.retry_button.clicked.connect(lambda:(dialog.accept(),QTimer.singleShot(0,self.pair_qr)))
        dialog.manual_button.clicked.connect(lambda:(dialog.accept(),QTimer.singleShot(0,self.manual_connect_address)))
        def progress(stage,msg):
            self.bridge.dispatch.emit(lambda: dialog.progress(stage,msg) if dialog.isVisible() and not cancel.is_set() else None)
        def pair_secret(address,password):
            # Secret is fed via stdin; it is never written to logs or command line.
            try:
                p=subprocess.Popen([self.engine.adb_exe(),'pair',address],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',cwd=self.engine.work_dir(),creationflags=core.NO_WINDOW)
                deadline=time.monotonic()+25
                pending_input=password+'\n'
                while True:
                    if cancel.is_set() or time.monotonic()>=deadline:
                        p.terminate()
                        try:p.communicate(timeout=2)
                        except subprocess.TimeoutExpired:p.kill();p.communicate()
                        return 124,''
                    try:
                        output,_=p.communicate(input=pending_input,timeout=.4)
                        return p.returncode,output or ''
                    except subprocess.TimeoutExpired:pending_input=None
            except (OSError,subprocess.SubprocessError):return 1,''
        def work():
            return run_qr_pairing(ticket,self.engine.adb_result,pair_secret,cancel,progress)
        def done(result,err):
            self.connection_busy=None
            if not result:result=QRResult('failed','Pairing QR gagal. Coba buat sesi baru.')
            if not cancel.is_set():
                if result.identity and result.state in ('online','paired_offline'):
                    self.auto.remember(result.identity);self.save_connections()
                if result.serial:self.select_after_refresh=result.serial
                self.connection_status.setText('WiFi tersambung' if result.state=='online' else 'Paired · menunggu koneksi' if result.state=='paired_offline' else 'QR belum tersambung')
                if dialog.isVisible():dialog.complete(result)
                self.notify(result.message)
            else:self.notify('Sesi QR ditutup. Jika pairing sempat berjalan, cek Paired devices di HP.')
            if dialog.isVisible():
                dialog.finished.connect(lambda _:dialog.deleteLater())
            else:dialog.deleteLater();self.qr_dialog=None
            self.refresh_devices()
        # The dialog remains open through pairing and online verification.
        dialog.finished.connect(lambda _:setattr(self,'qr_dialog',None) if self.qr_dialog is dialog else None)
        dialog.open()
        self.run_task(work,done,tracked=True)
    def pair(self):
        if self.connection_busy:self.notify('Koneksi sedang diproses. Tunggu sebentar.');return
        services=pairing_choices(self.services,self.selected_service());values=[s.address+' · '+s.name for s in services]+['Masukkan IP:port pairing manual…']
        value,ok=choice(self,'Pair Wireless ADB','HP: pilih Pair device with pairing code.\nKlik WiFi Discover jika port belum terlihat.',values)
        if not ok:return
        if value==values[-1]:
            addr,ok=QInputDialog.getText(self,'Pairing','IP:port pairing:')
            if not ok:return
        else:addr=value.split(' · ',1)[0]
        try:addr=endpoint(addr)
        except ValueError as e:self.error(str(e));return
        code,ok=QInputDialog.getText(self,'Pairing','Kode 6 digit di HP:',QLineEdit.EchoMode.Password)
        if not ok:return
        if not re.fullmatch(r'\d{6}',code):self.error('Kode harus 6 digit.');return
        if self.connection_busy:self.notify('Koneksi sedang diproses. Coba Pair WiFi kembali.');return
        self.connection_busy='pair'
        def work():
            # Send code via stdin; do not save/log it.
            p=subprocess.run([self.engine.adb_exe(),'pair',addr],input=code+'\n',capture_output=True,text=True,encoding='utf-8',errors='replace',cwd=self.engine.work_dir(),timeout=45,creationflags=core.NO_WINDOW)
            ok=p.returncode==0 and 'successfully paired' in (p.stdout+p.stderr).lower()
            identities=[]
            if ok:
                try:
                    host=addr.rsplit(':',1)[0]
                    identities=[s.serial for s in unique_services(read_services(self.engine.adb_result)).values() if s.host==host]
                except Exception:pass
            return ok,identities
        def done(res,err):
            self.connection_busy=None
            if err or not res[0]:self.error('Pairing gagal. Periksa kode dan port pairing; kode tidak disimpan.');return
            self.notify('Pairing berhasil. ADB mencoba auto-connect…')
            if len(res[1])==1:
                self.auto.remember(res[1][0]);self.save_connections()
                self.start_connection(res[1][0])
            else:QTimer.singleShot(1200,lambda:self.refresh_devices(force=True))
        self.run_task(work,done)
    def command(self,args,label,after=None,timeout=25):
        def done(res,err):
            if err or res[0] or (args[0]=='connect' and any(x in res[1].lower() for x in ('failed','unable','cannot','refused'))):self.error(label+' gagal: '+(err or res[1]));return
            self.notify(label+': '+res[1])
            if after:after()
        self.run_task(lambda:self.engine.adb_result(args,timeout),done)
    def disconnect(self):
        if self.connection_busy:self.notify('Koneksi sedang diproses. Tunggu sebentar.');return
        serial=self.need_serial()
        if not serial:return
        if not network_serial(serial):self.error('Perangkat USB bukan koneksi WiFi.');return
        if self.active_job or any(j.status=='Queued' for j in self.jobs):self.error('Selesaikan antrean transfer terlebih dahulu.');return
        if not ask(self,'Disconnect',f'Putuskan koneksi {serial}?'):return
        self.stop_mirror(serial)
        # mDNS serial is not necessarily accepted by adb disconnect; resolve exact service address.
        address=next((s.address for s in self.services if s.serial==serial),serial)
        try:address=endpoint(address)
        except ValueError:self.error('Alamat koneksi belum ditemukan. Klik Discover, lalu coba lagi.');return
        if self.connection_busy:self.notify('Koneksi sedang diproses. Coba Disconnect kembali.');return
        identity=next((s.serial for s in self.services if s.kind=='_adb-tls-connect._tcp' and serial in (s.serial,s.address)),serial)
        self.auto.pause(identity);self.save_connections()
        self.connection_busy='disconnect'
        def done(res,err):
            self.connection_busy=None
            if err or res[0]:self.error('Disconnect gagal: '+(err or res[1]));return
            self.notify('Disconnect · auto reconnect perangkat dijeda. Klik Connect untuk melanjutkan.')
            self.refresh_devices(force=True)
        self.run_task(lambda:self.engine.adb_result(['disconnect',address]),done)
    def start_selected(self):
        serial=self.need_serial()
        if serial:self.start_mirror(serial)
    def start_mirror(self,serial,options=None):
        if serial not in self.online:self.notify('Perangkat offline.');return
        if self.active_job and self.priority.currentText()=='Transfer Priority' and serial in (self.active_job.src.serial,self.active_job.dst.serial):self.notify('Transfer Priority sedang aktif.');return
        if serial in self.mirrors and self.mirrors[serial].poll() is None:self.notify('Mirroring sudah berjalan.');return
        opts=options or self.engine.options()
        try:p=self.engine.mirror_process(serial,opts)
        except Exception as e:self.error(str(e));return
        self.mirrors[serial]=p;self.mirror_options[serial]=opts;self.render_devices();self.notify('Mirroring dimulai · '+self.online[serial].model)
    def stop_mirror(self,serial,manual=True):
        if manual:self.resume.pop(serial,None)
        p=self.mirrors.get(serial)
        if p and p.poll() is None:
            try:p.terminate()
            except OSError as e:self.error(str(e))
        return p
    def stop_selected(self):
        serial=self.need_serial()
        if serial:self.stop_mirror(serial)
    def check_mirrors(self):
        ended=[s for s,p in self.mirrors.items() if p.poll() is not None]
        for s in ended:self.mirrors.pop(s,None)
        if ended:self.render_devices()
    def sync_global_hotkey(self,*_):
        if sys.platform!='win32':return
        import ctypes
        from ctypes import wintypes
        user32=ctypes.windll.user32
        user32.RegisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int,wintypes.UINT,wintypes.UINT]
        user32.RegisterHotKey.restype=wintypes.BOOL
        user32.UnregisterHotKey.argtypes=[wintypes.HWND,ctypes.c_int]
        user32.UnregisterHotKey.restype=wintypes.BOOL
        hwnd=int(self.winId())
        if not self.global_hotkey.isChecked():
            if self.global_hotkey_registered:user32.UnregisterHotKey(hwnd,0x4D50)
            self.global_hotkey_registered=False;return
        if not self.global_hotkey_registered:
            # Native Windows hotkey only; no keyboard hook or key logging.
            self.global_hotkey_registered=bool(user32.RegisterHotKey(hwnd,0x4D50,0x0001|0x0002|0x4000,0x20))
            if not self.global_hotkey_registered:self.notify('Ctrl+Alt+Space tidak tersedia; gunakan F6 dalam MirrorPanel.')
    def nativeEvent(self,event_type,message):
        if sys.platform=='win32' and getattr(self,'global_hotkey_registered',False):
            import ctypes
            from ctypes import wintypes
            msg=wintypes.MSG.from_address(int(message))
            if msg.message==0x0312 and msg.wParam==0x4D50:
                QTimer.singleShot(0,self.quick_menu);return True,0
        return super().nativeEvent(event_type,message)
    def quick_menu(self):
        if self.radial and self.radial.isVisible():self.radial.hide();return
        if QApplication.activeModalWidget() is not None:return
        if self.radial is None:
            actions=[('Mirror',self.start_selected),('Files',lambda:self.open_device(self.need_serial())),('Install',self.install_apk),('Disconnect',self.disconnect),('Info',self.device_info),('Screenshot',self.screenshot)]
            self.radial=Radial(self,actions,self.settings.get('radial_position'),self.settings.get('radial_pinned',False))
        self.radial.show_wheel()
    def device_info(self):
        serial=self.need_serial()
        if serial:
            def work():
                return [self.engine.adb_result(['-s',serial,'shell',cmd]) for cmd in ['getprop ro.product.model','getprop ro.build.version.release','dumpsys battery','df -h /sdcard']]
            self.run_task(work,lambda r,e: self.error(e) if e else QMessageBox.information(self,'Device info', '\n\n'.join(s for _,s in r)))
    def screenshot(self):
        serial=self.need_serial()
        if not serial:return
        def work():
            folder=Path(self.engine.v['output_dir'].get());folder.mkdir(parents=True,exist_ok=True)
            p=subprocess.run([self.engine.adb_exe(),'-s',serial,'exec-out','screencap','-p'],capture_output=True,timeout=30,creationflags=core.NO_WINDOW,cwd=self.engine.work_dir())
            if p.returncode or not p.stdout.startswith(b'\x89PNG'):raise RuntimeError('Screenshot gagal.')
            target=folder/core.unique_output_name('screenshot',serial,'png');target.write_bytes(p.stdout);return str(target)
        self.run_task(work,lambda r,e:self.error(e) if e else self.notify('Screenshot: '+r))
    def open_device(self,serial):
        if serial not in self.online:return
        self.right.set_targets(serial);self.right.show();self.set_page(1);self.set_active(self.right)
    def set_active(self,p):self.active_pane=p
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'file_split'):
            orientation=Qt.Orientation.Vertical if self.file_split.width()<680 and self.right.isVisible() else Qt.Orientation.Horizontal
            if self.file_split.orientation()!=orientation:self.file_split.setOrientation(orientation)
    def toggle_dual(self):
        if self.right.isVisible():self.right.hide();self.active_pane=self.left
        else:self.right.show()
    def eventFilter(self,obj,event):
        if obj.property('filepane'):
            p=getattr(self,obj.property('filepane'),None)
            if event.type()==QEvent.Type.FocusIn and p:self.set_active(p)
            if event.type()==QEvent.Type.KeyPress:
                if p:self.set_active(p)
                for key,fn in [(QKeySequence.StandardKey.Copy,lambda:self.copy(False)),(QKeySequence.StandardKey.Cut,lambda:self.copy(True)),(QKeySequence.StandardKey.Paste,self.paste),(QKeySequence.StandardKey.Delete,lambda:self.mutate('delete'))]:
                    if event.matches(key):fn();return True
                if p and event.key()==Qt.Key.Key_F5:p.refresh();return True
                if p and event.key()==Qt.Key.Key_Backspace:p.up();return True
                if event.key()==Qt.Key.Key_N and event.modifiers()==(Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier):self.mutate('mkdir');return True
        return super().eventFilter(obj,event)
    def copy(self,move):
        p=self.active_pane
        try:
            src=p.context();names=tuple(p.selected())
            if not names:raise ValueError('Pilih file atau folder.')
            self.clip=(src,names,move);self.notify(('Cut: ' if move else 'Copy: ')+str(len(names))+' item')
        except ValueError as e:self.error(str(e))
    def paste(self):
        if not self.clip:self.error('Clipboard kosong.');return
        try:
            src,names,move=self.clip;dst=self.active_pane.context()
            if src==dst and self.right.isVisible():dst=(self.right if self.active_pane==self.left else self.left).context()
            if self.enqueue(src,dst,names,move) and move:self.clip=None
        except ValueError as e:self.error(str(e))
    def direct(self,move):
        if not self.right.isVisible():self.error('Aktifkan Dual pane terlebih dahulu.');return
        try:
            p=self.active_pane;other=self.right if p==self.left else self.left;self.enqueue(p.context(),other.context(),tuple(p.selected()),move)
        except ValueError as e:self.error(str(e))
    def enqueue(self,src,dst,names,move):
        if not names:raise ValueError('Pilih file atau folder.')
        if (src.kind,src.serial,src.directory)==(dst.kind,dst.serial,dst.directory):raise ValueError('Pilih folder tujuan berbeda.')
        for n in names:core.child_path(src,n,destructive=move);core.child_path(dst,n,destructive=True)
        if move and not ask(self,'Move',f'Pindahkan {len(names)} item?\n{src.title}: {src.directory}\n→ {dst.title}: {dst.directory}\nSumber hanya dihapus setelah verifikasi SHA-256.'):return False
        self.jobs.append(Job(src,dst,names,move));self.queue_dock.show();self.update_queue();self.run_next();return True
    def update_queue(self):
        sel=self.jobtree.currentItem();i=sel.data(0,ROLE) if sel else -1;self.jobtree.clear()
        for n,j in enumerate(self.jobs):
            title=j.names[0]+(f' +{len(j.names)-1}' if len(j.names)>1 else '');item=QTreeWidgetItem([title,'Move' if j.move else 'Copy',j.status,j.percent,j.speed,j.eta]);item.setData(0,ROLE,n);self.jobtree.addTopLevelItem(item)
            if i==n:self.jobtree.setCurrentItem(item)
        active=sum(j.status in ('Queued','Running','Preparing') for j in self.jobs);self.queue_button.setText(f'●  Transfer queue ({active})' if active else '●  Transfer queue')
    def run_next(self):
        if self.active_job or self.mutation:return
        j=next((x for x in self.jobs if x.status=='Queued'),None)
        if j is None:
            pending=dict(self.resume);self.resume.clear()
            for s,opts in pending.items():
                if s in self.online:self.start_mirror(s,opts)
            return
        if self.paused:return
        self.active_job=j;j.status='Preparing';self.update_queue()
        affected={j.src.serial,j.dst.serial}&set(self.mirrors)
        stop=[]
        if self.priority.currentText()=='Transfer Priority':
            for s in affected:
                if s not in self.online or self.online[s].connection!='WiFi':continue
                opts=self.mirror_options.get(s,{})
                if opts.get('record'):self.notify('Recording aktif; mirror tidak dihentikan otomatis.');continue
                p=self.mirrors.get(s)
                if p and p.poll() is None:
                    self.resume[s]=opts.copy();stop.append(p);self.stop_mirror(s,manual=False)
        def launch():
            try:
                for ctx in (j.src,j.dst):
                    if ctx.serial and ctx.serial not in self.online:raise ValueError('Perangkat offline. Sambungkan ulang sebelum Retry.')
                j.status='Running';self.update_queue()
                if not self.adapter.start(j.src,j.dst,j.names,j.move):raise RuntimeError('Transfer tidak dapat dimulai.')
            except Exception as e:self.transfer_done(str(e),False)
        if stop:
            def wait():
                for p in stop:p.wait(timeout=8)
            self.run_task(wait,lambda r,e:self.transfer_done('Mirror belum berhenti; transfer tidak dimulai.',False) if e else launch())
        else:launch()
    def transfer_progress(self,label,percent,transferred,total,speed):
        if not self.active_job:return
        j=self.active_job;j.percent='…' if percent is None else f'~{percent}%'
        self.progress.setRange(0,0 if percent is None else 100)
        if percent is not None:self.progress.setValue(percent)
        if speed and speed>0:j.speed=size_text(speed)+'/s';j.eta=eta_text(transferred,total,speed)
        self.queue_status.setText(label);self.update_queue()
    def transfer_done(self,message,success):
        j=self.active_job
        if j:
            j.message=message;j.status='Completed' if success else 'Cancelled' if 'dibatalkan' in message.lower() else 'Failed'
            if success:j.percent='100%';j.eta='0:00'
        self.active_job=None;self.progress.setRange(0,100);self.progress.setValue(100 if success else 0);self.queue_status.setText(message);self.update_queue();self.notify(message)
        for p in (self.left,self.right):
            if p.loaded and j and p.loaded in (j.src,j.dst):p.refresh()
        QTimer.singleShot(150,self.run_next)
    def pause(self):self.paused=True;self.queue_status.setText('Jeda setelah job aktif selesai.')
    def continue_queue(self):self.paused=False;self.run_next()
    def cancel(self):
        item=self.jobtree.currentItem()
        job=self.jobs[item.data(0,ROLE)] if item else self.active_job
        if not job:return
        if job.status=='Queued':
            job.status='Cancelled';job.message='Dibatalkan sebelum mulai.';self.update_queue();self.run_next()
        elif job is self.active_job and job.status=='Running' and ask(self,'Cancel','Batalkan transfer? File parsial mungkin tertinggal; tahap hapus Move yang sudah dimulai tidak dihentikan.'):self.adapter.cancel()
        elif job.status=='Preparing':self.notify('Tunggu persiapan selesai sebelum Cancel.')

    def job_detail(self):
        i=self.jobtree.currentItem()
        if i:
            j=self.jobs[i.data(0,ROLE)];QMessageBox.information(self,'Transfer detail',f'{j.status}\n{j.src.title}: {j.src.directory}\n→ {j.dst.title}: {j.dst.directory}\n\n{j.message}')
    def retry(self):
        i=self.jobtree.currentItem()
        if i:
            j=self.jobs[i.data(0,ROLE)]
            if j.status in ('Failed','Cancelled') and ask(self,'Retry','Ulangi seluruh job? File parsial mungkin perlu dibersihkan. Tidak ada overwrite otomatis.'):
                self.jobs.append(Job(j.src,j.dst,j.names,j.move));self.update_queue();self.run_next()
    def mutate(self,op):
        if self.active_job or any(j.status=='Queued' for j in self.jobs) or self.mutation:self.error('Selesaikan transfer/operasi aktif terlebih dahulu.');return
        p=self.active_pane
        try:
            ctx=p.context();names=p.selected();new=None
            if op=='mkdir':
                new,ok=QInputDialog.getText(self,'New folder','Nama folder:')
                if not ok:return
                core.child_path(ctx,new,destructive=True)
            else:
                if not names:raise ValueError('Pilih item terlebih dahulu.')
                if op=='rename':
                    if len(names)!=1:raise ValueError('Pilih satu item untuk Rename.')
                    new,ok=QInputDialog.getText(self,'Rename','Nama baru:',text=names[0])
                    if not ok:return
                    core.child_path(ctx,new,destructive=True)
                if op=='delete' and not ask(self,'Delete permanen',f'Hapus PERMANEN {len(names)} item dari {ctx.title}:\n{ctx.directory}\nTidak masuk Recycle Bin.'):return
                for n in names:core.child_path(ctx,n,destructive=True)
        except ValueError as e:self.error(str(e));return
        def work():
            paths=[core.child_path(ctx,n,destructive=True) for n in names]
            target=core.child_path(ctx,new,destructive=True) if new else None
            if ctx.kind=='local':
                if op=='mkdir':safe_local_path(ctx.directory);os.mkdir(target)
                elif op=='rename':
                    safe_local_path(paths[0])
                    if os.path.lexists(target):raise FileExistsError(target)
                    os.rename(paths[0],target)
                else:
                    for path in paths:safe_local_path(path)
                    for path in paths:core.safe_local_delete(path)
            else:
                def shell(cmd):
                    rc,out=self.adapter._adb_shell_command(cmd,serial=ctx.serial,timeout=180)
                    if rc:raise RuntimeError(out)
                for path in paths+([target] if target else []):safe_remote_parent(self.adapter._adb_shell_command,ctx.serial,path)
                if op=='mkdir':shell('mkdir '+shlex.quote(target))
                elif op=='rename':
                    a,b=map(shlex.quote,(paths[0],target));shell(f'if [ -L {a} ] || [ -e {b} ] || [ -L {b} ]; then exit 1; else mv {a} {b}; fi')
                else:
                    for path in paths:
                        a=shlex.quote(path);shell(f'if [ -L {a} ]; then exit 1; else rm -rf {a}; fi')
        self.mutation=True
        def done(r,e):
            self.mutation=False
            if e:self.error('Operasi gagal atau sebagian selesai: '+e)
            else:self.notify('Operasi selesai.')
            p.refresh();self.run_next()
        self.run_task(work,done)
    def app_serial(self):
        s=self.app_target.currentData();return s if s in self.online else None
    def refresh_apps(self):
        serial=self.app_serial();self.packages.clear()
        if not serial:self.app_status.setText('Pilih HP online');return
        self.app_status.setText('Memuat…')
        def done(res,err):
            if serial!=self.app_serial():return
            if err or res[0]:self.app_status.setText('Gagal membaca aplikasi');return
            for pkg in sorted(x.removeprefix('package:').strip() for x in res[1].splitlines() if x.startswith('package:')):self.packages.addTopLevelItem(QTreeWidgetItem([pkg]))
            self.app_status.setText(f'{self.packages.topLevelItemCount()} package')
        self.run_task(lambda:self.engine.adb_result(['-s',serial,'shell','pm list packages']),done)
    def install_apk(self):
        s=self.app_serial() if self.pages.currentIndex()==2 else self.need_serial()
        if not s:return
        files,_=QFileDialog.getOpenFileNames(self,'Install APK','','APK (*.apk)')
        if not files:return
        if not ask(self,'Install APK',f'Install {len(files)} APK ke {self.online[s].model}?'):return
        self.app_status.setText('Install berjalan…');self.notify('Install APK berjalan…')
        def done(res,err):
            self.app_status.setText('Install selesai (lihat hasil)')
            if err:self.error(err)
            else:QMessageBox.information(self,'Hasil install','\n'.join(res));self.refresh_apps()
        def work():
            result=[]
            for f in files:
                rc,out=self.engine.adb_result(['-s',s,'install','-r',f],timeout=1800);status,detail=apk_result(rc,out);result.append(Path(f).name+' — '+status+'\n'+detail[:300])
            return result
        self.run_task(work,done)
    def launch_package(self):
        item=self.packages.currentItem();s=self.app_serial()
        if s and item and re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*',item.text(0)):self.command(['-s',s,'shell','monkey','-p',item.text(0),'-c','android.intent.category.LAUNCHER','1'],'Launch')
    def export_apk(self):
        item=self.packages.currentItem();s=self.app_serial()
        if not s or not item:return
        pkg=item.text(0)
        if not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*',pkg):return
        root=QFileDialog.getExistingDirectory(self,'Simpan APK')
        if not root:return
        def work():
            rc,out=self.engine.adb_result(['-s',s,'shell','pm','path',pkg])
            if rc:raise RuntimeError(out)
            paths=[a.removeprefix('package:').strip() for a in out.splitlines() if a.startswith('package:')]
            if not paths:raise RuntimeError('APK tidak ditemukan.')
            import tempfile
            dest=Path(tempfile.mkdtemp(prefix=pkg+'_',dir=root))
            for remote in paths:
                rc,out=self.engine.adb_result(['-s',s,'pull',remote,str(dest)],timeout=1800)
                if rc:raise RuntimeError(out)
            return str(dest)
        self.run_task(work,lambda r,e:self.error(e) if e else self.notify('APK disimpan: '+r))
    def mirror_settings(self):
        dlg=QDialog(self);dlg.setWindowTitle('Mirror settings');dlg.resize(520,560);layout=QVBoxLayout(dlg);tabs=QTabWidget();layout.addWidget(tabs)
        groups={'Video':['max_size','bitrate','max_fps','codec','orientation','crop'],'Control':['turn_screen_off','stay_awake','power_off_on_close','disable_screensaver','fullscreen','always_on_top','borderless','window_title','no_control','show_touches','keyboard','mouse','no_clipboard'],'Audio & record':['no_audio','audio_source','audio_bitrate','record','no_playback','record_format','output_dir'],'Camera':['camera','camera_facing','camera_size','extra']}
        widgets={};combos={'codec':['h264','h265','av1'],'orientation':list(core.ORIENTATIONS),'keyboard':['sdk','uhid','aoa'],'mouse':['sdk','uhid','aoa'],'audio_source':['output','mic','playback'],'record_format':['mp4','mkv'],'camera_facing':['back','front','external']}
        for title,keys in groups.items():
            page=QWidget();form=QFormLayout(page)
            for k in keys:
                value=self.engine.v[k].get()
                if isinstance(value,bool):w=QCheckBox();w.setChecked(value)
                elif k in combos:w=QComboBox();w.addItems(combos[k]);w.setEditable(True);w.setCurrentText(value)
                else:w=QLineEdit(value)
                widgets[k]=w;form.addRow(k.replace('_',' ').capitalize(),w)
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(page);tabs.addTab(scroll,title)
        bb=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel);bb.accepted.connect(dlg.accept);bb.rejected.connect(dlg.reject);layout.addWidget(bb)
        if dlg.exec()==QDialog.DialogCode.Accepted:
            for k,w in widgets.items():self.engine.v[k].set(w.isChecked() if isinstance(w,QCheckBox) else w.currentText() if isinstance(w,QComboBox) else w.text())
            self.notify('Pengaturan diterapkan untuk mirror berikutnya.')
    def open_output(self):
        try:p=Path(self.engine.v['output_dir'].get());p.mkdir(parents=True,exist_ok=True);os.startfile(str(p))
        except Exception as e:self.error(str(e))
    def closeEvent(self,event):
        if self.pending or self.active_job or any(j.status=='Queued' for j in self.jobs) or self.mutation:self.error('Selesaikan antrean/operasi aktif sebelum keluar.');event.ignore();return
        if self.mirrors and not ask(self,'Exit','Hentikan mirror yang aktif dan keluar?'):event.ignore();return
        self.closing=True
        if self.radial:self.radial.hide();self.settings.update(self.radial.configuration())
        if sys.platform=='win32' and self.global_hotkey_registered:
            import ctypes
            ctypes.windll.user32.UnregisterHotKey(int(self.winId()),0x4D50);self.global_hotkey_registered=False
        for serial in list(self.mirrors):self.stop_mirror(serial)
        try:write_json(SETTINGS,{'theme':self.theme.currentText(),'priority':self.priority.currentText(),'options':self.engine.options(),'geometry':base64.b64encode(bytes(self.saveGeometry())).decode(),'layout':base64.b64encode(bytes(self.saveState())).decode(),'split':self.split.sizes(),'radial_position':self.settings.get('radial_position'),'radial_pinned':self.settings.get('radial_pinned',False),'global_hotkey':self.global_hotkey.isChecked()})
        except Exception as e:print(e)
        event.accept()

def main():
    app=QApplication(sys.argv);app.setApplicationName('MirrorPanel');app.setFont(QFont('Segoe UI',10))
    w=Window();w.show();return app.exec()
if __name__=='__main__':sys.exit(main())
