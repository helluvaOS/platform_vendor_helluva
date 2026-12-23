# SPDX-License-Identifier: Apache-2.0
HELLUVA_BOOT_ANIMATION_RES ?= 1440
$(call inherit-product, vendor/helluva/products/helluva_common.mk)

# Settings with two panes: the list on the left and the page on the right
PRODUCT_PRODUCT_PROPERTIES += \
    persist.settings.large_screen_opt.enabled=true

# More than one user, and the rules for apps that support only one orientation
PRODUCT_PACKAGES += \
    helluvaLargeScreenOverlay \
    helluvaLargeScreenSystemUIOverlay
