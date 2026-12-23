const { copyFileSync, cpSync, mkdirSync } = require('node:fs');
const { join } = require('node:path');

const publicDir = 'public';
const staticDir = join(publicDir, 'static');
const voiceDir = join(staticDir, 'voice-asr');
const runtimeDir = join('node_modules', '@sherpaw', 'asr');

mkdirSync(staticDir, { recursive: true });
copyFileSync('frontend/index.html', join(publicDir, 'index.html'));
for (const file of ['trip-worker.js', 'app.js', 'style.css', 'cloud.png', 'voice-local-worker.js', 'voice-local-mic.js']) {
  copyFileSync(join('frontend', file), join(staticDir, file));
}
cpSync(join(runtimeDir, 'dist'), voiceDir, { recursive: true });
copyFileSync(join(runtimeDir, 'LICENSE'), join(voiceDir, 'LICENSE'));
