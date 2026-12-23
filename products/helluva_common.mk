# SPDX-License-Identifier: Apache-2.0
# The parts of helluvaOS that each product has. All files go to the product partition, so the generic
# system image stays the one of AOSP.
$(call inherit-product, vendor/helluva/config/version.mk)
$(call inherit-product, vendor/helluva/audio/audio.mk)

PRODUCT_PACKAGES += \
    helluvaDocumentsUIOverlay \
    helluvaDocumentsUIGoogleOverlay \
    helluvaFrameworkOverlay \
    helluvaSettingsOverlay \
    helluvaSettingsProviderOverlay \
    helluvaSystemUIOverlay \
    fonts_customization.xml \
    GoogleSansFlex-Regular.ttf

# Settings with our features. It replaces the Settings app of AOSP.
PRODUCT_PACKAGES += helluvaSettings

# The wallpaper picker with our lock screen effects. It replaces ThemePicker of AOSP.
PRODUCT_PACKAGES += helluvaThemePicker

# The clock behind the subject of the wallpaper, and the Shape wallpaper. This replaces the SystemUI
# app of AOSP and needs a fast processor for the subject search. The user turns the effect on.
HELLUVA_DEPTH_EFFECT ?= false
ifeq ($(HELLUVA_DEPTH_EFFECT),true)
PRODUCT_PACKAGES += helluvaSystemUI helluvaWallpapers
endif

# The camera app. A maintainer can name another module before this file is inherited, for example a
# camera app from vendor/gms. The module must override Camera2, or the build has two camera apps.
HELLUVA_CAMERA_APP ?= Aperture
PRODUCT_PACKAGES += $(HELLUVA_CAMERA_APP)

# The size of the boot animation: 720, 1080 or 1440. Set it before you inherit this file.
HELLUVA_BOOT_ANIMATION_RES ?= 1080
$(call soong_config_set,helluva,boot_animation_res,$(HELLUVA_BOOT_ANIMATION_RES))
PRODUCT_PACKAGES += \
    helluva_bootanimation \
    helluva_bootanimation_dark

# The preset colors of the wallpaper picker. Without this package it has no color page.
PRODUCT_PACKAGES += ThemesStub

# The images of the charger mode
PRODUCT_PACKAGES += charger_res_images_vendor_pixel

# The Google apps are in a private repository. A build without them is a complete AOSP system.
$(call inherit-product-if-exists, vendor/gms/gms.mk)

# The system modules with the signature of Google. Google Play updates only these. A device that needs one of our
# own modules sets this to false before it inherits this file, for example for Connectivity on Linux 7.3.
HELLUVA_GOOGLE_MODULES ?= $(if $(wildcard vendor/google_modules/google_modules.mk),true,false)
ifeq ($(HELLUVA_GOOGLE_MODULES),true)
$(call inherit-product, vendor/google_modules/google_modules.mk)
endif

# The Pixel Launcher also draws the recent apps and the taskbar, so it must match SystemUI. Use it
# only with vendor/gms from the same platform release. The default is the launcher of AOSP.
ifeq ($(HELLUVA_PIXEL_LAUNCHER),true)
$(call inherit-product, vendor/gms/launcher.mk)
endif
