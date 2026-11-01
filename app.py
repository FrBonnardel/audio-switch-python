import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys

if sys.platform != "win32":
    raise SystemExit("Audio Switch Python fonctionne uniquement sous Windows.")

from comtypes import COMError
from PySide6.QtCore import QPoint, QRect, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor, QCursor, QDesktopServices, QIcon, QPainter, QPen, QPixmap,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QPushButton, QScrollArea, QSlider, QSystemTrayIcon, QVBoxLayout,
)

from audio import AudioController, AudioState
from headset import ArctisReceiver, AutoSwitcher, HeadsetMonitor
from windows import APP_NAME, data_directory, set_startup, startup_enabled


LOG = logging.getLogger(APP_NAME)
EXPECTED_ERRORS = (COMError, OSError, RuntimeError, ValueError)

STYLE = """
QFrame#panel { background: #20242c; border: 1px solid #414957; border-radius: 12px; }
QLabel { color: #eef2f8; font-size: 13px; }
QLabel#title { font-size: 18px; font-weight: 600; }
QLabel#hint { color: #aeb8c8; font-size: 12px; }
QLabel#error { color: #ffb4b4; font-size: 12px; }
QPushButton { color: #eef2f8; background: #303744; border: 1px solid #414957;
              padding: 10px; border-radius: 6px; text-align: left; }
QPushButton:hover { background: #414c5f; }
QPushButton:checked { background: #244d75; border-color: #72b7ff; }
QPushButton:disabled { color: #778090; }
QSlider::groove:horizontal { background: #414957; height: 6px; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #72b7ff; border-radius: 3px; }
QSlider::handle:horizontal { background: #c6e4ff; width: 16px;
                            margin: -5px 0; border-radius: 8px; }
QScrollArea { border: none; background: transparent; }
QWidget#outputs { background: transparent; }
"""


def speaker_icon(muted: bool = False) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#8ac5ff"), 5, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline([QPoint(12, 26), QPoint(23, 26), QPoint(34, 15),
                          QPoint(34, 49), QPoint(23, 38), QPoint(12, 38),
                          QPoint(12, 26)])
    if muted:
        painter.drawLine(43, 25, 55, 39)
        painter.drawLine(55, 25, 43, 39)
    else:
        painter.drawArc(QRect(27, 19, 25, 26), -65 * 16, 130 * 16)
        painter.drawArc(QRect(25, 10, 36, 44), -65 * 16, 130 * 16)
    painter.end()
    return QIcon(pixmap)


def popup_position(anchor: QPoint, size, available: QRect) -> QPoint:
    x = max(available.left(), min(anchor.x() - size.width() // 2,
                                 available.right() - size.width() + 1))
    y = max(available.top(), min(anchor.y() - size.height() - 8,
                                available.bottom() - size.height() + 1))
    return QPoint(x, y)


def headset_icon(muted: bool = False) -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#8ac5ff"), 5, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawArc(QRect(12, 10, 40, 44), 0, 180 * 16)
    painter.drawLine(12, 32, 12, 44)
    painter.drawLine(52, 32, 52, 44)
    painter.drawRoundedRect(QRect(10, 32, 10, 20), 4, 4)
    painter.drawRoundedRect(QRect(44, 32, 10, 20), 4, 4)
    if muted:
        painter.drawLine(26, 35, 38, 47)
        painter.drawLine(38, 35, 26, 47)
    painter.end()
    return QIcon(pixmap)


