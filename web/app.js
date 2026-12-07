"use strict";

const $ = id => document.getElementById(id);
const chosen = name => document.querySelector('input[name="' + name + '"]:checked').value;
const defaultPrompt = "Perform the instructor’s pre-use check on this training item, then report ready, hold, or uncertain.";
const maxClipBytes = 64 * 1024 * 1024;
const studio = { phase: "idle", stream: null, recorder: null, attempt: null, clip: null, start: 0, timer: null, generation: 0 };
let audio = null;
let attempts = [];
let selectedId = null;
let fetchGeneration = 0;
const pending = new Map();
const uploading = new Set();

function status(message) { $("capture-status").textContent = message; }
function notice(message) {
  $("notice").textContent = message;
  $("notice").hidden = !message;
}
function show(id, visible) { $(id).hidden = !visible; }
function clock(ms) {
  const seconds = Math.floor(ms / 1000);
  return [Math.floor(seconds / 60), seconds % 60].map(n => String(n).padStart(2, "0")).join(":");
}
function update() {
  const phase = studio.phase;
  window.GIGSound?.sync(["opening", "recording", "stopping"].includes(phase));
  const paper = chosen("mode") === "paper";
  const practice = chosen("phase") === "practice";
  $("config").disabled = phase !== "idle";
  $("source").disabled = phase !== "idle";
  $("camera-device").disabled = phase !== "idle";
  show("browser-source", !paper && $("source").value === "browser");
  $("prompt").disabled = !practice;
  $("approved").disabled = !practice;
  $("arm-label").textContent = practice ? "Trial mode" : "Previous training arm";
  show("practice-options", practice);
  show("retest-help", !practice);
  show("devices", !paper);
  show("preview-btn", !paper && phase === "idle");
  $("preview-btn").textContent = studio.stream ? "Turn off preview" : "Enable preview";
  show("start", phase === "idle");
  show("no-camera", phase === "idle" && !paper && (!practice || studio.allowGap));
  $("no-camera").textContent = practice ? "Time without video" : "Start observer-only retest";
  show("stop", phase === "recording");
  show("cancel", ["opening","recording","stopped"].includes(phase));
  show("finish", phase === "stopped" || phase === "saving");
  $("save").disabled = phase !== "stopped";
  $("declaration").disabled = phase === "saving";
  const observerRetest = studio.attempt?.phase === "retest" && studio.observerOnly;
  $("gap-text").textContent = observerRetest ? "Save this observer-only retest without video." : "Save this attempt with missing video evidence.";
  show("gap-label", !paper && !studio.clip);
  $("capture-heading").textContent = paper ? "Observed attempt" : "Camera & microphone";
  show("standby", !studio.stream);
  show("preview", !!studio.stream);
  $("standby-title").textContent = paper ? "Paper observation" : phase === "recording" ? "Timing without video" : phase === "stopped" ? "Attempt stopped" : "Camera is off";
  $("standby-detail").textContent = paper ? "An instructor observes the check while the timer runs." :
    phase === "recording" ? "This attempt has no camera evidence." : phase === "stopped" ? "Enter the trainee’s declaration below." : "Enable preview to check the training item is in view.";
}
function closeStream() {
  const stream = studio.stream;
  studio.stream = null;
  $("preview").srcObject = null;
  stream?.getTracks().forEach(track => track.stop());
}
function stopVoice() {
  if (audio) { audio.onended = null; audio.onerror = null; audio.pause(); audio = null; }
  window.speechSynthesis?.cancel();
}
function speak(prompt) {
  if (chosen("phase") !== "practice" || studio.phase !== "recording") return;
  const request = studio.generation;
  const fallback = () => {
    if (request === studio.generation && studio.phase === "recording") status("Instructor: read the approved prompt aloud. Audio playback is unavailable.");
  };
  if (prompt === defaultPrompt) {
    audio = new Audio("/prompt.wav");
    audio.onerror = fallback;
    audio.play().catch(fallback);
    return;
  }
  const voice = window.speechSynthesis?.getVoices().find(v => v.localService && v.lang.toLowerCase().startsWith("en"));
  if (!voice) { fallback(); return; }
  const utterance = new SpeechSynthesisUtterance(prompt);
  utterance.voice = voice;
  utterance.onerror = fallback;
  window.speechSynthesis.speak(utterance);
}
async function refreshCameras() {
  const selector = $("camera-device");
  if (!navigator.mediaDevices?.enumerateDevices) return;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const previous = selector.value;
    selector.replaceChildren(new Option("Automatic (prefer rear camera)", ""));
    let count = 0;
    for (const device of devices) {
      if (device.kind !== "videoinput" || !device.deviceId) continue;
      selector.add(new Option(device.label || "Camera " + (++count), device.deviceId));
    }
    if ([...selector.options].some(option => option.value === previous)) selector.value = previous;
  } catch { /* The automatic input still works when enumeration is restricted. */ }
}
async function getStream() {
  if ($("source").value === "csi") {
    if (!window.GIGCSI) throw new Error("Pi camera bridge unavailable.");
    return window.GIGCSI.open();
  }
  if (!navigator.mediaDevices?.getUserMedia) throw new Error("Open the bench on localhost or HTTPS to use the browser camera.");
  const device = $("camera-device").value;
  const video = device ? {deviceId:{exact:device}} : {facingMode:{ideal:"environment"}};
  return navigator.mediaDevices.getUserMedia({video:{...video,width:{ideal:960},height:{ideal:540}},audio:true});
}
async function openCamera(generation) {
  if (studio.stream) return;
  const stream = await getStream();
  if (generation !== studio.generation) {
    stream.getTracks().forEach(track => track.stop());
    return;
  }
  if (!stream.getAudioTracks().length || !stream.getVideoTracks().length) {
    stream.getTracks().forEach(track => track.stop());
    throw new Error("Both a camera and a microphone are required.");
  }
  studio.stream = stream;
  if ($("source").value === "browser") refreshCameras();
  $("preview").srcObject = stream;
  $("preview").play().catch(() => {});
  stream.getTracks().forEach(track => track.addEventListener("ended", () => {
    if (studio.stream !== stream) return;
    if (studio.phase === "recording") {
      studio.interrupted = true;
      stopAttempt();
    } else {
      closeStream(); studio.allowGap = true; update();
      status("A recording device disconnected. Reconnect it or time an observed attempt without video.");
    }
  }));
}
function cameraError(error) {
  studio.phase = "idle";
  studio.allowGap = true;
  closeStream(); update();
  window.GIGSound?.cue("status");
  status("Capture unavailable. " + error.message + " Reconnect a device and retry, or explicitly time an attempt without video.");
}
function reset() {
  studio.generation++;
  clearInterval(studio.timer); stopVoice();
  const recorder = studio.recorder;
  if (recorder) {
    recorder.ondataavailable = null; recorder.onstop = null; recorder.onerror = null;
    if (recorder.state !== "inactive") recorder.stop();
  }
  closeStream();
  Object.assign(studio,{phase:"idle",recorder:null,attempt:null,clip:null,allowGap:false,interrupted:false,gapReason:""});
  $("clock").textContent = "00:00";
  $("declaration").value = "";
  $("gap").checked = false;
  status(""); update();
}
async function preview() {
  if (studio.stream) { closeStream(); update(); return; }
  const generation = ++studio.generation;
  studio.phase = "opening"; update(); status("Opening camera and microphone…");
  try {
    await openCamera(generation);
    if (generation !== studio.generation) return;
    studio.phase = "idle"; studio.allowGap = false;
    status("Preview enabled. Check the framing before starting."); update(); window.GIGSound?.cue("status");
  } catch (error) { if (generation === studio.generation) cameraError(error); }
}
async function startAttempt(withoutVideo = false) {
  if (studio.phase !== "idle" || !$("setup").reportValidity()) return;
  const unit = $("unit").value.trim(), participant = $("participant").value.trim();
  const mode = chosen("mode"), phase = chosen("phase");
  const prompt = phase === "practice" ? $("prompt").value.trim() : "";
  if (!unit || !participant || (phase === "practice" && !prompt)) {
    status("Enter a training item ID, a participant alias and an approved practice prompt."); return;
  }
  const generation = ++studio.generation;
  const attempt = {id:crypto.randomUUID(),item_id:unit,participant,mode,phase,prompt};
  studio.observerOnly = withoutVideo;
  studio.phase = "opening"; update();
  try {
    if (!withoutVideo && mode !== "paper") {
      status("Opening camera and microphone…"); await openCamera(generation);
      if (generation !== studio.generation) return;
      await window.GIGSound?.waitForOutput();
      if (generation !== studio.generation) return;
      if (!window.MediaRecorder) throw new Error("This browser cannot record video.");
      const mime = ["video/webm;codecs=vp8,opus","video/webm","video/mp4"].find(type => MediaRecorder.isTypeSupported(type));
      if (!mime) throw new Error("This browser does not support WebM or MP4 recording.");
      const recorder = new MediaRecorder(studio.stream,{mimeType:mime,videoBitsPerSecond:1500000});
      const chunks = [];
      let bytes = 0;
      studio.recorder = recorder;
      recorder.ondataavailable = event => {
        if (!event.data.size || studio.interrupted) return;
        bytes += event.data.size;
        if (bytes > maxClipBytes) {
          studio.interrupted = true;
          studio.gapReason = "The recording exceeded 64 MiB and could not be retained.";
          chunks.length = 0;
          if (studio.phase === "recording") stopAttempt();
          return;
        }
        chunks.push(event.data);
      };
      recorder.onerror = () => {
        if (generation !== studio.generation) return;
        studio.interrupted = true;
        if (studio.phase === "recording") stopAttempt();
      };
      recorder.onstop = () => {
        if (generation !== studio.generation) return;
        if (studio.phase === "recording") { studio.interrupted = true; stopClock(); }
        studio.clip = chunks.length && !studio.interrupted ? new Blob(chunks,{type:mime.split(";")[0]}) : null;
        studio.recorder = null; closeStream(); finish();
      };
      recorder.start(1000);
    } else { closeStream(); }
    studio.attempt = attempt; studio.start = performance.now();
    studio.phase = "recording"; studio.interrupted = false;
    studio.timer = setInterval(() => { $("clock").textContent = clock(performance.now()-studio.start); },200);
    update(); status(mode === "paper" || withoutVideo ? "Timer running. The instructor observes this attempt." : "Recording camera and microphone.");
    if (phase === "practice" && mode !== "paper") speak(prompt);
    if (phase === "practice" && mode === "paper") status("Timer running. The instructor uses the printed checklist and approved prompt.");
  } catch (error) { if (generation === studio.generation) cameraError(error); }
}
function stopClock() {
  clearInterval(studio.timer); stopVoice();
  studio.attempt.duration_ms = Math.max(0,Math.round(performance.now()-studio.start));
  $("clock").textContent = clock(studio.attempt.duration_ms);
}
function finish() {
  studio.phase = "stopped"; update();
  status(studio.attempt.mode === "paper" ? "Observation ended. Paper trials have no video." :
    studio.clip ? "Recording complete. Save the trainee’s declaration." :
    studio.observerOnly && studio.attempt.phase === "retest" ? "Observer-only retest ended. Confirm that it was timed without video." :
    (studio.gapReason || "Video evidence is missing or incomplete.") + " Confirm the gap before saving, or discard and repeat.");
}
function stopAttempt() {
  if (studio.phase !== "recording") return;
  stopClock();
  studio.phase = "stopping"; update();
  if (studio.recorder && studio.recorder.state !== "inactive") studio.recorder.stop();
  else if (!studio.recorder) { closeStream(); finish(); }
}

