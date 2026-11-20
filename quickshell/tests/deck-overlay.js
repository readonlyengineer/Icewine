// Run: node quickshell/tests/deck-overlay.js
// Actual QML functions/handlers with fake hosts. Native Process signal ordering
// is supplied explicitly; this does not instantiate QML or prove device behavior.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")
const Menu = require("../deck/DeckMenu.js")
const source = fs.readFileSync(process.argv[2] || path.join(__dirname, "../deck/DeckOverlay.qml"), "utf8")

function qmlFunction(name) {
    const start = source.indexOf(`    function ${name}(`)
    assert.notEqual(start, -1, `Missing QML function ${name}`)
    const brace = source.indexOf("{", start)
    let depth = 0
    for (let end = brace; end < source.length; end++) {
        if (source[end] === "{") depth++
        if (source[end] === "}" && --depth === 0) return source.slice(start, end + 1)
    }
    throw new Error(`Unterminated QML function ${name}`)
}

function fixture(held = {}) {
    const callbacks = [], actions = [], routes = []
    const timer = () => ({running: false, restarts: 0,
        restart() { this.running = true; ++this.restarts }, stop() { this.running = false }})
    const state = {
        Menu, Qt: {callLater: callback => callbacks.push(callback)},
        opened: true, sessionLocked: false, draining: false, held,
        pendingEntry: null, workspace: 1, inputError: "", streamGeneration: 0, streamRetired: false,
        capturePending: false, streamReady: true, eventTarget: "/old/dbus0",
        appliedRoute: "overlay", requestedRoute: "overlay", gamescopeFocused: true,
        keyboardReady: true, keyboardVisible: false, selected: 0,
        entries: Menu.rootEntries, acceptArmed: true,
        shell: {focusGeneration: 1, widgetEngaged: false, yieldFocus() {}},
        keyboard: {view: {cancels: 0, cancel() { ++this.cancels }}},
        drainWarning: timer(), gateRetry: timer(), reconnect: timer(),
        gate: {running: false, exec(argv) { this.running = true; routes.push(Array.from(argv)) }},
        events: {running: true},
        activate: (entry, workspace) => actions.push({entry, workspace})
    }
    state.root = state
    const context = vm.createContext(state)
    const route = source.match(/readonly property string wantedRoute: ([\s\S]*?)\n    readonly property bool captured/)[1]
    const captured = source.match(/readonly property bool captured: (.+)/)[1]
    Object.defineProperty(state, "wantedRoute", {get: () => vm.runInContext(route, context)})
    Object.defineProperty(state, "captured", {get: () => vm.runInContext(captured, context)})
    for (const name of ["requestClose", "drainInput", "finishClose", "receive",
            "retireStream", "updateStreamProcess", "reconcile", "finishCapture"])
        vm.runInContext(qmlFunction(name), context)
    function processHandler(id, signal, parameters) {
        const block = source.slice(source.indexOf(`        id: ${id}\n`)).split("\n    Timer {")[0]
        const handler = block.match(new RegExp(`        ${signal}: (.+)`))[1]
        return vm.runInContext(`(function(${parameters}) { ${handler} })`, context)
    }
    const gateChanged = processHandler("gate", "onRunningChanged", "running")
    const gateExited = vm.runInContext(source.slice(source.indexOf("        id: gate\n"))
        .match(/        onExited: (.+)/)[1], context)
    const eventsChanged = processHandler("events", "onRunningChanged", "running")
    function ready() {
        context.events.running = true; eventsChanged(true)
        context.receive("NIXDECK_TARGET /new/dbus1")
        context.receive("The name org.shadowblip.InputPlumber is owned by :1.99")
    }
    function input(action, pressed) {
        context.receive(`/new/dbus1: org.shadowblip.Input.DBusDevice.InputEvent ('${action}', ${pressed ? "1.0" : "0.0"})`)
    }
    function flush() { while (callbacks.length) callbacks.shift()() }
    function useRealActivate() { vm.runInContext(qmlFunction("activate"), context) }
    return {root: context, callbacks, actions, routes, ready, input, flush, useRealActivate,
        gateChanged, gateExited, eventsChanged}
}

// Normal release still launches once, after neutral, in the original workspace.
{
    const f = fixture({ui_right: true})
    f.root.requestClose({action: "steam"})
    f.flush()
    assert.equal(f.actions.length, 0)
    f.ready(); f.input("ui_right", false); f.flush()
    assert.equal(f.root.draining, false)
    assert.equal(f.actions.length, 1)
    assert.equal(f.actions[0].workspace, 1)
}

// Retire work, never invent a release. A new stream's release unblocks capture
// but must not finish an old menu choice or accept a pre-disconnect button.
{
    const f = fixture({ui_accept: true, ui_right: true})
    f.root.requestClose({action: "steam"})
    f.root.events.running = false; f.eventsChanged(false)
    assert.equal(f.root.pendingEntry, null)
    assert.equal(f.root.acceptArmed, false)
    assert.equal(f.root.keyboardReady, false)
    assert.equal(f.root.keyboard.view.cancels, 1)
    assert.equal(f.root.streamReady, false)
    assert.equal(f.root.eventTarget, "")
    assert.equal(f.root.held.ui_right, true)
    assert.equal(f.root.draining, true)
    assert.equal(f.root.wantedRoute, "overlay")
    f.ready(); f.input("ui_accept", false); f.flush()
    assert.equal(f.root.draining, true)
    f.input("ui_right", false); f.flush()
    assert.equal(f.root.draining, false)
    assert.equal(f.actions.length, 0)
}

