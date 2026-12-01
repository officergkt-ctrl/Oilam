# Hebrew Handwriting OCR

A small Windows desktop app for converting modern handwritten Hebrew (כתב יד) into editable text.

## Offline operation

The recognition model and language-model files are bundled with the Windows build. After the installer/archive has been downloaded, recognition runs locally. Your images and recognized text are not uploaded.

## Features

- Open a photo or scan (PNG, JPG, TIFF, BMP, WEBP)
- Recognize a full page of modern Hebrew cursive handwriting
- Right-aligned Hebrew text output
- Edit, copy, and save the transcript as UTF-8 text
- CPU inference; no GPU, API key, or internet connection needed at runtime

## Accuracy

Handwriting varies considerably. The output is a draft and should be proofread, especially for names, abbreviations, damaged scans, and unusual handwriting.

## Build

The GitHub Actions workflow builds a self-contained Windows x64 executable and uploads it as an artifact. The build downloads the Mishkefet-v1 model files once and bundles them into the app.

## Model and attribution

Recognition is powered by [Mishkefet-v1 / heb-ocr](https://github.com/itayinbarr/heb-ocr), by Itay Inbar. The model weights and associated data have their own licence terms; see the upstream project and model card before redistribution or commercial use.
