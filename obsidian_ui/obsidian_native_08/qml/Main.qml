import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Window

ApplicationWindow {
    id: root
    visible: true
    width: 1440; height: 900; minimumWidth: 960; minimumHeight: 640
    title: "Clash Farmer — Obsidian Preview"
    color: "#090909"
    property var snap: bridge.snapshot
    readonly property color ink: "#f5f5f7"
    readonly property color muted: "#b0b0b6"
    readonly property color surface: "#171719"
    readonly property color surfaceAlt: "#131315"
    readonly property color line: "#323235"
    readonly property color focusRing: "#e5e5ea"
    readonly property int bodySize: snap.large ? 16 : 14
    readonly property int motion: snap.reduced ? 0 : 180
    font.family: Qt.platform.os === "windows" ? "Segoe UI" : "Sans Serif"
    font.pixelSize: bodySize
    palette.window: root.color
    palette.windowText: ink
    palette.text: ink
    palette.base: surface
    palette.button: surface
    palette.buttonText: ink
    palette.highlight: "#a9a9b0"
    palette.highlightedText: "#090909"
    palette.placeholderText: root.muted
    palette.mid: root.line
    palette.dark: "#111113"
    property bool launched: false
    onMotionChanged: if (root.launched && motion === 0) { pageFade.stop(); pages.opacity = 1 }
    function animatePage() {
        pageFade.stop()
        pages.opacity = 1
        if (root.launched && root.motion > 0) pageFade.start()
    }
    property string workspaceName: snap.workspace === "royale" ? "Clash Royale" : snap.workspace === "clans" ? "Clash of Clans" : "Choose workspace"

    component Copy: Label { color: root.muted; wrapMode: Text.WordWrap; font.pixelSize: root.bodySize }
    component Heading: Label { color: root.ink; font.pixelSize: root.bodySize + 12; font.weight: Font.DemiBold; wrapMode: Text.WordWrap }
    component Panel: Rectangle { color: root.surface; radius: 14; border.color: root.line; border.width: 1 }
    ToolTip {
        id: sharedTip
        delay: 550
        timeout: 4000
        padding: 8
        leftPadding: 11; rightPadding: 11
        contentItem: Label {
            text: sharedTip.text
            color: root.ink
            font.pixelSize: 12
        }
        background: Rectangle {
            color: root.surfaceAlt
            radius: 7
            border.color: root.line
            border.width: 1
        }
    }
    function showTip(item, msg) {
        if (!msg) return
        sharedTip.parent = item
        sharedTip.text = msg
        sharedTip.open()
    }
    function hideTip(item) {
        if (sharedTip.parent === item) sharedTip.close()
    }

    component ObButton: Button {
        id: action
        property bool prominent: false
        property bool selected: false
        property string tip: ""
        hoverEnabled: true
        implicitHeight: 42
        leftPadding: 14; rightPadding: 14
        onHoveredChanged: if (action.tip !== "") { if (action.hovered) root.showTip(action, action.tip); else root.hideTip(action) }
        contentItem: Label {
            text: action.text
            color: action.prominent ? "#111113" : root.ink
            font.pixelSize: root.bodySize
            font.weight: action.prominent || action.selected ? Font.DemiBold : Font.Normal
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 8
            color: action.prominent
                   ? (action.down ? "#d2d2d7" : action.hovered ? "#ffffff" : "#f5f5f7")
                   : (action.down ? "#39393d" : action.hovered || action.selected ? "#2c2c30" : "#171719")
            border.width: action.activeFocus ? 2 : 1
            border.color: action.activeFocus ? root.focusRing : root.line
            opacity: action.enabled ? 1.0 : 0.45
            Behavior on color { ColorAnimation { duration: root.motion } }
        }
        Accessible.name: text
    }

    component NavButton: ObButton {
        id: nav
        property string iconKey: "overview"
        contentItem: RowLayout {
            spacing: 10
            Image {
                source: Qt.resolvedUrl("icons/" + nav.iconKey + ".svg")
                sourceSize: Qt.size(18, 18)
                Layout.preferredWidth: 18; Layout.preferredHeight: 18
                fillMode: Image.PreserveAspectFit
                opacity: nav.selected || nav.hovered ? 1 : 0.72
            }
            Label {
                text: nav.text
                color: nav.selected ? root.ink : root.muted
                font.pixelSize: root.bodySize
                font.weight: nav.selected ? Font.DemiBold : Font.Normal
                Layout.fillWidth: true
                elide: Text.ElideRight
                verticalAlignment: Text.AlignVCenter
            }
        }
        background: Rectangle {
            radius: 8
            color: nav.down ? "#333336" : nav.selected ? "#28282b" : nav.hovered ? "#1c1c1e" : "transparent"
            border.color: nav.activeFocus ? root.focusRing : "transparent"
            border.width: nav.activeFocus ? 2 : 0
            Behavior on color { ColorAnimation { duration: root.motion } }
            Rectangle {
                visible: nav.selected
                width: 3; height: 18; radius: 1.5; color: "#d8d8dc"
                anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter
            }
        }
    }

    component ObTextField: TextField {
        id: field
        implicitHeight: 42
        leftPadding: 12; rightPadding: 12
        color: root.ink
        placeholderTextColor: "#8e8e93"
        selectedTextColor: "#090909"
        selectionColor: "#d2d2d7"
        font.pixelSize: root.bodySize
        background: Rectangle {
            radius: 8
            color: "#131315"
            border.width: field.activeFocus ? 2 : 1
            border.color: field.activeFocus ? root.focusRing : root.line
        }
    }

    component ObComboBox: ComboBox {
        id: combo
        property string tip: "Filter cards"
        implicitHeight: 42
        implicitWidth: root.snap.large ? 164 : 148
        hoverEnabled: true
        leftPadding: 12; rightPadding: 34
        font.pixelSize: root.bodySize
        onHoveredChanged: if (combo.hovered && !combo.popup.visible) root.showTip(combo, combo.tip); else root.hideTip(combo)
        contentItem: Label {
            text: combo.displayText
            color: root.ink
            font: combo.font
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        indicator: Canvas {
            id: comboChevron
            x: combo.width - width - 12
            y: combo.topPadding + (combo.availableHeight - height) / 2
            width: 12; height: 8
            onPaint: {
                var ctx = getContext("2d")
                ctx.reset()
                ctx.strokeStyle = combo.activeFocus || combo.hovered ? "#f5f5f7" : "#b0b0b6"
                ctx.lineWidth = 1.6
                ctx.lineCap = "round"
                ctx.lineJoin = "round"
                ctx.beginPath()
                ctx.moveTo(1.5, 1.5)
                ctx.lineTo(6.0, 6.2)
                ctx.lineTo(10.5, 1.5)
                ctx.stroke()
            }
            Connections {
                target: combo
                function onHoveredChanged() { comboChevron.requestPaint() }
                function onActiveFocusChanged() { comboChevron.requestPaint() }
            }
        }
        background: Rectangle {
            radius: 8
            color: combo.down ? "#29292c" : combo.hovered ? "#1e1e22" : root.surface
            border.width: combo.activeFocus ? 2 : 1
            border.color: combo.activeFocus ? root.focusRing : root.line
        }
        delegate: ItemDelegate {
            id: itemDel
            required property var model
            required property int index
            width: combo.width
            implicitHeight: 36
            highlighted: combo.highlightedIndex === index
            contentItem: Label {
                text: itemDel.model[combo.textRole] !== undefined ? itemDel.model[combo.textRole] : String(itemDel.model)
                color: itemDel.highlighted || combo.currentIndex === itemDel.index ? root.ink : root.muted
                font.pixelSize: root.bodySize
                font.weight: combo.currentIndex === itemDel.index ? Font.DemiBold : Font.Normal
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
            background: Rectangle {
                radius: 6
                color: itemDel.highlighted ? "#29292c" : combo.currentIndex === itemDel.index ? "#1f1f23" : "transparent"
            }
        }
        popup: Popup {
            y: combo.height + 4
            width: combo.width
            implicitHeight: contentItem.implicitHeight + 8
            padding: 4
            contentItem: ListView {
                clip: true
                implicitHeight: contentHeight
                model: combo.popup.visible ? combo.delegateModel : null
                currentIndex: combo.highlightedIndex
            }
            background: Rectangle {
                color: root.surfaceAlt
                radius: 10
                border.color: root.line
                border.width: 1
            }
        }
    }

    component ObCheckBox: CheckBox {
        id: check
        implicitHeight: 42
        spacing: 8
        font.pixelSize: root.bodySize
        indicator: Rectangle {
            implicitWidth: 18; implicitHeight: 18
            x: check.leftPadding
            y: parent.height / 2 - height / 2
            radius: 5
            color: check.checked ? "#f5f5f7" : "#131315"
            border.width: check.activeFocus ? 2 : 1.2
            border.color: check.activeFocus ? root.focusRing : (check.checked ? "#f5f5f7" : "#63636a")
            Canvas {
                anchors.fill: parent
                visible: check.checked
                onVisibleChanged: if (visible) requestPaint()
                onPaint: {
                    var ctx = getContext("2d")
                    ctx.reset()
                    ctx.strokeStyle = "#090909"
                    ctx.lineWidth = 2.0
                    ctx.lineCap = "round"
                    ctx.lineJoin = "round"
                    ctx.beginPath()
                    ctx.moveTo(4.2, 9.4)
                    ctx.lineTo(7.4, 12.6)
                    ctx.lineTo(13.8, 5.8)
                    ctx.stroke()
                }
            }
        }
        contentItem: Label {
            text: check.text
            color: root.ink
            font: check.font
            verticalAlignment: Text.AlignVCenter
            leftPadding: check.indicator.width + check.spacing
        }
        Accessible.name: text
    }

    component ObSwitch: Switch {
        id: sw
        implicitHeight: 36
        spacing: 12
        font.pixelSize: root.bodySize
        indicator: Rectangle {
            implicitWidth: 44; implicitHeight: 24
            x: sw.leftPadding
            y: parent.height / 2 - height / 2
            radius: 12
            color: sw.checked ? "#f5f5f7" : "#26262a"
            border.width: sw.activeFocus ? 2 : 1
            border.color: sw.activeFocus ? root.focusRing : (sw.checked ? "#f5f5f7" : "#4a4a52")
            Behavior on color { ColorAnimation { duration: root.motion } }
            Rectangle {
                x: sw.checked ? parent.width - width - 3 : 3
                y: 3
                width: 18; height: 18; radius: 9
                color: sw.checked ? "#090909" : "#b0b0b6"
                Behavior on x { NumberAnimation { duration: root.motion; easing.type: Easing.OutCubic } }
            }
        }
        contentItem: Label {
            text: sw.text
            color: root.ink
            font: sw.font
            verticalAlignment: Text.AlignVCenter
            leftPadding: sw.indicator.width + sw.spacing
        }
        Accessible.name: text
    }

    component ObProgressBar: ProgressBar {
        id: bar
        implicitHeight: 6
        background: Rectangle {
            implicitWidth: 200; implicitHeight: 6
            color: "#26262a"
            radius: 3
        }
        contentItem: Item {
            implicitWidth: 200; implicitHeight: 6
            Rectangle {
                width: Math.max(bar.visualPosition > 0 ? 6 : 0, bar.visualPosition * parent.width)
                height: parent.height
                radius: 3
                color: "#d4d4dc"
                Behavior on width { NumberAnimation { duration: root.motion; easing.type: Easing.OutCubic } }
            }
        }
    }

    Shortcut { sequence: "Ctrl+K"; enabled: root.launched && !chooser.visible && !resetDialog.visible; onActivated: command.open() }
    Shortcut { sequence: "Ctrl+F"; enabled: root.snap.page === "Collection" && !chooser.visible && !command.visible && !resetDialog.visible; onActivated: { cardSearch.forceActiveFocus(); cardSearch.selectAll() } }
    Shortcut { sequence: "Ctrl+,"; enabled: root.launched && !chooser.visible && !command.visible && !resetDialog.visible; onActivated: bridge.navigate("Settings") }

    FileDialog {
        id: exporter
        title: "Export research summary"
        fileMode: FileDialog.SaveFile
        nameFilters: ["JSON files (*.json)"]
        defaultSuffix: "json"
        onAccepted: bridge.export(selectedFile)
    }

    Dialog {
        id: resetDialog
        modal: true
        anchors.centerIn: parent
        width: 420
        title: "Reset preferences?"
        Overlay.modal: Rectangle { color: "#B8000000" }
        background: Rectangle { color: root.surfaceAlt; radius: 14; border.color: root.line; border.width: 1 }
        header: Label {
            text: resetDialog.title
            color: root.ink
            font.pixelSize: root.bodySize + 4
            font.weight: Font.DemiBold
            padding: 20
            bottomPadding: 4
        }
        contentItem: ColumnLayout {
            spacing: 8
            Copy {
                text: "Saved cards and display preferences will be reset. Archived research data will not change."
                Layout.fillWidth: true
            }
        }
        footer: DialogButtonBox {
            padding: 16
            spacing: 10
            background: Item {}
            ObButton { text: "Cancel"; DialogButtonBox.buttonRole: DialogButtonBox.RejectRole }
            ObButton { text: "Reset"; prominent: true; DialogButtonBox.buttonRole: DialogButtonBox.AcceptRole }
        }
        onAccepted: bridge.reset()
    }

    Dialog {
        id: chooser
        modal: true
        anchors.centerIn: parent
        width: Math.min(root.width - 64, 680)
        closePolicy: root.snap.workspace ? (Popup.CloseOnEscape | Popup.CloseOnPressOutside) : Popup.NoAutoClose
        Overlay.modal: Rectangle { color: "#CC000000" }
        background: Rectangle { color: root.surfaceAlt; radius: 16; border.color: root.line; border.width: 1 }
        padding: 24
        contentItem: ColumnLayout {
            spacing: 18
            ColumnLayout {
                spacing: 4
                Layout.fillWidth: true
                Heading { text: "Choose your workspace"; Layout.fillWidth: true }
                Copy { text: "You can switch at any time. Each workspace keeps its own archived records."; Layout.fillWidth: true }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 14
                Panel {
                    Layout.fillWidth: true
                    implicitHeight: 204
                    color: root.surface
                    border.color: root.snap.workspace === "clans" ? root.focusRing : root.line
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 18; spacing: 10
                        Rectangle {
                            width: 44; height: 44; radius: 22; color: "#232327"; Layout.alignment: Qt.AlignHCenter
                            Image { anchors.centerIn: parent; width: 22; height: 22; sourceSize: Qt.size(22, 22); source: Qt.resolvedUrl("icons/building.svg"); fillMode: Image.PreserveAspectFit }
                        }
                        Label { text: "Clash of Clans"; color: root.ink; font.pixelSize: root.bodySize + 3; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignHCenter }
                        Copy { text: "Village overview and offline workspace"; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                        Item { Layout.fillHeight: true }
                        ObButton { objectName: "chooseClans"; text: "Open workspace"; Layout.fillWidth: true; onClicked: { bridge.workspace("clans"); chooser.close() } }
                    }
                }
                Panel {
                    Layout.fillWidth: true
                    implicitHeight: 204
                    color: root.surface
                    border.color: root.snap.workspace === "royale" ? root.focusRing : root.line
                    ColumnLayout {
                        anchors.fill: parent; anchors.margins: 18; spacing: 10
                        Rectangle {
                            width: 44; height: 44; radius: 22; color: "#232327"; Layout.alignment: Qt.AlignHCenter
                            Image { anchors.centerIn: parent; width: 24; height: 24; sourceSize: Qt.size(24, 24); source: Qt.resolvedUrl("icons/brand.svg"); fillMode: Image.PreserveAspectFit }
                        }
                        Label { text: "Clash Royale"; color: root.ink; font.pixelSize: root.bodySize + 3; font.weight: Font.DemiBold; Layout.alignment: Qt.AlignHCenter }
                        Copy { text: "Archived collection and research records"; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                        Item { Layout.fillHeight: true }
                        ObButton { objectName: "chooseRoyale"; text: "Open workspace"; prominent: true; Layout.fillWidth: true; onClicked: { bridge.workspace("royale"); chooser.close() } }
                    }
                }
            }
            Copy { text: "Independent offline design preview. No live game connection or account credentials required."; font.pixelSize: 12; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
        }
    }

    Dialog {
        id: command
        modal: true
        anchors.centerIn: parent
        width: 440
        title: "Find a page"
        Overlay.modal: Rectangle { color: "#B8000000" }
        background: Rectangle { color: root.surfaceAlt; radius: 14; border.color: root.line; border.width: 1 }
        header: Label {
            text: command.title
            color: root.ink
            font.pixelSize: root.bodySize + 4
            font.weight: Font.DemiBold
            padding: 18
            bottomPadding: 4
        }
        property var matches: bridge.findPages(commandInput.text)
        function openPage(name) { bridge.navigate(name); command.close() }
        onOpened: { commandInput.text = ""; commandInput.forceActiveFocus() }
        onClosed: commandTrigger.forceActiveFocus()
        contentItem: ColumnLayout {
            spacing: 8
            ObTextField {
                id: commandInput; objectName: "commandInput"
                placeholderText: "Search pages"
                Layout.fillWidth: true
                Accessible.name: "Search pages"
                onAccepted: { if (command.matches.length > 0) command.openPage(command.matches[0]) }
            }
            Copy { visible: command.matches.length === 0; text: "No pages match your search."; Layout.fillWidth: true }
            Repeater {
                model: command.matches
                delegate: NavButton {
                    required property string modelData
                    text: modelData
                    iconKey: modelData.toLowerCase()
                    Layout.fillWidth: true
                    onClicked: command.openPage(modelData)
                }
            }
            Copy { text: "Enter to open the first result · Esc to close"; font.pixelSize: 12; Layout.fillWidth: true }
        }
    }

    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.fillHeight: true
            Layout.preferredWidth: root.width < 1120 ? 192 : 228
            color: "#101012"
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 14; spacing: 8
                RowLayout {
                    spacing: 9
                    Image { source: Qt.resolvedUrl("icons/brand.svg"); sourceSize: Qt.size(30, 30); Layout.preferredWidth: 30; Layout.preferredHeight: 30; fillMode: Image.PreserveAspectFit }
                    ColumnLayout {
                        spacing: 1; Layout.fillWidth: true
                        Label { text: "Clash Farmer"; color: root.ink; font.pixelSize: root.width < 1120 ? 14 : 17; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
                        Copy { text: "OBSIDIAN"; font.letterSpacing: 2; font.pixelSize: 10 }
                    }
                }
                NavButton { objectName: "workspaceSwitcher"; text: root.workspaceName; iconKey: "switch"; tip: "Switch between Clash Royale and Clash of Clans workspaces"; Layout.fillWidth: true; onClicked: chooser.open() }
                Item { Layout.preferredHeight: 8 }
                Copy { text: "WORKSPACE"; font.pixelSize: 11; font.letterSpacing: 2 }
                NavButton { objectName: "navOverview"; text: "Overview"; iconKey: "overview"; selected: root.snap.page === "Overview"; Layout.fillWidth: true; onClicked: bridge.navigate("Overview") }
                NavButton { objectName: "navCollection"; text: "Collection"; iconKey: "collection"; selected: root.snap.page === "Collection"; Layout.fillWidth: true; onClicked: bridge.navigate("Collection") }
                NavButton { objectName: "navResearch"; text: "Research"; iconKey: "research"; selected: root.snap.page === "Research"; Layout.fillWidth: true; onClicked: bridge.navigate("Research") }
                NavButton { objectName: "navActivity"; text: "Activity"; iconKey: "activity"; selected: root.snap.page === "Activity"; Layout.fillWidth: true; onClicked: bridge.navigate("Activity") }
                Item { Layout.fillHeight: true }
                NavButton { objectName: "navSettings"; text: "Settings"; iconKey: "settings"; selected: root.snap.page === "Settings"; Layout.fillWidth: true; onClicked: bridge.navigate("Settings") }
                NavButton { objectName: "navHelp"; text: "Help"; iconKey: "help"; selected: root.snap.page === "Help"; Layout.fillWidth: true; onClicked: bridge.navigate("Help") }
                Rectangle { Layout.fillWidth: true; height: 1; color: root.line }
                Copy { text: "Offline design preview"; Layout.fillWidth: true; font.pixelSize: 12 }
            }
        }
        Rectangle { Layout.fillHeight: true; width: 1; color: root.line }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 0
            RowLayout {
                Layout.fillWidth: true; Layout.leftMargin: 24; Layout.rightMargin: 24; Layout.topMargin: 18; Layout.bottomMargin: 18
                Heading { text: root.snap.page; Layout.fillWidth: true }
                NavButton { id: commandTrigger; objectName: "commandTrigger"; text: "Find a page  ·  Ctrl+K"; iconKey: "search"; tip: "Open quick page search (Ctrl+K)"; onClicked: command.open() }
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: root.line }
            StackLayout {
                id: pages; Layout.fillWidth: true; Layout.fillHeight: true; Layout.margins: 24
                currentIndex: ["Overview","Collection","Research","Activity","Settings","Help"].indexOf(root.snap.page)
                onCurrentIndexChanged: if (root.launched) root.animatePage()
                NumberAnimation { id: pageFade; target: pages; property: "opacity"; from: 0.68; to: 1; duration: root.motion; easing.type: Easing.OutCubic }

                // Overview
                ScrollView {
                    id: overviewScroll; clip: true; contentWidth: availableWidth
                    ColumnLayout {
                        width: overviewScroll.availableWidth; spacing: 18
                        Copy { text: "YOUR WORKSPACE"; font.letterSpacing: 2; font.pixelSize: 11 }
                        Heading { text: "Everything in its place."; font.pixelSize: root.bodySize + 20; Layout.fillWidth: true }
                        Copy { text: "Browse archived records, review research evidence and manage your preferences."; Layout.fillWidth: true }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: 164
                            ColumnLayout {
                                anchors.fill: parent; anchors.margins: 20; spacing: 10
                                RowLayout {
                                    spacing: 8
                                    Rectangle { width: 8; height: 8; radius: 4; color: root.snap.research.available ? "#d4d4dc" : "#fbbf24" }
                                    Copy { text: root.snap.research.available ? "OFFLINE WORKSPACE · VERIFIED ARCHIVE" : "OFFLINE WORKSPACE · ARCHIVE ATTENTION REQUIRED"; font.pixelSize: 11; font.letterSpacing: 1.5; color: root.snap.research.available ? root.muted : "#fbbf24" }
                                }
                                Heading { text: root.snap.research.available ? "Offline preview" : "Archive unavailable"; font.pixelSize: root.bodySize + 8 }
                                Copy { text: root.snap.research.available ? "No live data or game connection. Research results are historical." : (root.snap.research.error || "Archived results could not be verified."); Layout.fillWidth: true }
                                ObButton { text: "Browse research"; prominent: true; onClicked: bridge.navigate("Research") }
                            }
                        }
                        GridLayout {
                            Layout.fillWidth: true; columns: 2; columnSpacing: 14; rowSpacing: 14
                            Repeater {
                                model: [
                                    {name:"Collection records",value:root.snap.workspace === "royale" ? String(root.snap.count) : "—"},
                                    {name:"Board vs Policy games",value:String(root.snap.research.games)},
                                    {name:"Deck groups studied",value:String(root.snap.research.groups)},
                                    {name:"Historical restore checks passed",value:root.snap.research.restore}
                                ]
                                delegate: Panel {
                                    required property var modelData
                                    Layout.fillWidth: true; implicitHeight: 104
                                    ColumnLayout {
                                        anchors.fill: parent; anchors.margins: 18; spacing: 6
                                        Copy { text: modelData.name; Layout.fillWidth: true }
                                        Heading { text: modelData.value }
                                    }
                                }
                            }
                        }
                        Copy { text: "CONTINUE WHERE YOU LEFT OFF"; font.letterSpacing: 2; font.pixelSize: 11; Layout.topMargin: 4 }
                        ColumnLayout {
                            Layout.fillWidth: true; spacing: 8
                            NavButton { text: "Card collection  —  Browse and inspect archived card records"; iconKey: "collection"; Layout.fillWidth: true; onClicked: bridge.navigate("Collection") }
                            NavButton { text: "Research records  —  Review historical comparison evidence"; iconKey: "research"; Layout.fillWidth: true; onClicked: bridge.navigate("Research") }
                            NavButton { text: "Activity & diagnostics  —  Inspect session events"; iconKey: "activity"; Layout.fillWidth: true; onClicked: bridge.navigate("Activity") }
                        }
                    }
                }

                // Collection
                ColumnLayout {
                    id: collectionPage
                    spacing: 12
                    function applyFilters() {
                        const vText = variantFilter.currentIndex >= 0 ? variantFilter.currentText : (root.snap.variant || "All")
                        const rText = rarity.currentIndex >= 0 ? rarity.currentText : (root.snap.rarity || "All")
                        const sText = sortFilter.currentIndex >= 0 ? sortFilter.currentText : (root.snap.sortBy || "Name A–Z")
                        if (bridge.filterCatalog !== undefined) {
                            bridge.filterCatalog(cardSearch.text, vText, rText, sText, savedOnly.checked)
                        } else {
                            bridge.filter(cardSearch.text, rText, savedOnly.checked)
                        }
                    }
                    Copy {
                        text: root.snap.workspace === "royale"
                            ? (root.snap.variantCounts
                                ? "Archived catalogue · " + root.snap.variantCounts.base + " base · " + root.snap.variantCounts.evo + " evolutions · " + root.snap.variantCounts.hero + " heroes · placeholder art"
                                : "Archived catalogue · original geometric placeholders · not current game data")
                            : "No collection is loaded for this workspace."
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        ObTextField { id: cardSearch; objectName: "cardSearch"; placeholderText: "Search name, arena, role, or property"; Layout.fillWidth: true; text: root.snap.query; Accessible.name: "Search cards"; onTextEdited: collectionPage.applyFilters() }
                        ObCheckBox { id: savedOnly; objectName: "savedFilter"; text: "Saved"; checked: root.snap.savedOnly; onToggled: collectionPage.applyFilters() }
                        ObButton { objectName: "clearFilters"; text: "Clear"; tip: "Reset search, variant, rarity, sort, and saved filters"; onClicked: bridge.clearFilters() }
                    }
                    RowLayout {
                        Layout.fillWidth: true; spacing: 10
                        ObComboBox {
                            id: variantFilter; objectName: "variantFilter"; tip: "Filter cards by form (Base, Evolution, Hero)"
                            model: bridge.variants !== undefined ? bridge.variants : root.snap.variants
                            currentIndex: Math.max(0, (bridge.variants !== undefined ? bridge.variants : root.snap.variants).indexOf(root.snap.variant))
                            Accessible.name: "Variant"
                            onActivated: collectionPage.applyFilters()
                        }
                        ObComboBox {
                            id: rarity; objectName: "rarityFilter"; tip: "Filter cards by rarity"
                            model: bridge.rarities !== undefined ? bridge.rarities : root.snap.rarities
                            currentIndex: Math.max(0, (bridge.rarities !== undefined ? bridge.rarities : root.snap.rarities).indexOf(root.snap.rarity))
                            Accessible.name: "Rarity"
                            onActivated: collectionPage.applyFilters()
                        }
                        ObComboBox {
                            id: sortFilter; objectName: "sortFilter"; tip: "Sort matching cards"
                            implicitWidth: root.snap.large ? 180 : 162
                            model: bridge.sorts !== undefined ? bridge.sorts : root.snap.sorts
                            currentIndex: Math.max(0, (bridge.sorts !== undefined ? bridge.sorts : root.snap.sorts).indexOf(root.snap.sortBy))
                            Accessible.name: "Sort order"
                            onActivated: collectionPage.applyFilters()
                        }
                        Item { Layout.fillWidth: true }
                        Copy { text: root.snap.workspace === "royale" ? gallery.count + " of " + root.snap.count + " cards" : "0 cards"; font.pixelSize: 12 }
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.fillHeight: true; spacing: 16
                        Item {
                            Layout.fillWidth: true; Layout.fillHeight: true
                            GridView {
                                id: gallery; anchors.fill: parent; clip: true
                                reuseItems: true
                                cacheBuffer: 380
                                cellWidth: Math.floor(Math.max(132, (width - 8) / Math.max(1, Math.floor((width - 8) / 148))))
                                cellHeight: root.snap.large ? 208 : 190
                                model: bridge.cardModel !== undefined ? bridge.cardModel : bridge.cards
                                keyNavigationEnabled: true; activeFocusOnTab: true
                                Keys.onReturnPressed: { if (currentIndex >= 0 && currentIndex < count) bridge.select(bridge.cardIdAt !== undefined ? bridge.cardIdAt(currentIndex) : bridge.cards[currentIndex].id) }
                                Keys.onSpacePressed: { if (currentIndex >= 0 && currentIndex < count) bridge.select(bridge.cardIdAt !== undefined ? bridge.cardIdAt(currentIndex) : bridge.cards[currentIndex].id) }
                                ScrollBar.vertical: ScrollBar {
                                    contentItem: Rectangle { implicitWidth: 6; radius: 3; color: parent.pressed ? "#8e8e93" : parent.hovered ? "#63636e" : "#3a3a3f" }
                                    background: Item {}
                                }
                                delegate: Item {
                                    id: tile
                                    required property int index
                                    required property string cardId
                                    required property string name
                                    required property string rarity
                                    required property string kind
                                    required property int cost
                                    required property string costLabel
                                    required property string variant
                                    required property string arena
                                    required property bool saved
                                    width: gallery.cellWidth; height: gallery.cellHeight
                                    property bool isSelected: root.snap.detail.id === tile.cardId
                                    Rectangle {
                                        id: cardBox
                                        anchors.fill: parent; anchors.margins: 5
                                        radius: 11
                                        color: cardMouse.pressed ? "#333336" : cardMouse.containsMouse || tile.isSelected ? "#222226" : "#171719"
                                        border.width: (gallery.activeFocus && gallery.currentIndex === tile.index) || tile.isSelected ? 2 : 1
                                        border.color: (gallery.activeFocus && gallery.currentIndex === tile.index) || tile.isSelected ? root.focusRing : root.line
                                        Accessible.role: Accessible.Button
                                        Accessible.name: tile.name + (tile.variant === "evo" ? " (Evolution)" : tile.variant === "hero" ? " (Hero)" : "") + ", " + tile.rarity + ", Elixir " + tile.costLabel + (tile.saved ? ", Saved" : "")
                                        MouseArea {
                                            id: cardMouse
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            onClicked: { gallery.forceActiveFocus(); gallery.currentIndex = tile.index; bridge.select(tile.cardId) }
                                        }
                                        Rectangle {
                                            id: artBox
                                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                                            anchors.margins: 10
                                            height: 94; color: "#26262a"; radius: 9
                                            Image {
                                                anchors.centerIn: parent; width: 36; height: 36
                                                sourceSize: Qt.size(36, 36)
                                                fillMode: Image.PreserveAspectFit
                                                source: Qt.resolvedUrl("icons/" + (tile.kind === "building" ? "building" : tile.kind === "spell" ? "spell" : "troop") + ".svg")
                                            }
                                            Label { anchors.left: parent.left; anchors.top: parent.top; anchors.margins: 8; text: tile.costLabel; color: root.ink; font.weight: Font.DemiBold }
                                            Rectangle {
                                                visible: tile.variant !== "base"
                                                anchors.left: parent.left; anchors.bottom: parent.bottom; anchors.margins: 7
                                                height: 18; width: variantTag.implicitWidth + 10; radius: 5
                                                color: tile.variant === "evo" ? "#2e2e34" : "#3a3a42"
                                                border.width: 1; border.color: "#52525b"
                                                Label {
                                                    id: variantTag
                                                    anchors.centerIn: parent
                                                    text: tile.variant === "evo" ? "EVO" : "HERO"
                                                    color: "#f5f5f7"; font.pixelSize: 10; font.weight: Font.DemiBold; font.letterSpacing: 0.6
                                                }
                                            }
                                            Rectangle {
                                                visible: tile.isSelected
                                                anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7
                                                width: 20; height: 20; radius: 10; color: "#f5f5f7"
                                                Label { anchors.centerIn: parent; text: "✓"; color: "#090909"; font.pixelSize: 11; font.weight: Font.Bold }
                                            }
                                        }
                                        Label {
                                            id: nameLbl
                                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: artBox.bottom
                                            anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 8
                                            text: tile.name; color: root.ink; font.weight: Font.DemiBold; font.pixelSize: root.bodySize; elide: Text.ElideRight
                                        }
                                        Copy {
                                            anchors.left: parent.left; anchors.right: parent.right; anchors.top: nameLbl.bottom
                                            anchors.leftMargin: 10; anchors.rightMargin: 10; anchors.topMargin: 3
                                            text: tile.rarity + (tile.saved ? " · Saved" : ""); font.pixelSize: 12; elide: Text.ElideRight; wrapMode: Text.NoWrap
                                        }
                                    }
                                }
                            }
                            Panel {
                                anchors.centerIn: parent
                                width: Math.min(parent.width - 32, 340)
                                implicitHeight: emptyCol.implicitHeight + 36
                                visible: gallery.count === 0
                                ColumnLayout {
                                    id: emptyCol
                                    anchors.centerIn: parent; width: parent.width - 36; spacing: 10
                                    Heading { text: root.snap.workspace === "royale" ? "No matching cards" : "No collection loaded"; font.pixelSize: root.bodySize + 4; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                                    Copy { text: root.snap.workspace === "royale" ? "Try another search or clear the active filters." : "Switch to Clash Royale to browse the archived card catalogue."; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                                    ObButton { visible: root.snap.workspace === "royale"; text: "Clear filters"; Layout.alignment: Qt.AlignHCenter; onClicked: bridge.clearFilters() }
                                    ObButton { visible: root.snap.workspace !== "royale"; text: "Switch workspace"; Layout.alignment: Qt.AlignHCenter; onClicked: chooser.open() }
                                }
                            }
                        }
                        Panel {
                            Layout.preferredWidth: root.width < 1120 ? 248 : 284
                            Layout.fillHeight: true
                            ScrollView {
                                id: detailScroll
                                anchors.fill: parent; anchors.margins: 16; clip: true
                                contentWidth: availableWidth
                                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                                ColumnLayout {
                                    width: detailScroll.availableWidth; spacing: 10
                                    Copy { text: "CARD DETAILS"; font.letterSpacing: 2; font.pixelSize: 11 }
                                    Heading { text: root.snap.detail.name || "Select a card"; font.pixelSize: root.bodySize + 4; Layout.fillWidth: true }
                                    RowLayout {
                                        visible: !!root.snap.detail.id
                                        Layout.fillWidth: true; spacing: 8
                                        Rectangle {
                                            height: 22; width: detailVarLbl.implicitWidth + 14; radius: 6
                                            color: "#232327"; border.width: 1; border.color: root.line
                                            Label {
                                                id: detailVarLbl
                                                anchors.centerIn: parent
                                                text: (root.snap.detail.variant === "evo" ? "Evolution" : root.snap.detail.variant === "hero" ? "Hero" : "Base")
                                                color: root.ink; font.pixelSize: 11; font.weight: Font.DemiBold
                                            }
                                        }
                                        Copy {
                                            text: (root.snap.detail.rarity || "") + " · " + (root.snap.detail.kind || "")
                                            font.pixelSize: 12; Layout.fillWidth: true
                                        }
                                    }
                                    Copy { visible: !root.snap.detail.id; text: "Choose an item to inspect its archived metadata."; Layout.fillWidth: true }
                                    Copy { visible: !!root.snap.detail.id; text: "Elixir: " + (root.snap.detail.costLabel || (root.snap.detail.cost ?? "—")); Layout.fillWidth: true }
                                    Copy { visible: !!(root.snap.detail.id && root.snap.detail.arena); text: "Arena: " + (root.snap.detail.arena || ""); font.pixelSize: 12; Layout.fillWidth: true }
                                    Copy { visible: !!(root.snap.detail.categories && root.snap.detail.categories.length > 0); text: "CATEGORIES"; font.letterSpacing: 1.5; font.pixelSize: 10; Layout.topMargin: 2 }
                                    Copy { visible: !!(root.snap.detail.categories && root.snap.detail.categories.length > 0); text: (root.snap.detail.categories || []).join(" · "); font.pixelSize: 12; color: root.ink; Layout.fillWidth: true }
                                    Copy { visible: !!(root.snap.detail.roles && root.snap.detail.roles.length > 0); text: "ROLES"; font.letterSpacing: 1.5; font.pixelSize: 10; Layout.topMargin: 2 }
                                    Copy { visible: !!(root.snap.detail.roles && root.snap.detail.roles.length > 0); text: (root.snap.detail.roles || []).join(" · "); font.pixelSize: 12; color: root.ink; Layout.fillWidth: true }
                                    Copy { visible: !!(root.snap.detail.properties && root.snap.detail.properties.length > 0); text: "PROPERTIES"; font.letterSpacing: 1.5; font.pixelSize: 10; Layout.topMargin: 2 }
                                    Copy { visible: !!(root.snap.detail.properties && root.snap.detail.properties.length > 0); text: (root.snap.detail.properties || []).join(" · "); font.pixelSize: 12; color: root.ink; Layout.fillWidth: true }
                                    Copy { visible: !!(root.snap.detail.related && root.snap.detail.related.length > 0); text: "RELATED FORMS"; font.letterSpacing: 1.5; font.pixelSize: 10; Layout.topMargin: 2 }
                                    ColumnLayout {
                                        visible: !!(root.snap.detail.related && root.snap.detail.related.length > 0)
                                        Layout.fillWidth: true; spacing: 6
                                        Repeater {
                                            model: root.snap.detail.related || []
                                            delegate: ObButton {
                                                required property var modelData
                                                Layout.fillWidth: true
                                                text: (modelData.variant === "evo" ? "Evolution: " : modelData.variant === "hero" ? "Hero: " : "Base: ") + modelData.name
                                                tip: "Inspect related card form"
                                                onClicked: {
                                                    if (bridge.filterCatalog !== undefined && root.snap.variant !== "All") {
                                                        bridge.filterCatalog(cardSearch.text, "All", rarity.currentText, sortFilter.currentText, savedOnly.checked)
                                                    }
                                                    bridge.select(modelData.id)
                                                }
                                            }
                                        }
                                    }
                                    Copy { visible: !!root.snap.detail.id; text: "Artwork: Original geometric placeholder (Supercell game art omitted)"; font.pixelSize: 11; Layout.fillWidth: true; Layout.topMargin: 4 }
                                    ObButton { objectName: "saveCard"; visible: !!root.snap.detail.id; text: root.snap.detail.saved ? "Remove from saved" : "Save card"; tip: "Bookmark card locally in preferences"; Layout.fillWidth: true; Layout.topMargin: 4; onClicked: bridge.toggleSaved() }
                                }
                            }
                        }
                    }
                }

                // Research
                ScrollView {
                    id: researchScroll; clip: true; contentWidth: availableWidth
                    ColumnLayout {
                        width: researchScroll.availableWidth; spacing: 14
                        Heading { text: "Research archive" }
                        Copy { text: "Historical synthetic comparisons only. No live telemetry or real-world win-rate claim."; Layout.fillWidth: true }
                        Copy { visible: !root.snap.research.available; text: root.snap.research.error || ""; Layout.fillWidth: true; color: "#fbbf24" }
                        Copy { visible: root.snap.research.available; text: root.snap.research.combinedDetail; Layout.fillWidth: true }
                        Copy { visible: root.snap.research.available; text: root.snap.research.decision; Layout.fillWidth: true }
                        Repeater {
                            model: root.snap.research.panels
                            delegate: Panel {
                                required property var modelData
                                Layout.fillWidth: true; implicitHeight: 132
                                ColumnLayout {
                                    anchors.fill: parent; anchors.margins: 16; spacing: 6
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Heading { text: modelData.name; font.pixelSize: 18 }
                                        Item { Layout.fillWidth: true }
                                        Heading { text: Number(modelData.score).toFixed(1) + "%"; font.pixelSize: 18 }
                                    }
                                    Copy { text: modelData.scope + " · " + modelData.wins + "/" + modelData.games + " Board wins"; Layout.fillWidth: true }
                                    Copy { text: "Recorded conditional 95% interval: " + Number(modelData.interval[0]).toFixed(1) + "–" + Number(modelData.interval[1]).toFixed(1) + "%"; Layout.fillWidth: true; font.pixelSize: 12 }
                                    ObProgressBar { Layout.fillWidth: true; from: 0; to: 100; value: modelData.score }
                                }
                            }
                        }
                        Heading { visible: root.snap.research.available; text: "Historical restore · " + root.snap.research.restoreStatus; Layout.fillWidth: true; font.pixelSize: 20 }
                        Copy { visible: root.snap.research.available; text: root.snap.research.restoreDetail + " — " + root.snap.research.restoreScope; Layout.fillWidth: true }
                        Repeater { model: root.snap.research.limitations; delegate: Copy { required property string modelData; text: "• " + modelData; Layout.fillWidth: true } }
                        RowLayout {
                            Layout.fillWidth: true; spacing: 10
                            ObButton { objectName: "refreshEvidence"; text: "Refresh evidence"; tip: "Re-verify archived SHA-256 research evidence"; onClicked: bridge.refreshEvidence() }
                            ObButton { objectName: "exportResearch"; text: "Export research summary"; tip: "Save verified research summary to JSON"; enabled: root.snap.research.available; onClicked: exporter.open() }
                        }
                    }
                }

                // Activity
                ColumnLayout {
                    spacing: 12
                    RowLayout {
                        Layout.fillWidth: true
                        Copy { text: "Current session only"; Layout.fillWidth: true }
                        ObButton { objectName: "clearActivity"; text: "Clear activity"; tip: "Clear session event history"; enabled: root.snap.events.length > 0; onClicked: bridge.clearActivity() }
                    }
                    Item {
                        Layout.fillWidth: true; Layout.fillHeight: true
                        ListView {
                            anchors.fill: parent; clip: true; spacing: 6
                            model: root.snap.events
                            ScrollBar.vertical: ScrollBar {
                                contentItem: Rectangle { implicitWidth: 6; radius: 3; color: parent.pressed ? "#8e8e93" : parent.hovered ? "#63636e" : "#3a3a3f" }
                                background: Item {}
                            }
                            delegate: Panel {
                                required property var modelData
                                width: ListView.view.width; height: 56
                                RowLayout {
                                    anchors.fill: parent; anchors.margins: 12
                                    Copy { text: modelData.message; color: root.ink; Layout.fillWidth: true }
                                    Copy { text: modelData.time; font.pixelSize: 12 }
                                }
                            }
                        }
                        Panel {
                            anchors.centerIn: parent
                            width: Math.min(parent.width - 32, 380)
                            implicitHeight: actEmptyCol.implicitHeight + 36
                            visible: root.snap.events.length === 0
                            ColumnLayout {
                                id: actEmptyCol
                                anchors.centerIn: parent; width: parent.width - 36; spacing: 8
                                Heading { text: "No session activity"; font.pixelSize: root.bodySize + 4; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                                Copy { text: "Navigation, bookmark, and export events appear here for the current session."; horizontalAlignment: Text.AlignHCenter; Layout.fillWidth: true }
                            }
                        }
                    }
                }

                // Settings
                ScrollView {
                    id: settingsScroll; clip: true; contentWidth: availableWidth
                    ColumnLayout {
                        width: settingsScroll.availableWidth; spacing: 16
                        Heading { text: "Appearance" }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: 118
                            ColumnLayout {
                                anchors.fill: parent; anchors.margins: 18; spacing: 12
                                ObSwitch { objectName: "reduceMotionSwitch"; text: "Reduce motion"; checked: root.snap.reduced; onToggled: bridge.preference("reduced_motion",checked) }
                                ObSwitch { objectName: "largeTextSwitch"; text: "Larger text"; checked: root.snap.large; onToggled: bridge.preference("large_text",checked) }
                            }
                        }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: 74
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 18
                                ColumnLayout {
                                    spacing: 2; Layout.fillWidth: true
                                    Label { text: "Interface language"; color: root.ink; font.weight: Font.DemiBold }
                                    Copy { text: "All interface text is in English."; font.pixelSize: 12 }
                                }
                                Copy { text: "English"; color: root.ink }
                            }
                        }
                        Heading { text: "Preferences"; font.pixelSize: 20 }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: 82
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 18; spacing: 12
                                ColumnLayout {
                                    spacing: 2; Layout.fillWidth: true
                                    Label { text: "Reset local preferences"; color: root.ink; font.weight: Font.DemiBold }
                                    Copy { text: "Restore default display settings and clear saved card bookmarks."; font.pixelSize: 12; Layout.fillWidth: true }
                                }
                                ObButton { objectName: "resetPreferences"; text: "Reset preferences"; onClicked: resetDialog.open() }
                            }
                        }
                        Item { Layout.fillHeight: true }
                    }
                }

                // Help
                ScrollView {
                    id: helpScroll; clip: true; contentWidth: availableWidth
                    ColumnLayout {
                        width: helpScroll.availableWidth; spacing: 16
                        Heading { text: "Help & support" }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: helpCopy.implicitHeight + 36
                            Copy { id: helpCopy; anchors.fill: parent; anchors.margins: 18; text: "This is an isolated desktop design preview. It reads an archived catalogue and research summary. It never connects to a game, starts models, or edits the original application." }
                        }
                        Panel {
                            Layout.fillWidth: true; implicitHeight: keysCopy.implicitHeight + 36
                            Copy { id: keysCopy; anchors.fill: parent; anchors.margins: 18; text: "Ctrl+K — Find a page\nCtrl+F — Search collection\nCtrl+, — Settings\nTab — Move keyboard focus\nEscape — Close a dismissible dialog" }
                        }
                        ObButton { text: "View research"; onClicked: bridge.navigate("Research") }
                    }
                }
            }
            Rectangle { Layout.fillWidth: true; height: 1; color: root.line }
            Copy { Layout.fillWidth: true; Layout.margins: 12; text: root.snap.notice || "Local workspace · No external connection"; font.pixelSize: 12; Accessible.name: text }
        }
    }

    Rectangle {
        id: reveal; anchors.fill: parent; color: "#090909"; z: 10; visible: opacity > 0; opacity: root.launched ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: root.snap.reduced ? 0 : 240 } }
        Column {
            anchors.centerIn: parent; spacing: 14
            Image { anchors.horizontalCenter: parent.horizontalCenter; source: Qt.resolvedUrl("icons/brand.svg"); sourceSize: Qt.size(84, 84); width: 84; height: 84; fillMode: Image.PreserveAspectFit }
            Label { anchors.horizontalCenter: parent.horizontalCenter; text: "CLASH FARMER"; font.pixelSize: 23; font.letterSpacing: 4; color: root.ink }
            Label { anchors.horizontalCenter: parent.horizontalCenter; text: "OBSIDIAN"; font.pixelSize: 12; font.letterSpacing: 5; color: root.muted }
        }
    }

    Component.onCompleted: Qt.callLater(function() { root.launched = true; if (!root.snap.workspace) chooser.open() })
}
