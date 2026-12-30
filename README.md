# vendor/helluva

This repository has the parts that make an Android build a helluvaOS build. It has the product makefiles, the
overlays, the sounds, the fonts and the boot animation, and the tools that check and sign a build.

Everything installs to `product` or `system_ext`, so the generic system image stays the one of AOSP. Only the
charger mode images go to `vendor`, because the health HAL reads them there.

## Use

A device inherits one of these files after the Android base and its own `device.mk`:

| File | Device |
| --- | --- |
| `products/helluva_tablet.mk` | Tablet |
| `products/helluva_phone.mk` | Phone |
| `products/helluva_foldable.mk` | Foldable phone |

A tablet with a modem also inherits `products/helluva_carrier.mk` if the modem is only for data, or
`products/helluva_telephony.mk` if the tablet can make calls and send messages. Both go after
`helluva_tablet.mk`. The phone and foldable products already include them.

These variables change what the product contains. Set them in `helluva_<device>.mk`, before the line that
inherits the product.

| Variable | Default | Effect |
| --- | --- | --- |
| `HELLUVA_SYSTEMUI` | `true` | `false` installs the SystemUI of AOSP instead of `helluvaSystemUI`. |
| `HELLUVA_SETTINGS` | `true` | `false` installs the Settings of AOSP instead of `helluvaSettings`. |
| `HELLUVA_DEPTH_EFFECT` | `true` | `false` leaves out `helluvaWallpapers`: the Shape wallpaper, and the lock screen clock behind the subject of the wallpaper. |
| `HELLUVA_SUMMARIES` | `true` | `false` leaves out `helluvaSummaries`, the app that writes notification summaries. A device without a 64-bit ARM processor, or with 32-bit apps, needs `false`. |
| `HELLUVA_UPDATER` | `true` | `false` leaves out `helluvaUpdater`, the system update app. It installs the updates of helluvaOS, so a build with its own updates, or a device without A/B updates, needs `false`. |
| `HELLUVA_CAMERA_APP` | `Aperture` | The module of the camera app. It must override `Camera2`, or the build has two camera apps. |
| `HELLUVA_GOOGLE_MODULES` | `true` if `vendor/google_modules` is in the tree | `false` builds the system modules from source. |
| `HELLUVA_PIXEL_LAUNCHER` | not set | `true` installs the Pixel Launcher from `vendor/gms`. It must come from the same platform release as SystemUI. |
| `HELLUVA_EUICC` | not set | `true` adds the eSIM manager from `vendor/gms`. |
| `HELLUVA_TETHERING_CHECK` | not set | `true` asks the network for approval before the user shares mobile data. It needs `vendor/gms` and `vendor/google_modules`. |

A device with Linux 7.3 needs `HELLUVA_GOOGLE_MODULES := false`. It starts only with the changes in our
Connectivity module, and the module of Google does not have them. An installed device that changes between the
modules of Google and our own needs a data wipe.

The model of the depth effect adds 56 MB to the image. It runs on the processor, about 4 to 6 seconds for a
new wallpaper on a Snapdragon 8 Gen 2, and needs more than 1 GB of memory during this time.

The default wallpaper is the Halo live wallpaper from the `halo` directory of helluvaWallpapers. Each product
has it, also with `HELLUVA_DEPTH_EFFECT := false`. A device tree cannot select another one in an overlay on
`vendor` or `odm`, because `helluvaFrameworkOverlay` wins. An installed device keeps its wallpaper after an
update.

Without `helluvaSystemUI`, the large clock of the lock screen covers the halo. There is also no depth effect,
and the wallpaper picker hides its switch. The Shape wallpaper still works, but only with the small clock.

The pages of the first start are in `packages/apps/helluvaSetupWizard`, and the ones for the screen lock, the
fingerprint and the face are in helluvaSettings. With `vendor/gms`, the setup wizard of Google runs them, together
with its own pages for the account and the copy of data.

Without `helluvaSettings` there are no pages for the charging mode, the pen, the pen cursor and handwriting, the
keyboard and the three-finger screenshot, which then stays off. A pen or keyboard service keeps its last
settings, because no other app can change them. Adaptive Charging stays on without a switch if the health HAL
supports a charging policy. If you do not want that, change the default in `AdaptiveChargingController` in
`frameworks/base`.

## Add a device

Add `helluva_<device>.mk` to the device tree. The order is the Android base, the device, then helluvaOS:

    $(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)
    $(call inherit-product, $(SRC_TARGET_DIR)/product/generic_system.mk)
    $(call inherit-product, $(SRC_TARGET_DIR)/product/handheld_system_ext.mk)
    $(call inherit-product, $(SRC_TARGET_DIR)/product/handheld_product.mk)
    $(call inherit-product, $(SRC_TARGET_DIR)/product/handheld_vendor.mk)

    $(call inherit-product, device/<vendor>/<device>/device.mk)

    $(call inherit-product, vendor/helluva/products/helluva_tablet.mk)

    PRODUCT_NAME := helluva_<device>
    PRODUCT_DEVICE := <device>

