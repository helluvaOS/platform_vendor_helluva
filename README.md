# vendor/helluva

The parts that make an AOSP product a helluvaOS product. Everything installs to `product` or
`system_ext`, except the images of the charger mode: the health HAL reads them from `vendor`. The
generic system image does not change.

| Path | Contents |
| --- | --- |
| `products/helluva_tablet.mk` | Inherit this after the AOSP product of a tablet. |
| `products/helluva_phone.mk` | Inherit this after the AOSP product of a phone. |
| `products/helluva_foldable.mk` | Inherit this after the AOSP product of a foldable phone. |
| `products/helluva_carrier.mk` | For a tablet with a modem for data. Inherit it after `helluva_tablet.mk`. |
| `products/helluva_telephony.mk` | The same, for a tablet that also makes calls and sends messages. |
| `products/helluva_common.mk` | The parts of all devices. The products above inherit it. |
| `config/BoardConfigHelluva.mk` | `build/make` reads this for each product. |
| `audio`, `bootanimation`, `fonts`, `animations` | Media files and their modules. |
| `overlay` | Overlays of the framework, Settings, SystemUI and the file picker. They win over the overlays on `vendor` and `odm`, so do not set the values of a device here. |
| `sepolicy/updater` | Policy of the updater. It is active only when the product has `helluvaUpdater`. |
| `tools/check_build.py` | Runs all checks on a finished build and prints one table. |
| `tools/release.py` | Signs a `user` build and makes the OTA and fastboot packages. |

## Add a device

Make `aosp_<device>.mk` first. It must build and boot without this repository. Then add
`helluva_<device>.mk`:

    $(call inherit-product, device/<vendor>/<device>/aosp_<device>.mk)
    $(call inherit-product, vendor/helluva/products/helluva_tablet.mk)

    PRODUCT_NAME := helluva_<device>

For a phone, use `helluva_phone.mk`. The device tree has the radio HAL, the IMS service, the feature files
`android.hardware.telephony.*.xml` and `PRODUCT_CHARACTERISTICS`. Set `HELLUVA_EUICC := true` before you
inherit the product if the device has an eSIM.

For a tablet with a modem only for data, also set `config_voice_capable` and `config_sms_capable` to `false`
in the framework overlay of the device.

For a foldable, use `helluva_foldable.mk`. These parts depend on the hardware, so they are in the device tree
(`device/google/cuttlefish/shared/foldable` has examples):

- `vendor/etc/devicestate/device_state_configuration.xml`: the fold states, and the sensor or switch of each.
- `vendor/etc/displayconfig/display_layout_configuration.xml`: the display addresses for each state.
- `android.hardware.sensor.hinge_angle.xml`, if the device has a hinge sensor.
- A framework overlay with `config_foldedDeviceStates`, `config_halfFoldedDeviceStates`, `config_openDeviceStates`,
  `config_rearDisplayDeviceStates`, `config_device_state_postures`, `config_perDeviceStateRotationLockDefaults` and
  `config_unfoldTransitionEnabled`.

AOSP gives Settings four rotation entries: folded, half folded, unfolded, rear display. If
`config_perDeviceStateRotationLockDefaults` has a different number of entries, Settings does not show the switches.
Then replace `config_settableAutoRotationDeviceStatesDescriptions` in an overlay on `product`.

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
