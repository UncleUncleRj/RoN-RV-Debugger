// The demo page's switches (demo.html sets them through demo-fakes.js): window.RONDBG_DEMO_AUDIO plays a fake level
// meter instead of sound, RONDBG_DEMO_BLOCKED acts as a browser holding the sound until a click, RONDBG_DEMO_FS starts
// in the full-screen fallback and RONDBG_FORCE_FS_FALLBACK never asks for the real full screen. The core reads them
// through page.demo; on the real page they are all unset.
import {S} from './viewer-core/state.js';
import {renderStatus} from './viewer-core/page.js';
import {setMeter, syncAudioStream} from './viewer-core/sound.js';

export let demoMeter = 0;      // the fake meter's interval, 0 while it is off

export const demo = {
  audio: () => window.RONDBG_DEMO_AUDIO,
  blocked: () => window.RONDBG_DEMO_BLOCKED,
  meterOn: () => demoMeter,
  startMeter() {
    if (!window.RONDBG_DEMO_BLOCKED && !demoMeter) {
      S.audioOn = true;
      let tick = 0;
      demoMeter = setInterval(() => {
        tick++;
        setMeter(0.28 + 0.45 * Math.abs(Math.sin(tick * 0.7)),
                 0.38 + 0.50 * Math.abs(Math.cos(tick * 0.5)),
                 0.24 + 0.42 * Math.abs(Math.sin(tick * 0.9 + 1)));
      }, 120);
    }
  },
  stopMeter() { clearInterval(demoMeter); demoMeter = 0; },
  // the first click ends the held sound: true when it did (tryResumeAudio then stops)
  resume() {
    if (window.RONDBG_DEMO_BLOCKED) {
      window.RONDBG_DEMO_BLOCKED = false;
      syncAudioStream();
      renderStatus();
      return true;
    }
    return false;
  },
  fullscreen: () => window.RONDBG_DEMO_FS === true,
  forceFsFallback: () => window.RONDBG_FORCE_FS_FALLBACK,
};