Then add the product to `AndroidProducts.mk`:

    PRODUCT_MAKEFILES := \
        $(LOCAL_DIR)/helluva_<device>.mk

    COMMON_LUNCH_CHOICES := \
        helluva_<device>-cp4a-userdebug \
        helluva_<device>-cp4a-user

`cp4a` is the release configuration. It changes with the Android release.

Do not inherit `aosp_product.mk` or `AllAudio.mk`. The build keeps the first copy of a file, so the AOSP sounds
would replace ours.

With the modules of Google, the packages of the module apps have other names, for example
`com.google.android.wifi.resources`. A device overlay for such an app needs a second version for that name.
Install only the version that matches, because `check_build.py` reports an overlay without a target.

The overlays here win over the overlays on `vendor` and `odm`. If a value from the device tree has no effect,
look for it in `overlay` first.

### Phones and tablets with a modem

The device tree supplies the radio HAL, the IMS service, the `android.hardware.telephony.*.xml` feature files
and `PRODUCT_CHARACTERISTICS`. A device with `HELLUVA_EUICC` also needs `android.hardware.telephony.euicc.xml`.

For a tablet with a modem only for data, set `config_voice_capable` and `config_sms_capable` to `false` in the
framework overlay of the device.

### Foldables

The device tree describes the hinge and the displays. `device/google/cuttlefish/shared/foldable` has examples
of the first two files.

- `vendor/etc/devicestate/device_state_configuration.xml` has the fold states and the sensor or switch for each.
- `vendor/etc/displayconfig/display_layout_configuration.xml` has the displays that each state uses.
- `android.hardware.sensor.hinge_angle.xml` is for a device with a hinge angle sensor.
- A framework overlay sets `config_foldedDeviceStates`, `config_halfFoldedDeviceStates`,
  `config_openDeviceStates`, `config_rearDisplayDeviceStates`, `config_device_state_postures`,
  `config_perDeviceStateRotationLockDefaults` and `config_unfoldTransitionEnabled`.

`config_perDeviceStateRotationLockDefaults` must have four entries, in this order: folded, half folded,
unfolded, rear display. With a different number of entries, Settings does not show the auto-rotate switches. A device with
other states must also replace `config_settableAutoRotationDeviceStatesDescriptions` of Settings, in an overlay
on `product`.

## Build

Build a helluvaOS product like any other AOSP product. A release needs the `user` variant and a new
`BUILD_NUMBER`. Without a new number, Android does not see that the build changed and keeps old package data. Run
these commands at the top of the tree, after `lunch`:

    export BUILD_NUMBER=$(date -u +%Y%m%d%H)
    m installclean
    m target-files-package otatools-package dexdump
    unzip -q ${OUT_DIR:-out}/soong/.intermediates/build/make/tools/otatools_package/otatools-package/*/gen/otatools.zip -d OTATOOLS
    vendor/helluva/tools/release.py --keys KEYS --otatools OTATOOLS --out RELEASE TARGET_FILES

A maintainer signs with their own keys. Make them once, on your own computer, and keep two copies of the directory:

    vendor/helluva/tools/make_keys.sh KEYS "YOUR NAME OR PROJECT"

`TARGET_FILES` is the zip in `obj/PACKAGING/target_files_intermediates` of the product. `KEYS` is a directory
outside the source tree with your release keys. `release.py` writes the signed target files, the OTA package and
the fastboot package to `RELEASE`. Add `--previous` with the signed target files of an older release to get an
incremental OTA too.

`release.py` stops if the build is not `user`, or if a key is missing or is a public test key. It does not
change the AVB keys. It prints the names of the prebuilt overlays that keep their own signature.

## Test

Check each build before you flash it. `check_build.py` prints one table and fails if the build has a problem:

    vendor/helluva/tools/check_build.py TARGET_FILES

For a release, check the signed files and the OTA package:

    vendor/helluva/tools/check_build.py --release --ota RELEASE/<name>-ota.zip RELEASE/<name>-target_files.zip

The tools have their own tests, which need no build:

    python3 -m unittest discover -s vendor/helluva/tools

## License

Apache 2.0, see [LICENSE](LICENSE). Google Sans Flex is under the SIL Open Font License, see
[OFL.txt](fonts/googlesansflex/OFL.txt) and [TRADEMARKS.md](fonts/googlesansflex/TRADEMARKS.md).
