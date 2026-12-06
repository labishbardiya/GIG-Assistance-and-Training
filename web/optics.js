/* The aperture is a standby graphic. A live camera frame always takes its place. */
(() => {
  const canvas = document.getElementById("optic");
  const field = document.getElementById("viewport");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const styles = getComputedStyle(document.documentElement);
  const color = name => styles.getPropertyValue(name).trim();
  const cyan = color("--phosphor"), blue = color("--rim"), amber = color("--amber");
  const deep = color("--glass"), ice = color("--ice");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const radians = deg => deg * Math.PI / 180;
  let frame = 0, opticalPhase = 0;

  function paint(angle = opticalPhase) {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return;
    const dpr = Math.min(devicePixelRatio || 1, 2);
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const scale = Math.min((width - 38) / 425, (height - 48) / 320);
    ctx.translate(width / 2, height / 2 - 13);
    ctx.scale(scale, scale);
    const arc = (r, start, end, ink, weight = 1, opacity = 1) => {
      ctx.globalAlpha = opacity; ctx.strokeStyle = ink; ctx.lineWidth = weight;
      ctx.beginPath(); ctx.arc(0, 0, r, radians(start), radians(end)); ctx.stroke();
    };
    function line(x1, y1, x2, y2, ink, opacity, thickness = 1) {
      ctx.globalAlpha = opacity; ctx.lineWidth = thickness; ctx.strokeStyle = ink;
      ctx.beginPath(); ctx.moveTo(x1,y1); ctx.lineTo(x2,y2); ctx.stroke();
    }
    const illumination = ctx.createRadialGradient(0,0,37,0,0,149);
    illumination.addColorStop(0, deep); illumination.addColorStop(.57,blue); illumination.addColorStop(1, deep);
    ctx.globalAlpha = .20; ctx.fillStyle = illumination; ctx.beginPath(); ctx.arc(0,0,149,0,Math.PI*2); ctx.fill();
    for (const side of [-1,1]) {
      for (let i=0; i<11; i++) {
        const x = side * (145 + i*5);
        line(x,-(i%5===0?5:2),x,(i%5===0?5:2),cyan,.35);
      }
      line(side*141,0,side*218,0,blue,.38);
    }
    arc(130,0,360,blue,1,.4);
    for (let i=0;i<96;i++) {
      const a=radians(i*360/96), r=i%8===0?119:i%2===0?124:126.5;
      line(r*Math.cos(a),r*Math.sin(a),129*Math.cos(a),129*Math.sin(a),i%8===0?ice:blue,i%8===0?.85:.62);
    }
    ctx.save();ctx.rotate(radians(angle));
    for (const [start,end] of [[-84,-12],[8,47],[70,112],[133,201],[217,251]]) {
      arc(114,start,end,cyan,2,.83);
      arc(109,start+2,end-3,blue,5,.50);
    }
    for (let i=0;i<5;i++) arc(114,51+i*3,52.8+i*3,amber,3,.95);
    ctx.restore();
    arc(99,0,360,blue,1,.8);
    for(let i=0;i<54;i++) arc(94,i*360/54,i*360/54+4.2,i<8?ice:cyan,4,i<8?.85:.44);
    arc(83,0,360,cyan,1,.8);
    arc(79,32,214,cyan,2,.72); arc(76,220,360,blue,1,.8);
    ctx.save();
    ctx.rotate(radians(-angle*.7));
    for(let i=0;i<7;i++){
      ctx.save();ctx.rotate(i*2*Math.PI/7);
      ctx.beginPath();ctx.moveTo(69,-8);ctx.quadraticCurveTo(66,31,32,50);
      ctx.lineTo(16,33);ctx.quadraticCurveTo(44,20,49,-13);ctx.closePath();
      ctx.fillStyle=blue;ctx.globalAlpha=.17;ctx.fill();
      ctx.globalAlpha=.75;ctx.strokeStyle=cyan;ctx.lineWidth=.85;ctx.stroke();ctx.restore();
    }
    ctx.restore();
    arc(32,0,360,blue,1,.9);arc(25,0,360,cyan,1,.65);
    for(let i=0;i<4;i++){
      ctx.save();ctx.rotate(i*Math.PI/2);line(11,0,20,0,ice,.89);ctx.restore();
    }
    ctx.globalAlpha=.95;ctx.fillStyle=amber;ctx.beginPath();ctx.arc(0,0,2.5,0,2*Math.PI);ctx.fill();
    ctx.globalAlpha=1;
  }
  function engage() {
    cancelAnimationFrame(frame);
    if (reduced.matches || document.getElementById("standby").hidden) { paint(); return; }
    const begin=performance.now(), initial=opticalPhase;
    const step=now=>{
      const t=Math.min((now-begin)/540,1);
      opticalPhase=initial+10*(1-Math.pow(1-t,3));paint(opticalPhase);
      if(t<1)frame=requestAnimationFrame(step);
    };
    frame=requestAnimationFrame(step);
  }
  new ResizeObserver(()=>paint()).observe(field);
  document.getElementById("record-tab").addEventListener("click",engage);
  document.getElementById("confirmed").addEventListener("change",engage);
  document.getElementById("source").addEventListener("change",engage);
  paint();
})();

// Read actual preview dimensions and microphone samples. The analyser has no
// output connection and is torn down as soon as the capture stream changes.
(() => {
  const preview = document.getElementById("preview");
  const hud = document.getElementById("live-instruments");
  const level = document.getElementById("mic-level");
  const group = document.getElementById("level-group");
  let activeStream = null;
  let audio = null, interval = null;
  function release() {
    clearInterval(interval);
    if (audio) audio.close().catch(() => {});
    audio = null;
    group.hidden = true;
  }
  function refresh() {
    const stream = preview.hidden ? null : preview.srcObject;
    hud.hidden = !stream || !preview.videoWidth;
    if (stream && !hud.hidden) {
      const recording = !document.getElementById("stop").hidden;
      hud.dataset.recording = String(recording);
      document.getElementById("feed-state").textContent = recording ? "Recording" : "Preview";
      document.getElementById("feed-format").textContent = preview.videoWidth + " × " + preview.videoHeight;
    }
    if (activeStream === stream) return;
    release(); activeStream = stream;
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!stream?.getAudioTracks().length || !Context) return;
    try {
      audio = new Context();
      const analyser = audio.createAnalyser();
      analyser.fftSize = 256;
      audio.createMediaStreamSource(stream).connect(analyser);
      const samples = new Uint8Array(analyser.fftSize);
      interval = setInterval(() => {
        group.hidden = audio?.state !== "running";
        if (group.hidden) return;
        analyser.getByteTimeDomainData(samples);
        let squared = 0;
        for (const value of samples) squared += ((value - 128) / 128) ** 2;
        level.value = Math.sqrt(squared / samples.length);
      }, 160);
      audio.resume().catch(() => {});
    } catch { release(); }
  }
  const obs = new MutationObserver(refresh);
  for (const node of [preview, document.getElementById("stop")]) {
    obs.observe(node, { attributes:true, attributeFilter:["hidden"] });
  }
  for(const event of ["loadedmetadata","resize","emptied"]) preview.addEventListener(event,refresh);
  window.addEventListener("pagehide",release);
})();
