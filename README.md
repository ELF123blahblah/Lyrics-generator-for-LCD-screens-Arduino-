# 🎵 LCD Lyric Generator

A tool that takes a song's timestamped lyrics (LRC file) and generates a ready-to-upload Arduino sketch that displays the lyrics in sync with the music on an LCD display.

Built by [ELF123blahblah](https://github.com/ELF123blahblah)

---

## What It Does

- You provide a **YouTube URL** (for reference) and a **.lrc file** (timestamped lyrics)
- The app parses the LRC timestamps and wraps each lyric line to fit your LCD screen — without splitting any words
- If a line is too long for one screen, it splits across multiple screens shown sequentially
- It generates a complete **Arduino `.ino` sketch** with all lyrics stored in flash memory (PROGMEM) so it fits on an Arduino Uno/Nano
- The LCD display size is fully configurable — works with 16×2, 20×4, 32×2, or any other size

---

## Requirements

### To run the Python app
- Python 3.8 or newer
- No third-party packages — everything uses the Python standard library

### Hardware
- Arduino Uno or Nano
- LCD display (any size — 16×2 is the default)
- 10kΩ potentiometer (for LCD contrast)
- Jumper wires

### Arduino
- [Arduino IDE](https://www.arduino.cc/en/software)
- `LiquidCrystal` library (built into the Arduino IDE — no installation needed)

---

## Wiring

| LCD Pin | Arduino Pin |
|---------|-------------|
| RS      | 2           |
| E (EN)  | 3           |
| D4      | 4           |
| D5      | 5           |
| D6      | 6           |
| D7      | 7           |
| VSS     | GND         |
| VDD     | 5V          |
| V0      | Middle pin of potentiometer (contrast) |
| A       | 5V (backlight, through 220Ω resistor)  |
| K       | GND         |

---

## How to Use

### Step 1 — Get an LRC file
Go to [lrclib.net](https://lrclib.net), search for your song, and download the `.lrc` file. LRC files contain timestamped lyrics in this format:
```
[00:14.50]Never gonna give you up
[00:17.20]Never gonna let you down
```

### Step 2 — Run the app
```bash
python3 lcd_lyric_generator.py
```
The app will open automatically in your browser at `http://localhost:7373`.

### Step 3 — Configure your LCD size
At the top of the page, set your LCD's **columns** and **rows**. The default is 16×2.

### Step 4 — Fill in the details
- Paste your YouTube URL (optional — just stored in the sketch as a comment)
- Click **Browse…** and load your `.lrc` file, or paste the LRC content manually

### Step 5 — Generate and download
- Click **⚙ Preview** to see how the lyrics will look on your LCD and preview the sketch
- Click **💾 Download .ino** to save the Arduino sketch

### Step 6 — Upload to Arduino
1. Create a folder called `lcd_lyrics`
2. Place `lcd_lyrics.ino` inside it
3. Open it in the Arduino IDE
4. Select your board and port under **Tools**
5. Click **Upload**

### Step 7 — Play your song
1. Open **Serial Monitor** in the Arduino IDE (`Tools → Serial Monitor`)
2. Set baud rate to **9600**
3. Type `START` and click **Send**
4. Immediately start playing the song — the lyrics will sync automatically

---

## Serial Commands

| Command  | What it does                          |
|----------|---------------------------------------|
| `START`  | Begin playback from the beginning     |
| `PAUSE`  | Freeze lyrics on screen               |
| `RESUME` | Continue from where you paused        |
| `STOP`   | Clear the display and reset           |

---

## License

See [LICENSE](./LICENSE) for terms.  
Credit must be given to [https://github.com/ELF123blahblah](https://github.com/ELF123blahblah) for any use or distribution.
