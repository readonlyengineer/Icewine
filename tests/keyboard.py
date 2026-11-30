#!/usr/bin/env python3
"""Actual QS keyboard owner with a fake wtype child: ordering, failure and lock gate.
No compositor injection or PAM. Run with the installed qs on PATH.
"""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from qml_fixture import theme_fixture

source = Path(sys.argv[1]).resolve()
qml = '''import QtQuick
import QtQuick.Window
import QtTest
import Quickshell
import Quickshell.Io
import "icewine/modules" as Modules
import "icewine/modules/topbar" as Bar
import "owner" as Owner
import "icewine/modules/KeyboardModel.js" as Model
ShellRoot {
    id: root
    property string phase: "startup"
    property var keyboard: owner
    Binding {
        target: owner
        property: "shellTarget"
        value: !session.locked && widgets.oskTarget ? {field: widgets.oskTarget, host: win.contentItem} : null
    }
    property var shell: ({instantHandoff() { throw Error("Radial keyboard must preserve the shell") },
        handoff() { throw Error("Radial keyboard must preserve the shell") }})
    __RADIAL_ACTIVATE__
    property int deliveryStarts: 0
    property int deliveryExits: 0
    property int hides: 0
    Connections { target: owner; function onHiding() { root.hides++ } }
    property int lastExit: -1
    QtObject { id: first; property string address: "0x1" }
    QtObject { id: second; property string address: "0x2" }
    QtObject {
        id: compositor
        property string activeWindowAddress: first.address
        property var toplevels: [first, second]
        function monitorFor(screen) { return {focused: true} }
    }
    Modules.SessionControl { id: session; authenticationRequired: true; keyboardController: owner }
    Owner.KeyboardController { id: owner; compositor: compositor; session: session; fixtureHost: win.contentItem }
    Connections {
        target: owner.deliveryProcess
        function onStarted() { root.deliveryStarts++ }
        function onExited(code, status) { root.deliveryExits++; root.lastExit = code }
    }
    FileView { id: calls; path: Quickshell.env("TEST_KEYBOARD_CALLS"); blockAllReads: true; printErrors: false }
    FileView { id: control; path: Quickshell.env("TEST_KEYBOARD_CONTROL"); blockWrites: true }
    Window {
        id: win; visible: true; width: 1280; height: 800
        Modules.LockScreenSurface { id: lockView; anchors.fill: parent; session: session }
        Bar.StatusPopout {
            id: widgets
            shown: false
            engaged: true
            animateClose: false
            width: 380; height: 320
            currentPage: "network"
            cardStacks: [{id: "network", modules: ["network"]}, {id: "launcher", modules: ["launcher"]},
                {id: "ssh", modules: ["ssh"]}]
            compositor: compositor
            oskView: owner.view
            metrics: ({now: Date.now(), network: {history: []}})
        }
        TestCase { id: check; when: false }
    }
    Window {
        id: otherWindow; width: 320; height: 200
        TextInput { id: otherInput; anchors.fill: parent }
    }
    function count() { calls.reload(); return calls.text().trim().split("\\n").filter(Boolean).length }
    function find(item, name) {
        if (item.objectName === name) return item
        for (const child of item.children ?? []) {
            const match = find(child, name)
            if (match) return match
        }
        return null
    }
    function geometry(locked) {
        session.lockRequested = locked
        session.keyboardHost = lockView
        // Exercise the cap, normal desktop, scrollable narrow output and portrait Deck.
        for (const [width, height, fullWidth = false] of [[2560,1440], [1280,800], [320,240], [800,1280,true]]) {
            root.phase = (locked ? "lock" : "desktop") + " geometry " + width + "x" + height
            owner.fullWidth = fullWidth
            win.width = width; win.height = height
            check.wait(30)
            owner.show()
            const panel = owner.view
            check.tryCompare(panel, "visible", true)
            check.verify(panel.width <= (fullWidth ? width : width-24) && panel.height <= height*0.55+0.01, "output fit")
            const hide = find(panel, "keyboardHide")
            check.verify(!find(panel, "keyboardPin"), "no pin control")
            for (const control of [hide]) {
                const point = control.mapToItem(panel, 0, 0)
                check.verify(point.x >= 0 && point.x+control.width <= panel.width, "header control fits")
                check.verify(point.y >= 0 && point.y+control.height <= panel.height, "header control height fits")
                check.compare(control.height, panel.keyHeight)
            }
            if (fullWidth) { panel.relativePosition = Qt.point(0.5, 1); panel.place() }
            const oldY = panel.y
            check.mouseDrag(panel, panel.width/2, panel.keyHeight/2, -70, -60)
            if (fullWidth) {
                check.compare(panel.width, width, "Deck container fills the output")
                check.compare(panel.x, 0, "diagonal drag leaves the Deck keyboard horizontally fixed")
                check.verify(panel.y < oldY, "Deck keyboard still drags vertically")
            }
            check.verify(panel.x >= 0 && panel.y >= 0 && panel.x+panel.width <= width+0.01
                && panel.y+panel.height <= height+0.01, "drag stays bounded")
            for (const key of [Model.keys[0], Model.keys.find(key => key.text === " "), Model.keys[Model.keys.length - 1]]) {
                panel.selected = key.index; panel.revealSelected()
                const button = find(panel, "oskKey"+key.index), viewport = button.parent.parent
                if (fullWidth) {
                    check.compare(panel.pitch, 48, "Deck key pitch is preserved")
                    check.verify(viewport.contentWidth <= viewport.width, "Deck keys fit without horizontal scrolling")
                    check.compare(viewport.contentX, 0, "revealing Deck keys leaves the viewport horizontally fixed")
                }
                const point = button.mapToItem(viewport, 0, 0)
                const visibleWidth = Math.min(viewport.width, point.x+button.width) - Math.max(0, point.x)
                // A wide Space key can exceed a narrow viewport; its visible part remains tappable.
                check.verify(visibleWidth >= Math.min(button.width, viewport.width)-0.01
                    && point.y >= -0.01 && point.y+button.height <= viewport.height+0.01,
                    "selected key reachable: "+key.index)
                check.compare(button.height, panel.keyHeight)
            }
            panel.selected = 0
            panel.controller({action:"ui_right", pressed:true})
            panel.controller({action:"ui_right", pressed:false})
            check.compare(panel.selected, 1, "controller navigation survives scaling")
            const firstKey = find(panel, "oskKey0")
            panel.selected = 0
            firstKey.forceActiveFocus(); check.keyClick(Qt.Key_Right)
            check.compare(panel.selected, 1, "keyboard navigation survives scaling")
            check.mouseClick(hide); check.tryCompare(owner, "visible", false)
        }
        owner.fullWidth = false
        win.width = 1280; win.height = 800
        session.lockRequested = false
        check.wait(30)
    }
    function findWidget(item, condition) {
        if (!item) return null
        if (condition(item)) return item
        for (const child of item.children ?? []) {
            const match = findWidget(child, condition)
            if (match) return match
        }
        return null
    }
    function shellPassword() {
        root.phase = "shell Wi-Fi password keyboard"
        widgets.shown = true
        check.tryVerify(() => findWidget(widgets.cardFor("network"), item => item.passwordNetwork !== undefined) !== null)
        const wifi = findWidget(widgets.cardFor("network"), item => item.passwordNetwork !== undefined)
        wifi.passwordNetwork = {name: "Fixture Wi-Fi", connectWithPsk(value) {}}
        widgets.focusInitial()
        check.tryVerify(() => widgets.oskTarget?.Accessible.name === "Wi-Fi password")
        const field = widgets.oskTarget
        root.activate({action: "keyboard"}, 1)
        check.tryCompare(owner, "visible", true)
        check.compare(owner.view.parent, win.contentItem, "keys share editor's native surface")
        check.compare(owner.destination, null, "shell credentials have no application destination")
        const before = count()
        const a = Model.keys.find(key => key.text === "a")
        owner.view.activate(a.index)
        check.tryCompare(field, "text", "a")
        owner.view.modifiers = Model.shift
        owner.view.activate(a.index)
        check.tryCompare(field, "text", "aA")
        owner.view.activate(Model.keys.find(key => key.symbol === "BackSpace").index)
        check.tryCompare(field, "text", "a")
        compositor.activeWindowAddress = first.address
        check.verify(owner.visible, "underlying app changes do not dismiss shell authentication")
        otherWindow.visible = true
        otherWindow.requestActivate()
        check.tryCompare(otherWindow, "active", true)
        otherInput.forceActiveFocus()
        owner.send(Model.action(a, 0, false))
        check.compare(field.text, "a", "inactive shell window refuses virtual input")
        check.compare(otherInput.text, "", "another shell editor receives no password key")
        otherWindow.visible = false
        win.requestActivate()
        check.tryCompare(win, "active", true)
        field.forceActiveFocus()
        if (!owner.visible) owner.show()
        check.mouseClick(find(owner.view, "keyboardHide"))
        check.verify(!owner.visible && field.visible && field.activeFocus && field.text === "a", "Hide preserves the focused editor and its secret")
        owner.show()
        check.compare(field.text, "a", "reopen retains password")
        const key = find(owner.view, "oskKey"+a.index)
        check.mouseClick(key)
        check.tryCompare(field, "text", "aa", 1000)
        const touch = check.touchEvent(win)
        touch.press(0, key, key.width/2, key.height/2).commit()
        touch.release(0, key, key.width/2, key.height/2).commit()
        check.tryCompare(field, "text", "aaa", 1000)
        check.compare(count(), before, "shell text never spawns external delivery")
        check.compare(owner.deliveryInput, "", "shell credentials never reach subprocess input")
        check.verify(!owner.view.allowed(Model.keys.find(key => key.symbol === "Print")), "password OSK excludes desktop shortcuts")
        owner.view.arm(a.index)
        session.lockRequested = true
        check.verify(!owner.desktopVisible && owner.view.armed === -1, "Lock closes and cancels shell keys")
        owner.send(Model.action(a, 0, false))
        check.compare(field.text, "aaa", "Lock prevents shell credential delivery")
        session.lockRequested = false
        field.forceActiveFocus()
        owner.show()
        owner.view.arm(a.index)
        widgets.shown = false
        check.verify(!owner.visible && owner.view.armed === -1, "target loss closes and cancels OSK")
        owner.view.release(a.index)
        check.compare(field.text, "aaa", "late release cannot type after target loss")
        check.compare(count(), before, "target loss cannot fall back to original app")
        wifi.closePassword()
        check.compare(field.text, "", "Cancel clears credentials")
        check.compare(widgets.oskTarget, null)

        root.phase = "shell launcher search keyboard"
        widgets.currentPage = "launcher"
        widgets.shown = true
        check.tryVerify(() => widgets.oskTarget && widgets.oskTarget === widgets.cardFor("launcher")?.initialFocus)
        const search = widgets.oskTarget
        root.activate({action: "keyboard"}, 1)
        check.tryCompare(owner, "visible", true)
        find(owner.view, "oskKey"+a.index).forceActiveFocus()
        check.compare(widgets.oskTarget, search, "a keyboard control retains the selected editor")
        owner.view.activate(a.index)
        check.tryCompare(search, "text", "a")
        owner.view.arm(a.index)

        root.phase = "shared SSH editors"
        widgets.currentPage = "ssh"
        check.tryCompare(owner, "visible", false)
        check.compare(owner.view.armed, -1, "card switch cancels a pending key")
        check.tryVerify(() => findWidget(widgets.cardFor("ssh"), item => typeof item.openForm === "function")?.available)
        const ssh = findWidget(widgets.cardFor("ssh"), item => typeof item.openForm === "function")
        ssh.openForm("import")
        check.tryVerify(() => widgets.oskTarget?.Accessible.name === "Pasted SSH private key")
        const pasted = widgets.oskTarget
        owner.show()
        const view = owner.view
        check.tryCompare(owner, "visible", true)
        view.activate(a.index)
        check.tryCompare(pasted, "text", "a")
        view.arm(a.index)
        const passphrase = findWidget(ssh, item => item.Accessible.name === "SSH key passphrase")
        passphrase.forceActiveFocus()
        check.tryCompare(widgets, "oskTarget", passphrase)
        check.verify(owner.visible && owner.view === view && view.armed === -1,
            "editor switch keeps the keyboard and cancels the old gesture")
        view.release(a.index)
        check.compare(passphrase.text, "", "late release cannot type into another shell editor")
        check.compare(pasted.text, "a", "late release cannot type into the old shell editor")
        view.activate(a.index)
        check.tryCompare(passphrase, "text", "a")
        check.compare(count(), before, "none of the shell editors spawn external delivery")
        check.mouseClick(find(view, "keyboardHide"))
        check.verify(!owner.visible && passphrase.activeFocus, "Hide restores the new editor")
        widgets.shown = false
        compositor.activeWindowAddress = second.address
    }
    function headerHide(locked) {
        session.lockRequested = locked
        session.keyboardHost = lockView
        for (const touch of [false, true]) {
            for (const mode of ["shown", "dragged"]) {
                root.phase = (locked ? "lock" : "desktop") + " Hide " + mode + (touch ? " touch" : " mouse")
                owner.show()
                check.tryCompare(owner, "visible", true)
                const panel = owner.view
                panel.relativePosition = Qt.point(0.5, 1); panel.place()
                check.verify(!find(panel, "keyboardPin"), "no pin control")
                const hide = find(panel, "keyboardHide")
                const tap = item => {
                    if (touch) {
                        const sequence = check.touchEvent(win)
                        sequence.press(0, item, item.width/2, item.height/2).commit()
                        sequence.release(0, item, item.width/2, item.height/2).commit()
                    } else check.mouseClick(item)
                }
                if (mode === "dragged") {
                    const oldX = panel.x, oldY = panel.y
                    if (touch) {
                        const sequence = check.touchEvent(win)
                        const point = panel.mapToItem(win.contentItem, panel.width/2, 20)
                        sequence.press(0, win.contentItem, point.x, point.y).commit()
                        sequence.move(0, win.contentItem, point.x-35, point.y-30).commit()
                        sequence.move(0, win.contentItem, point.x-70, point.y-60).commit()
                        sequence.release(0, win.contentItem, point.x-70, point.y-60).commit()
                    } else check.mouseDrag(panel, panel.width/2, 20, -70, -60)
                    check.verify(panel.x < oldX && panel.y < oldY, "real header drag moves view")
                }
                const savedX = panel.x, savedY = panel.y
                owner.hide(); owner.show()
                check.tryCompare(panel, "visible", true)
                check.fuzzyCompare(panel.x, savedX, 0.01, "reopen retains horizontal position")
                check.fuzzyCompare(panel.y, savedY, 0.01, "reopen retains vertical position")
                if (!locked) panel.controller({action:"ui_left", pressed:true})
                panel.modifiers = Model.shift; panel.caps = true
                const key = Model.keys.find(key => key.text === "a").index
                panel.arm(key)
                if (locked) {
                    check.wait(520)
                    check.verify(panel.repeated, "real repeat timer is active before Hide")
                }
                const selected = panel.selected, before = count(), password = session.password, hides = root.hides
                tap(hide)
                check.tryCompare(owner, "visible", false, 500)
                check.compare(root.hides, hides+1, "Hide notifies controller release-drain consumer")
                check.compare(panel.armed, -1, "Hide cancels armed input")
                check.compare(panel.repeated, false, "Hide cancels active repeat")
                check.compare(panel.modifiers, 0); check.compare(panel.caps, false)
                check.compare(panel.heldDirection, "")
                panel.release(key)
                panel.controller({action:"ui_accept", pressed:false})
                check.wait(550)
                check.compare(panel.selected, selected, "Hide stops navigation timer")
                check.compare(count(), before, "Hide stops repeats and late release without injection")
                check.compare(session.password, password, "Hide/release preserves lock input")
                check.compare(compositor.activeWindowAddress, second.address, "Hide preserves desktop destination focus")
                check.verify(!session.keyboardEnabled, "lock input method disabled on Hide")
            }
        }
        session.lockRequested = false
    }
    Timer { interval: 200; running: true; onTriggered: {
        try {
            owner.show()
            const hide = find(owner.view, "keyboardHide")
            check.compare(owner.view.firstControl, hide, "Tab entry is Hide")
            hide.forceActiveFocus(); check.keyClick(Qt.Key_Space)
            check.tryCompare(owner, "visible", false)
            const action = Model.action(Model.keys.find(key => key.text === "a"), Model.control, false)
            const process = owner.deliveryProcess
            const productionCommand = Array.from(process.command)
            check.verify(!JSON.stringify(productionCommand).includes("U0061"), "original production argv contains no typed keysym")
            root.phase = "one child, no backlog"
            owner.show(); check.verify(owner.desktopVisible)
            owner.send(action); check.verify(owner.busy)
            check.compare(JSON.stringify(process.command), JSON.stringify(productionCommand), "real send keeps production argv constant before any fixture override")
            check.compare(owner.deliveryInput, Model.command(action).join(" ") + "\\n", "real send carries the original input payload over stdin")
            owner.send(action)
            check.tryVerify(() => count() === 1)
            compositor.activeWindowAddress = second.address
            check.verify(!owner.desktopVisible, "destination change hides keyboard")
            check.tryCompare(owner, "busy", false, 4000)
            check.compare(count(), 1, "busy/focus transitions never replay work")
            check.compare(root.deliveryStarts, 1); check.compare(root.deliveryExits, 1)
            root.phase = "real child overlap with lock input gate"
            owner.show(); owner.send(action)
            check.verify(owner.busy)
            session.lockRequested = true
            check.verify(session.locked && !lockView.passwordInput.enabled, "lock acquisition retained, editor gated")
            check.keyClick(Qt.Key_X)
            check.compare(session.password, "")
            owner.send(action)
            check.tryCompare(owner, "busy", false, 4000)
            check.tryCompare(lockView.passwordInput, "enabled", true)
            check.compare(session.password, "")
            check.compare(count(), 2)
            root.phase = "child failure is generic and has no retry/backlog"
            session.lockRequested = false
            control.setText("fail"); control.waitForJob()
            owner.show(); owner.send(action)
            check.tryCompare(owner, "busy", false, 4000)
            check.verify(owner.error !== "" && owner.desktopVisible, "failure remains visible")
            owner.send(action); check.wait(100); check.compare(count(), 3, "failed owner refuses further input")
            owner.hide(); control.setText("ok"); control.waitForJob()
            owner.show(); check.compare(owner.error, "", "fresh invocation permits retry")
            owner.hide()
            root.phase = "bounded child timeout"
            control.setText("hang"); control.waitForJob()
            owner.show(); owner.send(action)
            check.tryCompare(owner, "busy", false, 4000)
            check.verify(owner.error !== "", "timeout fails closed without queued retries")
            owner.hide()
            root.phase = "empty child PATH is shell exit127, not startup failure"
            root.deliveryStarts = 0; root.deliveryExits = 0
            process.environment = {PATH:Quickshell.env("TEST_KEYBOARD_EMPTY_PATH")}
            owner.show(); owner.send(action)
            check.tryCompare(owner, "busy", false, 1000)
            check.verify(owner.error !== "")
            check.compare(root.deliveryStarts, 1); check.compare(root.deliveryExits, 1)
            check.compare(root.lastExit, 127, "shell started but cannot find timeout in child PATH")
            owner.hide(); process.environment = ({})
            root.phase = "failed startup releases pending and lock editor gate"
            root.deliveryStarts = 0; root.deliveryExits = 0
            const missingCommand = [Quickshell.env("TEST_KEYBOARD_MISSING_EXECUTABLE")].concat(productionCommand.slice(1))
            process.command = missingCommand
            owner.show(); owner.send(action)
            check.compare(JSON.stringify(process.command), JSON.stringify(missingCommand), "override changes only the executable, not original constant arguments")
            check.compare(owner.deliveryInput, Model.command(action).join(" ") + "\\n", "forced launch still receives the actual production payload")
            session.lockRequested = true
            check.verify(!lockView.passwordInput.enabled, "startup attempt gates lock editor")
            check.tryCompare(owner, "busy", false, 1000)
            check.verify(owner.error !== "" && owner.deliveryInput === "", "failed startup is terminal and discards input")
            check.compare(root.deliveryStarts, 0, "THIS delivery Process never started")
            check.compare(root.deliveryExits, 0, "FailedToStart emits no exited, unlike shell exit127")
            check.tryCompare(lockView.passwordInput, "enabled", true)
            check.compare(session.password, "")
            owner.send(action); check.wait(100); check.compare(count(), 4, "failed startup never queues a retry")
            session.lockRequested = false
            owner.hide(); process.command = productionCommand
            control.setText("ok"); control.waitForJob()
            owner.show(); check.compare(owner.error, "")
            owner.send(action)
            check.tryCompare(owner, "busy", false, 4000)
            check.compare(count(), 5, "fresh invocation recovers after failed startup")
            owner.hide()
            shellPassword()
            geometry(false); geometry(true)
            headerHide(false); headerHide(true)
            console.log("KEYBOARD_OWNER_PASSED"); Qt.quit()
        } catch (error) { console.error("KEYBOARD_OWNER_FAILED phase="+root.phase, error.stack || error); Qt.exit(1) }
    }}
}
'''
# Exercise the existing radial entry through its real handler and the real owner.
radial = (source / "quickshell/deck/DeckOverlay.qml").read_text()
radial_activate = re.search(r"    function activate\([^\n]*\) \{[\s\S]*?^    \}", radial, re.M)
assert radial_activate is not None
qml = qml.replace("__RADIAL_ACTIVATE__", radial_activate[0])

