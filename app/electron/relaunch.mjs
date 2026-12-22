/**
 * How to restart the app. An AppImage runs from a mount that disappears when the app exits, so
 * the AppImage file itself must be started, not the executable inside the mount.
 *
 * `APPIMAGE` is also inherited by programs started from another AppImage (an editor's terminal,
 * for example), so it only counts when this process runs from that AppImage's own mount.
 *
 * @param {{ env: Record<string, string | undefined>, execPath: string, argv: string[] }} proc
 * @returns {{ execPath: string, args: string[] }}
 */
export function relaunchOptions({ env, execPath, argv }) {
  const inAppImage = env.APPIMAGE && env.APPDIR && execPath.startsWith(`${env.APPDIR}/`);
  return { execPath: inAppImage ? env.APPIMAGE : execPath, args: argv.slice(1) };
}
