# Third-party notices

VN Reader includes or uses the software and assets listed below. Each remains under
its own licence; the full licence texts are included where noted. Versions are the ones
installed in the build environment when this file was written (November 2026); the
licence of each Python package was read from its installed package metadata.

## Assets bundled in the app

| Asset | Licence | Licence text |
|---|---|---|
| Inter font (Rasmus Andersson) | SIL Open Font License 1.1 | `assets/fonts/Inter-OFL.txt` |
| Geist and Geist Mono fonts (Vercel, with basement.studio) | SIL Open Font License 1.1 | `assets/fonts/OFL.txt` |
| Lucide icons (Lucide Icons and Contributors) | ISC | `assets/icons/LICENSE.txt` |
| PaddleOCR PP-OCRv6 small detection and recognition models (`*.onnx`, PaddlePaddle authors, via RapidOCR) | Apache License 2.0 | https://www.apache.org/licenses/LICENSE-2.0 |

## Python packages bundled in the exe

| Package | Version | Licence |
|---|---|---|
| PySide6 / Qt for Python (+ shiboken6) | 6.12.0 | LGPL-3.0-only (also offered under GPL-2.0/GPL-3.0) |
| requests | 2.34.2 | Apache-2.0 |
| NumPy | 2.5.4 | BSD-3-Clause (with 0BSD, MIT, Zlib, CC0-1.0 parts) |
| sounddevice | 0.5.6 | MIT |
| soundfile | 0.14.0 | BSD-3-Clause |
| mss | 10.2.0 | MIT |
| Pillow | 13.0.0 | MIT-CMU |
| winocr | 0.0.15 | MIT |
| winrt-runtime | 4.1.0 | MIT |
| comtypes | 1.5.0 | MIT |
| gender-guesser | 0.4.0 | **GPLv3** (see the note below) |
| pyspellchecker | 0.9.1 | MIT |
| RapidOCR | 3.10.0 | Apache-2.0 |
| ONNX Runtime (DirectML build), with `DirectML.dll` | 1.24.4 | MIT; ONNX Runtime's own notices are in its package (`onnxruntime/ThirdPartyNotices.txt`) |
| omegaconf | 2.4.0 | BSD |
| pyclipper | 1.4.0 | MIT |
| Shapely | 2.2.0 | BSD-3-Clause |
| PyYAML | 6.0.3 | MIT |
| cffi | 2.1.1 | MIT-0 |

## Separate programs (not included)

**VoiceStudio** is a separate application under the AGPL. VN Reader only talks to it
over its local HTTP API (`http://127.0.0.1:3900`) and can start its installed program.
No VoiceStudio code is included in VN Reader.

**Windows OCR** (`Windows.Media.Ocr`) and **Windows SAPI voices** are parts of Windows
that VN Reader calls; they are not redistributed.

## Points to check before distributing the exe

These are not legal advice; they are things to settle before sharing builds.

- **gender-guesser is GPLv3** and is bundled into `VN Reader.exe` (used by
  `app/voices.py` to guess a character's gender from a name). Distributing an exe that
  includes it generally means the GPLv3 terms apply to that distribution. Options:
  release VN Reader under a GPL-compatible licence, replace the package with a
  permissively licensed name list, or make it an optional download.
- **PySide6 is LGPLv3.** The LGPL asks that users can replace the Qt/PySide6
  libraries with their own versions. A single-file PyInstaller exe makes that harder;
  a one-folder build (or providing the object files) is the usual way to comply.
- VN Reader itself has no licence file yet (all rights reserved).
