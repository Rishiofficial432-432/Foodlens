# FoodLens Flutter client

This directory contains the Flutter client source. From this directory, generate the
native runner directories once with `flutter create . --platforms android,ios`, then
run `flutter pub get` and `flutter run`.

The Android emulator reaches the local API at `10.0.2.2:8000` by default. Override
the API base URL on another device with:

```sh
flutter run --dart-define=FOODLENS_API_URL=http://<your-lan-host>:8000
```

The client supports barcode lookup, label-image extraction, product comparison,
family flag checks, diary logging, local SQLite caching, and USDA/IFCT meal planning
with CSV/PDF sharing. AI-backed extraction, coaching, and meal plans require the
backend providers or local IFCT data to be configured.
