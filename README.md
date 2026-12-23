# vendor/helluva

The parts that make an AOSP product a helluvaOS product. Everything installs to `product` or
`system_ext`, except the images of the charger mode: the health HAL reads them from `vendor`. The
generic system image does not change.

| Path | Contents |
| --- | --- |
| `products/helluva_tablet.mk` | Inherit this after the AOSP product of a tablet. |
| `products/helluva_common.mk` | Inherit this for other devices. |
| `config/BoardConfigHelluva.mk` | `build/make` reads this for each product. |
| `audio`, `bootanimation`, `fonts`, `animations` | Media files and their modules. |
| `overlay` | Overlays of the framework, Settings, SystemUI and the file picker. They win over the overlays on `vendor` and `odm`, so do not set the values of a device here. |
| `sepolicy/updater` | Policy of the updater. It is active only when the product has `helluvaUpdater`. |
| `tools/check_build.py` | Runs all checks on a finished build and prints one table. |
| `tools/release.py` | Signs a `user` build and makes the OTA and fastboot packages. |

## Select the apps

Each product has our SystemUI and our Settings. A device does not have to set a variable for them. Set
a variable in `helluva_<device>.mk`, before the line that inherits the product of this repository.

| Variable | Default | Effect |
| --- | --- | --- |
| `HELLUVA_SYSTEMUI` | `true` | `false`: the device has the SystemUI app of AOSP. |
| `HELLUVA_SETTINGS` | `true` | `false`: the device has the Settings app of AOSP. |
| `HELLUVA_DEPTH_EFFECT` | `false` | `true`: the device has `helluvaWallpapers`, with a model of 56 MB. This gives the Shape wallpaper and the depth effect: the clock is behind the subject of the wallpaper. Use it only with a fast processor. The search takes about 4 seconds on a Snapdragon 8 Gen 2. |

Only the word `false` selects an app of AOSP. The AOSP product lists `SystemUI` and `Settings`. Our apps
have the Soong property `overrides`, so the build does not install the app of AOSP together with ours. The
package names, the permission files and the overlays are the same for both, so they need no change.

With `HELLUVA_SYSTEMUI := false`:

- There is no depth effect, and the wallpaper picker does not show its switch. With
  `HELLUVA_DEPTH_EFFECT := true`, the Shape wallpaper stays, with the small clock only.
- All other features stay. The changes of SystemUI that are not the depth effect are in `frameworks/base`.

With `HELLUVA_SETTINGS := false`:

- These pages do not exist: charging mode, pen, keyboard, cursor and handwriting of a pen, screenshot with
  three fingers. The Spatial Audio page has no picture, and the animations are the ones of AOSP.
- The screenshot with three fingers stays off, because its default is off.
- Adaptive Charging stays on if the health HAL has a charging policy, because its default in
  `AdaptiveChargingController` of `frameworks/base` is on. The Settings app of AOSP has no switch for it. On
  such a device, change this default first.
- A device service for a pen or a keyboard keeps its last settings. No app can change them, because
  `helluvaSettings` declares the permission for it.

## Add a device

Make `aosp_<device>.mk` first. It must build and boot without this repository. Then add
`helluva_<device>.mk`:

    $(call inherit-product, device/<vendor>/<device>/aosp_<device>.mk)
    $(call inherit-product, vendor/helluva/products/helluva_tablet.mk)

    PRODUCT_NAME := helluva_<device>

## Make a release

Build the `user` variant. Keep the keys outside the source tree. Set a new `BUILD_NUMBER` for each build,
also for a test build. Without it, each build has the number `eng` and the same fingerprint, and Android
does not see the update: it keeps old package data. Some files keep the old number until `m installclean`. Run the tools at the top of the tree:

    export BUILD_NUMBER=$(date -u +%Y%m%d%H)
    m installclean
    m target-files-package otatools-package dexdump
    unzip -q $OUT_DIR/soong/.intermediates/build/make/tools/otatools_package/otatools-package/*/gen/otatools.zip -d OTATOOLS
    vendor/helluva/tools/release.py --keys DIR --otatools OTATOOLS --out DIR TARGET_FILES

Check the result before you publish it:

    vendor/helluva/tools/check_build.py --release --ota DIR/<name>-ota.zip DIR/<name>-target_files.zip

`OUT_DIR` is `out` without your own setting. `TARGET_FILES` is the zip in `obj/PACKAGING/target_files_intermediates`
of the product. `release.py` stops when the build is not `user`, when a key is missing, or when a key is a public test
key. It does not change the AVB keys.
A prebuilt overlay has no entry for a key. It keeps its signature, and the tool prints its name.
