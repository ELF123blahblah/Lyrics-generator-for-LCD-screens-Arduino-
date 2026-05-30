"""
LCD Lyric Generator
-------------------
Opens a GUI in your web browser — no extra packages needed.
Run with:  python3 lcd_lyric_generator.py
Then open:  http://localhost:7373

Overflow screen timing: each screen's display time is proportional
to its character count relative to the total chars in that lyric line.

Serial commands: START / PAUSE / RESUME / STOP
Wiring: RS=2, E=3, D4=4, D5=5, D6=6, D7=7
All lyric strings use PROGMEM so RAM stays within Uno/Nano limits.
"""

import re
import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

# ─── LRC PARSER ──────────────────────────────────────────────────────────────

def parse_lrc(lrc_text: str) -> list:
    pattern = re.compile(r'\[(\d{1,2}):(\d{2})[.:](\d{1,3})\](.*)')
    entries = []
    for raw_line in lrc_text.splitlines():
        for m in pattern.finditer(raw_line.strip()):
            ms = (int(m.group(1)) * 60 + int(m.group(2))) * 1000 \
                 + int(m.group(3).ljust(3, '0')[:3])
            lyric = m.group(4).strip()
            entries.append((ms, lyric))
    entries.sort(key=lambda x: x[0])
    return entries


# ─── LCD LINE WRAPPER ─────────────────────────────────────────────────────────

def wrap_to_lcd(line: str, cols: int, rows: int) -> list:
    """
    Returns list of screens; each screen = list of `rows` strings.
    Words are never split. Overflow becomes additional screens.
    """
    words = line.split()
    if not words:
        return [[""] * rows]

    screens, current_rows, current_row = [], [], ""

    for word in words:
        while len(word) > cols:
            if len(current_rows) == rows:
                screens.append(current_rows); current_rows = []
            current_rows.append(word[:cols])
            word = word[cols:]
            current_row = ""
        if not word:
            continue
        candidate = (current_row + " " + word).strip() if current_row else word
        if len(candidate) <= cols:
            current_row = candidate
        else:
            if current_row:
                current_rows.append(current_row); current_row = ""
            if len(current_rows) == rows:
                screens.append(current_rows); current_rows = []
            current_row = word

    if current_row:
        current_rows.append(current_row)
    if current_rows:
        screens.append(current_rows)

    result = []
    for s in screens:
        while len(s) < rows: s.append("")
        result.append(s[:rows])
    return result


def screen_char_count(screen: list) -> int:
    """Total non-space characters across all rows of a screen."""
    return sum(len(row.replace(" ", "")) for row in screen)


# ─── ARDUINO GENERATOR ───────────────────────────────────────────────────────

MIN_SCREEN_MS = 300   # never show a screen for less than this

def esc(s: str) -> str:
    return s.replace('\\', '\\\\').replace('"', '\\"')

