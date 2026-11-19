pragma Singleton
import QtQml
import Quickshell
import Quickshell.Io
import "../icewine/modules/topbar/CardModules.js" as Cards

QtObject {
    id: root
    property var widgetSelections: ({})
    readonly property var widgetPolicy: {
        try { return JSON.parse(Quickshell.env("ICEWINE_WIDGET_POLICY") || "{}") }
        catch (error) { return ({}) }
    }
    readonly property bool notificationToasts: widgetEnabled("notificationToasts")
    readonly property bool windowSwitcher: widgetEnabled("windowSwitcher")

    readonly property string barBehaviour: barChoice("barBehaviour", Cards.barBehaviours, "keyboard")
    readonly property string barLocation: barChoice("barLocation", Cards.barLocations, "above")

    readonly property string oskAccess: barChoice("oskAccess", Cards.oskAccessModes, "none")

    readonly property string barStyle: barChoice("barStyle", Cards.barStyles, "anchored")
    readonly property int barWidth: {
        const policy = widgetPolicy.barWidth
        if (policy !== undefined && policy !== null)
            return Cards.validBarWidth(policy) ? policy : 80
        return widgetSelections.barWidth ?? 80
    }

    readonly property real barScale: sizeScale("barScale")
    readonly property real widgetScale: sizeScale("widgetScale")

    function sizeScale(name) {
        const value = widgetPolicy[name] ?? widgetSelections[name] ?? 100
        return Cards.validScale(value) ? value / 100 : 1
    }

    function barChoice(name, choices, fallback) {
        const policy = widgetPolicy[name]
        if (policy !== undefined && policy !== null)
            return choices.includes(policy) ? policy : fallback
        return widgetSelections[name] ?? fallback
    }

    readonly property var cardStacks: {
        if (widgetPolicy.cardStacks !== undefined && widgetPolicy.cardStacks !== null) {
            try { return Cards.validate(widgetPolicy.cardStacks) }
            catch (error) { console.warn("Invalid card stack policy:", error); return Cards.defaults }
        }
        return widgetSelections.cardStacks ?? Cards.defaults
    }

    function widgetEnabled(name) {
        if (typeof widgetPolicy[name] === "boolean") return widgetPolicy[name]
        return typeof widgetSelections[name] === "boolean" ? widgetSelections[name] : true
    }

    property FileView widgetsFile: FileView {
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state")
            + "/icewine/widgets.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try {
                const value = JSON.parse(text())
                root.widgetSelections = Cards.preferences(value)
            } catch (error) { console.warn("Widget preferences unchanged:", error) }
        }
        onLoadFailed: root.widgetSelections = ({})
    }

    readonly property var clipboardExpiryChoices: [0, 300, 1800, 3600, 86400]
    property int clipboardExpiry: 0

    function setClipboardExpiry(seconds) {
        if (!clipboardExpiryChoices.includes(seconds)) return
        clipboardFile.setText(JSON.stringify({expirySeconds: seconds}))
    }

    property FileView clipboardFile: FileView {
        path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state")
            + "/icewine/clipboard.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        function applyExpiry() {
            try {
                const value = JSON.parse(text()).expirySeconds
                if (!root.clipboardExpiryChoices.includes(value)) throw new Error("Invalid age limit")
                root.clipboardExpiry = value
            } catch (error) { console.warn("Clipboard preference unchanged:", error) }
        }
        onLoaded: applyExpiry()
        onSaved: applyExpiry()
        onLoadFailed: root.clipboardExpiry = 0
    }

    readonly property bool authenticationRequired: Quickshell.env("ICEWINE_AUTHENTICATION_REQUIRED") !== "false"
    readonly property int batteryLow: 20
    readonly property int batteryCritical: 10
    readonly property int batteryDanger: 5
    readonly property int batterySleep: 3
}