async function api(url,options) {
  const response = await fetch(url,options);
  if (!response.ok) {
    let detail;
    try { detail = (await response.json()).error; } catch {}
    throw new Error(detail || "Request failed (" + response.status + ").");
  }
  return response.json();
}
const json = (method,body) => ({method,headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});

// Retain the original ID, declarations and bytes until both server writes succeed.
let dbPromise;
function openQueue() {
  if (!dbPromise) dbPromise = new Promise((resolve,reject) => {
    const request = indexedDB.open("gig-training-outbox",1);
    request.onupgradeneeded = () => request.result.createObjectStore("attempts",{keyPath:"id"});
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return dbPromise;
}
async function queueOperation(method,arg) {
  const db = await openQueue();
  return new Promise((resolve,reject) => {
    const tx = db.transaction("attempts",method === "getAll" ? "readonly" : "readwrite");
    const store = tx.objectStore("attempts");
    const req = arg === undefined ? store[method]() : store[method](arg);
    tx.oncomplete = () => resolve(req.result);
    tx.onabort = tx.onerror = () => reject(tx.error || req.error);
  });
}
function drawQueue() {
  const list = $("pending-list"); list.replaceChildren();
  show("outbox",pending.size > 0);
  for (const entry of pending.values()) {
    const row = document.createElement("div"); row.className = "pending-row";
    const label = document.createElement("span"); label.textContent = entry.metadata.item_id + " · " + entry.metadata.participant;
    const btn = document.createElement("button"); btn.className="quiet";
    btn.disabled = uploading.has(entry.id); btn.textContent = btn.disabled ? "Saving…" : "Retry save";
    btn.onclick = () => sendEntry(entry);
    row.append(label,btn); list.append(row);
  }
}
async function sendEntry(entry) {
  if (uploading.has(entry.id)) return false;
  uploading.add(entry.id); drawQueue();
  try {
    await api("/api/attempts",json("POST",entry.metadata));
    if (entry.clip) await api("/api/attempts/"+entry.id+"/clip",{method:"PUT",headers:{"Content-Type":entry.clip.type},body:entry.clip});
    try { await queueOperation("delete",entry.id); } catch {}
    pending.delete(entry.id); notice("Attempt saved for " + entry.metadata.item_id + ".");
    if (entry.metadata.mode !== "paper" && entry.metadata.phase !== "retest") window.GIGSound?.cue("saved");
    if (!$("review-page").hidden) await loadReview();
    return true;
  } catch (error) {
    notice("Save incomplete for " + entry.metadata.item_id + ". " + error.message + " Use Retry save." + (entry.volatile ? " Keep this tab open until it succeeds." : ""));
    return false;
  } finally { uploading.delete(entry.id); drawQueue(); }
}
async function saveAttempt() {
  if (studio.phase !== "stopped") return;
  if (!$("declaration").value) { status("Choose the trainee’s declaration."); $("declaration").focus(); return; }
  if (studio.clip && studio.clip.size > maxClipBytes) {
    studio.clip=null; studio.gapReason="The recording exceeds 64 MiB."; finish(); return;
  }
  if (!studio.clip && studio.attempt.mode !== "paper" && !$("gap").checked) {
    status("Confirm that the video is missing before saving."); $("gap").focus(); return;
  }
  studio.phase="saving"; update();
  const metadata = {...studio.attempt,declaration:$("declaration").value};
  const entry = {id:metadata.id,metadata,clip:studio.clip};
  try { await queueOperation("put",entry); } catch { entry.volatile=true; }
  pending.set(entry.id,entry); drawQueue();
  await sendEntry(entry);
  reset(); $("confirmed").checked=false;
}

const modeLabels = {glasses:"Glasses",phone:"Phone",paper:"Paper"};
const phaseLabels = {practice:"Practice",retest:"Unaided retest"};
function metadataLine(a) { return [a.participant,modeLabels[a.mode],phaseLabels[a.phase]].join(" · "); }
function dateString(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});
}
function renderList() {
  const list = $("attempt-list");
  list.replaceChildren();
  const filter = $("filter").value.trim().toLowerCase();
  const matching = attempts.filter(a => a.item_id.toLowerCase().includes(filter));
  if (selectedId && !matching.some(a => a.id === selectedId)) chooseAttempt(null);
  if (!matching.length) {
    const message=document.createElement("p"); message.className="subtle";
    message.textContent=attempts.length ? "No items match this search." : "No saved attempts yet. Record a drill to start the log.";
    list.append(message); return;
  }
  for (const attempt of matching) {
    const button=document.createElement("button"); button.className="attempt-row";
    button.setAttribute("aria-pressed",String(attempt.id===selectedId));
    const name=document.createElement("strong"); name.textContent=attempt.item_id;
    const detail=document.createElement("small"); detail.textContent=metadataLine(attempt);
    const date=document.createElement("small"); date.textContent=dateString(attempt.created_at) + (attempt.assessment ? " · Assessed" : " · Awaiting assessment");
    button.append(name,detail,date);
    button.onclick=() => { chooseAttempt(attempt.id); renderList(); };
    list.append(button);
  }
}
function chooseAttempt(id) {
  selectedId=id;
  const a=attempts.find(entry=>entry.id===id);
  $("playback").pause();
  $("playback").removeAttribute("src"); $("playback").load();
  show("detail",!!a); show("empty-detail",!a);
  if (!a) return;
  $("detail-title").textContent=a.item_id;
  $("detail-meta").textContent=metadataLine(a)+" · "+dateString(a.created_at);
  $("detail-duration").textContent=clock(a.duration_ms);
  $("detail-report").textContent="Reported " + a.declaration + "." + (a.phase === "practice" ? "\nPractice prompt: "+a.prompt : "\nUnaided retest.");
  $("detail").querySelector("details").open=false;
  show("playback",a.has_clip); show("no-clip",!a.has_clip);
  $("no-clip").textContent=a.mode==="paper" || a.phase==="retest" ? "No video was saved. Use the instructor’s independent observation." : "Video evidence is unavailable for this attempt. A missing clip cannot establish whether the check was performed.";
  if (a.has_clip) $("playback").src="/api/attempts/"+a.id+"/clip";
  $("check").value=a.assessment?.check || "";
  $("condition").value=a.assessment?.condition || "";
  $("visibility").value=a.has_clip ? a.assessment?.visibility || "" : "no-video";
  $("visibility").disabled=!a.has_clip;
  $("visibility").querySelector('[value="no-video"]').disabled=a.has_clip;
  $("assessment-status").textContent="";
  $("save-assessment").disabled=false;
}
async function loadReview() {
  const generation=++fetchGeneration;
  $("refresh").disabled=true;
  try {
    const rows=await api("/api/attempts");
    if (generation!==fetchGeneration) return;
    attempts=rows; renderList();
    if (selectedId) chooseAttempt(selectedId);
  } catch(error) {
    if(generation===fetchGeneration) notice("Could not load the attempt log. "+error.message+" Use Refresh to retry.");
  } finally { if (generation===fetchGeneration) $("refresh").disabled=false; }
}
async function assess(event) {
  event.preventDefault();
  const id=selectedId;
  if (!id) return;
  const values={check:$("check").value,condition:$("condition").value,visibility:$("visibility").value};
  $("save-assessment").disabled=true;
  try {
    const row=await api("/api/attempts/"+id+"/assessment",json("PUT",values));
    const index=attempts.findIndex(a=>a.id===id);
    if (index!==-1) attempts[index]=row;
    if(selectedId===id) {
      $("assessment-status").textContent="Independent assessment saved.";
      window.GIGSound?.cue("saved");
    }
    renderList();
  } catch(error) { if(selectedId===id) $("assessment-status").textContent="Assessment not saved. "+error.message+" Try again."; }
  finally { if(selectedId===id) $("save-assessment").disabled=false; }
}
function switchPage(review) {
  if(review && studio.phase!=="idle") {
    notice("Finish or discard the current attempt before opening Review."); return;
  }
  const changed = review === $("review-page").hidden;
  const previouslyQuiet = window.GIGSound?.isQuiet();
  if (review) { closeStream(); update(); } else { $("playback").pause(); }
  show("record-page",!review); show("review-page",review);
  const active=review?"review-tab":"record-tab", inactive=review?"record-tab":"review-tab";
  $(active).setAttribute("aria-current","page"); $(inactive).removeAttribute("aria-current");
  window.GIGSound?.sync(["opening", "recording", "stopping"].includes(studio.phase));
  if(changed && !previouslyQuiet) window.GIGSound?.cue("nav");
  if(review) loadReview();
}
$("prompt").value=defaultPrompt;
$("setup").onsubmit=e=>e.preventDefault();
$("unit").oninput=()=>{ $("confirmed").checked=false; };
$("prompt").oninput=()=>{ $("approved").checked=false; };
document.querySelectorAll('input[name="mode"],input[name="phase"],#source').forEach(input=>input.onchange=()=>{
  if (studio.phase!=="idle") return;
  closeStream(); studio.allowGap=false; stopVoice(); status(""); update();
});
$("camera-device").onchange=() => {
  if (studio.phase !== "idle") return;
  if (studio.stream) { closeStream(); preview(); }
};
refreshCameras();
$("preview-btn").onclick=preview;
$("start").onclick=()=>startAttempt(false);
$("no-camera").onclick=()=>startAttempt(true);
$("stop").onclick=stopAttempt;
$("cancel").onclick=()=>{
  if (studio.phase==="opening" || window.confirm("Discard this unsaved attempt and its recording?")) reset();
};
$("save").onclick=saveAttempt;
$("record-tab").onclick=()=>switchPage(false);
$("review-tab").onclick=()=>switchPage(true);
$("refresh").onclick=loadReview;
$("filter").oninput=renderList;
$("assessment-form").onsubmit=assess;
$("playback").onerror=()=>{
  if (!$("playback").getAttribute("src")) return;
  show("no-clip",true);
  $("no-clip").textContent="This recording could not be played. Try reloading the log or using a browser that supports the recording format.";
};
window.addEventListener("beforeunload",event=>{
  if(studio.phase!=="idle" || [...pending.values()].some(e=>e.volatile)) {
    event.preventDefault(); event.returnValue="";
  }
});
window.addEventListener("pagehide",()=>{ stopVoice(); closeStream(); });
update();
queueOperation("getAll").then(entries=>{ for(const e of entries) pending.set(e.id,e); drawQueue(); }).catch(()=>{});
