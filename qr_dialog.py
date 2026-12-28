"""Qt view for the temporary Android Wireless Debugging enrollment QR."""
import math
import time
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QColor,QImage,QPainter,QPixmap
from PySide6.QtWidgets import QDialog,QLabel,QPushButton,QVBoxLayout,QHBoxLayout,QFrame
from qr_pairing import qr_matrix,SCAN_SECONDS

class PairQrDialog(QDialog):
    def __init__(self,parent,ticket):
        super().__init__(parent)
        self.setWindowTitle('Pair device · QR')
        self.setMinimumWidth(440)
        layout=QVBoxLayout(self);layout.setContentsMargins(22,20,22,20);layout.setSpacing(10)
        title=QLabel('Pair WiFi dengan QR');title.setObjectName('heading');layout.addWidget(title)
        hint=QLabel('Di HP: Developer Options → Wireless Debugging →\nPair device with QR code. Scan kode di bawah.');hint.setWordWrap(True);layout.addWidget(hint)
        frame=QFrame();frame.setStyleSheet('QFrame { background:#ffffff; border-radius:10px; }')
        box=QVBoxLayout(frame);box.setContentsMargins(12,12,12,12)
        self.qr=QLabel();self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter);self.qr.setStyleSheet('QLabel { background:#ffffff; color:#182535; }')
        matrix=qr_matrix(ticket);scale=max(6,336//len(matrix));size=scale*len(matrix)
        img=QImage(size,size,QImage.Format.Format_RGB32);img.fill(QColor('white'))
        painter=QPainter(img);painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor('black'))
        for y,row in enumerate(matrix):
            for x,dark in enumerate(row):
                if dark:painter.drawRect(x*scale,y*scale,scale,scale)
        painter.end();self.qr.setPixmap(QPixmap.fromImage(img));self.qr.setMinimumHeight(size);box.addWidget(self.qr)
        layout.addWidget(frame)
        self.status=QLabel('Menunggu HP scan QR…');self.status.setAlignment(Qt.AlignmentFlag.AlignCenter);self.status.setWordWrap(True);layout.addWidget(self.status)
        self.expiry=QLabel('');self.expiry.setAlignment(Qt.AlignmentFlag.AlignCenter);self.expiry.setObjectName('muted');layout.addWidget(self.expiry)
        note=QLabel('Gunakan jaringan WiFi tepercaya yang sama. QR ini khusus satu sesi; jangan dibagikan.');note.setWordWrap(True);note.setObjectName('muted');layout.addWidget(note)
        actions=QHBoxLayout();self.retry_button=QPushButton('QR baru');self.retry_button.hide();actions.addWidget(self.retry_button)
        self.manual_button=QPushButton('Connect manual…');self.manual_button.hide();actions.addWidget(self.manual_button)
        actions.addStretch();self.close_button=QPushButton('Batal');self.close_button.clicked.connect(self.reject);actions.addWidget(self.close_button);layout.addLayout(actions)
        self.deadline=time.monotonic()+SCAN_SECONDS;self.stage='waiting'
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(250);self.tick()
    def tick(self):
        remaining=max(0,math.ceil(self.deadline-time.monotonic()))
        self.expiry.setText(f'QR berlaku {remaining} detik')
        if not remaining:
            self.erase_qr('QR kedaluwarsa')
            self.timer.stop()
    def erase_qr(self,text):
        self.qr.clear();self.qr.setText(text)
    def progress(self,stage,message):
        self.stage=stage;self.status.setText(message)
        if stage!='waiting':
            self.timer.stop();self.expiry.setText('');self.erase_qr('QR terdeteksi')
    def complete(self,result):
        self.timer.stop();self.expiry.clear()
        if result.state=='online':title='Tersambung'
        elif result.state=='paired_offline':title='Paired · belum online'
        else:title='Sesi QR selesai'
        self.erase_qr(title)
        self.status.setText(result.message)
        self.close_button.setText('Tutup')
        if result.state in ('failed','timeout','cancelled'):self.retry_button.show()
        if result.state=='paired_offline':self.manual_button.show()
        if result.address and result.state=='paired_offline':
            self.expiry.setText('Iklan terakhir: '+result.address+' (cek port terbaru di HP)')
    def done(self,code):
        self.timer.stop();self.qr.clear()
        super().done(code)
