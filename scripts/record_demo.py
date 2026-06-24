"""Automated video demo recorder for the fshare POC.

Produces a narrated .mp4 showing the full pipeline:
  Home → Upload 3 docs live → Records → Data Model → LLM Activity

Usage:
  uv run scripts/record_demo.py          # auto-start server + record
  FSHARE_URL=http://localhost:8000 uv run scripts/record_demo.py  # reuse existing server

Prerequisites:
  uv run playwright install chromium     # one-time browser binary download
  brew install ffmpeg                    # needed for audio mux + webm→mp4 conversion
  uv run scripts/gen_samples.py         # if samples/ PDFs don't exist yet

Narration:
  Uses macOS `say` (built-in) for zero-config text-to-speech.
  Override the voice:  FSHARE_TTS_VOICE="Samantha" uv run scripts/record_demo.py
  Override the rate:   FSHARE_TTS_RATE=160 uv run scripts/record_demo.py
  Override audio lead: FSHARE_AUDIO_LEAD=0.8 uv run scripts/record_demo.py
  (Audio lead is the seconds between webm recording start and the first action in run_demo;
   increase if audio feels early, decrease if late.)

  For higher-quality voices: System Settings → Accessibility → Spoken Content → System Voice
  → Manage Voices → download a Premium or Enhanced voice, then set FSHARE_TTS_VOICE to its name.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

# ---------------------------------------------------------------------------
# Paths and config
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).parent.parent
SAMPLES   = REPO_ROOT / "samples"
DEMO_DIR  = REPO_ROOT / "demo"
AUDIO_DIR = DEMO_DIR / "audio"

DOCS_TO_UPLOAD = [
    SAMPLES / "w2_jane_smith_2024.pdf",
    SAMPLES / "form1099int_firstnational_2024.pdf",
    SAMPLES / "brokerage_vanguard_nov2024.pdf",
]

BASE_URL     = os.environ.get("FSHARE_URL", "http://localhost:8000")
PORT         = int(BASE_URL.split(":")[-1].split("/")[0])
CLIENT_ID    = "demo-client-001"
VIDEO_W, VIDEO_H = 1280, 800

WEBM_PATH = DEMO_DIR / "fshare-demo.webm"
MP4_PATH  = DEMO_DIR / "fshare-demo.mp4"

# ---------------------------------------------------------------------------
# TTS / narration config
# ---------------------------------------------------------------------------

TTS_VOICE = os.environ.get("FSHARE_TTS_VOICE", "Daniel (English (UK))")
TTS_RATE  = os.environ.get("FSHARE_TTS_RATE", "175")  # words per minute

# Seconds between webm recording start and the _T0 marker set at run_demo entry.
# The webm starts recording when the browser context opens; _T0 is set a few hundred
# milliseconds later inside run_demo. Tune up if audio feels early, down if late.
AUDIO_LEAD: float = float(os.environ.get("FSHARE_AUDIO_LEAD", "0.5"))

# Extra milliseconds the caption card stays visible after the voice clip ends.
CAPTION_PAD_MS = 400

# ---------------------------------------------------------------------------
# Narration script
# Each beat: id, caption (on-screen text), say (spoken text).
# dur (float) and clip (Path) are populated by generate_narration() at runtime.
# ---------------------------------------------------------------------------

NARRATION: list[dict] = [
    {
        "id":      "intro",
        "caption": "fshare — AI Document Extraction POC",
        "say":     "Welcome to fshare — a proof of concept that uses A.I. to classify financial "
                   "documents and extract structured data automatically, eliminating manual data entry.",
    },
    {
        "id":      "goto-upload",
        "caption": "Let's upload some financial documents →",
        "say":     "Let's start by uploading some financial documents.",
    },
    {
        "id":      "upload-intro",
        "caption": "Upload financial documents — W-2, 1099-INT, Brokerage Statement",
        "say":     "We'll upload three documents: a W-2, a 1099-INT, and a brokerage statement — "
                   "one for each section of the client's unified profile.",
    },
    {
        "id":      "click-upload",
        "caption": "3 documents queued — clicking Upload & Extract…",
        "say":     "All three files are queued. Clicking Upload sends each one to Claude "
                   "for classification and extraction.",
    },
    {
        "id":      "processing",
        "caption": "Claude is classifying and extracting each document…",
        "say":     "Claude is now running two A.P.I. calls per document: first it identifies the "
                   "document type, then it extracts every structured field using a schema enforced "
                   "at the A.P.I. level.",
    },
    {
        "id":      "results",
        "caption": "Documents classified, data extracted — ready for the advisor",
        "say":     "All three documents processed. Every field has been extracted automatically — "
                   "wages, account balances, holdings — ready for the advisor without anyone "
                   "retyping a thing.",
    },
    {
        "id":      "unified",
        "caption": "Unified client profile built from all 3 documents",
        "say":     "The extracted data is merged into a single unified client profile: "
                   "income from the W-2, tax data from the 1099, and asset details from the brokerage statement.",
    },
    {
        "id":      "records-intro",
        "caption": "One unified client record — Income, Tax, and Assets",
        "say":     "The Records page shows the complete unified profile — income, tax, and asset sections "
                   "built automatically from every document the client has submitted.",
    },
    {
        "id":      "doc-history",
        "caption": "Document History — per-document extraction records",
        "say":     "Document history shows each uploaded file alongside its extracted fields, "
                   "so an advisor can verify exactly what was captured from each source.",
    },
    {
        "id":      "show-doc",
        "caption": "Demo mode: view the original uploaded file inline",
        "say":     "In demo mode the original file can be previewed inline — "
                   "useful for verifying what Claude extracted from each source document.",
    },
    {
        "id":      "data-model",
        "caption": "Live data model — every field Claude extracts, typed and described",
        "say":     "The data model page shows every field the system can extract, with types and "
                   "descriptions — rendered live from the Pydantic models that enforce Claude's output.",
    },
    {
        "id":      "activity-intro",
        "caption": "Full transparency — every Claude call, prompt, schema, and response",
        "say":     "The L.L.M. Activity page gives complete transparency: the exact prompt sent to Claude, "
                   "the enforced JSON schema, the raw response, latency, and token counts.",
    },
    {
        "id":      "activity-detail",
        "caption": "6 LLM calls logged: Classify + Extract for each document",
        "say":     "Six calls total — a classify step and an extract step for each of the three documents, "
                   "all logged chronologically.",
    },
    {
        "id":      "outro",
        "caption": "fshare — from PDF to structured advisor data, automatically.",
        "say":     "That's fshare. Financial documents in, structured advisor-ready data out — "
                   "automatically, accurately, and at scale. No manual data entry.",
    },
]

_BEAT_MAP: dict[str, dict] = {b["id"]: b for b in NARRATION}

# ---------------------------------------------------------------------------
# Narration runtime state
# ---------------------------------------------------------------------------

_T0: float = 0.0                         # perf_counter() at start of run_demo
SEGMENTS: list[tuple[float, Path]] = []  # (video_offset_seconds, clip_path)
NARRATION_ENABLED: bool = False

# ---------------------------------------------------------------------------
# Synthetic cursor injected into every page via context.add_init_script()
# Playwright's recorded video never shows the real OS cursor; this synthetic
# cursor div tracks mouse events so clicks are visible in the recording.
# ---------------------------------------------------------------------------

_CURSOR_JS = """
(function() {
  if (document.getElementById('pw-cursor')) return;

  const dot = document.createElement('div');
  dot.id = 'pw-cursor';
  Object.assign(dot.style, {
    position:     'fixed',
    top:          '0',
    left:         '0',
    width:        '20px',
    height:       '20px',
    borderRadius: '50%',
    background:   'rgba(59,130,246,0.85)',
    border:       '2.5px solid #fff',
    boxShadow:    '0 2px 8px rgba(0,0,0,0.35)',
    pointerEvents:'none',
    zIndex:       '2147483647',
    transform:    'translate(-50%,-50%)',
    transition:   'transform 0.08s ease',
  });
  document.body.appendChild(dot);

  document.addEventListener('mousemove', e => {
    dot.style.left = e.clientX + 'px';
    dot.style.top  = e.clientY + 'px';
  });
  document.addEventListener('mousedown', () => {
    dot.style.transform = 'translate(-50%,-50%) scale(1.6)';
    dot.style.background = 'rgba(29,78,216,0.95)';
  });
  document.addEventListener('mouseup', () => {
    dot.style.transform = 'translate(-50%,-50%) scale(1)';
    dot.style.background = 'rgba(59,130,246,0.85)';
  });
})();
"""

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------

def check_samples() -> None:
    missing = [p for p in DOCS_TO_UPLOAD if not p.exists()]
    if missing:
        print("⚠  Missing sample PDFs:")
        for p in missing:
            print(f"   {p}")
        print("   Run:  uv run scripts/gen_samples.py")
        sys.exit(1)


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _wait_for_server(url: str, timeout: int = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError(f"Server at {url} did not become ready within {timeout}s")


# ---------------------------------------------------------------------------
# Narration: pre-generate audio clips
# ---------------------------------------------------------------------------

def _probe_duration(path: Path) -> float | None:
    """Return the duration in seconds of an audio file using ffprobe, or None on failure."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    result = subprocess.run(
        [
            ffprobe, "-v", "quiet",
            "-show_entries", "format=duration",
            "-of", "csv=p=0",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    try:
        return float(result.stdout.strip())
    except (ValueError, AttributeError):
        return None


def generate_narration() -> bool:
    """Pre-generate one AIFF clip per narration beat using macOS `say`.

    Returns True if narration is fully enabled, False if it should be skipped
    (say unavailable, ffprobe unavailable, or any clip fails to generate).
    """
    global NARRATION_ENABLED

    if not shutil.which("say"):
        print("ℹ  `say` not found — narration disabled (macOS only).")
        return False
    if not shutil.which("ffprobe"):
        print("ℹ  ffprobe not found — narration disabled (install ffmpeg: brew install ffmpeg).")
        return False

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    # Clear stale clips from previous runs
    for old in AUDIO_DIR.glob("*.aiff"):
        old.unlink()

    print(f"🎙  Generating {len(NARRATION)} narration clips (voice: {TTS_VOICE}, rate: {TTS_RATE} wpm)…")
    for i, beat in enumerate(NARRATION):
        clip = AUDIO_DIR / f"{i:02d}-{beat['id']}.aiff"
        result = subprocess.run(
            ["say", "-v", TTS_VOICE, "-r", TTS_RATE, "-o", str(clip), beat["say"]],
            capture_output=True, text=True,
        )
        if result.returncode != 0 or not clip.exists():
            print(f"   ⚠  Failed to generate clip for '{beat['id']}': {result.stderr.strip()}")
            return False
        dur = _probe_duration(clip)
        if dur is None:
            print(f"   ⚠  Could not probe duration of {clip.name}; disabling narration.")
            return False
        beat["clip"] = clip
        beat["dur"]  = dur
        print(f"   [{i+1:2d}/{len(NARRATION)}] {beat['id']:20s}  {dur:.1f}s")

    NARRATION_ENABLED = True
    print("   Narration ready.\n")
    return True


# ---------------------------------------------------------------------------
# Server lifecycle
# ---------------------------------------------------------------------------

def start_server() -> subprocess.Popen | None:
    """Start the FastAPI server as a subprocess. Return the process, or None if
    a server is already listening on the target port (caller-managed instance)."""
    if _port_in_use(PORT):
        print(f"ℹ  Server already running on port {PORT} — reusing it.")
        return None

    print(f"▶  Starting fshare server on port {PORT}…")
    proc = subprocess.Popen(
        ["uv", "run", "uvicorn", "app.main:app", f"--port={PORT}", "--host=127.0.0.1"],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_for_server(BASE_URL)
    print("   Server ready.")
    return proc


def stop_server(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    print("■  Server stopped.")


# ---------------------------------------------------------------------------
# Playwright helpers
# ---------------------------------------------------------------------------

async def move_and_click(page, selector: str, steps: int = 30) -> None:
    """Move the synthetic cursor smoothly to the element's center, then click."""
    el = page.locator(selector).first
    box = await el.bounding_box()
    if box is None:
        raise RuntimeError(f"Could not get bounding box for {selector!r}")
    cx = box["x"] + box["width"] / 2
    cy = box["y"] + box["height"] / 2
    await page.mouse.move(cx, cy, steps=steps)
    await asyncio.sleep(0.15)
    await page.mouse.click(cx, cy)


async def show_caption(page, text: str, hold_ms: int = 2200) -> None:
    """Overlay a caption card, hold it, then fade out."""
    await page.evaluate(f"""
    (function() {{
      const old = document.getElementById('pw-caption');
      if (old) old.remove();

      const cap = document.createElement('div');
      cap.id = 'pw-caption';
      Object.assign(cap.style, {{
        position:      'fixed',
        bottom:        '32px',
        left:          '50%',
        transform:     'translateX(-50%)',
        background:    'rgba(15,36,68,0.92)',
        color:         '#f0f6ff',
        fontFamily:    '-apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
        fontSize:      '18px',
        fontWeight:    '600',
        letterSpacing: '0.01em',
        padding:       '14px 32px',
        borderRadius:  '10px',
        boxShadow:     '0 4px 24px rgba(0,0,0,0.45)',
        zIndex:        '2147483646',
        pointerEvents: 'none',
        maxWidth:      '900px',
        textAlign:     'center',
        border:        '1px solid rgba(59,130,246,0.4)',
        transition:    'opacity 0.3s ease',
      }});
      cap.textContent = {repr(text)};
      document.body.appendChild(cap);
    }})();
    """)
    await asyncio.sleep(hold_ms / 1000)
    await page.evaluate("""
    (function() {
      const cap = document.getElementById('pw-caption');
      if (cap) { cap.style.opacity = '0'; setTimeout(() => cap.remove(), 300); }
    })();
    """)
    await asyncio.sleep(0.35)


async def narrate(page, beat_id: str, fallback_ms: int = 2200) -> None:
    """Show the caption for this beat and (if narration is enabled) record the video
    offset so the audio clip can be muxed in at the right position.

    The caption hold duration is driven by the voice clip length so both finish together.
    """
    global SEGMENTS
    beat = _BEAT_MAP[beat_id]

    if NARRATION_ENABLED and beat.get("dur") and beat.get("clip"):
        offset = time.perf_counter() - _T0 + AUDIO_LEAD
        SEGMENTS.append((offset, beat["clip"]))
        hold_ms = int(beat["dur"] * 1000) + CAPTION_PAD_MS
    else:
        hold_ms = fallback_ms

    await show_caption(page, beat["caption"], hold_ms=hold_ms)


async def smooth_scroll(page, target_y: int, duration_ms: int = 800) -> None:
    """Scroll the page smoothly to target_y."""
    await page.evaluate(f"window.scrollTo({{top: {target_y}, behavior: 'smooth'}})")
    await asyncio.sleep(duration_ms / 1000 + 0.1)


async def slow_fill(page, selector: str, text: str, delay: int = 60) -> None:
    """Click a field, clear it, and type with human-like delay."""
    await move_and_click(page, selector)
    await page.locator(selector).clear()
    await page.locator(selector).type(text, delay=delay)


# ---------------------------------------------------------------------------
# Clear DB before recording (off-camera)
# ---------------------------------------------------------------------------

def clear_db_sync() -> None:
    try:
        req = urllib.request.Request(
            f"{BASE_URL}/admin/clear",
            data=b"",
            method="POST",
        )
        urllib.request.urlopen(req, timeout=10)
        print("   DB cleared.")
    except Exception as e:
        print(f"   Warning: could not clear DB: {e}")


# ---------------------------------------------------------------------------
# Demo walkthrough
# ---------------------------------------------------------------------------

async def run_demo(page) -> None:
    global _T0, SEGMENTS
    context = page.context

    # Inject synthetic cursor on every navigation (context-level: survives page loads)
    await context.add_init_script(_CURSOR_JS)

    # Reset timing segments each run
    SEGMENTS = []
    # Mark _T0 as late as possible — right before the first browser action — so
    # offsets accurately track where each beat lands on the webm timeline.
    _T0 = time.perf_counter()

    # ------------------------------------------------------------------
    # 1. HOME PAGE
    # ------------------------------------------------------------------
    print("📍 Home page…")
    await page.goto(BASE_URL + "/")
    await page.wait_for_load_state("networkidle")

    await narrate(page, "intro")

    # Smooth-scroll the hero / pipeline diagram, then back up to click CTA
    await asyncio.sleep(0.4)
    await smooth_scroll(page, 350)
    await asyncio.sleep(0.6)
    await smooth_scroll(page, 0)
    await asyncio.sleep(0.4)

    await narrate(page, "goto-upload", fallback_ms=1600)
    await move_and_click(page, "a.hero-cta")
    await page.wait_for_url("**/upload**")
    await page.wait_for_load_state("networkidle")

    # ------------------------------------------------------------------
    # 2. UPLOAD PAGE
    # ------------------------------------------------------------------
    print("📍 Upload page — attaching 3 docs…")
    await narrate(page, "upload-intro", fallback_ms=2200)

    # Set files directly on the hidden input (reliable; queue renders via JS change listener)
    await page.locator("#file-input").set_input_files([str(p) for p in DOCS_TO_UPLOAD])
    await asyncio.sleep(1.0)  # let renderQueue() paint

    # Hover over the queue so it's legible on camera
    queue = page.locator("#file-queue")
    if await queue.is_visible():
        box = await queue.bounding_box()
        if box:
            await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + 20, steps=15)
    await asyncio.sleep(0.8)

    await narrate(page, "click-upload", fallback_ms=1400)
    await move_and_click(page, "#upload-btn")

    # Narrate the processing wait, then keep waiting (real Claude calls; generous timeout)
    print("   Waiting for Claude to classify + extract all 3 docs…")
    await narrate(page, "processing", fallback_ms=1000)
    await page.locator("#error-container .batch-msg").wait_for(state="visible", timeout=180_000)
    print("   All uploads complete.")

    # Confirm both cards are visible (fixed by index.html display:'block' fix)
    await page.locator("#result-card").wait_for(state="visible", timeout=10_000)
    await page.locator("#unified-card").wait_for(state="visible", timeout=20_000)
    await asyncio.sleep(0.6)

    await narrate(page, "results", fallback_ms=2500)

    # Scroll through extracted fields
    await smooth_scroll(page, 500)
    await asyncio.sleep(0.8)
    await smooth_scroll(page, 900)
    await asyncio.sleep(0.8)

    # Scroll to unified profile card
    box = await page.locator("#unified-card").bounding_box()
    if box:
        await smooth_scroll(page, int(box["y"]) - 80)
    await asyncio.sleep(1.0)
    await narrate(page, "unified", fallback_ms=2000)

    # ------------------------------------------------------------------
    # 3. RECORDS PAGE
    # ------------------------------------------------------------------
    print("📍 Records page…")
    await page.goto(f"{BASE_URL}/records?client_id={CLIENT_ID}")
    await page.wait_for_load_state("networkidle")
    await page.locator("#profile-card").wait_for(state="visible", timeout=15_000)

    await narrate(page, "records-intro", fallback_ms=2200)
    await asyncio.sleep(0.4)
    await smooth_scroll(page, 300)
    await asyncio.sleep(0.7)
    await smooth_scroll(page, 700)
    await asyncio.sleep(0.7)

    # Document history section
    history = page.locator("#history-card")
    if await history.is_visible():
        box = await history.bounding_box()
        if box:
            await smooth_scroll(page, int(box["y"]) - 60)
        await asyncio.sleep(0.6)
        await narrate(page, "doc-history", fallback_ms=1800)

        # "Show document" button (demo-mode retained file preview)
        show_btn = page.locator(".show-doc-btn").first
        if await show_btn.is_visible():
            await asyncio.sleep(0.5)
            await narrate(page, "show-doc", fallback_ms=1200)
            await move_and_click(page, ".show-doc-btn")
            await asyncio.sleep(1.5)

    # ------------------------------------------------------------------
    # 4. DATA MODEL PAGE
    # ------------------------------------------------------------------
    print("📍 Data Model page…")
    await page.goto(f"{BASE_URL}/data-model")
    await page.wait_for_load_state("networkidle")
    await page.locator(".doc-type-card").first.wait_for(state="visible", timeout=15_000)

    await narrate(page, "data-model", fallback_ms=2200)
    await asyncio.sleep(0.4)
    await smooth_scroll(page, 400)
    await asyncio.sleep(0.8)
    await smooth_scroll(page, 900)
    await asyncio.sleep(0.8)
    await smooth_scroll(page, 1400)
    await asyncio.sleep(0.6)

    # ------------------------------------------------------------------
    # 5. LLM ACTIVITY PAGE
    # ------------------------------------------------------------------
    print("📍 LLM Activity page…")
    await page.goto(f"{BASE_URL}/activity?client_id={CLIENT_ID}")
    await page.wait_for_load_state("networkidle")
    await page.locator(".activity-card").first.wait_for(state="visible", timeout=15_000)

    await narrate(page, "activity-intro", fallback_ms=2400)
    await asyncio.sleep(0.5)
    await smooth_scroll(page, 400)
    await asyncio.sleep(0.8)
    await smooth_scroll(page, 900)
    await asyncio.sleep(0.8)
    await smooth_scroll(page, 1500)
    await asyncio.sleep(1.0)

    await narrate(page, "activity-detail", fallback_ms=2200)
    await smooth_scroll(page, 2200)
    await asyncio.sleep(1.0)

    # ------------------------------------------------------------------
    # END CARD
    # ------------------------------------------------------------------
    await narrate(page, "outro", fallback_ms=3500)
    await asyncio.sleep(0.5)

    print("✅ Demo walkthrough complete.")


# ---------------------------------------------------------------------------
# ffmpeg: convert webm → mp4 with muxed narration
# ---------------------------------------------------------------------------

def mux_with_narration(webm: Path, mp4: Path, segments: list[tuple[float, Path]]) -> None:
    """Mux the narration clips onto the video timeline and encode to mp4.

    Each segment is (video_offset_seconds, clip_path). Clips are delayed to their
    recorded offset using adelay, then mixed with amix.

    Falls back to a silent mp4 if ffmpeg is unavailable or segments is empty.
    """
    if not shutil.which("ffmpeg"):
        print("ℹ  ffmpeg not found — skipping conversion. Install with: brew install ffmpeg")
        return

    if not segments:
        # No narration: plain silent conversion
        _convert_silent(webm, mp4)
        return

    print(f"🎬 Muxing {len(segments)} narration clips onto video timeline…")

    cmd = ["ffmpeg", "-y", "-i", str(webm)]
    for _, clip in segments:
        cmd += ["-i", str(clip)]

    # Build the filtergraph: delay each clip to its video offset, then mix all
    n = len(segments)
    delay_filters = []
    for i, (offset_sec, _) in enumerate(segments):
        ms = int(offset_sec * 1000)
        delay_filters.append(f"[{i + 1}:a]adelay={ms}|{ms}[a{i + 1}]")

    mix_inputs = "".join(f"[a{i + 1}]" for i in range(n))
    mix_filter = (
        f"{mix_inputs}amix=inputs={n}:normalize=0:dropout_transition=0[aout]"
    )
    filtergraph = ";".join(delay_filters + [mix_filter])

    cmd += [
        "-filter_complex", filtergraph,
        "-map", "0:v",
        "-map", "[aout]",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-movflags", "+faststart",
        str(mp4),
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"⚠  ffmpeg mux failed — falling back to silent mp4.\n{result.stderr[-2000:]}")
        _convert_silent(webm, mp4)
    else:
        print(f"   mp4 with narration: {mp4}")


def _convert_silent(webm: Path, mp4: Path) -> None:
    """Convert webm → mp4 without audio."""
    if not shutil.which("ffmpeg"):
        return
    print(f"🎬 Converting {webm.name} → {mp4.name} (silent)…")
    result = subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(webm),
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(mp4),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"⚠  ffmpeg failed:\n{result.stderr}")
    else:
        print(f"   mp4 written (silent): {mp4}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    check_samples()
    DEMO_DIR.mkdir(exist_ok=True)

    # Generate narration clips before recording (so we know their durations for pacing)
    generate_narration()  # sets NARRATION_ENABLED; safe to call even if say is absent

    server_proc = start_server()
    try:
        print("🗑  Clearing database…")
        clear_db_sync()

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(
                record_video_dir=str(DEMO_DIR),
                record_video_size={"width": VIDEO_W, "height": VIDEO_H},
                viewport={"width": VIDEO_W, "height": VIDEO_H},
            )
            page = await context.new_page()

            await run_demo(page)

            # Close context to flush video to disk before renaming
            raw_video = page.video
            await context.close()
            await browser.close()

            if raw_video:
                raw_path = Path(await raw_video.path())
                if raw_path.exists():
                    raw_path.rename(WEBM_PATH)
                    print(f"\n📹 webm: {WEBM_PATH}")
                    mux_with_narration(WEBM_PATH, MP4_PATH, SEGMENTS)
                    if MP4_PATH.exists():
                        print(f"📹 mp4:  {MP4_PATH}")
                else:
                    print(f"⚠  Expected video file not found at {raw_path}")

    finally:
        stop_server(server_proc)


if __name__ == "__main__":
    asyncio.run(main())
