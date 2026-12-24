# Map Builder

Turns a map drawn as picture layers, with English name tags, into one flat picture per language.
Runs on Windows, Linux and macOS (Python 3.10 or later).

    pip install -r requirements.txt
    python -m mapbuilder

## The window

It has two pages.

**Library**
- **Maps**: every map in `library/`, with its catalogue details (title, region, period, keywords) and the scans
  it was made from. Double-click one to open it in the editor.
- **Scanned maps**: the list of scanned atlas pages, with the same details and the library map each was remade
  as. The scans stay where they are; **List scans in folder** (or `python -m mapbuilder scans <folder>`) reads a
  folder that has one sub-folder per atlas, each with a `maps` folder and a `SOURCE.txt`.
- Type details into the table, or select rows and press **Find details with AI**: each picture goes to Claude
  (`claude-sonnet-5-5`), about one US cent a picture, and only empty details are filled in. This needs
  `pip install anthropic` and Claude API credentials (`ANTHROPIC_API_KEY`, or `ant auth login`).
- **Remake with AI** sends the selected scans to Gemini (`gemini-nano-banana-3`). Each is drawn again as a base
  without names and a transparent layer of English name tags, and becomes a new map in the library. Many atlas
  plates are printed sideways, so it asks whether to turn them first. This needs `pip install google-genai` and
  `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) for a project with billing on: two pictures, about 12 US cents a map. Type the names of the
  tags in the editor afterwards, and compare them with the scan: the AI can misspell or misplace a name, and can
  draw a modern reservoir on an ancient river.
- Nothing else in Map Builder uses the network.
- **Remade as** records which library map was made from the selected scans. Search filters either list.

**Editor**
- **Map > New map from pictures**: pick the base picture, then the layer pictures, then a name. The pictures are
  copied to the map's `source` folder, which is never changed, the tags are found and the map opens.
- **Left**: tick the layers to draw, pick the language, and export the current language or all of them to the
  map's `out` folder.
- **Middle**: the map as it will be exported. Click a tag to find it in the table. Ctrl + wheel zooms.
- **Right**: every tag with its picture. Type its English name, then its name in the chosen language.
  Red: no translation yet. Yellow: not checked by a reader; editing it clears the mark. Tick **Remove** to take
  a tag off the map. Write ` / ` where a new line starts.

What you type is saved at once.

The same work from the command line (`python -m mapbuilder -h`):

    python -m mapbuilder detect library/semitic_world
    python -m mapbuilder export library/semitic_world --lang ta hi --layers 1 3

## How it works

1. A map is a folder in `library/` with `source/` (a base picture with no names on it, and transparent layers
   that hold the name tags) and `project.json` (described at the top of `mapbuilder/project.py`).
2. `detect` finds every tag in the layers: its place, turn, colours, and where its text sits. Lines, pins and
   dots are left alone. It writes `tags.png`, which shows each tag with its number.
3. You type each tag's English name into `project.json` (`"text"`). The picture's own text is never read.
4. `export` removes each old tag from its layer and draws a new one from the same artwork, as wide as the
   translated name needs, then flattens everything. The side of a tag that touches a pin or line stays in place.

## Translations

`names.json` holds every name in every language, keyed by the English name in lower case. An entry with
`"_check": true` was translated without a source to copy from and has not been checked by a reader of the
language. `"_ref"` names the verse whose Tamil spelling was taken (e.g. `Genesis 12:6`), so a reader can
check it. The others come from `Bible-Indic/maps/i18n`. A name with no translation is drawn in English, and
`export` lists it.

## Languages and fonts

English, Tamil, Hindi, Telugu, Kannada, Malayalam, Marathi, Gujarati, Bengali, Punjabi, Odia, Assamese, Urdu:
the table is `LANGS` in `mapbuilder/project.py`. The fonts in `fonts/` are under the SIL Open Font Licence
(the `OFL-*.txt` files) and are used unchanged.

## Maps

The maps are not part of this repository: `library/` holds them on your own computer and is ignored by git.
Make the first one with **Map > New map from pictures**.

## Tests

    python -m pytest
