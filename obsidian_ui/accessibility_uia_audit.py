"""Inspect Qt's live QAccessible accessibility tree (used by Windows Narrator / UIA) across all Obsidian pages."""
import json
import sys
from pathlib import Path

OBS_ROOT = Path(__file__).resolve().parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
OUT = OBS_ROOT / "results" / "qaccessible_audit.json"
sys.path.insert(0, str(OBS_ROOT))

from PySide6.QtCore import QTimer, QUrl  # noqa: E402
from PySide6.QtGui import QAccessible, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuickControls2 import QQuickStyle  # noqa: E402

from standalone_launcher import _build_bridge, create_standalone_context  # noqa: E402


def walk_accessible(iface, out, depth=0, seen=None):
    if iface is None or not iface.isValid():
        return
    if seen is None:
        seen = set()
    key = (repr(iface.object()), iface.text(QAccessible.Name), str(iface.role()), depth)
    if len(out) > 250:
        return
    name = iface.text(QAccessible.Name) or ""
    role = str(iface.role()).split(".")[-1]
    st = iface.state()
    if name or role in ("PushButton", "CheckBox", "ComboBox", "EditableText", "Dialog", "PageTab", "ListItem", "ProgressBar"):
        out.append({
            "depth": depth,
            "role": role,
            "name": name,
            "focusable": bool(st.focusable),
            "focused": bool(st.focused),
            "checked": bool(st.checked),
            "disabled": bool(st.disabled),
        })
    for i in range(iface.childCount()):
        child = iface.child(i)
        if child is not None and child.isValid():
            walk_accessible(child, out, depth + 1, seen)


def main():
    app = QGuiApplication(sys.argv[:1])
    QQuickStyle.setStyle("Basic")
    ctx = create_standalone_context(ephemeral=True)
    bridge = _build_bridge(ctx)
    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("bridge", bridge)
    engine.load(QUrl.fromLocalFile(str(APP_ROOT / "qml" / "Main.qml")))
    win = engine.rootObjects()[0]

    report = {"screens": {}, "narrator_ready_checks": []}

    def capture(label):
        root_iface = QAccessible.queryAccessibleInterface(win)
        nodes = []
        walk_accessible(root_iface, nodes)
        named = [n for n in nodes if n["name"]]
        report["screens"][label] = {
            "total_nodes": len(nodes),
            "named_nodes": len(named),
            "sample_named": named[:30],
        }

    def s1():
        capture("Chooser")
        bridge.workspace("royale")
        QTimer.singleShot(250, s2)

    def s2():
        capture("Overview")
        bridge.navigate("Collection")
        bridge.select("knight")
        QTimer.singleShot(250, s3)

    def s3():
        capture("Collection")
        bridge.navigate("Settings")
        QTimer.singleShot(250, s4)

    def s4():
        capture("Settings")
        bridge.navigate("Research")
        QTimer.singleShot(250, s5)

    def s5():
        capture("Research")
        for scr, info in report["screens"].items():
            report["narrator_ready_checks"].append({
                "screen": scr,
                "named_nodes": info["named_nodes"],
                "pass": info["named_nodes"] >= 5,
            })
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["narrator_ready_checks"], indent=2))
        app.exit(0 if all(c["pass"] for c in report["narrator_ready_checks"]) else 1)

    QTimer.singleShot(450, s1)
    QTimer.singleShot(15000, lambda: app.exit(2))
    rc = app.exec()
    ctx["temp_dir"].cleanup()
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
