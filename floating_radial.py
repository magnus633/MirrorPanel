"""Non-modal, movable command ring. No external images or game assets."""
import math
from PySide6.QtCore import Qt,QPoint,QPointF,QRectF,QRect
from PySide6.QtGui import QColor,QPainter,QPainterPath,QPen,QFont,QRegion,QCursor
from PySide6.QtWidgets import QWidget,QApplication
from radial_logic import sector_at,cycle_sector

class Radial(QWidget):
    SIZE=330
    CENTER=165
    OUTER=155
    INNER=62
    def __init__(self,parent,actions,position=None,pinned=False):
        super().__init__(parent,Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(self.SIZE,self.SIZE)
        self.setMask(QRegion(QRect(5,5,320,320),QRegion.RegionType.Ellipse))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setWindowTitle('MirrorPanel · Quick Menu')
        self.actions=list(actions);self.selected=None;self.pinned=bool(pinned)
        self.saved_position=position;self.press_pos=None;self.drag_offset=None
        self.pressed_sector=None;self.did_drag=False
        self.setToolTip('1–6: jalankan aksi · ←/→: pilih · Enter: jalankan · Esc/F6: sembunyikan · Drag tengah: pindah · Klik tengah: pin/unpin')
    def show_wheel(self):
        pos=self.saved_position
        if not isinstance(pos,(tuple,list)) or len(pos)!=2 or not all(isinstance(n,int) for n in pos):
            cursor=QCursor.pos();pos=(cursor.x()-self.CENTER,cursor.y()-self.CENTER)
        pt=QPoint(*pos)
        screen=QApplication.screenAt(pt+QPoint(self.CENTER,self.CENTER)) or QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen:
            r=screen.availableGeometry()
            pt=QPoint(max(r.left(),min(pt.x(),r.right()-self.SIZE+1)),max(r.top(),min(pt.y(),r.bottom()-self.SIZE+1)))
        self.move(pt);self.selected=None;self.show();self.raise_();self.activateWindow();self.setFocus();self.update()
    def ring_path(self,index):
        c=self.CENTER;outer=self.OUTER;inner=self.INNER
        span=360/len(self.actions)-5
        angle=90-index*360/len(self.actions)+span/2
        def point(r,a):
            a=math.radians(a)
            return QPointF(c+r*math.cos(a),c-r*math.sin(a))
        p=QPainterPath(point(outer,angle))
        p.arcTo(QRectF(c-outer,c-outer,2*outer,2*outer),angle,-span)
        p.lineTo(point(inner,angle-span))
        p.arcTo(QRectF(c-inner,c-inner,2*inner,2*inner),angle-span,span)
        p.closeSubpath()
        return p
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=self.CENTER
        p.setPen(QPen(QColor('#52728a'),1.4));p.setBrush(QColor(12,22,32,232));p.drawEllipse(QPointF(c,c),159,159)
        for i,(label,_) in enumerate(self.actions):
            active=i==self.selected
            p.setPen(QPen(QColor('#88e1ff' if active else '#405665'),2 if active else 1))
            p.setBrush(QColor('#206b91' if active else '#1b3445'))
            p.drawPath(self.ring_path(i))
            ang=math.radians(i*360/len(self.actions)-90)
            x=c+112*math.cos(ang);y=c+112*math.sin(ang)
            p.setFont(QFont('Segoe UI',10,QFont.Weight.Bold));p.setPen(QColor('#f4f9ff'))
            p.drawText(QRectF(x-52,y-10,104,24),Qt.AlignmentFlag.AlignCenter,label)
            p.setFont(QFont('Segoe UI',9,QFont.Weight.DemiBold));p.setPen(QColor('#a7e5ff' if active else '#9ac1d2'))
            p.drawText(QRectF(x-18,y-30,36,17),Qt.AlignmentFlag.AlignCenter,str(i+1))
        p.setPen(QPen(QColor('#75d5fa' if self.pinned else '#467d9d'),2));p.setBrush(QColor('#112b3f'));p.drawEllipse(QPointF(c,c),57,57)
        p.setFont(QFont('Segoe UI',11,QFont.Weight.Bold));p.setPen(QColor('#f0f7fc'))
        p.drawText(QRectF(c-53,c-33,106,40),Qt.AlignmentFlag.AlignCenter,'QUICK\nMENU')
        p.setFont(QFont('Segoe UI',8));p.setPen(QColor('#8ce1f6' if self.pinned else '#a7c3d4'))
        p.drawText(QRectF(c-55,c+9,110,18),Qt.AlignmentFlag.AlignCenter,'PINNED' if self.pinned else 'Drag to move')
        p.drawText(QRectF(c-55,c+25,110,16),Qt.AlignmentFlag.AlignCenter,'Click: unpin' if self.pinned else 'Click: pin')
        p.end()
    def sector(self,pos):
        return sector_at(pos.x()-self.CENTER,pos.y()-self.CENTER,self.INNER,self.OUTER,len(self.actions))
    def in_center(self,pos):
        return math.hypot(pos.x()-self.CENTER,pos.y()-self.CENTER)<self.INNER
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.press_pos=event.globalPosition().toPoint();self.did_drag=False
            if self.in_center(event.position()):
                self.drag_offset=self.press_pos-self.pos();self.pressed_sector=None
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            else:self.pressed_sector=self.sector(event.position())
            event.accept()
        elif event.button()==Qt.MouseButton.RightButton:self.hide();event.accept()
    def mouseMoveEvent(self,event):
        if self.drag_offset is not None and self.press_pos is not None:
            p=event.globalPosition().toPoint()
            if (p-self.press_pos).manhattanLength()>=4:self.did_drag=True
            if self.did_drag:
                self.move(p-self.drag_offset);self.saved_position=[self.x(),self.y()]
        else:
            self.selected=self.sector(event.position());self.update()
            self.setCursor(Qt.CursorShape.OpenHandCursor if self.in_center(event.position()) else Qt.CursorShape.PointingHandCursor if self.selected is not None else Qt.CursorShape.ArrowCursor)
    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:return
        drag=self.drag_offset is not None;pressed=self.pressed_sector;self.drag_offset=None;self.press_pos=None;self.pressed_sector=None
        if drag:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not self.did_drag:self.pinned=not self.pinned;self.update()
        elif pressed is not None and pressed==self.sector(event.position()):self.pick(pressed)
        event.accept()
    def leaveEvent(self,event):
        if self.drag_offset is None:self.selected=None;self.update()
    def keyPressEvent(self,event):
        key=event.key()
        if event.isAutoRepeat() and key not in (Qt.Key.Key_Left,Qt.Key.Key_Right,Qt.Key.Key_A,Qt.Key.Key_D):event.accept();return
        if key in (Qt.Key.Key_Escape,Qt.Key.Key_F6):self.hide()
        elif Qt.Key.Key_1<=key<=Qt.Key.Key_6 and key-Qt.Key.Key_1<len(self.actions):self.pick(int(key-Qt.Key.Key_1))
        elif key in (Qt.Key.Key_Left,Qt.Key.Key_A):self.selected=cycle_sector(self.selected,-1,len(self.actions));self.update()
        elif key in (Qt.Key.Key_Right,Qt.Key.Key_D):self.selected=cycle_sector(self.selected,1,len(self.actions));self.update()
        elif key in (Qt.Key.Key_Up,Qt.Key.Key_W):self.selected=0;self.update()
        elif key in (Qt.Key.Key_Down,Qt.Key.Key_S):self.selected=len(self.actions)//2;self.update()
        elif key in (Qt.Key.Key_Return,Qt.Key.Key_Enter,Qt.Key.Key_Space):
            if self.selected is not None:self.pick(self.selected)
        else:super().keyPressEvent(event);return
        event.accept()
    def pick(self,index):
        if not 0<=index<len(self.actions):return
        self.hide()
        try:self.actions[index][1]()
        finally:
            if self.pinned and not getattr(self.parentWidget(),'closing',False):
                self.show();self.raise_()
    def configuration(self):
        return {'radial_position':self.saved_position,'radial_pinned':self.pinned}