class AudioPopup(QFrame):
    def __init__(self, audio: AudioController):
        super().__init__(None, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.audio = audio
        self.state: AudioState | None = None
        self.last_error: str | None = None
        self.setObjectName("panel")
        self.setStyleSheet(STYLE)
        self.setFixedWidth(380)
        self.setWindowTitle("Audio Switch Python")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        title = QLabel("Audio Switch")
        title.setObjectName("title")
        layout.addWidget(title)
        self.current = QLabel("Chargement...")
        self.current.setWordWrap(True)
        layout.addWidget(self.current)

        volume_row = QHBoxLayout()
        self.mute = QPushButton("Muet")
        self.mute.setCheckable(True)
        self.mute.setFixedWidth(80)
        self.mute.clicked.connect(self.change_mute)
        volume_row.addWidget(self.mute)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setAccessibleName("Volume de la sortie audio")
        self.slider.valueChanged.connect(self.change_volume)
        volume_row.addWidget(self.slider)
        self.percent = QLabel("0 %")
        self.percent.setFixedWidth(45)
        volume_row.addWidget(self.percent)
        layout.addLayout(volume_row)

        hint = QLabel("Sortie par defaut - clic pour changer")
        hint.setObjectName("hint")
        layout.addWidget(hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.output_widget = QFrame()
        self.output_widget.setObjectName("outputs")
        self.outputs_layout = QVBoxLayout(self.output_widget)
        self.outputs_layout.setContentsMargins(0, 0, 0, 0)
        self.outputs_layout.setSpacing(6)
        self.scroll.setWidget(self.output_widget)
        layout.addWidget(self.scroll)
        self.buttons: dict[str, QPushButton] = {}

        self.error = QLabel()
        self.error.setObjectName("error")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        refresh = QPushButton("Actualiser")
        refresh.clicked.connect(self.refresh)
        layout.addWidget(refresh)

        self.timer = QTimer(self)
        self.timer.setInterval(700)
        self.timer.timeout.connect(self.refresh)

    def report_error(self, message: str) -> None:
        if message != self.last_error:
            LOG.exception(message)
        self.last_error = message
        self.error.setText(message)
        self.error.show()
        self.adjustSize()

    def refresh(self) -> bool:
        try:
            state = self.audio.snapshot()
        except EXPECTED_ERRORS as error:
            self.state = None
            self.slider.setEnabled(False)
            self.mute.setEnabled(False)
            for button in self.buttons.values():
                button.setEnabled(False)
            self.report_error(f"Lecture audio impossible : {error}")
            return False

        previous = self.state
        self.state = state
        self.last_error = None
        self.error.hide()
        output_names = {output.id: output.name for output in state.outputs}
        self.current.setText(output_names.get(state.default_id, "Aucune sortie par defaut"))
        self.slider.setEnabled(state.default_id is not None)
        self.mute.setEnabled(state.default_id is not None)
        # Keep a drag attached to its original endpoint if Windows changes defaults.
        if previous and previous.default_id != state.default_id and self.slider.isSliderDown():
            self.slider.setSliderDown(False)
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True)
            self.slider.setValue(state.volume)
            self.slider.blockSignals(False)
            self.percent.setText(f"{state.volume} %")
        self.mute.setChecked(state.muted)
        self.mute.setText("Son" if state.muted else "Muet")
        if previous is None or previous.outputs != state.outputs:
            while self.outputs_layout.count():
                item = self.outputs_layout.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            self.buttons.clear()
            for output in state.outputs:
                button = QPushButton(output.name)
                button.setCheckable(True)
                button.setToolTip(output.name)
                button.setAccessibleName(f"Selectionner {output.name}")
                button.clicked.connect(
                    lambda _checked=False, device_id=output.id: self.select_output(device_id)
                )
                self.buttons[output.id] = button
                self.outputs_layout.addWidget(button)
            if not state.outputs:
                self.outputs_layout.addWidget(QLabel("Aucune sortie audio connectee."))
            self.scroll.setFixedHeight(min(240, max(48, len(state.outputs) * 48)))
        for device_id, button in self.buttons.items():
            button.setEnabled(True)
            button.setChecked(device_id == state.default_id)
        self.adjustSize()
        return True

    def change_volume(self, value: int) -> None:
        if self.state is None or self.state.default_id is None:
            return
        try:
            self.audio.set_volume(self.state.default_id, value)
        except EXPECTED_ERRORS as error:
            self.report_error(f"Volume non applique : {error}")
            return
        self.percent.setText(f"{value} %")

    def change_mute(self, checked: bool) -> None:
        if self.state is None or self.state.default_id is None:
            return
        try:
            self.audio.set_mute(self.state.default_id, checked)
        except EXPECTED_ERRORS as error:
            self.mute.setChecked(self.state.muted)
            self.report_error(f"Mode muet non applique : {error}")
            return
        self.refresh()

    def select_output(self, device_id: str) -> None:
        try:
            self.audio.select_output(device_id)
        except EXPECTED_ERRORS as error:
            # Read the real state even after a partially applied role change.
            self.refresh()
            self.report_error(f"Changement de sortie impossible : {error}")
            return
        self.refresh()

    def open_at(self, anchor: QPoint) -> None:
        self.refresh()
        screen = QApplication.screenAt(anchor) or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            self.setFixedWidth(min(380, available.width()))
            self.adjustSize()
            self.move(popup_position(anchor, self.size(), available))
        self.show()
        self.raise_()
        self.activateWindow()

    def showEvent(self, event) -> None:
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.timer.stop()
        super().hideEvent(event)


class TrayApplication:
    def __init__(self, app: QApplication, log_path: Path):
        self.app = app
        self.log_path = log_path
        self.popup = AudioPopup(AudioController())
        self.headset_connected = False
        self.icon_muted = False
        self.tray = QSystemTrayIcon(speaker_icon(), app)
        self.tray.setToolTip("Audio Switch - clic pour le volume et les sorties")
        self.menu = QMenu()
        self.menu.addAction("Volume et sorties", self.show_popup)
        settings = QSettings(str(data_directory() / "automation.ini"), QSettings.Format.IniFormat)
        self.automation = AutoSwitcher(self.popup.audio, settings)
        self.auto_action = self.menu.addAction("Auto : casque Arctis 7 sans fil")
        self.auto_action.setCheckable(True)
        self.auto_action.setChecked(self.automation.enabled)
        self.auto_action.triggered.connect(self.toggle_automation)
        self.headset_status = self.menu.addAction("Arctis 7 : detection en cours")
        self.headset_status.setEnabled(False)
        self.auto_error: str | None = None
        self.monitor = HeadsetMonitor(app)
        self.monitor.presence.connect(self.headset_presence)
        self.monitor.failure.connect(self.headset_failure)
        self.monitor.start()
        self.startup = self.menu.addAction("Lancer a l'ouverture de session")
        self.startup.setCheckable(True)
        self.startup.triggered.connect(self.toggle_startup)
        self.menu.aboutToShow.connect(self.read_startup)
        self.menu.addAction("Ouvrir le journal", self.open_log)
        self.menu.addSeparator()
        self.menu.addAction("Quitter", app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.tray.show()
        self.timer = QTimer(app)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.update_tooltip)
        self.timer.start()
        self.last_error: str | None = None
        self.update_tooltip()
        app.aboutToQuit.connect(self.tray.hide)
        app.aboutToQuit.connect(self.shutdown)

    def toggle_automation(self, enabled: bool) -> None:
        try:
            self.automation.set_enabled(enabled)
        except EXPECTED_ERRORS as error:
            self.headset_failure(str(error))
        self.auto_action.setChecked(self.automation.enabled)

    def headset_presence(self, connected: bool) -> None:
        self.headset_connected = connected
        self.update_icon()
        self.headset_status.setText(
            "Arctis 7 : connecte" if connected else "Arctis 7 : eteint / hors liaison"
        )
        try:
            self.automation.update(connected)
        except EXPECTED_ERRORS as error:
            self.headset_failure(str(error))
            return
        self.auto_error = None
        if self.popup.isVisible():
            self.popup.refresh()

    def headset_failure(self, message: str) -> None:
        self.headset_status.setText(f"Arctis 7 : {message}")
        if message != self.auto_error:
            LOG.error("Detection/commutation Arctis 7 : %s", message)
            self.tray.showMessage("Arctis 7", message, QSystemTrayIcon.MessageIcon.Warning)
        self.auto_error = message

    def shutdown(self) -> None:
        self.monitor.stop()
        try:
            self.automation.restore()
        except EXPECTED_ERRORS as error:
            LOG.exception("Restauration des sorties a la fermeture : %s", error)
            QMessageBox.warning(None, "Audio Switch", f"Sorties non restaurees : {error}")

    def notify_error(self, message: str) -> None:
        LOG.exception(message)
        self.tray.showMessage("Audio Switch", message, QSystemTrayIcon.MessageIcon.Warning)

    def read_startup(self) -> None:
        try:
            self.startup.setChecked(startup_enabled())
            self.startup.setEnabled(True)
        except EXPECTED_ERRORS as error:
            self.startup.setEnabled(False)
            self.notify_error(f"Lecture du demarrage automatique impossible : {error}")

    def toggle_startup(self, enabled: bool) -> None:
        try:
            set_startup(enabled)
        except EXPECTED_ERRORS as error:
            self.read_startup()
            self.notify_error(f"Demarrage automatique non modifie : {error}")

    def open_log(self) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_path))):
            message = "Impossible d'ouvrir le journal."
            LOG.error(message)
            self.tray.showMessage("Audio Switch", message, QSystemTrayIcon.MessageIcon.Warning)

    def show_popup(self) -> None:
        rect = self.tray.geometry()
        self.popup.open_at(rect.center() if rect.isValid() else QCursor.pos())

    def activate(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if self.popup.isVisible():
                self.popup.hide()
            else:
                self.show_popup()

    def update_tooltip(self) -> None:
        try:
            state = self.popup.audio.snapshot()
        except EXPECTED_ERRORS as error:
            message = f"Audio indisponible : {error}"
            if message != self.last_error:
                self.notify_error(message)
            self.last_error = message
            self.tray.setToolTip(message)
            return
        self.last_error = None
        name = next((output.name for output in state.outputs
                     if output.id == state.default_id), "Aucune sortie par defaut")
        self.icon_muted = state.muted
        self.update_icon()
        self.tray.setToolTip(f"{name}\n{'Muet' if state.muted else f'{state.volume} %'}")

    def update_icon(self) -> None:
        icon = headset_icon if self.headset_connected else speaker_icon
        self.tray.setIcon(icon(self.icon_muted))


def smoke_test(app: QApplication) -> int:
    state = AudioController().snapshot()
    popup = AudioPopup(AudioController())
    popup.open_at(QPoint(300, 500))
    app.processEvents()
    if popup.state != state or len(popup.buttons) != len(state.outputs):
        raise RuntimeError("Le panneau ne correspond pas a l'etat audio Windows.")
    popup.hide()
    result = {
        "tray_available": QSystemTrayIcon.isSystemTrayAvailable(),
        "outputs": len(state.outputs),
        "default_present": state.default_id is not None,
        "volume": state.volume,
        "popup_ok": True,
    }
    print(json.dumps(result))
    (data_directory() / "smoke-test.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    return 0 if result["tray_available"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Volume et sorties audio depuis le tray Windows.")
    parser.add_argument("--smoke-test", action="store_true", help="Verifier sans changer le son.")
    parser.add_argument("--headset-test", action="store_true", help="Lire la liaison Arctis 7.")
    args = parser.parse_args()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(speaker_icon())
    try:
        log_path = data_directory() / "audio-switch.log"
        handler = RotatingFileHandler(log_path, maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(handler)
        LOG.setLevel(logging.INFO)
        logging.captureWarnings(True)
        logging.getLogger("py.warnings").addHandler(handler)
        if args.smoke_test:
            return smoke_test(app)
        if args.headset_test:
            result = {"arctis_connected": ArctisReceiver().connected()}
            print(json.dumps(result))
            (data_directory() / "headset-test.json").write_text(
                json.dumps(result), encoding="utf-8"
            )
            return 0
        if not QSystemTrayIcon.isSystemTrayAvailable():
            raise RuntimeError("La zone de notification Windows n'est pas disponible.")
        socket = QLocalSocket()
        socket.connectToServer(APP_NAME)
        if socket.waitForConnected(500):
            socket.write(b"show")
            socket.flush()
            socket.waitForBytesWritten(500)
            socket.disconnectFromServer()
            return 0
        server = QLocalServer(app)
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(APP_NAME):
            raise RuntimeError(f"Impossible de creer l'instance unique : {server.errorString()}")
        controller = TrayApplication(app, log_path)

        def connection() -> None:
            client = server.nextPendingConnection()
            if client is not None:
                controller.show_popup()
                client.disconnectFromServer()
                client.deleteLater()

        server.newConnection.connect(connection)
        LOG.info("Application demarree.")
        result = app.exec()
        server.close()
        return result
    except EXPECTED_ERRORS as error:
        LOG.exception("Echec du lancement")
        QMessageBox.critical(None, "Audio Switch", str(error))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
