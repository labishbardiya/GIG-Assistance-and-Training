# GIG Assistance and Training Glasses

GIG is a supervised responder-training prototype. This repository contains the local capture-and-review software and the original mechanical design files.

## Working prototype

The training bench links a confirmed equipment ID, a trainee’s declaration and a short recording to an independent instructor assessment. Practice can use an approved spoken prompt. The later retest runs without prompts. A keyboard confirms the item ID on this build.

### Start the bench

Use Python 3.9 or newer and a recent Chromium browser. From the repository root, run:

```sh
python3 app.py
```

Open **http://127.0.0.1:8765** on the computer running the app. Allow microphone and camera access for video trials. A USB webcam works through the browser. The default spoken practice prompt is bundled and works offline; an instructor can read an edited prompt aloud if a local speech voice is unavailable.

The console shows the live camera dimensions, microphone level when available, and elapsed time. **Sound on/off** controls the interface clicks and saves the setting on this device. The spoken practice prompt and video playback have separate audio. The console suppresses interface sounds while recording and during unaided retests.

For a ribbon camera, use Raspberry Pi OS with a desktop. On the Pi, in a second terminal:

```sh
sudo apt install python3-picamera2
/usr/bin/python3 pi_camera.py
```

Select **Pi ribbon camera** in the browser and use the Pi’s microphone and speakers. The bridge exposes 640 × 480 JPEG frames on local port 8766. The browser adds the microphone track and records the clip. Measure the actual recording frame rate on your Pi. The capture target is not a measured rate. Keep the Pi on the bench with tethered power for the first test.

### Run a practice and an unaided retest

1. Label a training item, enter its ID and a participant alias, and confirm the label.
2. Choose the equipment arrangement you actually use. For practice, have the instructor approve the prompt. Preview the equipment and the trainee’s hands before recording. For a paper baseline, the observer times the exercise and the trainee uses the physical card.
3. Start the attempt, perform the supervised check, and stop the timer when the trainee gives their declaration. Save **ready**, **hold**, or **uncertain** as reported. If an item has a fault, physically tag and isolate it. A declaration in this app does not release equipment.
4. In **Review**, select the item and replay its clip. The instructor scores the observed check, the physical condition established independently, and whether the action is visible. Record **unknown** when the check cannot be established. Missing footage alone does not prove a missed action.
5. For a later **unaided retest**, retain the participant alias and original training arm. Remove the practice aid and have an observer time and score the repeat using the same rubric. Keep the scorer unaware of training assignment when feasible. Report incomplete and unknown records alongside completed checks.
6. **Export CSV** in Review. Run `python3 summarize.py path/to/gig-results.csv` to summarize recorded attempts by arm and phase. Multiple attempts from one person do not represent independent people.

For a mounted-phone comparison, run the same browser workflow on the actual phone. One option for an Android phone is USB debugging and `adb reverse tcp:8765 tcp:8765` from the computer serving GIG, then open **http://127.0.0.1:8765** in Chrome on that phone. Choose its rear camera and use the same approved prompts and review as the glasses group. Disable USB debugging when finished. The **Phone** control labels the trial; it cannot change the physical recording device.

### Verify the build

```sh
python3 -m unittest discover -s tests -v
```

These tests use disposable synthetic records and media. They test storage and playback behavior. The team must separately verify actual Pi capture and measure learning on supervised training equipment.

To repeat the browser and recording checks, install Google Chrome, FFmpeg (including ffprobe) and [uv](https://docs.astral.sh/uv/), then run:

```sh
uv run --with playwright python tools/verify_recordings.py
```

The check starts a private instance on a free local port, exercises the browser-camera and CSI recording paths with synthetic inputs, decodes each clip’s audio and video, then interrupts an upload and checks the saved recording after a reload and retry. It uses a temporary directory and leaves your drill records alone.

For the physical bench measurement, record a timed run with the actual Pi, item and camera. Measure that specific saved clip:

```sh
python3 tools/measure_clip.py data/clips/YOUR_RECORDING.webm
```

Replace the path with the real file. Report the frame count, first-to-last frame interval, average recorded frames per second and longest frame gap alongside the run date and camera placement. This measures the encoded video timeline. A frozen camera can deliver repeated images, so review the clip for visible motion before reporting it as a successful physical trial.

The app stores SQLite records and clips in the ignored `data/` directory; use `--data-dir` to select another location. Local recordings stay on the host. Use aliases and keep identifiable drill footage out of Git. Exported CSV contains the observations; the recording files stay in `data/clips/`. Back up the data directory with the service stopped. This prototype is intended for supervised practice on training equipment. The camera cannot verify pressure or certify an item as fit for service.

## Stage 3 working software

For the Vishwakarma Awards entry **VK26-AU-HCI-0032**, open the [equipment-readiness console and setup instructions](https://github.com/labishbardiya/GIG-Assistance-and-Training/tree/prototype/readiness-drill#start-the-bench). This browser-based application runs on a local computer. A trainee confirms an item ID, carries out a supervised check and records a declaration. The instructor can replay the linked attempt and score what was visible. The branch includes the [verification procedure](https://github.com/labishbardiya/GIG-Assistance-and-Training/tree/prototype/readiness-drill#verify-the-build).

The [Hey GIG glasses platform](https://github.com/labishbardiya/gig) provides separate camera and Android companion tools. The [Android release and checksum](https://github.com/labishbardiya/gig/releases/tag/v0.6.6) are public. Using its live feeds requires pairing the companion with a running Hey GIG backend.

## Files

- [`cad/gig/GIG_parametric_temple_module.scad`](cad/gig/GIG_parametric_temple_module.scad): original parametric clip-on module draft; generic dimensions only.
- [`third_party/meyelens/frame.3mf`](third_party/meyelens/frame.3mf) and [`frame_stls.zip`](third_party/meyelens/frame_stls.zip): unchanged open-hardware reference geometry for an eye-tracking frame.
- [`docs/build-plan.md`](docs/build-plan.md): proposed adaptation, parts to select, and checks before fabrication.

**Status:** No combined GIG CAD assembly, printed fit test, FEA, working glasses, or user-study result is claimed here. The reference frame and original module have not been checked for mutual fit.

The third-party files are from [MEYELens](https://github.com/raffaelemazziotti/MEYElens) at commit `e2a981c0b1212c12837837c4813c33fd0b3173b8`, under CERN-OHL-P-2.0. The license and source notice are in `third_party/meyelens/`. Their software is GPL-3.0 and has **not** been imported into this repository. The original GIG OpenSCAD draft is separate.

## Presentation

The [Final Stage 2 presentation](presentation/GIG_Stage2_VK26-AU-HCI-0032_Final.pptx) and its four illustrative concept images are included for team review. The concept images are AI-generated and do not show a built device or field test.