def generate_arduino(youtube_url: str, entries: list, cols: int, rows: int) -> str:
    """
    Builds a flat event list with proportional timing.

    For each lyric line:
      - total_window  = time until the next lyric cue
      - total_chars   = sum of chars across all screens of this line
      - each screen's display time = (its_chars / total_chars) * total_window
        capped to a minimum of MIN_SCREEN_MS
    """
    events = []  # list of (timestamp_ms, screen_rows_list)

    for i, (ms, lyric) in enumerate(entries):
        screens = wrap_to_lcd(lyric, cols, rows)
        next_ms = entries[i + 1][0] if i + 1 < len(entries) else ms + 5000
        total_window = next_ms - ms

        if len(screens) == 1:
            # No overflow — simple case
            events.append((ms, screens[0]))
        else:
            # Proportional timing based on character count
            char_counts = [max(1, screen_char_count(s)) for s in screens]
            total_chars = sum(char_counts)

            t = ms
            for j, (screen, chars) in enumerate(zip(screens, char_counts)):
                events.append((t, screen))
                proportion = chars / total_chars
                duration = max(MIN_SCREEN_MS, int(total_window * proportion))
                t += duration

    count = len(events)

    # PROGMEM string declarations
    progmem_lines = []
    for i, (t, screen) in enumerate(events):
        for r, row_text in enumerate(screen):
            progmem_lines.append(
                f'const char c{i}_r{r}[] PROGMEM = "{esc(row_text)}";'
            )
    progmem_block = '\n'.join(progmem_lines)

    # One pointer array per row
    row_arrays = ""
    for r in range(rows):
        ptrs = ', '.join(f'c{i}_r{r}' for i in range(count))
        row_arrays += f'const char* const row{r}[{count}] PROGMEM = {{ {ptrs} }};\n'

    ts_list = ', '.join(str(e[0]) for e in events)

    # showCue body — reads each row from flash
    show_cue_body = ""
    for r in range(rows):
        show_cue_body += (
            f'  strcpy_P(buf, (PGM_P)pgm_read_ptr(&row{r}[i]));\n'
            f'  lcd.setCursor(0, {r}); lcd.print(buf);\n'
        )

    return f"""\
/*
 * LCD Lyric Display — generated by LCD Lyric Generator
 * Song: {youtube_url}
 *
 * LCD size: {cols} cols x {rows} rows
 * Wiring:   RS=2  E=3  D4=4  D5=5  D6=6  D7=7
 *
 * Serial commands (9600 baud):
 *   START  — begin playback
 *   PAUSE  — freeze lyrics on screen
 *   RESUME — continue from where you paused
 *   STOP   — stop and clear display
 *
 * Overflow screen timing is proportional to character count:
 *   display_time = (screen_chars / total_line_chars) * time_until_next_cue
 *
 * All strings stored in PROGMEM (flash) to keep RAM usage low.
 */

#include <LiquidCrystal.h>
#include <avr/pgmspace.h>

// ── LCD configuration ─────────────────────────────────────────────
#define LCD_COLS {cols}
#define LCD_ROWS {rows}

//                RS  E  D4  D5  D6  D7
LiquidCrystal lcd( 2, 3,  4,  5,  6,  7);

// ── Lyric strings in flash ────────────────────────────────────────
{progmem_block}

const int NUM_CUES = {count};

const unsigned long timestamps[{count}] PROGMEM = {{ {ts_list} }};

{row_arrays}

// ── Runtime state ─────────────────────────────────────────────────
enum State {{ IDLE, PLAYING, PAUSED }};
State         state    = IDLE;
unsigned long startMs  = 0;
unsigned long pausedAt = 0;
int           nextIdx  = 0;
char          buf[LCD_COLS + 1];

// ── Helpers ───────────────────────────────────────────────────────
unsigned long getTS(int i) {{
  return pgm_read_dword(&timestamps[i]);
}}

void showCue(int i) {{
  lcd.clear();
{show_cue_body}}}

void showStatus(const __FlashStringHelper* line1,
                const __FlashStringHelper* line2 = nullptr) {{
  lcd.clear();
  lcd.setCursor(0, 0); lcd.print(line1);
  if (line2 && LCD_ROWS > 1) {{ lcd.setCursor(0, 1); lcd.print(line2); }}
}}

// ── Setup ─────────────────────────────────────────────────────────
void setup() {{
  Serial.begin(9600);
  lcd.begin(LCD_COLS, LCD_ROWS);
  showStatus(F("Send START"), F("via Serial..."));
  Serial.println(F("Commands: START / PAUSE / RESUME / STOP"));
}}

// ── Loop ──────────────────────────────────────────────────────────
void loop() {{
  if (Serial.available()) {{
    String cmd = Serial.readStringUntil('\\n');
    cmd.trim();

    if (cmd.equalsIgnoreCase("START")) {{
      state   = PLAYING;
      startMs = millis();
      nextIdx = 0;
      lcd.clear();
      Serial.println(F("Playing. Start your song now!"));
    }}
    else if (cmd.equalsIgnoreCase("PAUSE") && state == PLAYING) {{
      pausedAt = millis() - startMs;
      state    = PAUSED;
      showStatus(F("** PAUSED **"), F("Send RESUME"));
      Serial.println(F("Paused."));
    }}
    else if (cmd.equalsIgnoreCase("RESUME") && state == PAUSED) {{
      startMs = millis() - pausedAt;
      state   = PLAYING;
      Serial.println(F("Resumed."));
    }}
    else if (cmd.equalsIgnoreCase("STOP")) {{
      state   = IDLE;
      nextIdx = 0;
      showStatus(F("Stopped."), F("Send START"));
      Serial.println(F("Stopped."));
    }}
  }}

  if (state == PLAYING) {{
    unsigned long elapsed = millis() - startMs;
    while (nextIdx < NUM_CUES && elapsed >= getTS(nextIdx)) {{
      showCue(nextIdx);
      nextIdx++;
    }}
  }}
}}
"""


