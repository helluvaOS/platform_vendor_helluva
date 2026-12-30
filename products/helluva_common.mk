# SPDX-License-Identifier: Apache-2.0
# The parts of helluvaOS that each product has. All files go to the product partition, so the generic
# system image stays the one of AOSP.
$(call inherit-product, vendor/helluva/config/version.mk)
$(call inherit-product, vendor/helluva/audio/audio.mk)

# The aconfig flags of AOSP features that we turn on
PRODUCT_RELEASE_CONFIG_MAPS += vendor/helluva/flags/release_config_map.textproto

PRODUCT_PACKAGES += \
    helluvaFrameworkOverlay \
    helluvaSettingsOverlay \
    helluvaSettingsProviderOverlay \
    helluvaSystemUIOverlay \
    fonts_customization.xml \
    GoogleSansFlex-Regular.ttf \
    Inter-Italic.ttf \
    Inter-Regular.ttf

# SystemUI and Settings with our features. Each device has them. A device that wants the app of AOSP
# sets the variable to false before it inherits this file. README.md tells what the device loses.
HELLUVA_SYSTEMUI ?= true
ifneq ($(strip $(HELLUVA_SYSTEMUI)),false)
PRODUCT_PACKAGES += helluvaSystemUI
endif
HELLUVA_SETTINGS ?= true
ifneq ($(strip $(HELLUVA_SETTINGS)),false)
PRODUCT_PACKAGES += helluvaSettings
endif

# Compile the apps that are always visible in the image. Without this, they are slow after each update
# until Android compiles them, which it does only when the device is not in use.
PRODUCT_DEXPREOPT_SPEED_APPS += \
    helluvaSystemUI \
    Launcher3QuickStep

# The wallpaper picker with our lock screen effects. It replaces ThemePicker of AOSP.
PRODUCT_PACKAGES += helluvaThemePicker

# The default wallpaper. helluvaFrameworkOverlay selects it.
PRODUCT_PACKAGES += helluvaHaloWallpaper

# The clock behind the subject of the wallpaper, and the Shape wallpaper, with a model of 56 MB. The
# overlay of helluvaWallpapers turns the effect on in helluvaSystemUI. The user has a switch for it.
HELLUVA_DEPTH_EFFECT ?= true
ifneq ($(strip $(HELLUVA_DEPTH_EFFECT)),false)
PRODUCT_PACKAGES += helluvaWallpapers
endif

# The app that writes summaries of long chats. helluvaFrameworkOverlay names its service. It is off until
# the user sets it up. It has libraries only for 64-bit ARM.
HELLUVA_SUMMARIES ?= true
ifneq ($(strip $(HELLUVA_SUMMARIES)),false)
PRODUCT_PACKAGES += helluvaSummaries
endif

# The system update app. It works only on devices with A/B updates and gets the updates of helluvaOS, so a build
# with its own updates sets this to false before it inherits this file.
HELLUVA_UPDATER ?= true
ifneq ($(strip $(HELLUVA_UPDATER)),false)
PRODUCT_PACKAGES += helluvaUpdater
endif

# The camera app. A maintainer can name another module before this file is inherited, for example a
# camera app from vendor/gms. The module must override Camera2, or the build has two camera apps.
HELLUVA_CAMERA_APP ?= Aperture
PRODUCT_PACKAGES += $(HELLUVA_CAMERA_APP)

# The boot animation, light and dark. It fits each screen.
PRODUCT_PACKAGES += \
    helluva_bootanimation \
    helluva_bootanimation_dark

# The preset colors of the wallpaper picker. Without this package it has no color page.
PRODUCT_PACKAGES += ThemesStub

# The images of the charger mode
PRODUCT_PACKAGES += charger_res_images_vendor_pixel

# The Google apps are in a private repository. A build without them is a complete AOSP system.
$(call inherit-product-if-exists, vendor/gms/gms.mk)

# The first start. With the Google apps, the setup wizard of Google opens these pages. Without them, the
# entry app runs the same pages. Android accepts only one app with this task.
PRODUCT_PACKAGES += helluvaSetupWizard
ifeq ($(wildcard vendor/gms/gms.mk),)
PRODUCT_PACKAGES += helluvaSetupWizardEntry
PRODUCT_PRODUCT_PROPERTIES += setupwizard.theme=glif_expressive
endif

# The system modules with the signature of Google. Google Play updates only these. A device that needs one of our
# own modules sets this to false before it inherits this file, for example for Connectivity on Linux 7.3.
HELLUVA_GOOGLE_MODULES ?= $(if $(wildcard vendor/google_modules/google_modules.mk),true,false)
ifeq ($(HELLUVA_GOOGLE_MODULES),true)
$(call inherit-product, vendor/google_modules/google_modules.mk)
PRODUCT_PACKAGES += helluvaDocumentsUIGoogleOverlay
else
PRODUCT_PACKAGES += helluvaDocumentsUIOverlay
endif

# The Pixel Launcher also draws the recent apps and the taskbar, so it must match SystemUI. Use it
# only with vendor/gms from the same platform release. The default is the launcher of AOSP.
ifeq ($(HELLUVA_PIXEL_LAUNCHER),true)
$(call inherit-product, vendor/gms/launcher.mk)
endif
