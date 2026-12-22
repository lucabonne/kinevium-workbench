import assert from 'node:assert/strict';
import test from 'node:test';
import { relaunchOptions } from '../electron/relaunch.mjs';

test('an AppImage restarts from its own file, everything else from its executable', () => {
  const argv = ['/tmp/.mount_K/kinevium', '--flag'];
  const env = { APPIMAGE: '/home/u/K.AppImage', APPDIR: '/tmp/.mount_K' };
  assert.deepEqual(relaunchOptions({ env, execPath: '/tmp/.mount_K/kinevium', argv }), {
    execPath: '/home/u/K.AppImage',
    args: ['--flag'],
  });
  // Started from a terminal inside another AppImage: never restart that other program.
  assert.equal(relaunchOptions({ env, execPath: '/opt/kinevium/kinevium', argv }).execPath, '/opt/kinevium/kinevium');
  assert.equal(relaunchOptions({ env: {}, execPath: '/opt/k', argv }).execPath, '/opt/k');
});