with tempfile.TemporaryDirectory(prefix="icewine-keyboard-") as directory:
    root = Path(directory)
    (root / "icewine").mkdir()
    (root / "icewine/modules").symlink_to(source / "quickshell/modules")
    (root / "config").symlink_to(source / "quickshell/config")
    (root / "icewine/theme").symlink_to(root / "theme")
    config = theme_fixture(source, root, os.environ.get("TEST_KEYBOARD_THEME", "tokyo-night"))
    # Offscreen has no layer-shell PanelWindow backend. Substitute only that
    # platform surface, keeping every owner handler/Process/Timer unchanged.
    # A fixture-only alias exposes the real Process for native signal counting
    # and a unique missing absolute executable; no production switch/fake error.
    (root / "owner").mkdir()
    for name in ("KeyboardView.qml", "KeyboardModel.js"):
        (root / "owner" / name).symlink_to(source / "quickshell/modules" / name)
    owner = (source / "quickshell/modules/KeyboardController.qml").read_text()
    owner = owner.replace("    id: root\n", "    id: root\n    property alias deliveryProcess: delivery\n    property Item fixtureHost\n", 1)
    start = owner.index("    PanelWindow {")
    end = owner.index("        KeyboardView {", start)
    owner = owner[:start] + "    Item { id: desktopWindow; readonly property Item contentItem: desktopWindow; parent: root.fixtureHost; width: root.fixtureHost.width; height: root.fixtureHost.height; visible: root.desktopVisible && !root.session.locked\n" + owner[end:]
    (root / "owner/KeyboardController.qml").write_text(owner)
    (root / "bin").mkdir()
    (root / "empty-path").mkdir()
    missing_executable = root / "missing-delivery-executable"
    assert missing_executable.is_absolute() and not missing_executable.exists()
    (root / "runtime").mkdir(mode=0o700)
    (root / "control").write_text("ok")
    (root / "calls").write_text("")
    fake = root / "bin/wtype"
    fake.write_text("#!"+sys.executable+"\n"+'''import json, os, pathlib, sys, time
with open(os.environ["TEST_KEYBOARD_CALLS"], "a") as output:
    output.write(json.dumps(sys.argv[1:])+"\\n")
time.sleep(6 if pathlib.Path(os.environ["TEST_KEYBOARD_CONTROL"]).read_text() == "hang" else 0.18)
sys.exit(1 if pathlib.Path(os.environ["TEST_KEYBOARD_CONTROL"]).read_text() == "fail" else 0)
''')
    fake.chmod(0o755)
    ssh = root / "bin/icewine-ssh"
    ssh.write_text("#!" + sys.executable + "\n" + '''import json, sys
assert json.load(sys.stdin) == {"action": "status"}
print('{"available":true,"entries":[]}')
''')
    ssh.chmod(0o755)
    (root / "shell.qml").write_text(qml)
    env = dict(os.environ, PATH=str(root / "bin")+":"+os.environ["PATH"], QT_QPA_PLATFORM="offscreen",
               QT_QUICK_BACKEND="software", QT_IM_MODULE="qtvirtualkeyboard", QT_VIRTUALKEYBOARD_DESKTOP_DISABLE="1",
               XDG_CONFIG_HOME=config, QML_IMPORT_PATH=str(root), XDG_DATA_HOME=str(root / "data"),
               XDG_CACHE_HOME=str(root / "cache"), XDG_RUNTIME_DIR=str(root / "runtime"),
               DBUS_SESSION_BUS_ADDRESS="unix:path="+str(root / "no-bus"),
               DBUS_SYSTEM_BUS_ADDRESS="unix:path="+str(root / "no-system-bus"),
               TEST_KEYBOARD_CALLS=str(root / "calls"), TEST_KEYBOARD_CONTROL=str(root / "control"), TEST_KEYBOARD_EMPTY_PATH=str(root / "empty-path"), TEST_KEYBOARD_MISSING_EXECUTABLE=str(missing_executable))
    result = subprocess.run([os.environ.get("ICEWINE_TEST_QS", "qs"), "-p", str(root), "--no-color"], env=env, capture_output=True, text=True, timeout=45)
    output = result.stdout + result.stderr
    assert result.returncode == 0 and "KEYBOARD_OWNER_PASSED" in output, output
    startup_warnings = [line for line in output.splitlines()
                        if "Process failed to start" in line and str(missing_executable) in line]
    assert len(startup_warnings) == 1, output
    assert "U0061" not in output, "QS startup diagnostics must not include typed input"
    # This synthetic input is logged only by the explicit fake developer backend.
    commands = [json.loads(line) for line in (root / "calls").read_text().splitlines()]
    assert commands == [["-M", "ctrl", "-k", "U0061", "-m", "ctrl"]] * 5, commands
print("PASS: Wi-Fi, search and SSH same-surface input/no external delivery/Hide focus/editor and card switch cancellation; real delivery FailedToStart (0 started/0 exited) versus shell exit127 (1/1), constant production argv/stdin privacy, lock/busy/reopen/no-backlog exact fake-wtype argv, desktop/lock bounded geometry/edge and wide-key reachability/controller and keyboard navigation, mouse/touch Hide, always-draggable header and remembered reopen position and input cancellation")
