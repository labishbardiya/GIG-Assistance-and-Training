/* Adapt Pi camera JPEGs to the same MediaRecorder path as browser cameras. */
window.GIGCSI = {
  async open() {
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    const stop = new AbortController();
    let audio;
    let output;
    let timer;
    const close = () => {
      if (stop.signal.aborted) return;
      stop.abort();
      clearTimeout(timer);
      audio?.getTracks().forEach(track => track.stop());
    };

    async function draw() {
      const request = new AbortController();
      const abort = () => request.abort();
      stop.signal.addEventListener("abort", abort, { once: true });
      const timeout = setTimeout(abort, 4000);
      try {
        const result = await fetch("http://127.0.0.1:8766/frame.jpg", {
          cache: "no-store", signal: request.signal,
        });
        if (!result.ok) throw new Error("CSI bridge could not capture a frame");
        const bitmap = await createImageBitmap(await result.blob());
        try {
          if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
            canvas.width = bitmap.width;
            canvas.height = bitmap.height;
          }
          context.drawImage(bitmap, 0, 0);
        } finally {
          bitmap.close();
        }
      } finally {
        clearTimeout(timeout);
        stop.signal.removeEventListener("abort", abort);
      }
    }

    try {
      await draw();
      audio = await navigator.mediaDevices.getUserMedia({ audio: true });
      output = canvas.captureStream(15);
      const video = output.getVideoTracks()[0];
      const stopVideo = video.stop.bind(video);
      video.stop = () => { close(); stopVideo(); };
      audio.getAudioTracks().forEach(track => output.addTrack(track));
      async function next() {
        if (stop.signal.aborted) return;
        try {
          await draw();
          if (!stop.signal.aborted) timer = setTimeout(next, 35);
        } catch {
          if (stop.signal.aborted) return;
          video.stop();
          video.dispatchEvent(new Event("ended"));
        }
      }
      timer = setTimeout(next, 0);
      return output;
    } catch (error) {
      close();
      output?.getTracks().forEach(track => track.stop());
      throw new Error("Pi ribbon camera unavailable. Start pi_camera.py on the Pi and allow microphone access. " + error.message);
    }
  },
};
