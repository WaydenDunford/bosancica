# Bosancica Font Glyph Analysis

## Script used

The font analysis and per-letter export are handled by:

`ocr/scripts/analyze_bosancica_fonts.py`

This script reads the Bosancica fonts from `ocr/fonts`, checks which Latin labels each font can render, and exports one folder per letter class such as:

`ocr/datasets/glyph-analysis/<run>/letters/a/a1.png`

## What the script does

It uses four steps:

1. `fontTools` inspects each font's cmap and name tables so we know which letters are really mapped.
2. `Pillow` renders each glyph into an image, crops the ink area, and saves a readable PNG.
3. The glyph is normalized to a fixed square image so it can be used later as ML training input.
4. `numpy` and `scikit-image` extract helper features such as:
   - normalized pixel grid
   - ink density
   - bounding-box ratios
   - centroid
   - horizontal and vertical projection profiles
   - connected components
   - Euler number and estimated holes
   - Hu moments

The main training artifact is still the image itself. The JSON features are extra metadata that can help with inspection, clustering, and future experiments.

## Letter inventory

The editable class list lives in:

`ocr/config/bosancica_letter_inventory.json`

Right now it defines lowercase Latin labels `a-z`. Each item can hold more than one `input_characters` value, which is how we can support multiple Bosancica forms for the same Latin letter over time.

That means the future workflow can be:

- keep generated font variants in `letters/a/a1.png`, `a2.png`, ...
- add manually cropped manuscript variants into the same class later
- reuse the manifest and per-letter folders for a classifier or for OCR support tooling

## Outputs

Each run writes a new folder under:

`ocr/datasets/glyph-analysis/`

Important files:

- `letters/<letter>/a1.png`: cropped glyph image
- `letters/<letter>/a1.normalized.png`: normalized square image
- `letters/<letter>/a1.features.json`: pixel values and extracted features
- `glyph_manifest.jsonl`: one JSON line per glyph sample
- `reports/font_inventory.json`: per-font coverage report
- `reports/letter_summary.json`: per-letter variant counts and distances
- `summary.json`: top-level run summary

## How to run it

From the project root:

```powershell
ocr\.venv\Scripts\python.exe ocr\scripts\analyze_bosancica_fonts.py --clean
```

To analyze only selected fonts:

```powershell
ocr\.venv\Scripts\python.exe ocr\scripts\analyze_bosancica_fonts.py `
  --font ocr/fonts/BoSanko2.ttf `
  --font ocr/fonts/Bosančica_1A.ttf
```

## How font learning now helps OCR

The synthetic pretraining scripts also now support multiple fonts by default:

- `ocr/scripts/generate_synthetic_font_dataset.py`
- `ocr/scripts/train_font_pretrain_comparison.py`

If you run them without `--font`, they mix all `.ttf` and `.otf` files from `ocr/fonts`. That gives the OCR model more shape variety before fine-tuning on real manuscript lines.

Example:

```powershell
ocr\.venv\Scripts\python.exe ocr\scripts\generate_synthetic_font_dataset.py --clean
ocr\.venv\Scripts\python.exe ocr\scripts\train_font_pretrain_comparison.py --clean
```
