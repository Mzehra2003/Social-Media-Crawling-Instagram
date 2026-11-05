# Setting up the analysis

**Time:** about 15 minutes, once per machine.

## Step 1 — Install
From the repo root, if not done already:
```
pip install -r instagram/requirements.txt
```
This includes **EasyOCR** (with PyTorch, a few hundred MB), **OpenCV**, **Whisper** (`faster-whisper`, speech-to-text) and the **Anthropic** library. No graphics card is needed.

## Step 2 — Anthropic API key
Claude Haiku translates every piece of text, describes video scenes, and checks that posts and comments by others are really about the bank. Without a key, everything else still runs. The first run with a key fills in the translations, and posts by others aren't shown until then.

1. In the **Anthropic Console** (console.anthropic.com), use the organisation's account.
2. **API Keys** → **Create Key** → copy it (it's shown only once).
3. Copy `instagram/.env.example` to `instagram/.env` (never committed) and add it there:
   ```
   ANTHROPIC_API_KEY=sk-ant-...
   ```

## Step 3 — First run
```
python "instagram/6- analysis/3- code/1- read_media.py" --limit 5
```
- The first time, EasyOCR downloads its Arabic and English reading models (about 100 MB), and Whisper downloads its speech model (about 500 MB). Once only.
- Expected: `Done — 5 read (… with text or speech), 0 failed.`

## Step 4 — Normal use
Nothing to do: `python "instagram/3- main.py"` runs every step after collecting. If EasyOCR isn't installed, `3- main.py` skips reading media and says so.

To run steps on their own:
```
python "instagram/6- analysis/3- code/1- read_media.py"            # posts since the first run, not read yet, up to 2 hours
python "instagram/6- analysis/3- code/1- read_media.py" --all      # every stored post, however old, however long it takes
python "instagram/6- analysis/3- code/1- read_media.py" --limit 20 # at most 20 items
python "instagram/6- analysis/3- code/2- text_tables.py"           # text tables for the latest collection run
```
Media reading saves after every item, so it's safe to stop (Ctrl+C) and run again later. It continues where it left off.
