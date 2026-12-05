#!/usr/bin/env python3
"""Build a clean portrait broadcast page without altering the original game."""
import base64
import json
import os
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = (root / 'public/index.html').read_text(encoding='utf-8')
settings = root / 'config/settings.json'
encoded = ''
if settings.exists():
    data = json.loads(settings.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('cfg'), dict) or not isinstance(data.get('roster'), list):
        raise SystemExit('Invalid BattleVerse exported settings JSON')
    encoded = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
# Run after the original definitions but before initialization, so the existing
# settings validation and roster logic remain in charge.
marker = 'setupGames();syncControls();resize();start();requestAnimationFrame(loop);'
assert source.count(marker) == 1
patch = '''
if (PAYLOAD) {
  const imported = JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(PAYLOAD), c => c.charCodeAt(0))));
  cfg = validate(imported.cfg); roster = validRoster(imported.roster);
}
BENCH_SOUND
cfg.quality = 1.5;
cfg.auto = true;
cfg.demo = false;
document.body.classList.add('stream');
$('exit').style.display = 'none';
const clean = document.createElement('style');
clean.textContent = 'html,body{margin:0;overflow:hidden;background:#000}.stream .screen{width:100vw;height:100vh;aspect-ratio:auto}.stream .stage{height:100vh;gap:0}';
document.head.append(clean);
'''.replace('PAYLOAD', json.dumps(encoded))
bench_audio = os.environ.get('BATTLEVERSE_BENCH_AUDIO', '')
patch = patch.replace('BENCH_SOUND', "cfg.sound=true; try {audio ||= new (window.AudioContext||window.webkitAudioContext)();audio.resume().catch(()=>{});}catch{}" if bench_audio=='on' else "cfg.sound=false;" if bench_audio=='off' else "")
source = source.replace(marker, patch + '\n' + marker)
output = root / 'runtime/broadcast.html'
output.parent.mkdir(exist_ok=True)
output.write_text(source, encoding='utf-8')
print(output)
