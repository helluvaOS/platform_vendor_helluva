# vendor/helluva

Read [README.md](README.md) first. It has the products, the variables and the release steps.

## Rules

- Do not install files to `system`. The generic system image must stay the one of AOSP.
- Do not put values for one device in `overlay`. These overlays win over `vendor` and `odm`, so the device
  tree cannot correct them.
- `build/make` reads `config/BoardConfigHelluva.mk` for every product, including plain AOSP ones. Put each setting
  there behind a condition on the product.
- Check that a resource exists in the target app before you add it to an overlay. Android ignores an unknown
  name without an error. `check_build.py` reports it, but only after a full build.
- `vendor/gms` and `vendor/google_modules` are optional. A tree without them must still build.
- In `check_build.py`, raise `Skip` only when a check does not apply to the build. A check that cannot run must
  fail.

## Files that change together

- A new `HELLUVA_*` variable needs a row in the table of README.md.
- `helluvaSystemUIOverlay` and `helluvaSettingsOverlay` have the same font values. Change both.
- `helluvaLargeScreenSystemUIOverlay` and `helluvaSettingsOverlay` have the same `config_useDualShadeSetting`. Change both.

## Test

Run `python3 -m unittest discover -s tools` after a change in `tools`.
