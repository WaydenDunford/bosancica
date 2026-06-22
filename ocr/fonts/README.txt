Place Bosancica-compatible .ttf or .otf font files in this folder.

This folder now holds the Bosancica training fonts used by the OCR scripts.

Example usage:

python ocr/scripts/analyze_bosancica_fonts.py --clean

python ocr/scripts/generate_synthetic_font_dataset.py --clean

python ocr/scripts/train_font_pretrain_comparison.py --clean

Notes:

- The analysis script scans all .ttf/.otf files in ocr/fonts by default.
- The synthetic dataset and pretraining scripts now mix all fonts in this folder by default.
- You can still target specific fonts by repeating --font:
  python ocr/scripts/analyze_bosancica_fonts.py --font ocr/fonts/BoSanko2.ttf --font ocr/fonts/Bosančica_1A.ttf