# ─── HTML UI ─────────────────────────────────────────────────────────────────

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>LCD Lyric Generator</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: system-ui, sans-serif; background: #0f0f1a; color: #e0e0e0; }
  header { background: #1a1a2e; padding: 18px 24px; display: flex; align-items: center; gap: 12px; }
  header h1 { font-size: 1.3rem; font-weight: 700; color: #fff; }
  main { max-width: 860px; margin: 32px auto; padding: 0 20px; display: flex; flex-direction: column; gap: 20px; }
  label { display: block; font-size: .82rem; color: #aaa; margin-bottom: 5px; text-transform: uppercase; letter-spacing: .05em; }
  input[type=text], input[type=number], textarea {
    width: 100%; padding: 10px 12px; background: #1e1e30; border: 1px solid #333;
    border-radius: 6px; color: #e0e0e0; font-size: .95rem; outline: none; transition: border .2s;
  }
  input[type=text]:focus, input[type=number]:focus, textarea:focus { border-color: #7c6fff; }
  textarea { font-family: 'Courier New', monospace; font-size: .85rem; resize: vertical; }
  .row { display: flex; gap: 12px; align-items: flex-start; }
  .row input { flex: 1; }
  .half { display: flex; gap: 12px; }
  .half > div { flex: 1; }
  .file-btn {
    padding: 10px 16px; background: #2a2a40; border: 1px solid #444;
    border-radius: 6px; color: #ccc; cursor: pointer; font-size: .9rem;
    white-space: nowrap; transition: background .2s;
  }
  .file-btn:hover { background: #3a3a55; }
  .lcd-config {
    background: #1a1a2e; border: 2px solid #7c6fff44; border-radius: 8px; padding: 16px 18px;
  }
  .lcd-config h3 { font-size: .82rem; color: #7c6fff; text-transform: uppercase; letter-spacing: .05em; margin-bottom: 12px; }
  .lcd-config input[type=number] { width: 100px; }
  .lcd-hint { font-size: .78rem; color: #555; margin-top: 6px; }
  .actions { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  button {
    padding: 10px 22px; border: none; border-radius: 6px; cursor: pointer;
    font-size: .95rem; font-weight: 600; transition: opacity .2s;
  }
  button:hover { opacity: .85; }
  #btn-preview  { background: #7c6fff; color: #fff; }
  #btn-download { background: #2ecc71; color: #111; }
  #btn-download:disabled { background: #444; color: #888; cursor: not-allowed; opacity: 1; }
  #status { font-size: .9rem; }
  .ok  { color: #2ecc71; }
  .err { color: #e74c3c; }
  .lcd-wrap { background: #1e1e30; border: 1px solid #333; border-radius: 8px; padding: 16px; }
  .lcd-label { font-size: .78rem; color: #777; margin-bottom: 10px; text-transform: uppercase; letter-spacing: .05em; }
  .lcd-group { display: flex; flex-wrap: wrap; gap: 8px; align-items: flex-end; margin-bottom: 18px; }
  .lcd-group-label { font-size: .7rem; color: #555; width: 100%; }
  .lcd-screen-wrap { display: flex; flex-direction: column; align-items: center; gap: 4px; }
  .lcd-screen {
    display: inline-block; background: #4a7c2f; border: 3px solid #2a4a1a;
    border-radius: 4px; padding: 10px 14px; font-family: 'Courier New', monospace;
    font-size: 1.05rem; color: #c8ff80; line-height: 1.7; letter-spacing: .12em;
    box-shadow: 0 0 12px #3a6a2088;
  }
  .lcd-timing { font-size: .7rem; color: #7c6fff; }
  .lcd-arrow { color: #555; font-size: 1.2rem; align-self: center; }
  .lcd-overflow-note { font-size: .72rem; color: #7c6fff; margin-top: 4px; width: 100%; }
  .sketch-wrap { background: #111; border: 1px solid #333; border-radius: 8px; overflow: hidden; }
  .sketch-header { background: #1a1a1a; padding: 8px 14px; font-size: .8rem; color: #888; border-bottom: 1px solid #222; }
  #sketch-out { width: 100%; padding: 14px; background: transparent; border: none;
    color: #b0ffb0; font-family: 'Courier New', monospace; font-size: .8rem;
    resize: vertical; outline: none; min-height: 280px; }
  .cmds { background: #1e1e30; border: 1px solid #333; border-radius: 8px; padding: 14px 18px; }
  .cmds h3 { font-size: .82rem; color: #aaa; text-transform: uppercase; letter-spacing: .05em; margin-bottom: 10px; }
  .cmd-row { display: flex; gap: 10px; flex-wrap: wrap; }
  .cmd { background: #2a2a40; border: 1px solid #444; border-radius: 5px;
         padding: 6px 14px; font-family: 'Courier New', monospace; font-size: .9rem; color: #7c6fff; }
  .cmd span { color: #888; font-family: system-ui; font-size: .82rem; margin-left: 8px; }
  .info { font-size: .8rem; color: #555; text-align: center; padding-bottom: 32px; }
  input[type=file] { display: none; }
</style>
</head>
<body>
<header><span>🎵</span><h1>LCD Lyric Generator</h1></header>
<main>

  <div class="lcd-config">
    <h3>⚙ LCD Display Size</h3>
    <div class="half">
      <div>
        <label>Columns (chars per row)</label>
        <input type="number" id="lcd-cols" value="16" min="8" max="80">
        <div class="lcd-hint">Common: 16, 20, 32, 40</div>
      </div>
      <div>
        <label>Rows</label>
        <input type="number" id="lcd-rows" value="2" min="1" max="4">
        <div class="lcd-hint">Common: 1, 2, 4</div>
      </div>
    </div>
  </div>

  <div>
    <label>YouTube URL (stored in sketch comment)</label>
    <input type="text" id="url" placeholder="https://www.youtube.com/watch?v=...">
  </div>

  <div>
    <label>LRC File (timestamped lyrics)</label>
    <div class="row">
      <input type="text" id="lrc-name" placeholder="No file selected" readonly>
      <label class="file-btn" for="lrc-file">Browse…</label>
      <input type="file" id="lrc-file" accept=".lrc,.txt">
    </div>
  </div>

  <div>
    <label>LRC Content — auto-filled from file, or paste manually</label>
    <textarea id="lrc-text" rows="10"
      placeholder="[00:01.00]Never gonna give you up&#10;[00:04.50]Never gonna let you down&#10;..."></textarea>
  </div>

  <div class="actions">
    <button id="btn-preview">⚙ Preview</button>
    <button id="btn-download" disabled>💾 Download .ino</button>
    <span id="status"></span>
  </div>

  <div class="cmds">
    <h3>Serial Monitor Commands (9600 baud)</h3>
    <div class="cmd-row">
      <div class="cmd">START<span>begin playback</span></div>
      <div class="cmd">PAUSE<span>freeze lyrics</span></div>
      <div class="cmd">RESUME<span>continue</span></div>
      <div class="cmd">STOP<span>clear &amp; reset</span></div>
    </div>
  </div>

  <div class="lcd-wrap" id="lcd-wrap" style="display:none">
    <div class="lcd-label">LCD Preview — first 6 lyric lines (timing shown per screen)</div>
    <div id="lcd-preview"></div>
  </div>

  <div class="sketch-wrap" id="sketch-wrap" style="display:none">
    <div class="sketch-header">arduino sketch — lcd_lyrics.ino</div>
    <textarea id="sketch-out" readonly spellcheck="false"></textarea>
  </div>

</main>
<p class="info">Wiring: RS=2 E=3 D4=4 D5=5 D6=6 D7=7 &nbsp;•&nbsp; PROGMEM strings &nbsp;•&nbsp; Proportional overflow timing</p>

<script>
let sketchText = "";

document.getElementById('lrc-file').addEventListener('change', e => {
  const file = e.target.files[0];
  if (!file) return;
  document.getElementById('lrc-name').value = file.name;
  const reader = new FileReader();
  reader.onload = ev => { document.getElementById('lrc-text').value = ev.target.result; };
  reader.readAsText(file);
});

document.getElementById('btn-preview').addEventListener('click', async () => {
  const url  = document.getElementById('url').value.trim();
  const lrc  = document.getElementById('lrc-text').value.trim();
  const cols = parseInt(document.getElementById('lcd-cols').value) || 16;
  const rows = parseInt(document.getElementById('lcd-rows').value) || 2;
  const stat = document.getElementById('status');

  if (!lrc) { stat.textContent = '✗ Paste or load an LRC file first.'; stat.className='err'; return; }
  stat.textContent = 'Generating…'; stat.className = '';

  const resp = await fetch('/generate', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({url, lrc, cols, rows})
  });
  const data = await resp.json();

  if (data.error) { stat.textContent = '✗ ' + data.error; stat.className = 'err'; return; }

  sketchText = data.sketch;
  document.getElementById('sketch-out').value = sketchText;
  document.getElementById('sketch-wrap').style.display = '';
  document.getElementById('btn-download').disabled = false;
  stat.textContent = `✓ ${data.lyric_count} lyrics → ${data.cue_count} LCD cues  (${cols}×${rows} LCD)`;
  stat.className = 'ok';

  const preview = document.getElementById('lcd-preview');
  preview.innerHTML = '';

  data.preview.forEach(({lyric, screens, durations, total_window}) => {
    const group = document.createElement('div');
    group.className = 'lcd-group';

    const lbl = document.createElement('div');
    lbl.className = 'lcd-group-label';
    lbl.textContent = `"${lyric}"  —  ${total_window}ms window`;
    group.appendChild(lbl);

    screens.forEach((screen, i) => {
      if (i > 0) {
        const arrow = document.createElement('span');
        arrow.className = 'lcd-arrow'; arrow.textContent = '→';
        group.appendChild(arrow);
      }
      const wrap = document.createElement('div');
      wrap.className = 'lcd-screen-wrap';

      const el = document.createElement('div');
      el.className = 'lcd-screen';
      el.innerHTML = screen.map(row =>
        `<span style="display:block">${pad(row, cols)}</span>`
      ).join('');
      wrap.appendChild(el);

      const timing = document.createElement('div');
      timing.className = 'lcd-timing';
      timing.textContent = `${durations[i]}ms`;
      wrap.appendChild(timing);

      group.appendChild(wrap);
    });

    if (screens.length > 1) {
      const note = document.createElement('div');
      note.className = 'lcd-overflow-note';
      note.textContent = `↑ ${screens.length} screens — time split proportionally by character count`;
      group.appendChild(note);
    }

    preview.appendChild(group);
  });

  document.getElementById('lcd-wrap').style.display = '';
});

document.getElementById('btn-download').addEventListener('click', () => {
  const blob = new Blob([sketchText], {type: 'text/plain'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'lcd_lyrics.ino';
  a.click();
});

function pad(s, cols) {
  return (s + ' '.repeat(cols)).slice(0, cols).replace(/ /g, '&nbsp;');
}
</script>
</body>
</html>
"""


# ─── HTTP SERVER ─────────────────────────────────────────────────────────────

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(HTML.encode())

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body   = json.loads(self.rfile.read(length))
        url    = body.get('url', '')
        lrc    = body.get('lrc', '')
        cols   = max(1, int(body.get('cols', 16)))
        rows   = max(1, int(body.get('rows', 2)))

        entries = parse_lrc(lrc)
        if not entries:
            self._json({'error': 'No valid [mm:ss.xx] timestamps found in LRC.'})
            return

        sketch = generate_arduino(url, entries, cols, rows)

        # Build preview with timing breakdown
        preview = []
        for idx, (ms, lyric) in enumerate(entries[:6]):
            screens = wrap_to_lcd(lyric, cols, rows)
            next_ms = entries[idx + 1][0] if idx + 1 < len(entries) else ms + 5000
            total_window = next_ms - ms

            if len(screens) == 1:
                durations = [total_window]
            else:
                char_counts = [max(1, screen_char_count(s)) for s in screens]
                total_chars = sum(char_counts)
                durations = [
                    max(MIN_SCREEN_MS, int(total_window * (c / total_chars)))
                    for c in char_counts
                ]

            preview.append({
                'lyric':        lyric,
                'screens':      screens,
                'durations':    durations,
                'total_window': total_window,
            })

        total_cues = sum(len(wrap_to_lcd(lyric, cols, rows)) for _, lyric in entries)

        self._json({
            'sketch':      sketch,
            'lyric_count': len(entries),
            'cue_count':   total_cues,
            'preview':     preview,
        })

    def _json(self, data):
        payload = json.dumps(data).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


# ─── MAIN ────────────────────────────────────────────────────────────────────

PORT = 7373

def main():
    server = HTTPServer(('127.0.0.1', PORT), Handler)
    url = f'http://localhost:{PORT}'
    print(f"\n  LCD Lyric Generator")
    print(f"  Open in browser → {url}")
    print(f"  Press Ctrl+C to quit\n")
    threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")

if __name__ == '__main__':
    main()
