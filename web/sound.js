/* Local interaction cues. The practice prompt and evidence playback have their own audio paths. */
(() => {
  "use strict";
  const toggle = document.getElementById("sound-toggle");
  const label = document.getElementById("sound-label");
  if (!toggle || !label) return;
  const preferenceKey = "gig-interface-sound";
  let enabled = true;
  try { enabled = localStorage.getItem(preferenceKey) !== "off"; } catch {}
  let context;
  let capturing = false;
  let outputQuietAt = 0;
  const playing = new Set();
  // Each note is [frequency (Hz), onset (seconds), duration (seconds)].
  const cues = {
    tick:    [[940, 0, .028]],
    nav:     [[420, 0, .042], [630, .038, .045]],
    confirm: [[660, 0, .04], [990, .042, .052]],
    status:  [[310, 0, .072]],
    saved:   [[520, 0, .045], [780, .043, .05], [1040, .09, .07]],
  };
  function isQuiet() {
    const recordingPage = !document.getElementById("record-page").hidden;
    const trainingSilence = recordingPage && (
      document.querySelector('[name="phase"]:checked')?.value === "retest" ||
      document.querySelector('[name="mode"]:checked')?.value === "paper"
    );
    return capturing || trainingSilence || !document.getElementById("playback").paused;
  }
  function render() {
    label.textContent = enabled ? "Sound on" : "Sound off";
    toggle.setAttribute("aria-label", "Interface sound");
    toggle.setAttribute("aria-pressed", String(enabled));
  }
  function quiet() {
    if (!playing.size) return;
    for (const voice of playing) {
      voice.gain.disconnect();
      try { voice.oscillator.stop(); } catch {}
    }
    playing.clear();
    // Flush the last rendered audio quantum before opening a microphone recording.
    const latency = (context.baseLatency || .02) + (context.outputLatency || .05) + .02;
    outputQuietAt = performance.now() + latency * 1000;
  }
  function sync(isCapturing) {
    capturing = isCapturing;
    if (isQuiet()) quiet();
  }
  function arm(event) {
    if (!event.isTrusted || isQuiet() || (!enabled && !toggle.contains(event.target))) return;
    const Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) return;
    try {
      context ||= new Audio();
      if (context.state === "suspended") context.resume().catch(() => {});
    } catch { /* Visual controls remain available without audio. */ }
  }
  function cue(name) {
    if (!enabled || isQuiet() || context?.state !== "running") return;
    quiet();
    const now = context.currentTime + .004;
    for (const [frequency, delay, duration] of cues[name]) {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const on = now + delay, off = on + duration;
      oscillator.type = "triangle";
      oscillator.frequency.setValueAtTime(frequency, on);
      oscillator.frequency.exponentialRampToValueAtTime(frequency * .83, off);
      gain.gain.setValueAtTime(.0001, on);
      gain.gain.exponentialRampToValueAtTime(.058, on + .004);
      gain.gain.exponentialRampToValueAtTime(.0001, off);
      oscillator.connect(gain);
      gain.connect(context.destination);
      const voice = { oscillator, gain };
      playing.add(voice);
      oscillator.onended = () => {
        oscillator.disconnect(); gain.disconnect(); playing.delete(voice);
      };
      oscillator.start(on); oscillator.stop(off);
      const latency = (context.baseLatency || .02) + (context.outputLatency || .05) + .02;
      outputQuietAt = Math.max(outputQuietAt, performance.now() + (delay + duration + latency) * 1000);
    }
  }
  function waitForOutput() {
    const remaining = outputQuietAt - performance.now();
    return remaining > 0 ? new Promise(resolve => setTimeout(resolve, remaining)) : Promise.resolve();
  }
  document.addEventListener("pointerdown", arm, true);
  document.addEventListener("keydown", arm, true);
  toggle.addEventListener("click", () => {
    enabled = !enabled;
    try { localStorage.setItem(preferenceKey, enabled ? "on" : "off"); } catch {}
    render();
    if (enabled) cue("confirm"); else quiet();
  });
  document.addEventListener("change", event => {
    if (!event.isTrusted) return;
    const control = event.target;
    if (control.matches('input[type="checkbox"]')) cue(control.checked ? "confirm" : "tick");
    if (control.matches('select, input[type="radio"]')) cue(control.id === "declaration" ? "confirm" : "tick");
  });
  document.addEventListener("click", event => {
    if (event.isTrusted && event.target.closest("button.attempt-row, #refresh, summary, a[download]")) cue("tick");
  });
  document.getElementById("playback").addEventListener("play", quiet);
  window.addEventListener("pagehide", quiet);
  window.GIGSound = { cue, sync, isQuiet, waitForOutput };
  render();
})();
