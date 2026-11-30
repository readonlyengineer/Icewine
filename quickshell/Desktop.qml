import Quickshell
import Quickshell.Io
import qs.config as Config
import "adapters" as Adapters
import "modules" as Modules

ShellRoot {
    IpcHandler {
        target: "diagnostics"

        function capture(): string {
            const snapshot = JSON.stringify({
                outputs: Quickshell.screens.map(screen => ({
                    name: screen.name, x: screen.x, y: screen.y,
                    width: screen.width, height: screen.height, scale: screen.devicePixelRatio
                })),
                locked: session.locked,
                topbar: topbar.diagnostics(),
                wallpaper: wallpaperOwner.diagnostics()
            })
            console.info("Icewine diagnostics:", snapshot)
            return snapshot
        }
    }

    Modules.ThemeService {}
    Modules.Wallpaper { id: wallpaperOwner }

    Modules.SessionControl {
        id: session
        wallpaper: wallpaperOwner
        authenticationRequired: Config.Settings.authenticationRequired
        keyboardController: keyboard
    }

    Modules.KeyboardController { id: keyboard; compositor: hyprlandAdapter; session: session }
    Adapters.Hyprland {
        id: hyprlandAdapter
        layoutActive: topbar.layoutActive
    }

    Modules.NotificationService {
        id: notifications
    }
    Modules.BatteryAlert { session: session }

    LazyLoader {
        active: Config.Settings.notificationToasts
        component: Modules.NotificationToasts {
            compositor: hyprlandAdapter
            notificationService: notifications
        }
    }

    Modules.Topbar {
        id: topbar
        compositor: hyprlandAdapter
        notificationService: notifications
        session: session
        keyboard: keyboard
        sessionLocked: session.locked
    }

    Modules.GameLauncher {
        compositor: hyprlandAdapter
    }
}
