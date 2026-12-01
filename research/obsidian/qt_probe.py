import sys
import PySide6
from PySide6.QtCore import QTimer, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

print("Python:", sys.version, "PySide:", PySide6.__version__, "Qt:", qVersion(), flush=True)
app = QGuiApplication([])
engine = QQmlApplicationEngine()
warnings = []
engine.warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
engine.loadData(b"""
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window
ApplicationWindow {
    visible: true
    width: 400
    height: 240
    color: "#090909"
    property bool activated: false
    ColumnLayout {
        anchors.centerIn: parent
        Label { text: "Obsidian runtime probe"; color: "#f5f5f7" }
        Button { text: "Check"; onClicked: activated = true }
    }
    FileDialog { title: "Export"; fileMode: FileDialog.SaveFile }
    Timer { interval: 100; running: true; onTriggered: activated = true }
}
""")
if not engine.rootObjects():
    raise SystemExit("FAIL: QML root unavailable")
root = engine.rootObjects()[0]
def finish():
    image = root.grabWindow()
    saved = not image.isNull() and image.save("qt-probe.png")
    ok = bool(root.property("activated")) and saved and not warnings
    print("Warnings:", warnings, flush=True)
    print("Result:", "PASS" if ok else "FAIL", flush=True)
    app.exit(0 if ok else 1)
QTimer.singleShot(1000, finish)
QTimer.singleShot(10000, lambda: app.exit(1))
sys.exit(app.exec())