// Retirement while the UI is still open also retains capture for known holds.
{
    const f = fixture({ui_right: true})
    f.root.events.running = false; f.eventsChanged(false)
    assert.equal(f.root.draining, true)
    f.ready()
    assert.equal(f.root.wantedRoute, "overlay")
    assert.equal(f.root.held.ui_right, true)
}

// A queued callback remains invalid even after the replacement stream is ready.
for (const reconnect of [false, true]) {
    const f = fixture()
    f.root.requestClose({action: "steam"})
    assert.equal(f.callbacks.length, 1)
    f.root.events.running = false; f.eventsChanged(false)
    if (reconnect) f.ready()
    f.flush()
    assert.equal(f.actions.length, 0)
    assert.equal(f.root.reconnect.restarts, 1)
}

// Screenshots have a second deferred boundary after hiding the shell.
for (const retire of [false, true]) {
    const f = fixture(), commands = []
    f.root.Quickshell = {execDetached: argv => commands.push(Array.from(argv))}
    f.root.shell.instantHandoff = () => ++f.root.shell.focusGeneration
    f.useRealActivate()
    f.root.requestClose({action: "screenshot"})
    f.callbacks.shift()()
    assert.equal(f.callbacks.length, 1)
    if (retire) { f.root.events.running = false; f.eventsChanged(false) }
    f.flush()
    assert.equal(commands.length, retire ? 0 : 1)
    if (!retire) assert.deepEqual(commands[0], ["icewine", "screenshot"])
}

// Invalidate immediately on lifecycle signals, before Process actually exits.
for (const line of ["The name org.shadowblip.InputPlumber does not have an owner",
        "/org: org.freedesktop.DBus.ObjectManager.InterfacesRemoved ('/old/dbus0', [])",
        "/org: org.freedesktop.DBus.ObjectManager.InterfacesRemoved (objectpath '/old/dbus0', @as [])"]) {
    const f = fixture()
    f.root.requestClose({action: "steam"})
    f.root.receive(line); f.flush()
    assert.equal(f.actions.length, 0)
    assert.equal(f.root.events.running, false)
    assert.equal(f.root.streamGeneration, 1)
    assert.equal(f.root.reconnect.restarts, 0, "Wait for the old helper to stop before reconnecting")
    f.eventsChanged(false)
    assert.equal(f.root.streamGeneration, 1, "The stop signal must not retire the same stream twice")
    assert.equal(f.root.keyboard.view.cancels, 1)
    assert.equal(f.root.reconnect.restarts, 1)
    f.ready()
    f.root.events.running = false; f.eventsChanged(false)
    assert.equal(f.root.streamGeneration, 2, "A replacement stream retires independently")
}

// Unrelated removals must not retire this stream, especially before discovery.
for (const target of ["", "/old/dbus0"]) {
    for (const removed of ["/unrelated/dbus9", "/old/dbus01"]) {
        const f = fixture({ui_right: true})
        f.root.eventTarget = target
        f.root.requestClose({action: "steam"})
        f.root.receive(`/org: org.freedesktop.DBus.ObjectManager.InterfacesRemoved (objectpath '${removed}', @as [])`)
        assert.equal(f.root.streamGeneration, 0)
        assert.equal(f.root.events.running, true)
        assert.equal(f.root.pendingEntry.action, "steam")
    }
}

// Existing lock, reopen and focus guards still cancel deferred actions.
for (const change of [root => root.sessionLocked = true, root => root.opened = true,
        root => ++root.shell.focusGeneration]) {
    const f = fixture()
    f.root.requestClose({action: "steam"}); change(f.root); f.flush()
    assert.equal(f.actions.length, 0)
}

// FailedToStart has no exited signal. Both processes must still recover.
{
    const f = fixture()
    f.root.reconcile()
    assert.equal(f.root.capturePending, true)
    assert.equal(f.root.captured, false)
    f.root.gate.running = false; f.gateChanged(false)
    assert.equal(f.root.capturePending, false)
    assert.equal(f.root.appliedRoute, "")
    assert.match(f.root.inputError, /capture failed/)
    assert.equal(f.root.gateRetry.restarts, 1)
    f.root.gateRetry.stop(); f.root.reconcile()
    f.root.gate.running = false; f.gateExited(0); f.gateChanged(false)
    assert.equal(f.root.captured, true)
    assert.equal(f.root.inputError, "")
    assert.equal(f.root.gateRetry.restarts, 1, "Successful exits must not retry")
}
{
    const f = fixture()
    f.eventsChanged(true)
    assert.equal(f.root.reconnect.restarts, 0)
    f.root.events.running = false; f.eventsChanged(false)
    assert.equal(f.root.reconnect.restarts, 1)
    assert.equal(f.root.streamGeneration, 1)
    assert.equal(f.root.streamReady, false)
}
for (const code of [0, 1]) {
    const f = fixture()
    f.root.reconcile(); f.root.gate.running = false
    f.gateExited(code); f.gateChanged(false)
    assert.equal(f.root.gateRetry.restarts, code === 0 ? 0 : 1,
        "Normal exited + runningChanged settles exactly once")
}

// An in-flight route that became obsolete is followed by the current route.
{
    const f = fixture()
    f.root.opened = false
    f.root.reconcile()
    assert.equal(f.root.requestedRoute, "game")
    f.root.opened = true
    f.root.reconcile()
    assert.equal(f.routes.length, 1, "Do not overlap capture helpers")
    f.root.gate.running = false; f.gateExited(0); f.gateChanged(false)
    f.flush()
    assert.equal(f.routes.length, 2)
    assert.equal(f.root.requestedRoute, "overlay")
    assert.equal(f.root.captured, false)
    f.root.gate.running = false; f.gateExited(0); f.gateChanged(false)
    assert.equal(f.root.captured, true)
}

console.log("Deck lifecycle: release barrier, stream retirement and process recovery checks passed.")
